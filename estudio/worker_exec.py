# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Internal Linux exec helper. Resource ceilings are per-process, not cgroups."""
import os
import resource
import sys

def main():
    seconds=int(float(sys.argv[1]))+5
    for key,limit in ((resource.RLIMIT_CPU,seconds),(resource.RLIMIT_FSIZE,512*1024*1024),
                      (resource.RLIMIT_NOFILE,1024),(resource.RLIMIT_CORE,0)):
        _,hard=resource.getrlimit(key)
        value=limit if hard==resource.RLIM_INFINITY else min(limit,hard)
        resource.setrlimit(key,(value,value))
    os.umask(0o077)
    os.execvpe(sys.argv[2],sys.argv[2:],os.environ)

if __name__=="__main__":
    main()
