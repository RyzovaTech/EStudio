# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Measure durable project operations; no unmeasured speedup claims."""
import argparse
import json
from pathlib import Path
import resource
import statistics
import tempfile
import time
from .bridge import Bridge
from .audit import audit_database

def measure(root,count=40,payload_bytes=65536):
    if not 2<=count<=200 or not 1<=payload_bytes<=1024*1024:
        raise ValueError("bounded benchmark required")
    with tempfile.TemporaryDirectory(dir=root,prefix="estudio-bench-") as temp:
        db=Path(temp)/"project.sqlite"
        timings=[]
        payload=b"x"*payload_bytes
        start=time.perf_counter()
        with Bridge(db) as b:
            for i in range(count):
                t=time.perf_counter()
                r=b.stage("a"+str(i),"pcb","kicad",payload,expected=0,
                          inputs={"a"+str(i-1):1} if i else {})
                b.approve(r.tx,r.approval)
                timings.append((time.perf_counter()-t)*1000)
        elapsed=time.perf_counter()-start
        t=time.perf_counter()
        report=audit_database(db)
        audit_ms=(time.perf_counter()-t)*1000
        if not report["ok"] or report["revisions"]!=count:
            raise RuntimeError("benchmark integrity failed")
        return {"scope":"synthetic durable dependency chain; not native editor performance",
                "count":count,"payload_bytes":payload_bytes,"total_seconds":elapsed,
                "stage_approve_median_ms":statistics.median(timings),
                "stage_approve_max_ms":max(timings),"audit_ms":audit_ms,
                "database_bytes":db.stat().st_size,
                "process_peak_rss_kib_linux":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    a.output.write_text(json.dumps(measure(a.root),indent=2)+"\n")

if __name__=="__main__":
    main()
