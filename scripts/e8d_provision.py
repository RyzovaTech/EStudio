# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Opt-in source provisioning on a dedicated Ubuntu 26.04 x86-64 workstation.

Never downloads prebuilt EStudio binaries or distributes upstream components.
Uses existing exact-source build recipes. System package changes require
explicit operator consent. Failed prefixes are retained for diagnosis.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from estudio import runtime
from estudio.atomic_json import publish
from scripts.e7_package import build,install

REPO=Path(__file__).resolve().parents[1]
ENGINES=("ngspice","platformio","kicad","freecad")
PIXI_VERSION="0.82.1"

def write(path,obj):
    publish(path,obj)

def revision():
    return subprocess.check_output(["git","rev-parse","HEAD"],cwd=REPO,text=True).strip()

def host_check():
    os_release=platform.freedesktop_os_release()
    if (os_release.get("ID")!="ubuntu" or os_release.get("VERSION_ID")!="26.04"
            or platform.machine()!="x86_64" or sys.version_info<(3,11)):
        raise ValueError("initial supported provisioning target: Ubuntu 26.04 x86-64, Python 3.11+")
    if os.geteuid()==0:
        raise ValueError("run as non-root; existing build recipes use sudo for system packages")

def pixi_check():
    exe=shutil.which("pixi")
    if not exe:
        raise ValueError("install Pixi "+PIXI_VERSION+" from a trusted source before FreeCAD provisioning")
    version=subprocess.check_output([exe,"--version"],text=True,timeout=30).strip().split()
    if len(version)<2 or version[1]!=PIXI_VERSION:
        raise ValueError("expected Pixi "+PIXI_VERSION)
    return Path(exe).resolve()

def init(root):
    host_check()
    if root.is_relative_to(REPO) or REPO.is_relative_to(root):
        raise ValueError("runtime must be separate from source checkout")
    if subprocess.check_output(["git","status","--porcelain","--untracked-files=all"],cwd=REPO,text=True).strip():
        raise ValueError("clean exact source checkout required")
    root.mkdir(mode=0o700,parents=False,exist_ok=False)
    write(root/"provisioning.json",{"schema":1,"commit":revision(),"prefix":str(root),
          "scope":runtime.SCOPE,"commercial_release_authorized":False,
          "engine_pins":runtime.json_file(REPO/"upstream/lock.json")["engines"]})

def state(root):
    obj=runtime.json_file(root/"provisioning.json")
    if obj["commit"]!=revision() or obj["prefix"]!=str(root) or obj["scope"]!=runtime.SCOPE:
        raise ValueError("wrong provisioning source or prefix")
    return obj

def prepare(root,engine):
    state(root)
    src=root/("upstream-"+engine)
    evidence=root/runtime.EVIDENCE[engine]
    subprocess.run([sys.executable,str(REPO/"scripts/e1b_prepare.py"),engine,str(src),
                    str(evidence/"source-provenance.json")],cwd=REPO,check=True)

def build_engine(root,engine,consent):
    if not consent:
        raise ValueError("--allow-system-changes required; build recipes may use sudo/download dependencies")
    host_check()
    obj=state(root)
    src=root/("upstream-"+engine)
    evidence=root/runtime.EVIDENCE[engine]
    provenance=runtime.json_file(evidence/"source-provenance.json")
    if provenance["estudio_commit"]!=obj["commit"] or provenance["engine"]!=engine:
        raise ValueError("source provenance mismatch")
    marker=evidence/"build-complete.json"
    if marker.exists():
        raise ValueError("engine already built; use a fresh prefix for rebuild")
    if engine=="freecad":
        pixi_check()
        subprocess.run(["pixi","install","--locked"],cwd=src,check=True)
    subprocess.run(["bash",str(REPO/"scripts/e1_build.sh"),engine,str(src),str(evidence)],cwd=REPO,check=True)
    write(marker,{"engine":engine,"commit":obj["commit"],"build_log_sha256":runtime.sha(evidence/"build.log"),
                  "provenance_sha256":runtime.sha(evidence/"source-provenance.json")})

def installed_cmd(root,*args):
    # No source-checkout import or inherited Python path.
    return [sys.executable,"-I","-c",
            "import sys,runpy;sys.path.insert(0,sys.argv.pop(1));runpy.run_module('estudio.runtime',run_name='__main__')",
            str(root/"coordinator"),*args]

def inventory(root,obj):
    # Actual package-manager records and selected entrypoint hashes, not a
    # complete SBOM or redistribution rights determination.
    evidence={}
    for engine,relative in runtime.EVIDENCE.items():
        folder=root/relative
        marker=runtime.json_file(folder/"build-complete.json")
        if (marker["engine"]!=engine or marker["commit"]!=obj["commit"]
                or marker["build_log_sha256"]!=runtime.sha(folder/"build.log")
                or marker["provenance_sha256"]!=runtime.sha(folder/"source-provenance.json")):
            raise ValueError("build evidence changed: "+engine)
        for name in ("source-provenance.json","build-complete.json","system-packages.tsv",
                     "pixi-packages.json","pixi-inputs.txt","python-dependencies.txt","kicad-runtime-libraries.txt"):
            path=folder/name
            if path.is_file():
                evidence[path.relative_to(root).as_posix()]={"sha256":runtime.sha(path),"bytes":path.stat().st_size}
    pio=root/"evidence/pio/pio-home"
    for group in ("packages","platforms"):
        for p in sorted((pio/group).glob("*/package.json")):
            evidence[p.relative_to(root).as_posix()]={"sha256":runtime.sha(p),"bytes":p.stat().st_size}
        for p in sorted((pio/group).glob("*/platform.json")):
            evidence[p.relative_to(root).as_posix()]={"sha256":runtime.sha(p),"bytes":p.stat().st_size}
    return {"schema":1,"scope":"initial runtime inventory, not complete SBOM",
            "commit":obj["commit"],"engine_pins":obj["engine_pins"],
            "entrypoints":runtime.entry_inventory(root),"package_evidence":evidence,
            "redistribution_qualified":False,"commercial_release_authorized":False}

def finalize(root,project):
    obj=state(root)
    pixi=pixi_check()
    for relative in runtime.EVIDENCE.values():
        if not (root/relative/"build-complete.json").is_file():
            raise ValueError("all four verified source builds required")
    archive=root/"coordinator.zip"
    checksum=build(REPO,archive,obj["commit"])
    install(archive,root/"coordinator",checksum)
    env=dict(os.environ)
    for key in ("PYTHONPATH","PYTHONHOME","PYTHONOPTIMIZE"):
        env.pop(key,None)
    # Native tools may print to stdout: isolate qualification JSON by using
    # the installed module directly and writing its return object to a file.
    evidence=root/"qualification.json"
    cmd=[sys.executable,"-I","-c",
         "import sys,json;sys.path.insert(0,sys.argv[1]);from estudio.runtime import qualify;from pathlib import Path;r=qualify(sys.argv[2],sys.argv[3]);Path(sys.argv[4]).open('x').write(json.dumps(r,indent=2))",
         str(root/"coordinator"),str(root),str(project),str(evidence)]
    subprocess.run(cmd,cwd=root/"coordinator",env=env,check=True,timeout=2400)
    proof=runtime.json_file(evidence)
    if proof["stale_export_rejected"] is not True or proof["manufacturing_authorized"] is not False:
        raise ValueError("native qualification failed")
    write(root/"runtime-inventory.json",inventory(root,obj))
    write(root/"runtime.json",{"schema":1,"scope":runtime.SCOPE,"prefix":str(root),"commit":obj["commit"],
          "entrypoints":runtime.entry_inventory(root),"coordinator_manifest_sha256":runtime.installed_inventory(root,obj["commit"]),
          "coordinator_zip_sha256":checksum,"pixi_sha256":runtime.sha(pixi),
          "qualification_sha256":runtime.sha(evidence),"initial_inventory_sha256":runtime.sha(root/"runtime-inventory.json"),
          "native_smoke":"pass","commercial_release_authorized":False})
    # An installed launcher uses fixed local prefix and isolated imports.
    import shlex
    prefix=" ".join(shlex.quote(x) for x in installed_cmd(root,"launch","--root",str(root),"--project"))
    launcher=root/"estudio-launch"
    with launcher.open("x") as f:
        f.write("#!/bin/sh\nset -eu\n[ \"$#\" -eq 1 ] || { echo 'Usage: estudio-launch PROJECT' >&2; exit 2; }\nexec "+prefix+" \"$1\"\n")
    launcher.chmod(0o700)
    subprocess.run(installed_cmd(root,"verify","--root",str(root)),cwd=root/"coordinator",env=env,check=True,timeout=120)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("init","prepare","build","finalize","bootstrap"))
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--engine",choices=ENGINES)
    p.add_argument("--project",type=Path)
    p.add_argument("--allow-system-changes",action="store_true")
    p.add_argument("--reclaim-build-intermediates",action="store_true",help="bootstrap only: remove successful KiCad/ngspice build intermediates, retain install and source")
    a=p.parse_args()
    root=a.root.resolve()
    if a.action in ("prepare","build") and not a.engine:
        p.error("--engine required")
    if a.action in ("finalize","bootstrap") and not a.project:
        p.error("--project required (new disposable path outside prefix)")
    if a.action=="init":
        init(root)
    elif a.action=="prepare":
        prepare(root,a.engine)
    elif a.action=="build":
        build_engine(root,a.engine,a.allow_system_changes)
    elif a.action=="finalize":
        finalize(root,a.project.resolve())
    else:
        if not a.allow_system_changes:
            p.error("bootstrap requires --allow-system-changes")
        host_check()
        pixi_check()
        init(root)
        # Explicit system prerequisite setup for the dedicated supported host.
        subprocess.run(["sudo","apt-get","update"],check=True)
        subprocess.run(["sudo","apt-get","install","-y","python3-venv","python3-tk",
                        "xvfb","xauth","libgl1-mesa-dri","git","pkg-config"],check=True)
        for engine in ENGINES:
            prepare(root,engine)
            build_engine(root,engine,True)
            if a.reclaim_build_intermediates and engine in ("kicad","ngspice"):
                # Only known build directories in this freshly created prefix.
                # Source trees, installed runtime and evidence are retained.
                folder=root/runtime.EVIDENCE[engine]/"build"
                if folder.is_symlink() or not folder.resolve().is_relative_to(root):
                    raise ValueError("unsafe build intermediate directory")
                shutil.rmtree(folder)
        finalize(root,a.project.resolve())

if __name__=="__main__":
    main()
