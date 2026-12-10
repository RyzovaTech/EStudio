# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from estudio.workspace_service import Workspace
from estudio.bridge import Bridge
from estudio.core import ContractError
from estudio import worker

class ReviewRecoveryTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name)
        self.w=Workspace(self.root)

    def stage(self):
        self.w.stage("stage-divider",{"volts":"10","upper":"1000","lower":"1000"})
        return self.w.inspect()["pending"][0]

    def test_preview_survives_controller_restart(self):
        r=self.stage()
        self.assertIn("text_prefix",r["preview"]["detail"])
        w=Workspace(self.root)
        self.assertEqual(w.inspect()["pending"][0]["preview"],r["preview"])
        w.decide(r["tx"],r["approval"],True)
        self.assertFalse(w.inspect()["pending"])

    def test_preview_tamper_fails_closed(self):
        r=self.stage()
        with Bridge(self.w.db) as b:
            b.db.execute("UPDATE workspace_preview SET body='{}'")
        self.assertIsNone(self.w.inspect()["pending"][0]["preview"])
        with self.assertRaisesRegex(ContractError,"preview integrity"):
            self.w.decide(r["tx"],r["approval"],True)
        self.assertFalse(self.w.inspect()["artifacts"])
        self.w.decide(r["tx"],r["approval"],False)

    def test_cancel_before_stage(self):
        job=worker.Job()
        job.cancel()
        with self.assertRaises(ContractError):
            self.w.stage("stage-divider",{"volts":"10","upper":"1000","lower":"1000"},job=job)
        self.assertFalse(self.w.inspect()["pending"])

    def test_missing_preview_not_approved(self):
        r=self.stage()
        with Bridge(self.w.db) as b:
            b.db.execute("DELETE FROM workspace_preview")
        with self.assertRaisesRegex(ContractError,"preview missing"):
            self.w.decide(r["tx"],r["approval"],True)

    def test_filtered_environment_and_limits(self):
        job=worker.Job()
        out=self.root/"out"
        code="import os,resource;print(os.getenv('E8C_TEST_SECRET'));print(resource.getrlimit(resource.RLIMIT_CORE)[0])"
        with worker.activate(job),out.open("w") as f:
            r=worker.run([sys.executable,"-c",code],cwd=self.root,
                         env=dict(os.environ,E8C_TEST_SECRET="test"),stdout=f,timeout=5)
        self.assertEqual(r.returncode,0)
        self.assertEqual(out.read_text().splitlines(),["None","0"])

    def test_cancel_running_process(self):
        job=worker.Job()
        timer=threading.Timer(.3,job.cancel)
        timer.start()
        try:
            start=time.monotonic()
            with worker.activate(job),self.assertRaisesRegex(ContractError,"cancelled"):
                worker.run([sys.executable,"-c","import time;time.sleep(20)"],
                           cwd=self.root,env=os.environ.copy(),timeout=25)
            self.assertLess(time.monotonic()-start,5)
            self.assertIsNone(job.command)
        finally:
            timer.cancel()

    def test_storage_admission(self):
        (self.root/"payload").write_bytes(b"abc")
        from unittest.mock import patch
        with patch.object(worker,"PROJECT_LIMIT",2),self.assertRaisesRegex(ContractError,"storage admission"):
            worker.storage(self.root)
