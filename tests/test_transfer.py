# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

import os
from pathlib import Path
import tempfile
import unittest

from estudio.bridge import Bridge, digest
from estudio.core import ContractError
from estudio.transfer import TransferRoot

PCB=b"(kicad_pcb (version 20240108))"


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.b=Bridge(self.root/"db.sqlite")
        self.addCleanup(self.b.close)
        self.t=TransferRoot(self.root)
        self.addCleanup(self.t.__exit__,None,None,None)
        (self.root/"board.kicad_pcb").write_bytes(PCB)

    def publish(self):
        r=self.t.stage_file(self.b,"board.kicad_pcb","board","pcb","kicad",expected=0)
        self.assertEqual(self.b.approve(r.tx,r.approval),1)
        return r.digest

    def test_native_bytes_roundtrip(self):
        p=Path(__file__).resolve().parents[1]/"apps/kicad/demos/ecc83/ecc83-pp.kicad_pcb"
        data=p.read_bytes()
        (self.root/"board.kicad_pcb").write_bytes(data)
        checksum=self.publish()
        self.assertEqual(checksum,digest(data))
        a=self.t.export(self.b,"board",1,"copy.kicad_pcb",expected_digest=checksum)
        self.assertEqual((self.root/"copy.kicad_pcb").read_bytes(),data)
        self.assertEqual(a,self.t.export(self.b,"board",1,"copy.kicad_pcb",expected_digest=checksum))

    def test_no_overwrite(self):
        checksum=self.publish()
        p=self.root/"copy.kicad_pcb"
        p.write_bytes(b"existing")
        with self.assertRaises(ContractError):
            self.t.export(self.b,"board",1,p.name,expected_digest=checksum)
        self.assertEqual(p.read_bytes(),b"existing")

    def test_wrong_ack(self):
        self.publish()
        with self.assertRaises(ContractError):
            self.t.export(self.b,"board",1,"copy.kicad_pcb",expected_digest="wrong")
        self.assertFalse((self.root/"copy.kicad_pcb").exists())

    def test_path_escape(self):
        for path in ("../board.kicad_pcb","/board.kicad_pcb","a//b.kicad_pcb","a/../b.kicad_pcb"):
            with self.subTest(path=path),self.assertRaises(ContractError):
                self.t.stage_file(self.b,path,"board","pcb","kicad",expected=0)

    def test_symlink_import_export(self):
        (self.root/"alias.kicad_pcb").symlink_to("board.kicad_pcb")
        with self.assertRaises(ContractError):
            self.t.stage_file(self.b,"alias.kicad_pcb","board","pcb","kicad",expected=0)
        checksum=self.publish()
        with self.assertRaises(ContractError):
            self.t.export(self.b,"board",1,"alias.kicad_pcb",expected_digest=checksum)
        self.assertEqual((self.root/"board.kicad_pcb").read_bytes(),PCB)

    def test_symlink_parent(self):
        (self.root/"alias").symlink_to(self.root,target_is_directory=True)
        with self.assertRaises(ContractError):
            self.t.stage_file(self.b,"alias/board.kicad_pcb","board","pcb","kicad",expected=0)

    def test_hardlink_and_fifo(self):
        os.link(self.root/"board.kicad_pcb",self.root/"hard.kicad_pcb")
        os.mkfifo(self.root/"fifo.kicad_pcb")
        for name in ("hard.kicad_pcb","fifo.kicad_pcb"):
            with self.assertRaises(ContractError):
                self.t.stage_file(self.b,name,"board","pcb","kicad",expected=0)

    def test_wrong_format(self):
        (self.root/"board.kicad_pcb").write_bytes(b"not a board")
        with self.assertRaises(ContractError):
            self.publish()
        self.assertEqual(self.b.pending(),())

    def test_real_freecad_fixture(self):
        src=Path(__file__).resolve().parents[1]/"apps/freecad/data/examples/EngineBlock.FCStd"
        data=src.read_bytes()
        (self.root/"model.FCStd").write_bytes(data)
        r=self.t.stage_file(self.b,"model.FCStd","model","enclosure","freecad",expected=0)
        self.b.approve(r.tx,r.approval)
        self.t.export(self.b,"model",1,"copy.FCStd",expected_digest=r.digest)
        self.assertEqual((self.root/"copy.FCStd").read_bytes(),data)


    def test_fcstd_archive_member_boundaries(self):
        import io
        import stat
        import warnings
        import zipfile
        from estudio.transfer import check_type

        def archive(extra):
            data=io.BytesIO()
            with warnings.catch_warnings():
                warnings.simplefilter("ignore",UserWarning)
                with zipfile.ZipFile(data,"w") as z:
                    z.writestr("Document.xml",b"<Document/>")
                    for name in extra:
                        z.writestr(name,b"x")
            return data.getvalue()

        check_type("model.FCStd","enclosure",archive(["Shape.brp","GuiDocument.xml"]))
        link=zipfile.ZipInfo("link")
        link.create_system=3
        link.external_attr=(stat.S_IFLNK|0o777)<<16
        for extra in (["../escape"],["/absolute"],["a\\b"],["C:/x"],["nested/../x"],
                      ["same","same"],["file","file/child"],[link],["bad\nname"]):
            with self.subTest(extra=extra),self.assertRaises(ContractError):
                check_type("model.FCStd","enclosure",archive(extra))
