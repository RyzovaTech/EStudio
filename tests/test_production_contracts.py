# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

import tempfile
import unittest
from pathlib import Path
from estudio.workspace_service import Workspace
from estudio.core import ContractError
from estudio.bridge import Bridge
from estudio.performance import measure
from scripts.e7_package import build,install

class ProductionContracts(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name)

    def test_stage_review_reject_and_approve(self):
        w=Workspace(self.root)
        params={"volts":"10","upper":"1000","lower":"1000"}
        w.stage("stage-divider",params)
        state=w.inspect()
        self.assertFalse(state["artifacts"])
        self.assertEqual(len(state["pending"]),1)
        r=state["pending"][0]
        with self.assertRaises(ContractError):
            w.stage("stage-divider",params)
        with self.assertRaises(ContractError):
            w.decide(r["tx"],"bad",True)
        w.decide(r["tx"],r["approval"],False)
        w.stage("stage-divider",params)
        r=w.inspect()["pending"][0]
        w.decide(r["tx"],r["approval"],True)
        self.assertEqual(w.inspect()["artifacts"][0]["id"],"deck")
        self.assertFalse(w.inspect()["manufacturing_authorized"])

    def test_stale_inspection(self):
        w=Workspace(self.root)
        with Bridge(w.db) as b:
            for data,expected in ((b"one",0),(b"two",1)):
                r=b.stage("board","pcb","kicad",data,expected=expected)
                b.approve(r.tx,r.approval)
                if expected==0:
                    r=b.stage("step","step","kicad",b"step",expected=0,inputs={"board":1})
                    b.approve(r.tx,r.approval)
        self.assertEqual({i["id"]:i["state"] for i in w.inspect()["artifacts"]}["step"],"stale or corrupt")

    def test_source_kit(self):
        root=Path(__file__).resolve().parents[1]
        a=self.root/"a.zip"
        b=self.root/"b.zip"
        sha=build(root,a,"a"*64)
        self.assertEqual(build(root,b,"a"*64),sha)
        self.assertEqual(a.read_bytes(),b.read_bytes())
        with self.assertRaises(ValueError):
            install(a,self.root/"bad","0"*64)
        target=self.root/"installed"
        install(a,target,sha)
        self.assertTrue((target/"estudio/workspace.py").is_file())
        self.assertFalse((target/"apps").exists())
        with self.assertRaises(FileExistsError):
            install(a,target,sha)

    def test_benchmark_integrity(self):
        r=measure(self.root,5,1024)
        self.assertEqual(r["count"],5)
        self.assertGreater(r["database_bytes"],0)
