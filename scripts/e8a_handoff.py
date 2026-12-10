# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Build a private reviewer handoff from the exact checked-out Git revision."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from scripts.e7_package import build, install


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def handoff(root,dest,commit):
    root=Path(root).resolve(strict=True)
    actual=subprocess.check_output(["git","-C",str(root),"rev-parse","HEAD"],text=True).strip()
    if actual!=commit:
        raise ValueError("wrong source revision")
    if subprocess.check_output(["git","-C",str(root),"status","--porcelain","--untracked-files=all"],text=True).strip():
        raise ValueError("clean source checkout required")
    dest=Path(dest)
    dest.mkdir(mode=0o700,parents=False,exist_ok=False)
    try:
        archive=dest/"coordinator.zip"
        digest=build(root,archive,commit)
        (dest/"coordinator.sha256").write_text(digest+"\n")
        for src,name in (("scripts/e7_package.py","install-coordinator.py"),
                         ("docs/e8a-reviewer.md","REVIEWER.md"),
                         ("docs/e8a-report-template.json","review-report.json")):
            shutil.copyfile(root/src,dest/name)
        # Test a fresh installed copy, without using source-checkout imports.
        installed=dest/"installation-smoke"
        install(archive,installed,digest)
        env={"PATH":__import__("os").environ.get("PATH",""),"PYTHONDONTWRITEBYTECODE":"1"}
        subprocess.run([__import__("sys").executable,"-I","-c",
                        "import sys,runpy;sys.path.insert(0,sys.argv.pop(1));runpy.run_module('estudio.demo',run_name='__main__')",
                        str(installed.resolve())],cwd=installed,env=env,check=True,timeout=60)
        shutil.rmtree(installed)
        meta={"schema":1,"commit":commit,"scope":"private first-party reviewer kit; no bundled engines",
              "install_smoke":"pass","independent_review":"pending","commercial_release_authorized":False,
              "members":{p.name:{"sha256":sha(p),"bytes":p.stat().st_size} for p in sorted(dest.iterdir())}}
        (dest/"handoff.json").write_text(json.dumps(meta,indent=2,sort_keys=True)+"\n")
        return meta
    except BaseException:
        shutil.rmtree(dest)
        raise


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--commit",required=True)
    a=p.parse_args()
    print(json.dumps(handoff(a.root,a.output,a.commit),indent=2))

if __name__=="__main__":
    main()
