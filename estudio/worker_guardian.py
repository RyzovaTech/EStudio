# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Linux guardian: parent lifetime pipe, child process group, no_new_privs.

Trusted programs only. A malicious process can escape a process group.
No filesystem/network sandbox. Never signal a PID read from persisted metadata.
"""
import ctypes
import os
import resource
import select
import signal
import subprocess
import sys
import time

def restrict(seconds):
    libc=ctypes.CDLL(None,use_errno=True)
    if libc.prctl(38,1,0,0,0)!=0:  # PR_SET_NO_NEW_PRIVS
        raise OSError(ctypes.get_errno(),"PR_SET_NO_NEW_PRIVS")
    for key,limit in ((resource.RLIMIT_CPU,seconds+5),(resource.RLIMIT_FSIZE,512*1024*1024),
                      (resource.RLIMIT_NOFILE,1024),(resource.RLIMIT_CORE,0)):
        _,hard=resource.getrlimit(key)
        value=limit if hard==resource.RLIM_INFINITY else min(limit,hard)
        resource.setrlimit(key,(value,value))
    os.umask(0o077)

def main():
    fd=int(sys.argv[1])
    seconds=float(sys.argv[2])
    argv=sys.argv[3:]
    stopping=False
    def stop(*_):
        nonlocal stopping
        stopping=True
    signal.signal(signal.SIGTERM,stop)
    signal.signal(signal.SIGINT,stop)
    restrict(int(seconds))
    # If the coordinator died before launch, never start the command.
    if select.select([fd],[],[],0)[0] or stopping:
        return 125
    child=subprocess.Popen(argv,stdin=subprocess.DEVNULL,close_fds=True,start_new_session=True)
    deadline=time.monotonic()+seconds
    code=125
    try:
        while not stopping:
            # WNOWAIT retains the leader's PID until the entire group is signalled.
            status=os.waitid(os.P_PID,child.pid,os.WEXITED|os.WNOHANG|os.WNOWAIT)
            if status is not None:
                code=status.si_status if status.si_code==os.CLD_EXITED else 128+status.si_status
                break
            remaining=deadline-time.monotonic()
            if remaining<=0 or select.select([fd],[],[],min(.05,remaining))[0]:
                break
    finally:
        for sig in (signal.SIGTERM,signal.SIGKILL):
            try:
                os.killpg(child.pid,sig)
            except ProcessLookupError:
                pass
            if sig==signal.SIGTERM:
                time.sleep(.1)
        child.wait()
        os.close(fd)
    return code

if __name__=="__main__":
    raise SystemExit(main())
