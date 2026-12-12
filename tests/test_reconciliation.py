# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

import tempfile
from pathlib import Path
import unittest
from types import SimpleNamespace
from estudio import lifecycle
from estudio.bridge import Bridge,digest
from estudio.core import ContractError
from estudio.workspace_service import Workspace

class ReconciliationTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name).resolve()
        self.w=Workspace(self.root)

    def test_interrupted_receipt_observed_without_approval(self):
        self.w.stage("stage-divider",{"volts":"10","upper":"1000","lower":"1000"})
        with Bridge(self.w.db) as b:
            b.db.execute("UPDATE workspace_operations SET status='running'")
        state=Workspace(self.root).inspect()
        self.assertEqual(state["recovery"][0]["status"],"receipt staged")
        self.assertEqual(len(state["pending"]),1)
        self.assertFalse(state["artifacts"])

    def test_historical_export_observation_not_replay(self):
        with Bridge(self.w.db) as b:
            r=b.stage("board","pcb","kicad",b"(kicad_pcb)",expected=0)
            b.approve(r.tx,r.approval)
            operation=lifecycle.begin(b,"export-fabrication")
            lifecycle.export_intent(b,operation,("board",1,r.digest),"copy.kicad_pcb")
        (self.root/"copy.kicad_pcb").write_bytes(b"(kicad_pcb)")
        state=Workspace(self.root).inspect()
        self.assertEqual(state["recovery"][0]["status"],"matching historical file observed")
        self.assertFalse(state["recovery"][0]["automatic_replay"])
        (self.root/"copy.kicad_pcb").write_bytes(b"changed")
        self.assertEqual(self.w.inspect()["recovery"][0]["status"],"export bytes differ; review")

    def test_strict_unqualified_engine_fails_closed(self):
        w=Workspace(self.root,sandbox=SimpleNamespace(project=self.root))
        with self.assertRaisesRegex(ContractError,"no unconfined fallback"):
            w.stage("compile",{"fixture":"1"})
        self.assertFalse(w.inspect()["pending"])

    def test_direct_change_separate_from_review_impact(self):
        board=self.root/"board.kicad_pcb"
        board.write_bytes(b"(kicad_pcb)")
        self.w.stage("stage-board",{"path":board.name})
        r=self.w.inspect()["pending"][0]
        self.w.decide(r["tx"],r["approval"],True)
        with Bridge(self.w.db) as b:
            r=b.stage("fabrication","fabrication-bundle","estudio",b"fixture",expected=0,inputs={"board":1})
            b.approve(r.tx,r.approval)
        board.write_bytes(b"(kicad_pcb)\n")
        impact=self.w.inspect()["impact_details"][board.name]
        self.assertEqual(impact["direct_source_artifacts"],["board"])
        self.assertEqual(impact["requires_review"],["fabrication"])

    def test_bubblewrap_requires_explicit_user_namespace(self):
        from estudio.sandbox import Sandbox
        # Command construction only; actual namespaces exercised by native CI.
        profile=Sandbox.__new__(Sandbox)
        profile.project=self.root
        profile.cgroup=self.root/"test-cgroup"
        profile.cgroup.mkdir()
        (profile.cgroup/"cgroup.subtree_control").write_text("cpu memory pids")
        profile.readonly=()
        profile.bwrap="/usr/bin/bwrap"
        job=self.root/"job"
        job.mkdir()
        cmd=profile.command(["/usr/bin/python3","-V"],job,{})
        for flag in ("--unshare-all","--unshare-user","--disable-userns","--cap-drop","--clearenv"):
            self.assertIn(flag,cmd)
        self.assertLess(cmd.index("--unshare-user"),cmd.index("--disable-userns"))
