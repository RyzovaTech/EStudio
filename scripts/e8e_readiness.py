# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Private commercial readiness evidence, never payment or release authorization."""
import argparse
import json
from pathlib import Path
import re
from estudio import runtime
from estudio.atomic_json import publish
from scripts.e8e_pilot_metrics import summarize

def assess(commit,paths):
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}",commit):
        raise ValueError("exact commit required")
    objects={}
    evidence={}
    for key,path in paths.items():
        path=Path(path)
        obj=runtime.json_file(path)
        if obj.get("commit")!=commit:
            raise ValueError("evidence revision mismatch: "+key)
        objects[key]=obj
        evidence[key]={"sha256":runtime.sha(path),"bytes":path.stat().st_size}
    native=objects["native"]
    source=objects["source"]
    sandbox=objects["sandbox"]
    compliance=objects["compliance"]
    profile=objects["runtime"]
    if (native.get("old_export_preserved") is not True
            or native.get("human_pilot")!="not run" or native.get("manufacturing_authorized") is not False
            or native.get("readiness",{}).get("state")!="blocked"
            or native.get("changes")!={"drill_mm":["0.4","0.5"],"solid_width_mm":[40,45],"avr_fixture":[1,2]}):
        raise ValueError("native rehearsal evidence incomplete")
    if (source.get("source_archive_verified") is not True
            or source.get("commercial_release_authorized") is not False
            or source.get("source_archive_publication_authorized") is not False):
        raise ValueError("source evidence incomplete")
    for key in ("host_files_hidden","network_namespace_separate","user_namespace_separate",
                "no_external_routes","job_write_pass","configured_cgroup_limits_readback",
                "cgroup_removed","unqualified_engine_rejected"):
        if sandbox.get(key) is not True:
            raise ValueError("sandbox evidence incomplete: "+key)
    if sandbox.get("native_simulation")!="pass" or profile.get("native_smoke")!="pass":
        raise ValueError("native runtime evidence incomplete")
    if compliance.get("redistribution_qualified") is not False or compliance.get("commercial_release_authorized") is not False:
        raise ValueError("unexpected distribution authorization")
    gates={name:"open" for name in (
        "independent_clean_machine_install","recipient_source_delivery","package_license_review",
        "corresponding_source_and_dependency_closure","vulnerability_review",
        "all_engine_sandbox_or_reviewed_trusted_scope","native_two_version_upgrade_rollback",
        "consenting_human_pilot","price_validation","support_and_refund_policy",
        "independent_final_review","founder_release_approval")}
    return {"schema":1,"commit":commit,"scope":"hosted evidence consistency only; not independent verification",
            "evidence":evidence,"hosted_qualification":"evidence checks passed",
            "gates":gates,"offer":{"edition":"source-built candidate","model":"optional one-time official distribution",
               "price_usd":None,"payment_provider":None,"checkout_enabled":False,
               "license_rights_restricted":False,"customer_delivery_enabled":False},
            "verdicts":{"supervised_private_beta":"conditional; subject to independent review",
                "public_beta":"no-go","commercial_source_built":"no-go","commercial_precompiled":"no-go"},
            "commercial_release_authorized":False,"redistribution_qualified":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--commit",required=True)
    for name in ("native","source","sandbox","compliance","runtime","output"):
        p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args()
    result=assess(a.commit,{k:getattr(a,k) for k in ("native","source","sandbox","compliance","runtime")})
    publish(a.output,result)

if __name__=="__main__":
    main()
