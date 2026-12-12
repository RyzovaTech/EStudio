# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Opt-in workspace native subprocess supervision, not a security sandbox."""
from contextlib import contextmanager
from contextvars import ContextVar
import os
from pathlib import Path
import resource
import signal
import subprocess
import sys
import threading
import time
from .core import ContractError

ACTIVE=ContextVar("workspace_native_job",default=None)
# Explicit inherited variables needed by qualified Linux tools. No API tokens,
# proxy credentials, PYTHONPATH, arbitrary loader injection, or shell startup.
ENV={"PATH","HOME","USER","LOGNAME","LANG","LC_ALL","LC_CTYPE","TZ","DISPLAY","XAUTHORITY",
     "XDG_RUNTIME_DIR","XDG_CONFIG_HOME","XDG_CACHE_HOME","XDG_DATA_HOME",
     "QT_QPA_PLATFORM","LIBGL_ALWAYS_SOFTWARE","GDK_BACKEND","LD_LIBRARY_PATH",
     "PLATFORMIO_CORE_DIR","PLATFORMIO_SETTING_ENABLE_TELEMETRY",
     "PLATFORMIO_SETTING_CHECK_PLATFORMIO_INTERVAL","PIXI_HOME","RATTLER_CACHE_DIR",
     "SSL_CERT_FILE","SSL_CERT_DIR","TMPDIR"}
FILE_LIMIT=512*1024*1024
PROJECT_LIMIT=2*1024*1024*1024
MAX_ENTRIES=100000

class Job:
    def __init__(self):
        self.cancelled=threading.Event()
        self.started=time.monotonic()
        self.command=None
        self.lock_fd=None
        self.sandbox=None
    def cancel(self):
        self.cancelled.set()
    def check(self):
        if self.cancelled.is_set():
            raise ContractError("native operation cancelled before publication")

@contextmanager
def activate(job):
    token=ACTIVE.set(job)
    try:
        yield
    finally:
        ACTIVE.reset(token)

def storage(root):
    """Admission measurement only; no deletion or filesystem quota."""
    size=0
    entries=0
    for folder,dirs,files in os.walk(root,followlinks=False):
        dirs[:]=[d for d in dirs if not (Path(folder)/d).is_symlink()]
        for name in dirs+files:
            entries+=1
            if entries>MAX_ENTRIES:
                raise ContractError("project entry limit exceeded; archive manually")
            p=Path(folder)/name
            st=p.lstat()
            if not p.is_symlink() and p.is_file():
                size+=st.st_size
            if size>PROJECT_LIMIT:
                raise ContractError("project storage admission limit exceeded; archive manually")
    return {"bytes":size,"entries":entries,"admission_limit_bytes":PROJECT_LIMIT,
            "scope":"logical bytes at admission; no hard disk quota or automatic deletion"}

def terminate(proc):
    # Reap leader and terminate remaining same-group descendants, including
    # descendants surviving after the leader exits. Not containment of setsid.
    try:
        os.killpg(proc.pid,signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(proc.pid,signal.SIGKILL)
    except ProcessLookupError:
        pass
    proc.wait()

def run(argv,*,cwd,env,timeout,check=False,stdin=None,stdout=None,stderr=None):
    job=ACTIVE.get()
    if job is None:
        return subprocess.run(argv,cwd=cwd,env=env,timeout=timeout,check=check,
                              stdin=stdin,stdout=stdout,stderr=stderr)
    job.check()
    # Separate helper applies limits before exec; never preexec_fn in a Tk worker.
    clean={k:v for k,v in env.items() if k in ENV}
    # Only adapter-supplied loader directory is allowed; strip inherited values
    # when the adapter simply copied the parent environment.
    if clean.get("LD_LIBRARY_PATH")==os.environ.get("LD_LIBRARY_PATH"):
        clean.pop("LD_LIBRARY_PATH",None)
    args=list(argv)
    if job.sandbox is not None:
        args=["--cgroup",str(job.sandbox.cgroup),*job.sandbox.command(argv,cwd,clean)]
    read_fd,write_fd=os.pipe()
    launcher=[sys.executable,"-I",str(Path(__file__).with_name("worker_guardian.py")),str(read_fd),str(timeout),*args]
    job.command=Path(argv[0]).name
    proc=None
    try:
        inherited=(read_fd,) if job.lock_fd is None else (read_fd,job.lock_fd)
        proc=subprocess.Popen(launcher,cwd=cwd,env=clean,stdin=subprocess.DEVNULL,
                              stdout=stdout,stderr=stderr,start_new_session=True,close_fds=True,
                              pass_fds=inherited)
        os.close(read_fd)
        read_fd=None
        deadline=time.monotonic()+timeout
        while True:
            job.check()
            remaining=deadline-time.monotonic()
            if remaining<=0:
                raise subprocess.TimeoutExpired(argv,timeout)
            try:
                code=proc.wait(timeout=min(.1,remaining))
                break
            except subprocess.TimeoutExpired:
                pass
        job.check()
        if code==125:
            raise ContractError("native guardian stopped operation")
        if job.sandbox is not None and any(job.sandbox.cgroup.glob("estudio-*")):
            raise ContractError("sandbox cleanup incomplete; publication blocked")
        if check and code:
            raise subprocess.CalledProcessError(code,argv)
        return subprocess.CompletedProcess(argv,code)
    finally:
        # EOF is also delivered when the coordinator is killed or crashes.
        # Do not kill the guardian before it has cleaned its child group.
        os.close(write_fd)
        if read_fd is not None:
            os.close(read_fd)
        if proc is not None:
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    # Retain its inherited project lock until it exits.
                    # No unsafe PID-based cleanup on restart.
                    job.command=None
                    raise ContractError("native guardian unresponsive; project remains locked")
        job.command=None
