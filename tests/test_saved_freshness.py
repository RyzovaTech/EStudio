# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

import tempfile
import unittest
from pathlib import Path
from estudio.bridge import Bridge
from estudio.freshness import require_matched
from estudio.core import ContractError
from estudio.workspace_service import Workspace

class SavedFreshnessTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name)
        self.board=self.root/"board.kicad_pcb"
        self.board.write_bytes(b"(kicad_pcb)")
        self.w=Workspace(self.root)
        self.params={"path":self.board.name,"output":"old.zip"}

    def approve(self):
        r=self.w.inspect()["pending"][0]
        return self.w.decide(r["tx"],r["approval"],True)

    def board_stage(self):
        self.w.stage("stage-board",self.params)

    def fake_descendant(self,key="fabrication",kind="fabrication-bundle",owner="estudio",inputs=None):
        # Synthetic payloads only for testing freshness before domain validation.
        with Bridge(self.w.db) as b:
            r=b.stage(key,kind,owner,b"synthetic",expected=0,inputs=inputs or {"board":1})
            b.approve(r.tx,r.approval)

    def test_disk_edit_transitive_and_restart(self):
        self.board_stage()
        self.approve()
        self.fake_descendant()
        self.fake_descendant("readiness","readiness-report",inputs={"fabrication":1})
        self.assertEqual(self.w.inspect()["impact"],{})
        self.board.write_bytes(b"(kicad_pcb)\n")
        self.w=Workspace(self.root)
        result=self.w.inspect()
        self.assertEqual(result["impact"][self.board.name],["board","fabrication","readiness"])
        self.assertTrue(all(r["state"]=="saved source changed" for r in result["artifacts"]))
        self.assertTrue(all(r["journal_state"]=="current" for r in result["artifacts"]))
        with self.assertRaisesRegex(ContractError,"saved source freshness blocked"):
            self.w.stage("export-fabrication",self.params)
        self.assertFalse((self.root/"old.zip").exists())
        self.board_stage()
        self.approve()
        result=self.w.inspect()
        self.assertEqual({r["id"]:r["state"] for r in result["artifacts"]}["board"],"current")
        self.assertEqual({r["id"]:r["journal_state"] for r in result["artifacts"]}["fabrication"],"stale")

    def test_changed_before_approval_rolls_back(self):
        self.board_stage()
        self.board.write_bytes(b"(kicad_pcb changed)")
        with self.assertRaisesRegex(ContractError,"saved source freshness blocked"):
            self.approve()
        self.assertEqual(self.w.inspect()["artifacts"],[])
        self.assertEqual(len(self.w.inspect()["pending"]),1)

    def test_deleted_replaced_and_restored_source(self):
        self.board_stage()
        self.approve()
        self.board.unlink()
        self.assertEqual(self.w.inspect()["artifacts"][0]["saved_sources"][0]["status"],"unavailable")
        other=self.root/"other"
        other.write_bytes(b"(kicad_pcb)")
        self.board.symlink_to(other)
        self.assertEqual(self.w.inspect()["artifacts"][0]["saved_sources"][0]["status"],"unavailable")
        self.board.unlink()
        self.board.write_bytes(b"(kicad_pcb)")
        self.assertEqual(self.w.inspect()["artifacts"][0]["state"],"current")

    def test_legacy_requires_explicit_restage_even_if_deduplicated(self):
        with Bridge(self.w.db) as b:
            r=b.stage("board","pcb","kicad",self.board.read_bytes(),expected=0)
            b.approve(r.tx,r.approval)
        self.assertEqual(self.w.inspect()["artifacts"][0]["state"],"saved source unverified")
        self.board_stage()
        self.assertEqual(self.approve(),1)
        self.assertEqual(self.w.inspect()["artifacts"][0]["state"],"current")

    def test_rejected_rebinding_does_not_replace_origin(self):
        self.board_stage()
        self.approve()
        alias=self.root/"other.kicad_pcb"
        alias.write_bytes(self.board.read_bytes())
        self.w.stage("stage-board",dict(self.params,path=alias.name))
        r=self.w.inspect()["pending"][0]
        self.w.decide(r["tx"],r["approval"],False)
        self.board.write_bytes(b"(kicad_pcb changed)")
        self.assertEqual(self.w.inspect()["artifacts"][0]["state"],"saved source changed")

    def test_dependency_save_after_output_staged_blocks_approval(self):
        self.board_stage()
        self.approve()
        with Bridge(self.w.db) as b:
            b.stage("fabrication","fabrication-bundle","estudio",b"synthetic",expected=0,inputs={"board":1})
        self.board.write_bytes(b"(kicad_pcb changed)")
        with self.assertRaisesRegex(ContractError,"saved source freshness blocked"):
            self.approve()
        self.assertEqual(len(self.w.inspect()["pending"]),1)

    def test_refusal_deduplicates_before_display_limit(self):
        findings=[{"path":"board.kicad_pcb","artifact":"design","revision":1,"status":"changed"} for _ in range(8)]
        findings.append({"path":"board.kicad_pcb","artifact":"board","revision":1,"status":"changed"})
        findings.append({"path":"part.FCStd","artifact":"model","revision":1,"status":"unavailable"})
        with self.assertRaises(ContractError) as cm:
            require_matched(findings)
        text=str(cm.exception)
        self.assertEqual(text.count("board.kicad_pcb"),1)
        self.assertIn("part.FCStd",text)
        self.assertIn("2 recorded origin(s)",text)
        self.assertEqual(len(findings),10)
