# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Local source-built runtime profile; trusted workstation, no binary distribution."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

ENTRIES={
    "kicad":"evidence/build/install/bin/kicad-cli",
    "freecad":"upstream-freecad/build/release/bin/FreeCAD",
    "ngspice":"evidence/ngspice/install/bin/ngspice",
    "pio":"evidence/pio/venv/bin/pio",
    "objcopy":"evidence/pio/pio-home/packages/toolchain-atmelavr/bin/avr-objcopy",
}
ENGINE_PATHS={
    "kicad":"evidence/build/install","freecad":"upstream-freecad",
    "ngspice":ENTRIES["ngspice"],"pio":ENTRIES["pio"],
    "core":"evidence/pio/pio-home",
}
EVIDENCE={
    "kicad":"evidence/build","freecad":"evidence/freecad/build",
    "ngspice":"evidence/ngspice","platformio":"evidence/pio",
}
SCOPE="trusted local source-built runtime; not a redistributable installer"

def sha(path):
    h=hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""):
            h.update(block)
    return h.hexdigest()

def inside(root,relative):
    p=(root/relative).resolve(strict=True)
    if not p.is_relative_to(root):
        raise ValueError("runtime path outside prefix: "+relative)
    return p

def json_file(path):
    if path.stat().st_size>16*1024*1024:
        raise ValueError("metadata too large")
    return json.loads(path.read_bytes())

def entry_inventory(root):
    root=Path(root).resolve(strict=True)
    result={}
    for key,relative in ENTRIES.items():
        path=inside(root,relative)
        if not path.is_file() or not os.access(path,os.X_OK):
            raise ValueError("missing executable: "+key)
        result[key]={"path":relative,"sha256":sha(path),"bytes":path.stat().st_size}
    return result

def installed_inventory(root,commit):
    coordinator=inside(root,"coordinator")
    meta=json_file(coordinator/"manifest.json")
    if meta["commit"]!=commit:
        raise ValueError("coordinator commit mismatch")
    members=meta["members"]
    if not isinstance(members,dict) or not {"estudio/runtime.py","estudio/workspace.py","LICENSE"}<=set(members):
        raise ValueError("invalid coordinator inventory")
    for name,info in members.items():
        if not isinstance(name,str) or name.startswith("/") or any(p in ("",".","..") for p in name.split("/")):
            raise ValueError("invalid coordinator member path")
        p=inside(coordinator,name)
        if not p.is_file() or p.stat().st_size!=info["bytes"] or sha(p)!=info["sha256"]:
            raise ValueError("coordinator member changed: "+name)
    return sha(coordinator/"manifest.json")

def verify_profile(root):
    root=Path(root).resolve(strict=True)
    obj=json_file(root/"runtime.json")
    if (obj["schema"]!=1 or obj["scope"]!=SCOPE or obj["prefix"]!=str(root)
            or obj["commercial_release_authorized"] is not False
            or obj["native_smoke"]!="pass"):
        raise ValueError("invalid or unqualified runtime profile")
    if obj["entrypoints"]!=entry_inventory(root):
        raise ValueError("runtime entrypoint integrity mismatch")
    if obj["coordinator_manifest_sha256"]!=installed_inventory(root,obj["commit"]):
        raise ValueError("coordinator manifest integrity mismatch")
    if obj["qualification_sha256"]!=sha(inside(root,"qualification.json")):
        raise ValueError("qualification evidence changed")
    if obj["initial_inventory_sha256"]!=sha(inside(root,"runtime-inventory.json")):
        raise ValueError("runtime inventory evidence changed")
    pixi=shutil.which("pixi")
    if not pixi or sha(Path(pixi).resolve())!=obj["pixi_sha256"]:
        raise ValueError("Pixi executable missing or changed")
    for k,v in ENGINE_PATHS.items():
        inside(root,v)
    return obj

def options(root):
    root=Path(root).resolve(strict=True)
    # Keep original lexical paths for the venv and native prefix.
    return {k:root/v for k,v in ENGINE_PATHS.items()}

def launch(root,project):
    root=Path(root).resolve(strict=True)
    verify_profile(root)
    if Path(__file__).resolve().parent!=inside(root,"coordinator/estudio"):
        raise ValueError("launch from the installed coordinator")
    project=Path(project).resolve(strict=True)
    if not project.is_dir() or project.is_relative_to(root):
        raise ValueError("use an existing project directory outside the runtime prefix")
    from .workspace import main
    args=[str(project)]
    for k,v in options(root).items():
        args.extend(["--"+k,str(v)])
    sys.argv=["estudio.workspace",*args]
    main()

def qualify(root,project):
    """Real installed-coordinator qualification with known diagnostic fixtures."""
    root=Path(root).resolve(strict=True)
    project=Path(project).resolve()
    if Path(__file__).resolve().parent!=inside(root,"coordinator/estudio"):
        raise ValueError("qualification must use installed coordinator")
    if project.is_relative_to(root) or root.is_relative_to(project):
        raise ValueError("use a separate disposable qualification project")
    project.mkdir(mode=0o700,parents=False,exist_ok=False)
    from .workspace_service import Workspace
    from .mechanical import NativeMechanical,BoxReview
    from .core import ContractError
    import tkinter as tk
    display=tk.Tk()
    display.withdraw()
    display.update()
    display.destroy()
    fixture=inside(root,"upstream-kicad/qa/data/cli/basic_test")
    for ext in ("kicad_pcb","kicad_sch","kicad_pro"):
        shutil.copyfile(fixture/("basic_test."+ext),project/("board."+ext))
    opts=options(root)
    (project/"part.FCStd").write_bytes(NativeMechanical(project,opts["freecad"]).fixture(BoxReview(40,25,3)))
    w=Workspace(project,**opts)
    params={"volts":"10","upper":"1000","lower":"1000","fixture":"1",
            "width":"40","depth":"25","height":"3",
            "board_path":"board.kicad_pcb","schematic_path":"board.kicad_sch",
            "project_path":"board.kicad_pro","model_path":"part.FCStd"}
    receipts=[]
    def run(action):
        w.stage(action,params)
        pending=w.inspect()["pending"]
        if len(pending)!=1 or pending[0]["preview"] is None:
            raise RuntimeError("missing durable review: "+action)
        r=pending[0]
        rev=w.decide(r["tx"],r["approval"],True)
        receipts.append({"action":action,"revision":rev,"sha256":r["sha256"]})
    for action in ("stage-divider","simulate","stage-design","stage-board","stage-schematic",
                   "stage-project","stage-model","stage-firmware","compile"):
        run(action)
    w=Workspace(project,**opts)
    for action in ("package-firmware","electrical","fabrication","assembly","mechanical","candidate","readiness"):
        run(action)
    exports={}
    for action,name in (("export-candidate","candidate.zip"),("export-readiness","readiness.json"),
                        ("export-firmware","firmware.zip")):
        w.stage(action,dict(params,output=name))
        exports[name]=sha(project/name)
    report=json_file(project/"readiness.json")
    if report["manufacturing_authorized"] is not False or report["state"]!="blocked":
        raise RuntimeError("diagnostic fixture incorrectly cleared")
    with (project/"board.kicad_pcb").open("ab") as f:
        f.write(b"\n")
    try:
        w.stage("export-candidate",dict(params,output="stale.zip"))
    except ContractError as exc:
        if "saved source freshness blocked" not in str(exc):
            raise
    else:
        raise RuntimeError("stale output allowed")
    if (project/"stale.zip").exists():
        raise RuntimeError("stale output published")
    return {"schema":1,"scope":"installed coordinator native diagnostic fixture",
            "tk_connection":"pass","receipts":receipts,"exports":exports,
            "stale_export_rejected":True,"manufacturing_authorized":False,
            "human_pilot":"not run","full_desktop_interaction":"separate qualification"}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("verify","launch","qualify"))
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--project",type=Path)
    a=p.parse_args()
    if a.action=="verify":
        print(json.dumps(verify_profile(a.root),indent=2))
    elif a.project is None:
        p.error("--project required")
    elif a.action=="launch":
        launch(a.root,a.project)
    else:
        print(json.dumps(qualify(a.root,a.project),indent=2))

if __name__=="__main__":
    main()
