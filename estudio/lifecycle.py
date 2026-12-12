# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Durable operation history and single-coordinator project admission."""
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import stat
import time
from uuid import uuid4
from .bridge import Bridge,digest,encode
from .transfer import TransferRoot,components
from . import preview
from .core import ContractError

@contextmanager
def locked(root):
    fd=os.open(Path(root)/".estudio-operation.lock",os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ContractError("invalid operation lock")
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ContractError("project busy; another workspace operation or guardian is active") from exc
        yield fd
    finally:
        # Close only: explicit LOCK_UN would also release a guardian's shared
        # open-file-description lock if cleanup is still active.
        os.close(fd)

def initialize(b):
    b.db.execute("""CREATE TABLE IF NOT EXISTS workspace_operations(
        id TEXT PRIMARY KEY, action TEXT NOT NULL, status TEXT NOT NULL,
        started_ns INTEGER NOT NULL, ended_ns INTEGER, receipt TEXT REFERENCES transfers(tx),
        detail TEXT NOT NULL)""")
    b.db.execute("""CREATE TABLE IF NOT EXISTS workspace_export_intents(
        operation TEXT PRIMARY KEY REFERENCES workspace_operations(id),
        artifact TEXT NOT NULL, revision INTEGER NOT NULL, sha256 TEXT NOT NULL,
        path TEXT NOT NULL)""")

def recover(b):
    # Caller holds the exclusive lock; all cooperating guardians have exited.
    b.db.execute("""UPDATE workspace_operations SET status='interrupted',
        ended_ns=?,detail='coordinator interrupted; retained evidence and pending receipt for explicit review'
        WHERE status='running'""",(time.time_ns(),))

def begin(b,action):
    key=uuid4().hex
    b.db.execute("INSERT INTO workspace_operations VALUES(?,?, 'running', ?, NULL,NULL,'')",
                 (key,action,time.time_ns()))
    return key

def attach(b,key,tx):
    result=b.db.execute("UPDATE workspace_operations SET receipt=? WHERE id=? AND status='running' AND receipt IS NULL",
                        (tx,key))
    if result.rowcount!=1:
        raise ContractError("operation receipt linkage failure")

def finish(b,key,status,detail=""):
    result=b.db.execute("UPDATE workspace_operations SET status=?,ended_ns=?,detail=? WHERE id=? AND status='running'",
                        (status,time.time_ns(),detail[:2048],key))
    if result.rowcount!=1:
        raise ContractError("operation lifecycle mismatch")

def recent(b):
    return [dict(row) for row in b.db.execute(
        "SELECT * FROM workspace_operations ORDER BY started_ns DESC LIMIT 100")]


def export_intent(b,key,ref,path):
    components(path)
    artifact,revision,sha=ref
    b.db.execute("INSERT INTO workspace_export_intents VALUES(?,?,?,?,?)",(key,artifact,revision,sha,path))

def reconcile(b,root):
    """Read-only observations of interrupted work, not automatic replay/approval."""
    results=[]
    for operation in b.db.execute("SELECT * FROM workspace_operations WHERE status='interrupted' ORDER BY started_ns DESC LIMIT 100"):
        row=dict(operation)
        finding={"id":row["id"],"action":row["action"],"status":"no durable result recorded",
                 "automatic_replay":False}
        if row["receipt"]:
            try:
                r=b.lookup(row["receipt"])
                preview.load(b,r)
                if r["state"]=="committed" and b.read(r["artifact"],r["result_rev"])!=r["data"]:
                    raise ContractError("committed payload differs")
                finding.update(status="receipt "+r["state"],receipt=r["tx"],sha256=r["digest"])
            except (ContractError,ValueError,KeyError) as exc:
                finding.update(status="receipt review required",error=str(exc))
        elif row["action"].startswith("export-"):
            intent=b.db.execute("SELECT * FROM workspace_export_intents WHERE operation=?",(row["id"],)).fetchone()
            if intent is not None:
                finding["intent"]=dict(intent)
                try:
                    approved=b.read(intent["artifact"],intent["revision"])
                    if digest(approved)!=intent["sha256"]:
                        raise ContractError("intent digest mismatch")
                    with TransferRoot(root) as files:
                        with files.parent(intent["path"]) as (fd,name):
                            actual=files.read_at(fd,name)
                    finding["status"]="matching historical file observed" if actual==approved else "export bytes differ; review"
                except FileNotFoundError:
                    finding["status"]="export file not observed"
                except (ContractError,OSError) as exc:
                    finding.update(status="export review required",error=str(exc))
                finding["note"]="Matching bytes do not prove which operation published them or current freshness."
        results.append(finding)
    return results
