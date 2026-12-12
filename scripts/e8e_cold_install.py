# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Instrumented cold source bootstrap on a dedicated supported host.

No compiler cache restoration. Host-wide samples are not per-process peaks.
Reports never authorize release. Failed prefixes are retained, never resumed
blindly or deleted; retry using a new runtime and qualification project.
"""
import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import sys
import time
from estudio import runtime
from estudio.atomic_json import publish
from scripts import e8d_provision as provision

def sample(path):
    disk=shutil.disk_usage(path)
    info={}
    for line in Path("/proc/meminfo").read_text().splitlines():
        key,_,value=line.partition(":")
        if key in ("MemTotal","MemAvailable"):
            info[key]=int(value.split()[0])*1024
    return {"disk_free_bytes":disk.free,"host_memory_used_estimate_bytes":info["MemTotal"]-info["MemAvailable"]}

def launch_smoke(root,project):
    project.mkdir(mode=0o700,exist_ok=False)
    proc=subprocess.Popen([str(root/"estudio-launch"),str(project)],start_new_session=True)
    try:
        deadline=time.monotonic()+60
        while time.monotonic()<deadline:
            if proc.poll() is not None:
                raise RuntimeError("installed launcher exited before visible workspace")
            found=subprocess.run(["xdotool","search","--onlyvisible","--name","EStudio"],
                                 stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=5)
            if found.returncode==0 and found.stdout.strip():
                return {"visible_workspace":True,"scope":"isolated X11 display; controlled termination after visibility, not graceful-close acceptance"}
            time.sleep(.25)
        raise RuntimeError("installed workspace window not observed")
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

def run(root,project,evidence,consent):
    if not consent:
        raise ValueError("explicit --allow-system-changes required")
    provision.host_check()
    provision.pixi_check()
    root,project,evidence=(Path(p).resolve() for p in (root,project,evidence))
    for p in (root,project,evidence):
        if p.exists() or p.is_relative_to(provision.REPO) or provision.REPO.is_relative_to(p):
            raise ValueError("fresh separate paths outside repository required")
    if any(a.is_relative_to(b) for a in (root,project,evidence) for b in (root,project,evidence) if a!=b) or len({root,project,evidence})!=3:
        raise ValueError("runtime, project and evidence must be distinct non-nested paths")
    if not os.environ.get("DISPLAY") or not shutil.which("xdotool"):
        raise ValueError("isolated X11 display and xdotool required")
    evidence.mkdir(mode=0o700,exist_ok=False)
    started=time.monotonic()
    initial=sample(root.parent)
    report={"schema":1,"commit":provision.revision(),"host":platform.platform(),
            "host_os":platform.freedesktop_os_release().get("PRETTY_NAME"),
            "scope":"cold source bootstrap on hosted or dedicated host; no independent customer acceptance",
            "runtime":str(root),"project":str(project),"status":"running",
            "compiler_cache":"disabled; no restore requested","initial":initial,"samples":1,
            "min_sampled_disk_free_bytes":initial["disk_free_bytes"],
            "max_sampled_host_memory_used_estimate_bytes":initial["host_memory_used_estimate_bytes"],
            "commercial_release_authorized":False}
    result=evidence/"cold-install.json"
    publish(result,report)
    env=dict(os.environ)
    for key in ("ESTUDIO_CCACHE_DIR","CCACHE_DIR","CMAKE_C_COMPILER_LAUNCHER","CMAKE_CXX_COMPILER_LAUNCHER","PYTHONPATH","PYTHONHOME","PYTHONOPTIMIZE"):
        env.pop(key,None)
    env["CCACHE_DISABLE"]="1"
    command=[sys.executable,"-m","scripts.e8d_provision","bootstrap","--root",str(root),
             "--project",str(project),"--allow-system-changes","--reclaim-build-intermediates"]
    def measure():
        current=sample(root.parent)
        report["samples"]+=1
        report["min_sampled_disk_free_bytes"]=min(report["min_sampled_disk_free_bytes"],current["disk_free_bytes"])
        report["max_sampled_host_memory_used_estimate_bytes"]=max(report["max_sampled_host_memory_used_estimate_bytes"],current["host_memory_used_estimate_bytes"])
        report["elapsed_seconds"]=round(time.monotonic()-started,3)
    try:
        with (evidence/"bootstrap.log").open("x") as log:
            proc=subprocess.Popen(command,cwd=provision.REPO,env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
            try:
                while proc.poll() is None:
                    measure()
                    publish(result,report,replace=True)
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        pass
                if proc.returncode:
                    raise subprocess.CalledProcessError(proc.returncode,command)
            except BaseException:
                if proc.poll() is None:
                    os.killpg(proc.pid,signal.SIGTERM)
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        os.killpg(proc.pid,signal.SIGKILL)
                        proc.wait()
                raise
        profile=runtime.verify_profile(root)
        if profile["commit"]!=report["commit"]:
            raise ValueError("wrong installed commit")
        report["native_smoke"]="pass"
        report["launch"]=launch_smoke(root,evidence/"launch-project")
        report["runtime_profile_sha256"]=runtime.sha(root/"runtime.json")
        report["status"]="pass"
    except BaseException as exc:
        report["status"]="failed"
        report["error"]=str(exc)[:2048]
        report["recovery"]="retain evidence; ensure builders stopped; retry from exact checkout with fresh paths; no automatic system rollback"
        raise
    finally:
        measure()
        report["bootstrap_log_sha256"]=runtime.sha(evidence/"bootstrap.log") if (evidence/"bootstrap.log").is_file() else None
        publish(result,report,replace=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("root","project","evidence"):
        p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--allow-system-changes",action="store_true")
    a=p.parse_args()
    run(a.root,a.project,a.evidence,a.allow_system_changes)

if __name__=="__main__":
    main()
