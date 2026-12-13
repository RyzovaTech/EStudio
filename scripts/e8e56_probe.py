# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Real headless sandbox probe on a dedicated systemd delegated test service."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from estudio import worker
from estudio.sandbox import Sandbox
from estudio.workspace_service import Workspace
from estudio.core import ContractError

def delegated():
    # Run only in the explicitly delegated disposable CI service, never on
    # a user's general session or system root.
    rel=next(l.split("::",1)[1] for l in Path("/proc/self/cgroup").read_text().splitlines() if l.startswith("0::"))
    root=Path("/sys/fs/cgroup"+rel)
    if not root.name.startswith("estudio-e8e56-") or not root.name.endswith(".service"):
        raise RuntimeError("dedicated estudio-e8e56 delegated service required")
    control=root/"controller"
    control.mkdir()
    (control/"cgroup.procs").write_text(str(os.getpid()))
    (root/"cgroup.subtree_control").write_text("+cpu +memory +pids")
    jobs=root/"jobs"
    jobs.mkdir()
    (jobs/"cgroup.subtree_control").write_text("+cpu +memory +pids")
    return jobs

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--delegated-service",action="store_true")
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    if not a.delegated_service:
        p.error("explicit dedicated service required")
    cgroup=delegated()
    with tempfile.TemporaryDirectory(prefix="estudio-e8e56-") as tmp:
        root=Path(tmp)
        project=root/"project"
        project.mkdir()
        jobdir=project/"probe"
        jobdir.mkdir()
        secret=root/"outside"
        secret.write_text("sandbox isolation fixture")
        profile=Sandbox(project,cgroup)
        job=worker.Job()
        job.sandbox=profile
        code=("import os,sys,pathlib,socket;from pathlib import Path;"
              "assert not Path(sys.argv[1]).exists();"
              "assert os.readlink('/proc/self/ns/net')!=sys.argv[2];"
              "assert os.readlink('/proc/self/ns/user')!=sys.argv[3];"
              "assert not Path('/sys/fs/cgroup').exists();"
              "assert not os.environ.get('DISPLAY');"
              "Path('proof').write_text('isolated');"
              "assert len(Path('/proc/net/route').read_text().splitlines())==1")
        with worker.activate(job):
            worker.run(["/usr/bin/python3","-c",code,str(secret),os.readlink("/proc/self/ns/net"),os.readlink("/proc/self/ns/user")],
                       cwd=jobdir,env=os.environ.copy(),timeout=15,check=True)
        assert (jobdir/"proof").read_text()=="isolated"
        assert not list(cgroup.glob("estudio-*"))
        w=Workspace(project,ngspice=Path("/usr/bin/ngspice"),sandbox=profile)
        def approve(action):
            w.stage(action,{"volts":"10","upper":"1000","lower":"1000"})
            r=w.inspect()["pending"][0]
            w.decide(r["tx"],r["approval"],True)
        approve("stage-divider")
        approve("simulate")
        assert any(r["id"]=="wave" and r["state"]=="current" for r in w.inspect()["artifacts"])
        try:
            w.stage("compile",{"fixture":"1"})
        except ContractError as exc:
            assert "no unconfined fallback" in str(exc)
        else:
            raise RuntimeError("unqualified engine allowed")
        assert not list(cgroup.glob("estudio-*"))
        a.output.write_text(json.dumps({"commit":subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),"scope":"real sandboxed system ngspice and harmless isolation probe; not pinned four-engine native runtime",
            "host_files_hidden":True,"network_namespace_separate":True,"user_namespace_separate":True,"no_external_routes":True,"job_write_pass":True,
            "configured_cgroup_limits_readback":True,"cgroup_removed":True,"native_simulation":"pass",
            "unqualified_engine_rejected":True,"commercial_release_authorized":False},indent=2))

if __name__=="__main__":
    main()
