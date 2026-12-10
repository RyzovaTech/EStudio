"""Read-only integrity audit of one existing local EStudio project database.

A passing audit means stored history/receipt consistency, not engineering
correctness, cryptographic authenticity, or manufacturing clearance.
"""
import argparse
from collections import deque
import json
from pathlib import Path
import sqlite3
from .bridge import MAX_BYTES, MAX_INPUTS, KINDS, digest, encode, identity, revision
from .core import ContractError


def inputs_of(raw):
    obj=json.loads(raw)
    if not isinstance(obj,dict) or len(obj)>MAX_INPUTS or encode(obj)!=raw:
        raise ContractError("invalid canonical dependency map")
    for k,v in obj.items():
        identity(k)
        revision(v,1)
    return obj


def audit_database(path):
    path=Path(path).resolve(strict=True)
    if not path.is_file():
        raise ContractError("existing project database required")
    db=sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=10,isolation_level=None)
    db.row_factory=sqlite3.Row
    errors=[]
    count=0
    def issue(label,message):
        nonlocal count
        count+=1
        if len(errors)<100:
            errors.append({"record":label,"error":message})
    try:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        if db.execute("PRAGMA user_version").fetchone()[0]!=1:
            raise ContractError("unsupported bridge schema")
        for row in db.execute("PRAGMA quick_check"):
            if row[0]!="ok":
                issue("sqlite",str(row[0]))
        for row in db.execute("PRAGMA foreign_key_check"):
            issue("sqlite","foreign key violation: "+str(tuple(row)))
        history={}
        latest={}
        types={}
        # Read one payload at a time; keep only metadata and graph edges.
        for row in db.execute("SELECT artifact,rev,kind,digest,inputs,data FROM revisions ORDER BY artifact,rev"):
            key,rev=row["artifact"],row["rev"]
            label=f"{key}@{rev}"
            try:
                identity(key)
                revision(rev,1)
                if row["kind"] not in KINDS or (key in types and types[key]!=row["kind"]):
                    raise ContractError("unknown or changed artifact kind")
                if rev!=latest.get(key,0)+1:
                    raise ContractError("noncontiguous revision history")
                raw=row["data"]
                if not isinstance(raw,bytes) or not 0<len(raw)<=MAX_BYTES or digest(raw)!=row["digest"]:
                    raise ContractError("revision payload integrity failure")
                deps=inputs_of(row["inputs"])
                if key in deps:
                    raise ContractError("self dependency")
                history[(key,rev)]=(row["kind"],row["digest"],row["inputs"],deps)
                latest[key]=rev
                types[key]=row["kind"]
            except (ValueError,TypeError,KeyError) as exc:
                issue(label,str(exc))
        # Historical dependency edges need not point at latest revisions.
        # Detect missing historical records and cycles without recursion.
        indegree={node:0 for node in history}
        dependents={node:[] for node in history}
        for node,item in history.items():
            for parent in item[3].items():
                if parent not in history:
                    issue(f"{node[0]}@{node[1]}","missing historical dependency "+str(parent))
                else:
                    indegree[node]+=1
                    dependents[parent].append(node)
        queue=deque(k for k,v in indegree.items() if v==0)
        visited=0
        while queue:
            node=queue.popleft()
            visited+=1
            for child in dependents[node]:
                indegree[child]-=1
                if indegree[child]==0:
                    queue.append(child)
        if visited!=len(history):
            issue("graph","historical dependency cycle")
        # Current freshness, including transitive dependencies; stale history
        # and staged transfers are normal project states, not corruption.
        stale=set()
        queue=deque(node for node,item in history.items()
                    if any(latest.get(k)!=r for k,r in item[3].items()))
        stale.update(queue)
        while queue:
            for child in dependents[queue.popleft()]:
                if child not in stale:
                    stale.add(child)
                    queue.append(child)
        states={"staged":0,"committed":0,"cancelled":0}
        stale_pending=0
        covered=set()
        for row in db.execute("SELECT * FROM transfers ORDER BY tx"):
            label=row["tx"]
            try:
                identity(label)
                key=identity(row["artifact"])
                expected=revision(row["expected"])
                if row["kind"] not in KINDS or row["state"] not in states:
                    raise ContractError("unknown transfer kind or state")
                states[row["state"]]+=1
                raw=row["data"]
                if not isinstance(raw,bytes) or not 0<len(raw)<=MAX_BYTES or digest(raw)!=row["digest"]:
                    raise ContractError("transfer payload integrity failure")
                deps=inputs_of(row["inputs"])
                if key in deps or any(parent not in history for parent in deps.items()):
                    raise ContractError("invalid historical transfer dependency")
                approval=digest(encode([1,label,key,row["kind"],expected,row["digest"],deps]).encode())
                if row["approval"]!=approval:
                    raise ContractError("approval receipt integrity failure")
                result=row["result_rev"]
                if row["state"]=="committed":
                    revision(result,1)
                    item=history.get((key,result))
                    if result not in (expected,expected+1) or item is None or item[:3]!=(row["kind"],row["digest"],row["inputs"]):
                        raise ContractError("committed receipt differs from published revision")
                    covered.add((key,result))
                elif result is not None:
                    raise ContractError("uncommitted transfer has result revision")
                elif row["state"]=="staged" and (latest.get(key,0)!=expected or
                        any(latest.get(k)!=r or (k,r) in stale for k,r in deps.items())):
                    stale_pending+=1
            except (ValueError,TypeError,KeyError) as exc:
                issue(label,str(exc))
        for key,rev in history.keys()-covered:
            issue(f"{key}@{rev}","missing committed approval receipt")
        return {"schema":1,"scope":"local project integrity only; no manufacturing authorization",
                "ok":count==0,"error_count":count,"errors":errors,"artifacts":len(latest),
                "revisions":len(history),"transfers":states,"stale_pending":stale_pending,
                "stale_current":[k for k,r in sorted(latest.items()) if (k,r) in stale]}
    finally:
        db.close()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("database")
    a=p.parse_args()
    try:
        report=audit_database(a.database)
    except (OSError,sqlite3.Error,ContractError) as exc:
        report={"schema":1,"ok":False,"error":str(exc)}
    print(json.dumps(report,indent=2,sort_keys=True))
    return 0 if report["ok"] else 1


if __name__=="__main__":
    raise SystemExit(main())
