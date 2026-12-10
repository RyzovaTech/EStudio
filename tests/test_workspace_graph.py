# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

import tempfile
import unittest
from pathlib import Path
import zipfile
from estudio.bridge import Bridge
from estudio.core import ContractError
from estudio.workspace_service import Workspace

class WorkspaceGraphTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.w=Workspace(self.root)
        self.params={"board_path":"board.kicad_pcb","schematic_path":"board.kicad_sch",
                     "project_path":"board.kicad_pro","model_path":"part.FCStd",
                     "path":"board.kicad_pcb","fixture":"1","width":"40","depth":"25","height":"3"}
        (self.root/"board.kicad_pcb").write_bytes(b"(kicad_pcb)")
        (self.root/"board.kicad_sch").write_bytes(b"(kicad_sch)")
        (self.root/"board.kicad_pro").write_bytes(b"{}")
        with zipfile.ZipFile(self.root/"part.FCStd","w") as z:
            z.writestr("Document.xml",b"<Document/>")

    def action(self,name,approve=True):
        self.w.stage(name,self.params)
        r=self.w.inspect()["pending"][0]
        self.w.decide(r["tx"],r["approval"],approve)

    def test_design_and_exact_sources(self):
        self.action("stage-design")
        for action in ("stage-board","stage-schematic","stage-project","stage-model","stage-firmware"):
            self.action(action)
        with Bridge(self.w.db) as b:
            for role in ("board","schematic","project","model","source"):
                self.assertEqual(b.latest(role)["inputs"],'{"design":1}')
        (self.root/"board.kicad_pcb").write_bytes(b"(kicad_pcb changed)")
        with self.assertRaises(ContractError):
            self.w.stage("stage-board",self.params)
        self.action("stage-design")
        self.assertEqual({r["id"]:r["state"] for r in self.w.inspect()["artifacts"]}["board"],"stale or corrupt")
        self.action("stage-board")
        self.assertEqual({r["id"]:r["state"] for r in self.w.inspect()["artifacts"]}["board"],"current")

    def test_rejected_plan_does_not_publish(self):
        self.action("stage-design",False)
        self.assertFalse(self.w.inspect()["artifacts"])

    def test_candidate_and_package_require_approved_inputs(self):
        for action in ("candidate","readiness","package-firmware","export-candidate"):
            with self.assertRaises(ContractError):
                self.w.stage(action,dict(self.params,output="out.zip"))
        self.assertFalse((self.root/"out.zip").exists())
