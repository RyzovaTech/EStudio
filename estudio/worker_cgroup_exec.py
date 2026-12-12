# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Join already configured job cgroup before executing bubblewrap."""
import os
from pathlib import Path
import sys

def main():
    cgroup=Path(sys.argv[1])
    (cgroup/"cgroup.procs").write_text(str(os.getpid()))
    os.execv(sys.argv[2],sys.argv[2:])

if __name__=="__main__":
    main()
