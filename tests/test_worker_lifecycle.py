# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from estudio import lifecycle,worker
from estudio.bridge import Bridge
from estudio.core import ContractError
from estudio.workspace_service import Workspace

class WorkerLifecycleTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        self.w=Workspace(self.root)

    def test_exclusive_operation_and_recovery(self):
        with lifecycle.locked(self.root),Bridge(self.w.db) as b,b.atomic():
            operation=lifecycle.begin(b,"simulate")
            with self.assertRaisesRegex(ContractError,"project busy"):
                Workspace(self.root)
        restarted=Workspace(self.root)
        row=restarted.inspect()["operations"][0]
        self.assertEqual((row["id"],row["status"]),(operation,"interrupted"))
        self.assertFalse(restarted.inspect()["pending"])

    def test_durable_receipt_link(self):
        self.w.stage("stage-divider",{"volts":"10","upper":"1000","lower":"1000"})
        state=self.w.inspect()
        row=state["operations"][0]
        self.assertEqual(row["status"],"staged")
        self.assertEqual(row["receipt"],state["pending"][0]["tx"])
        self.assertEqual(Workspace(self.root).inspect()["operations"][0],row)

    def test_no_new_privileges(self):
        out=self.root/"status"
        with worker.activate(worker.Job()),out.open("w") as f:
            result=worker.run([sys.executable,"-c","print(open('/proc/self/status').read())"],
                             cwd=self.root,env=os.environ.copy(),stdout=f,timeout=5)
        self.assertEqual(result.returncode,0)
        self.assertIn("NoNewPrivs:\t1",out.read_text())

    def test_coordinator_kill_cleans_native_group(self):
        # Separate actual coordinator process, not a mocked kill call.
        code=("import os,sys,time;from pathlib import Path;"
              "from estudio import worker,lifecycle;"
              "root=Path(sys.argv[1]);"
              "exec('with lifecycle.locked(root) as fd:\\n job=worker.Job();job.lock_fd=fd\\n with worker.activate(job):\\n  worker.run([sys.executable,\"-c\",sys.argv[2],str(root)],cwd=root,env=os.environ.copy(),timeout=30)')")
        childcode=("import os,sys,time,subprocess;from pathlib import Path;"
                   "c=subprocess.Popen([sys.executable,'-c','import time;time.sleep(30)']);"
                   "Path(sys.argv[1],'pids.tmp').write_text(str(os.getpid())+' '+str(c.pid));Path(sys.argv[1],'pids.tmp').rename(Path(sys.argv[1],'pids'));time.sleep(30)")
        proc=subprocess.Popen([sys.executable,"-c",code,str(self.root),childcode])
        def alive(pid):
            try:
                return Path("/proc",str(pid),"stat").read_text().rsplit(")",1)[1].split()[0]!="Z"
            except FileNotFoundError:
                return False
        try:
            deadline=time.monotonic()+8
            while not (self.root/"pids").exists() and time.monotonic()<deadline:
                time.sleep(.05)
            pids=list(map(int,(self.root/"pids").read_text().split()))
            self.assertEqual(len(pids),2)
            self.assertTrue(all(alive(p) for p in pids))
            with self.assertRaisesRegex(ContractError,"project busy"):
                with lifecycle.locked(self.root):
                    self.fail("active native operation lost its project lock")
            proc.kill()
            proc.wait(timeout=5)
            deadline=time.monotonic()+8
            while any(alive(p) for p in pids) and time.monotonic()<deadline:
                time.sleep(.05)
            self.assertFalse(any(alive(p) for p in pids))
            # Child termination precedes guardian reaping and lock release.
            # Wait for the actual lock, not merely the disappearance of children.
            deadline=time.monotonic()+8
            while True:
                try:
                    with lifecycle.locked(self.root):
                        self.assertFalse(any(alive(p) for p in pids))
                    break
                except ContractError as exc:
                    if "project busy" not in str(exc) or time.monotonic()>=deadline:
                        raise
                    time.sleep(.05)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()

    def test_timeout_cleans_group(self):
        with worker.activate(worker.Job()),self.assertRaises((subprocess.TimeoutExpired,ContractError)):
            worker.run([sys.executable,"-c","import time;time.sleep(20)"],cwd=self.root,env=os.environ.copy(),timeout=.3)
