# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Read-only local prerequisite inspection; no downloads or engine execution."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import sys


def inspect(project, *, kicad=None, freecad=None, ngspice=None, pio=None, core=None):
    checks={}
    def check(name, ok, description):
        checks[name]={"present":bool(ok),"detail":description}
    def pathcheck(name,path,executable=False):
        p=Path(path).expanduser() if path is not None else None
        ok=p is not None and (p.is_file() and os.access(p,os.X_OK) if executable else p.is_dir())
        check(name,ok,str(p) if p is not None else "not configured")
    check("linux",sys.platform.startswith("linux"),platform.system())
    check("python",sys.version_info >= (3,11),platform.python_version())
    check("tk",importlib.util.find_spec("tkinter") is not None,"Tk import availability only")
    check("display",bool(os.environ.get("DISPLAY")),"DISPLAY configured; connection not tested")
    pathcheck("project",project)
    p=Path(project)
    check("project_write_access",p.is_dir() and os.access(p,os.W_OK|os.X_OK),"permission check, no files created")
    pathcheck("kicad_cli",Path(kicad)/"bin/kicad-cli" if kicad else None,True)
    pathcheck("freecad",Path(freecad)/"build/release/bin/FreeCAD" if freecad else None,True)
    check("pixi",shutil.which("pixi") is not None,"FreeCAD build environment launcher")
    pathcheck("ngspice",ngspice,True)
    pathcheck("platformio",pio,True)
    pathcheck("platformio_core",core)
    pathcheck("avr_objcopy",Path(core)/"packages/toolchain-atmelavr/bin/avr-objcopy" if core else None,True)
    return {"schema":1,"scope":"presence checks only; versions, native execution and licensing unverified",
            "all_prerequisites_present":all(c["present"] for c in checks.values()),
            "checks":checks,"commercial_release_authorized":False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("project",type=Path)
    for key in ("kicad","freecad","ngspice","pio","core"):
        p.add_argument("--"+key,type=Path)
    a=p.parse_args()
    result=inspect(a.project,kicad=a.kicad,freecad=a.freecad,ngspice=a.ngspice,pio=a.pio,core=a.core)
    print(json.dumps(result,indent=2))
    return 0 if result["all_prerequisites_present"] else 1

if __name__=="__main__":
    raise SystemExit(main())
