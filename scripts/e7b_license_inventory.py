# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Source license inventory; not a binary SBOM or distribution approval."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re

ROOT=Path(__file__).resolve().parents[1]
NOTICE_NAME=re.compile(r"^(?:licen[cs]e|copying|copyright|notice|authors|third[-_ ]party)(?:[._ -].*)?$",re.I)


def is_notice(path):
    parts=path.split("/")
    return bool(NOTICE_NAME.fullmatch(parts[-1]) or parts[-1].lower().endswith(".license")
                or any(p.lower() in ("licenses","license","legal") for p in parts[2:-1]))


def inventory(root):
    root=Path(root)
    policy=json.loads((root/"upstream/license-policy.json").read_bytes())
    lock=json.loads((root/"upstream/lock.json").read_bytes())
    manifest=json.loads((root/"upstream/vendor-manifest.json").read_bytes())
    pins={p["id"]:p for p in lock["engines"]}
    rules={p["id"]:p for p in policy["engines"]}
    if (policy["first_party_license"]!="MPL-2.0" or policy["redistribution_qualified"] is not False
            or set(pins)!=set(rules) or len(rules)!=4 or manifest["pins"]!=lock["engines"]):
        raise ValueError("license policy or source pins differ")
    records={r["path"]:r for r in manifest["files"]}
    if len(records)!=len(manifest["files"]):
        raise ValueError("duplicate vendored paths")
    counts=Counter()
    notices=[]
    for path,row in sorted(records.items()):
        parts=path.split("/")
        if (len(parts)<3 or parts[0]!="apps" or parts[1] not in rules
                or any(p in ("",".","..") for p in parts)):
            raise ValueError("unexpected vendored path")
        counts[parts[1]]+=1
        if is_notice(path):
            notices.append({"engine":parts[1],"path":path,"sha256":row["sha256"],
                            "bytes":row["bytes"],"mode":row["mode"]})
    engines=[]
    for engine,rule in sorted(rules.items()):
        path=rule["path"]
        if path!="apps/"+engine+"/"+pins[engine]["license"] or path not in records:
            raise ValueError("missing pinned root license")
        row=records[path]
        actual=(root/path).read_bytes()
        if (row["mode"] not in ("100644","100755") or len(actual)!=row["bytes"]
                or hashlib.sha256(actual).hexdigest()!=row["sha256"]
                or rule["marker"].encode() not in actual):
            raise ValueError("root license differs from vendor manifest: "+path)
        engines.append({"id":engine,"commit":pins[engine]["commit"],"root_license":rule["root_license"],
                        "root_license_path":path,"root_license_sha256":row["sha256"],
                        "vendored_records":counts[engine],"review":rule["review"]})
    return {"schema":1,"scope":"source notice candidates only; not a binary SBOM",
            "first_party_license":"MPL-2.0","redistribution_qualified":False,
            "engines":engines,"notice_candidates":notices}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path)
    a=p.parse_args()
    report=inventory(ROOT)
    if a.output:
        a.output.write_text(json.dumps(report,indent=2,sort_keys=True)+"\n")
    print(json.dumps({k:v for k,v in report.items() if k!="notice_candidates"},indent=2))
    print("Notice candidates:",len(report["notice_candidates"]))


if __name__=="__main__":
    main()
