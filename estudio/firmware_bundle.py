"""E5D local firmware release artifact, not authorization to flash.

The coordinator and compiler are trusted. ZIP manifest provides integrity and
lineage, not a signature or reproducible-build attestation.
"""
import io
import json
from pathlib import Path
import zipfile

from .bridge import digest, identity, revision
from .core import ContractError
from .firmware import AVRFixture, CONFIG, FLASH_LIMIT, validate_firmware
from .transfer import TransferRoot

LIMITS={"main.c":65536,"platformio.ini":4096,"firmware.hex":256*1024,
        "firmware.elf":4*1024*1024,"flash.bin":FLASH_LIMIT}
MAX_MANIFEST=16384
MAX_PACKAGE=sum(LIMITS.values())+MAX_MANIFEST+8192


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode("ascii")


def manifest(files,source,source_rev,hex_id,hex_rev,review):
    identity(source)
    identity(hex_id)
    revision(source_rev,1)
    revision(hex_rev,1)
    if source==hex_id or type(review) is not AVRFixture or set(files)!=set(LIMITS):
        raise ContractError("invalid bundle inputs")
    for name,data in files.items():
        if not isinstance(data,bytes) or not 0<len(data)<=LIMITS[name]:
            raise ContractError("invalid member size: "+name)
    if files["main.c"]!=review.source() or files["platformio.ini"]!=CONFIG.encode("ascii"):
        raise ContractError("source or build config mismatch")
    validate_firmware(files["firmware.hex"],files["firmware.elf"],files["flash.bin"],review)
    return {"schema":1,"target":"uno/atmega328p","fixture":review.number,
            "source":{"id":source,"revision":source_rev},
            "hex":{"id":hex_id,"revision":hex_rev},
            "members":{name:{"sha256":digest(data),"bytes":len(data)} for name,data in files.items()},
            "qualification":"trusted local AVR build; no hardware execution"}


def create_bundle(files,source,source_rev,hex_id,hex_rev,review):
    meta=manifest(files,source,source_rev,hex_id,hex_rev,review)
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w",compression=zipfile.ZIP_STORED) as z:
        for name,data in sorted(dict(files,**{"manifest.json":canonical(meta)}).items()):
            info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0))
            info.create_system=3
            info.external_attr=0o100644<<16
            z.writestr(info,data)
    return out.getvalue()


def validate_bundle(data,source,source_rev,hex_id,hex_rev,review):
    if not isinstance(data,bytes) or not 0<len(data)<=MAX_PACKAGE:
        raise ContractError("invalid bundle size")
    limits=dict(LIMITS,**{"manifest.json":MAX_MANIFEST})
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            entries=z.infolist()
            if len(entries)!=len(limits) or {e.filename for e in entries}!=set(limits):
                raise ContractError("unexpected, missing or duplicate ZIP member")
            for e in entries:
                if (e.compress_type!=zipfile.ZIP_STORED or e.flag_bits&1 or e.is_dir()
                        or not 0<e.file_size<=limits[e.filename] or e.compress_size!=e.file_size):
                    raise ContractError("invalid ZIP member")
            files={name:z.read(name) for name in LIMITS}
            expected=manifest(files,source,source_rev,hex_id,hex_rev,review)
            if z.read("manifest.json")!=canonical(expected):
                raise ContractError("manifest or member digest mismatch")
    except (zipfile.BadZipFile,RuntimeError,NotImplementedError,OSError,ValueError) as exc:
        raise ContractError("invalid firmware package: "+str(exc)) from exc
    return files,expected


def snapshot(bridge,source,source_rev,hex_id,hex_rev):
    s,h=bridge.latest(source),bridge.latest(hex_id)
    if (s is None or h is None or s["kind"]!="firmware-source" or h["kind"]!="firmware-hex"
            or s["rev"]!=source_rev or h["rev"]!=hex_rev
            or json.loads(h["inputs"])!={source:source_rev}):
        raise ContractError("stale or wrong firmware lineage")
    bridge.dependencies(hex_id,"firmware-hex",hex_rev,{source:source_rev})
    return bridge.read(source,source_rev),bridge.read(hex_id,hex_rev)


def stage_bundle(bridge,job,proof,source,source_rev,hex_id,hex_rev,target,expected,*,review):
    """Use the exact approved HEX and hashes observed by the native adapter."""
    for key in (source,hex_id,target):
        identity(key)
    revision(source_rev,1)
    revision(hex_rev,1)
    revision(expected)
    if len({source,hex_id,target})!=3:
        raise ContractError("distinct artifact identities required")
    with bridge.atomic():
        src,hex_data=snapshot(bridge,source,source_rev,hex_id,hex_rev)
        bridge.dependencies(target,"firmware-bundle",expected,{hex_id:hex_rev})
    paths={"main.c":"src/main.c","platformio.ini":"platformio.ini",
           "firmware.hex":".pio/build/uno/firmware.hex",
           "firmware.elf":".pio/build/uno/firmware.elf","flash.bin":"flash.bin"}
    # The existing TransferRoot intentionally excludes dot-prefixed components.
    # Anchor the trusted native output directory separately.
    files={}
    with TransferRoot(job) as root:
        for name in ("main.c","platformio.ini","flash.bin"):
            with root.parent(paths[name]) as (fd,leaf):
                files[name]=root.read_at(fd,leaf)
    build=Path(job)/".pio/build/uno"
    with TransferRoot(build) as root:
        for name in ("firmware.hex","firmware.elf"):
            with root.parent(name) as (fd,leaf):
                files[name]=root.read_at(fd,leaf)
    if (files["main.c"]!=src or files["firmware.hex"]!=hex_data
            or proof.get("flash_sha256")!=digest(files["flash.bin"])
            or proof.get("elf_sha256")!=digest(files["firmware.elf"])
            or proof.get("config_sha256")!=digest(files["platformio.ini"])
            or proof.get("flash_bytes")!=len(files["flash.bin"])):
        raise ContractError("native job differs from approved build evidence")
    data=create_bundle(files,source,source_rev,hex_id,hex_rev,review)
    return bridge.stage(target,"firmware-bundle","estudio",data,expected=expected,
                        inputs={hex_id:hex_rev})


def export_bundle(bridge,root,relative,target,target_rev,expected_digest,*,source,source_rev,hex_id,hex_rev,review):
    """No stale export, no overwrite, and readback verification under DB lock."""
    for key in (source,hex_id,target):
        identity(key)
    for rev in (source_rev,hex_rev,target_rev):
        revision(rev,1)
    with bridge.atomic():
        src,hex_data=snapshot(bridge,source,source_rev,hex_id,hex_rev)
        row=bridge.latest(target)
        if (row is None or row["kind"]!="firmware-bundle" or row["rev"]!=target_rev
                or row["digest"]!=expected_digest or json.loads(row["inputs"])!={hex_id:hex_rev}):
            raise ContractError("stale or unapproved package")
        bridge.dependencies(target,"firmware-bundle",target_rev,{hex_id:hex_rev})
        files,_=validate_bundle(bridge.read(target,target_rev),source,source_rev,hex_id,hex_rev,review)
        if files["main.c"]!=src or files["firmware.hex"]!=hex_data:
            raise ContractError("package differs from current approved build")
        with TransferRoot(root) as transfer:
            return transfer.export(bridge,target,target_rev,relative,expected_digest=expected_digest)
