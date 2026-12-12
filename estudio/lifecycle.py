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
from .bridge import Bridge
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
