import io
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path
from estudio.bridge import Bridge, digest
from estudio.core import ContractError
from estudio.firmware import AVRFixture, CONFIG
from estudio.firmware_bundle import create_bundle, validate_bundle, stage_bundle, export_bundle


def record(address,kind,data=b""):
    b=bytes([len(data)])+address.to_bytes(2,"big")+bytes([kind])+data
    return b":"+(b+bytes([-sum(b)%256])).hex().upper().encode()+b"\n"


def fixture(review):
    image=bytes(range(32))+review.marker
    elf=b"\x7fELF\x01\x01\x01"+bytes(9)+struct.pack("<HHI",2,83,1)+bytes(28)+image
    return {"main.c":review.source(),"platformio.ini":CONFIG.encode(),
            "firmware.hex":record(0,0,image)+record(0,1),"firmware.elf":elf,"flash.bin":image}


class FirmwareBundleTests(unittest.TestCase):
    def setUp(self):
        self.review=AVRFixture(1)
        self.files=fixture(self.review)
        self.args=("src",1,"hex",1,self.review)
        self.data=create_bundle(self.files,*self.args)

    def test_deterministic_roundtrip(self):
        self.assertEqual(self.data,create_bundle(self.files,*self.args))
        members,meta=validate_bundle(self.data,*self.args)
        self.assertEqual(members,self.files)
        self.assertEqual(meta["members"]["flash.bin"]["sha256"],digest(self.files["flash.bin"]))

    def test_wrong_lineage_and_member(self):
        with self.assertRaises(ContractError):
            validate_bundle(self.data,"src",2,"hex",1,self.review)
        for name in ("flash.bin","manifest.json","firmware.elf"):
            dst=io.BytesIO()
            with zipfile.ZipFile(io.BytesIO(self.data)) as orig,zipfile.ZipFile(dst,"w") as z:
                for key in orig.namelist():
                    z.writestr(key,orig.read(key)+(b"x" if key==name else b""))
            with self.subTest(name=name),self.assertRaises(ContractError):
                validate_bundle(dst.getvalue(),*self.args)

    def test_extra_and_compressed_members(self):
        for extra,compression in ((True,zipfile.ZIP_STORED),(False,zipfile.ZIP_DEFLATED)):
            dst=io.BytesIO()
            with zipfile.ZipFile(io.BytesIO(self.data)) as orig,zipfile.ZipFile(dst,"w",compression=compression) as z:
                for key in orig.namelist():
                    z.writestr(key,orig.read(key))
                if extra:
                    z.writestr("../escape",b"x")
            with self.assertRaises(ContractError):
                validate_bundle(dst.getvalue(),*self.args)

    def test_stage_export_approval_and_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            job=root/"job"
            (job/"src").mkdir(parents=True)
            build=job/".pio/build/uno"
            build.mkdir(parents=True)
            for name,data in self.files.items():
                path=(job/"src"/name if name=="main.c" else
                      build/name if name in ("firmware.elf","firmware.hex") else job/name)
                path.write_bytes(data)
            proof={"flash_sha256":digest(self.files["flash.bin"]),"flash_bytes":len(self.files["flash.bin"]),
                   "elf_sha256":digest(self.files["firmware.elf"]),"config_sha256":digest(self.files["platformio.ini"])}
            with Bridge(root/"db.sqlite") as b:
                src=b.stage("src","firmware-source","estudio",self.files["main.c"],expected=0)
                b.approve(src.tx,src.approval)
                hx=b.stage("hex","firmware-hex","platformio",self.files["firmware.hex"],expected=0,inputs={"src":1})
                b.approve(hx.tx,hx.approval)
                with self.assertRaises(ContractError):
                    stage_bundle(b,job,dict(proof,elf_sha256="wrong"),"src",1,"hex",1,"pack",0,review=self.review)
                r=stage_bundle(b,job,proof,"src",1,"hex",1,"pack",0,review=self.review)
                def export(name):
                    return export_bundle(b,root,name,"pack",1,r.digest,source="src",source_rev=1,
                                         hex_id="hex",hex_rev=1,review=self.review)
                with self.assertRaises(ContractError):
                    export("out.zip")
                b.approve(r.tx,r.approval)
                export("out.zip")
                export("out.zip")
                self.assertEqual((root/"out.zip").read_bytes(),self.data)
                (root/"conflict.zip").write_bytes(b"existing")
                with self.assertRaises(ContractError):
                    export("conflict.zip")
                next_src=b.stage("src","firmware-source","estudio",AVRFixture(2).source(),expected=1)
                b.approve(next_src.tx,next_src.approval)
                with self.assertRaises(ContractError):
                    export("stale.zip")
                self.assertFalse((root/"stale.zip").exists())
