# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Validate anonymized paired human pilot measurements, never invent acceptance."""
import argparse
import json
import math
from pathlib import Path
import re
import statistics
from estudio.atomic_json import publish

MEASURES=("seconds","manual_steps","missed_stale_outputs","false_warnings","recovery_seconds")
MODES=("manual","estudio")

def number(value,integer=False):
    if type(value) not in (int,float) or not math.isfinite(value) or value<0 or (integer and type(value)!=int):
        raise ValueError("invalid measurement")
    return value

def summarize(data,commit):
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}",commit):
        raise ValueError("exact commit required")
    if data.get("exact_revision")!=commit or data.get("schema")!=1:
        raise ValueError("pilot revision/schema mismatch")
    if data.get("status")=="not run":
        if data.get("tasks")!=[] or data.get("consent") is not None or data.get("willingness_to_pay") is not None:
            raise ValueError("unrun pilot cannot contain results")
        return {"schema":1,"commit":commit,"status":"not run","pairs":0,"commercial_release_authorized":False}
    if data.get("status")!="human completed" or data.get("consent") is not True:
        raise ValueError("consenting human participant required")
    if data.get("scope")!="human engineer pilot":
        raise ValueError("automated rehearsal is not human pilot")
    host=data.get("host")
    if not isinstance(host,str) or not host.strip() or len(host)>200:
        raise ValueError("anonymized host description required")
    install=data["install"]
    number(install["elapsed_seconds"])
    if type(install["assistance"])!=bool or not isinstance(install["failures"],list):
        raise ValueError("installation observations required")
    pairs=data["tasks"]
    if not isinstance(pairs,list) or not 2<=len(pairs)<=100:
        raise ValueError("at least two paired tasks required")
    ids=set()
    orders=set()
    differences={k:[] for k in MEASURES}
    correct={k:0 for k in MODES}
    for task in pairs:
        key=task["id"]
        if not isinstance(key,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,40}",key) or key in ids:
            raise ValueError("invalid task id")
        ids.add(key)
        order=tuple(task["order"])
        if order not in (MODES,MODES[::-1]) or task.get("matched_scope") is not True:
            raise ValueError("matched scope and comparison order required")
        orders.add(order)
        for mode in MODES:
            m=task[mode]
            if type(m["artifact_correctness"])!=bool:
                raise ValueError("artifact correctness must be assessed")
            correct[mode]+=int(m["artifact_correctness"])
            for field in MEASURES:
                number(m[field],integer=field not in ("seconds","recovery_seconds"))
            if m["seconds"]<=0:
                raise ValueError("positive task duration required")
        for field in MEASURES:
            differences[field].append(task["manual"][field]-task["estudio"][field])
    if len(orders)!=2:
        raise ValueError("alternate task order required")
    willingness=data.get("willingness_to_pay")
    if willingness is not None:
        if type(willingness.get("would_pay"))!=bool:
            raise ValueError("explicit willingness answer required")
        if willingness.get("usd_one_time") is not None:
            number(willingness["usd_one_time"])
    return {"schema":1,"commit":commit,"status":"submitted human observations; independent review pending",
            "pairs":len(pairs),"median_manual_minus_estudio":{k:statistics.median(v) for k,v in differences.items()},
            "correct_bundles":correct,"willingness_to_pay":willingness,
            "scope":"descriptive paired observations, not verified demand or authorization",
            "commercial_release_authorized":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",type=Path,required=True)
    p.add_argument("--commit",required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    result=summarize(json.loads(a.input.read_text()),a.commit)
    publish(a.output,result)

if __name__=="__main__":
    main()
