"""E5C: bounded AVR firmware compilation through actual PlatformIO Core.

Trusted local toolchain and package registry; no arbitrary source or flashing.
"""
from dataclasses import dataclass
import os
from pathlib import Path
import re
import struct
import subprocess
from .worker import run as supervised_run
from uuid import uuid4

from .bridge import digest, identity, revision
from .core import ContractError
from .transfer import TransferRoot

FLASH_LIMIT=32256
CONFIG="""[env:uno]
platform = platformio/atmelavr@5.1.0
board = uno
platform_packages = platformio/toolchain-atmelavr@1.70300.191015
"""


@dataclass(frozen=True)
class AVRFixture:
    number: int

    def __post_init__(self):
        if type(self.number) is not int or not 1<=self.number<=999999:
            raise ContractError("invalid fixture revision number")

    @property
    def marker(self):
        return f"ESTUDIO-AVR-{self.number:06d}".encode("ascii")

    def source(self):
        return (f'#include <avr/io.h>\n#include <avr/pgmspace.h>\n'
                f'static const char marker[] PROGMEM = "{self.marker.decode()}";\n'
                'int main(void) {\n'
                '    DDRB |= _BV(DDB5);\n'
                '    for (;;) {\n'
                '        for (unsigned char i=0; i<sizeof(marker)-1; ++i) {\n'
                '            PORTB = (PORTB & ~_BV(PORTB5)) | ((pgm_read_byte(&marker[i]) & 1) << PORTB5);\n'
                '        }\n'
                '    }\n'
                '}\n').encode("ascii")



@dataclass(frozen=True)
class RCDriveFixture(AVRFixture):
    """Canonical Uno D13/PB5 high-output fixture; not a measured hardware step."""
    def source(self):
        return (f'#include <avr/io.h>\n#include <avr/pgmspace.h>\n'
                f'static const char marker[] PROGMEM = "{self.marker.decode()}";\n'
                'static volatile unsigned char observed;\n'
                'int main(void) {\n'
                '    DDRB |= _BV(DDB5);\n'
                '    PORTB |= _BV(PORTB5);\n'
                '    for (;;) {\n'
                '        for (unsigned char i=0; i<sizeof(marker)-1; ++i) {\n'
                '            observed = pgm_read_byte(&marker[i]);\n'
                '        }\n'
                '    }\n'
                '}\n').encode("ascii")


def decode_hex(data):
    """Strict AVR flash Intel HEX validation; returns contiguous bytes."""
    if not isinstance(data,bytes) or not 0<len(data)<=256*1024:
        raise ContractError("invalid HEX size")
    try:
        lines=data.decode("ascii").splitlines()
        image={}
        upper=0
        eof=False
        for line in lines:
            if eof or not re.fullmatch(r":[0-9a-fA-F]{10,520}",line) or len(line)%2!=1:
                raise ValueError("invalid record or data after EOF")
            raw=bytes.fromhex(line[1:])
            count,address,kind=raw[0],int.from_bytes(raw[1:3],"big"),raw[3]
            payload=raw[4:-1]
            if len(payload)!=count or sum(raw)%256:
                raise ValueError("record length or checksum mismatch")
            if kind==0:
                if count==0 or address+count>65536:
                    raise ValueError("invalid data record")
                for i,v in enumerate(payload):
                    loc=upper+address+i
                    if loc>=FLASH_LIMIT or loc in image:
                        raise ValueError("flash range or overlap")
                    image[loc]=v
            elif kind==1:
                if count or address:
                    raise ValueError("invalid EOF")
                eof=True
            elif kind in (2,4):
                if count!=2 or address:
                    raise ValueError("invalid extended address")
                upper=int.from_bytes(payload,"big")*(16 if kind==2 else 65536)
            else:
                raise ValueError("unsupported AVR record type")
        if not eof or len(image)<32 or 0 not in image:
            raise ValueError("missing EOF or reset-vector image")
        end=max(image)+1
        return bytes(image.get(i,255) for i in range(end))
    except (ValueError,UnicodeError,IndexError) as exc:
        raise ContractError("invalid AVR HEX: "+str(exc)) from exc


def validate_firmware(hex_data,elf_data,binary,review):
    if type(review) not in (AVRFixture,RCDriveFixture):
        raise ContractError("invalid firmware review")
    image=decode_hex(hex_data)
    if (not isinstance(elf_data,bytes) or not 52<=len(elf_data)<=4*1024*1024
            or elf_data[:7]!=b"\x7fELF\x01\x01\x01"
            or struct.unpack_from("<HH",elf_data,16)!=(2,83)
            or struct.unpack_from("<I",elf_data,20)[0]!=1):
        raise ContractError("expected executable AVR ELF32")
    if image!=binary or image.count(review.marker)!=1 or review.marker not in elf_data:
        raise ContractError("firmware image or source marker mismatch")
    return image


class NativeFirmware:
    def __init__(self,root,pio,core_dir):
        self.root=Path(root).resolve(strict=True)
        self.pio=Path(pio).absolute()
        self.core=Path(core_dir).resolve()
        if not self.root.is_dir() or not self.pio.is_file() or not os.access(self.pio,os.X_OK):
            raise ContractError("trusted PlatformIO executable and root required")
        self.core.mkdir(parents=True,exist_ok=True)

    def stage(self,bridge,source,source_rev,source_sha,target,expected,*,review):
        if type(review) not in (AVRFixture,RCDriveFixture):
            raise ContractError("explicit canonical firmware review required")
        identity(source)
        identity(target)
        revision(source_rev,1)
        revision(expected)
        with bridge.atomic():
            row=bridge.latest(source)
            if (row is None or row["kind"]!="firmware-source" or row["rev"]!=source_rev
                    or row["digest"]!=source_sha or bridge.read(source,source_rev)!=review.source()):
                raise ContractError("source revision/digest or canonical firmware mismatch")
            bridge.dependencies(target,"firmware-hex",expected,{source:source_rev})
        job=self.root/("fw-"+uuid4().hex)
        job.mkdir(mode=0o700)
        (job/"src").mkdir()
        config=job/"platformio.ini"
        config.write_text(CONFIG,encoding="ascii")
        with TransferRoot(job) as files:
            files.export(bridge,source,source_rev,"src/main.c",expected_digest=source_sha)
            env=os.environ.copy()
            for key in tuple(env):
                if key.startswith("PLATFORMIO_"):
                    env.pop(key)
            env.update({"PLATFORMIO_CORE_DIR":str(self.core),"PLATFORMIO_SETTING_ENABLE_TELEMETRY":"no",
                        "PLATFORMIO_SETTING_CHECK_PLATFORMIO_INTERVAL":"0","LC_ALL":"C"})
            with (job/"build.log").open("w") as log:
                result=supervised_run([str(self.pio),"run","--project-dir",str(job),"--environment","uno"],
                                      cwd=job,env=env,stdin=subprocess.DEVNULL,stdout=log,
                                      stderr=subprocess.STDOUT,timeout=900)
            if result.returncode:
                raise ContractError("PlatformIO build failed: "+str(result.returncode))
            if digest((job/"src/main.c").read_bytes())!=source_sha or config.read_text()!=CONFIG:
                raise ContractError("build changed source or config")
            build=job/".pio/build/uno"
            elf=build/"firmware.elf"
            hexfile=build/"firmware.hex"
            if not elf.is_file() or not hexfile.is_file() or elf.stat().st_size>4*1024*1024 or hexfile.stat().st_size>256*1024:
                raise ContractError("missing or oversized native build artifacts")
            objcopy=self.core/"packages/toolchain-atmelavr/bin/avr-objcopy"
            binary=job/"flash.bin"
            supervised_run([str(objcopy),"-O","binary","-R",".eeprom",str(elf),str(binary)],
                           cwd=job,env=env,stdin=subprocess.DEVNULL,check=True,timeout=30)
            if not binary.is_file() or not 0<binary.stat().st_size<=FLASH_LIMIT:
                raise ContractError("invalid flash binary length")
            data=hexfile.read_bytes()
            image=validate_firmware(data,elf.read_bytes(),binary.read_bytes(),review)
            receipt=bridge.stage(target,"firmware-hex","platformio",data,expected=expected,
                                 inputs={source:source_rev})
        return receipt,{"flash_bytes":len(image),"flash_sha256":digest(image),
                        "elf_sha256":digest(elf.read_bytes()),"config_sha256":digest(CONFIG.encode())},job
