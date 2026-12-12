# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Distribution review evidence, never release authorization."""
import argparse
import json
from pathlib import Path
import subprocess
from estudio import runtime
from estudio.atomic_json import publish
from scripts.e7b_license_inventory import inventory
from scripts.e8d_inventory import ROOTS

REPO=Path(__file__).resolve().parents[1]
REQUIRED=("shipping_payload","component_license_review","corresponding_source_delivery",
          "build_and_install_scripts","third_party_notices","relinking_and_update_obligations",
          "vulnerability_review","independent_distribution_review","founder_release_approval")

def verify_members(folder,summary):
    if set(summary["members"])!={"runtime.cdx.json","files.jsonl","host-packages.tsv"}:
        raise ValueError("wrong inventory member set")
    for name,info in summary["members"].items():
        p=folder/name
        if p.is_symlink() or p.stat().st_size!=info["bytes"] or runtime.sha(p)!=info["sha256"]:
            raise ValueError("inventory evidence mismatch: "+name)

def report(repo,folder):
    repo=Path(repo).resolve(strict=True)
    folder=Path(folder).resolve(strict=True)
    summary=runtime.json_file(folder/"inventory-summary.json")
    if summary["schema"]!=1 or summary["roots"]!=ROOTS or summary["redistribution_qualified"] is not False:
        raise ValueError("invalid observed inventory")
    verify_members(folder,summary)
    commit=subprocess.check_output(["git","rev-parse","HEAD"],cwd=repo,text=True).strip()
    if commit!=summary["commit"]:
        raise ValueError("inventory is not from exact source revision")
    source=inventory(repo)
    notices=[]
    for item in source["notice_candidates"]:
        if item["mode"] not in ("100644","100755"):
            notices.append(dict(item,status="nonregular notice; review required"))
            continue
        p=repo/item["path"]
        if p.is_symlink() or not p.is_file() or runtime.sha(p)!=item["sha256"]:
            raise ValueError("source notice mismatch: "+item["path"])
        notices.append(dict(item,status="source notice hash verified"))
    inputs={}
    for name in ("LICENSE","LICENSING.md","upstream/lock.json","upstream/vendor-manifest.json",
                 "scripts/e1_build.sh","scripts/e1b_prepare.py","scripts/e8d_provision.py"):
        p=repo/name
        inputs[name]={"sha256":runtime.sha(p),"bytes":p.stat().st_size}
    gates={k:{"status":"open","reason":"requires package-specific independent evidence"} for k in REQUIRED}
    gates["build_and_install_scripts"]["reason"]="existing recipes hashed; corresponding source scope not reviewed"
    gates["third_party_notices"]["reason"]="source notices verified; shipping completeness not established"
    return {"schema":1,"commit":commit,"scope":"distribution review preparation; not legal clearance",
            "source_engines":source["engines"],"source_notice_candidates":notices,
            "source_inputs":inputs,"runtime_inventory_sha256":runtime.sha(folder/"inventory-summary.json"),
            "gates":gates,"redistribution_qualified":False,"commercial_release_authorized":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--inventory",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    result=report(REPO,a.inventory)
    publish(a.output,result)
    print("Distribution gates OPEN; source and runtime review evidence recorded.")

if __name__=="__main__":
    main()
