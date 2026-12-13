# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Workspace saved-file provenance and dependency impact.

The journal remains an immutable approved snapshot history. This layer checks
the saved bytes at their recorded paths, not unsaved editor buffers. Trusted
local operator/filesystem; not a lock against independent native editor writes.
"""
import json
from .bridge import digest,encode
from .core import ContractError
from .transfer import TransferRoot,components

FILE_ROLES={"board","schematic","project","part","model"}
PLAN_ROLES={"board","schematic","project","model"}
TRACKED=FILE_ROLES|{"design"}


def initialize(b):
    # Additive workspace metadata; legacy journals remain readable. Old file
    # revisions have no trustworthy path and must be re-staged in this UI.
    b.db.execute("""CREATE TABLE IF NOT EXISTS workspace_saved(
        tx TEXT PRIMARY KEY REFERENCES transfers(tx),
        records TEXT NOT NULL,
        approved_order INTEGER UNIQUE)""")


def records_for(artifact,raw,paths):
    if artifact=="design":
        expected=json.loads(raw)["source_sha256"]
        keys=PLAN_ROLES
    elif artifact in FILE_ROLES:
        expected={artifact:digest(raw)}
        keys={artifact}
    else:
        raise ContractError("not a saved-file artifact")
    if set(paths)!=keys:
        raise ContractError("exact saved source paths required")
    result={}
    for role,path in paths.items():
        components(path)
        result[role]={"path":path,"sha256":expected[role]}
    return result


def validate_records(artifact,raw,records):
    try:
        paths={k:v["path"] for k,v in records.items()}
        if records!=records_for(artifact,raw,paths):
            raise ValueError("saved path/hash context mismatch")
        return records
    except (ValueError,TypeError,KeyError,AttributeError) as exc:
        raise ContractError("invalid saved source provenance") from exc


def attach(b,tx,records):
    row=b.lookup(tx)
    validate_records(row["artifact"],row["data"],records)
    b.db.execute("INSERT INTO workspace_saved(tx,records) VALUES(?,?)",(tx,encode(records)))


def disk_hash(root,path,cache):
    if path not in cache:
        try:
            with TransferRoot(root) as files:
                with files.parent(path) as (fd,name):
                    cache[path]=("readable",digest(files.read_at(fd,name)))
        except (OSError,ContractError):
            cache[path]=("unavailable",None)
    return cache[path]


def compare(root,artifact,rev,records,cache):
    result=[]
    for role,v in sorted(records.items()):
        status,actual=disk_hash(root,v["path"],cache)
        if status=="readable":
            status="matched" if actual==v["sha256"] else "changed"
        result.append({"artifact":artifact,"revision":rev,"role":role,"path":v["path"],
                       "status":status,"approved_sha256":v["sha256"],"observed_sha256":actual})
    return result


def origin(b,key,rev):
    row=b.db.execute("""SELECT s.records,t.data,t.digest FROM workspace_saved s
        JOIN transfers t ON t.tx=s.tx
        WHERE t.artifact=? AND t.result_rev=? AND t.state='committed'
        AND s.approved_order IS NOT NULL ORDER BY s.approved_order DESC LIMIT 1""",(key,rev)).fetchone()
    if row is None:
        return None
    raw=b.read(key,rev)
    if digest(row["data"])!=row["digest"] or row["data"]!=raw:
        raise ContractError("saved provenance differs from approved snapshot")
    try:
        records=json.loads(row["records"])
        if encode(records)!=row["records"]:
            raise ValueError("noncanonical source context")
        return validate_records(key,raw,records)
    except (ValueError,TypeError,KeyError) as exc:
        raise ContractError("invalid saved provenance") from exc


def assess(b,root,inputs,cache=None):
    """Inspect only the exact historical dependency graph of the requested inputs."""
    cache={} if cache is None else cache
    todo=list(inputs.items())
    seen=set()
    findings=[]
    while todo:
        key,rev=todo.pop()
        if (key,rev) in seen:
            continue
        seen.add((key,rev))
        row=b.db.execute("SELECT inputs FROM revisions WHERE artifact=? AND rev=?",(key,rev)).fetchone()
        if row is None:
            findings.append({"artifact":key,"revision":rev,"status":"missing revision"})
            continue
        if key in TRACKED:
            try:
                records=origin(b,key,rev)
                if records is None:
                    findings.append({"artifact":key,"revision":rev,"status":"untracked"})
                else:
                    findings.extend(compare(root,key,rev,records,cache))
            except ContractError:
                findings.append({"artifact":key,"revision":rev,"status":"invalid provenance"})
        todo.extend(json.loads(row["inputs"]).items())
    return sorted(findings,key=lambda f:(f["artifact"],f["revision"],f.get("role","")))


def require_matched(findings):
    bad=[f for f in findings if f["status"]!="matched"]
    if bad:
        grouped={}
        for f in bad:
            key=f.get("path",f["artifact"])
            g=grouped.setdefault(key,{"statuses":set(),"origins":set()})
            g["statuses"].add(f["status"])
            g["origins"].add((f["artifact"],f["revision"]))
        detail=", ".join(key+": "+"/".join(sorted(g["statuses"]))+" ("+str(len(g["origins"]))+" recorded origin(s))" for key,g in list(sorted(grouped.items()))[:6])
        if len(grouped)>6:
            detail+="; "+str(len(grouped)-6)+" additional path(s); see full saved-source review"
        raise ContractError("saved source freshness blocked: "+detail+"; save and re-stage exact sources")


def require_current(b,root,key,rev):
    require_matched(assess(b,root,{key:rev}))


def approve_context(b,root,row,result):
    # Runs in the existing journal approval transaction. A failed disk check
    # rolls back revision publication and leaves the receipt staged.
    require_matched(assess(b,root,json.loads(row["inputs"])))
    if row["artifact"] not in TRACKED:
        return
    record=b.db.execute("SELECT records,approved_order FROM workspace_saved WHERE tx=?",(row["tx"],)).fetchone()
    if record is None or record["approved_order"] is not None:
        raise ContractError("saved source receipt context missing; reject and re-stage")
    records=validate_records(row["artifact"],row["data"],json.loads(record["records"]))
    require_matched(compare(root,row["artifact"],result,records,{}))
    order=b.db.execute("SELECT COALESCE(MAX(approved_order),0)+1 FROM workspace_saved").fetchone()[0]
    b.db.execute("UPDATE workspace_saved SET approved_order=? WHERE tx=?",(order,row["tx"]))
