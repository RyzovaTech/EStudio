# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Local side-by-side runtime selection, not project migration or OS rollback."""
import argparse
import json
from pathlib import Path
import subprocess
from estudio import lifecycle,runtime
from estudio.atomic_json import publish

def identity(prefix):
    prefix=Path(prefix).resolve(strict=True)
    profile=runtime.verify_profile(prefix)
    launcher=runtime.inside(prefix,"estudio-launch")
    if not launcher.is_file() or not launcher.stat().st_mode&0o111:
        raise ValueError("missing executable launcher")
    return {"prefix":str(prefix),"commit":profile["commit"],
            "profile_sha256":runtime.sha(prefix/"runtime.json"),"launcher_sha256":runtime.sha(launcher)}

def verify(record):
    if identity(record["prefix"])!=record:
        raise ValueError("selected runtime changed; requalification required")
    return record

def read(registry):
    path=registry/"selection.json"
    if not path.exists():
        return {"schema":1,"generation":0,"active":None,"previous":None}
    obj=runtime.json_file(path)
    if obj["schema"]!=1 or type(obj["generation"]) is not int or obj["generation"]<1:
        raise ValueError("invalid selection state")
    return obj

def select(registry,prefix,expected,rollback=False):
    registry=Path(registry).resolve(strict=True)
    with lifecycle.locked(registry):
        state=read(registry)
        if state["generation"]!=expected:
            raise ValueError("selection generation changed")
        if rollback:
            if not state["previous"]:
                raise ValueError("no retained rollback runtime")
            target=verify(state["previous"])
        else:
            target=identity(prefix)
        path=Path(target["prefix"])
        if registry.is_relative_to(path) or path.is_relative_to(registry):
            raise ValueError("registry must be separate from runtime prefix")
        if target==state["active"]:
            raise ValueError("runtime already active")
        # Preserve last selected prefix; do not delete it or rewrite projects.
        result={"schema":1,"generation":expected+1,"active":target,"previous":state["active"]}
        publish(registry/"selection.json",result,replace=expected>0)
        return result

def launch(registry,project):
    registry=Path(registry).resolve(strict=True)
    # Hold selection lock through the launched session; selection cannot
    # change while this managed launcher is open. Direct launchers bypass it.
    with lifecycle.locked(registry):
        state=read(registry)
        if not state["active"]:
            raise ValueError("no active runtime")
        target=verify(state["active"])
        project=Path(project).resolve(strict=True)
        for record in (state["active"],state["previous"]):
            if record and project.is_relative_to(Path(record["prefix"])):
                raise ValueError("project must be separate from retained runtime")
        if project.is_relative_to(registry):
            raise ValueError("project must be separate from registry")
        subprocess.run([str(Path(target["prefix"])/"estudio-launch"),str(project)],check=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("status","select","rollback","launch"))
    p.add_argument("--registry",type=Path,required=True)
    p.add_argument("--prefix",type=Path)
    p.add_argument("--expected-generation",type=int)
    p.add_argument("--project",type=Path)
    a=p.parse_args()
    if a.action=="status":
        print(json.dumps(read(a.registry.resolve(strict=True)),indent=2))
    elif a.action=="launch":
        if not a.project:
            p.error("--project required")
        launch(a.registry,a.project)
    else:
        if a.expected_generation is None or (a.action=="select" and not a.prefix):
            p.error("--expected-generation and select --prefix required")
        print(json.dumps(select(a.registry,a.prefix,a.expected_generation,a.action=="rollback"),indent=2))

if __name__=="__main__":
    main()
