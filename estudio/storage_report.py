# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Read-only storage/lifecycle report. No deletion of engineering evidence."""
import argparse
import json
import os
from pathlib import Path
import stat
from .bridge import Bridge
from . import lifecycle,worker

def inspect(root):
    root=Path(root).resolve(strict=True)
    with lifecycle.locked(root),Bridge(root/"project.sqlite") as b:
        rows=lifecycle.recent(b)
        groups={}
        entries=0
        for folder,dirs,files in os.walk(root,followlinks=False):
            dirs[:]=[d for d in dirs if not (Path(folder)/d).is_symlink()]
            for name in files:
                p=Path(folder)/name
                s=p.lstat()
                entries+=1
                if entries>worker.MAX_ENTRIES:
                    raise ValueError("report entry limit")
                if not stat.S_ISREG(s.st_mode):
                    continue
                group=p.relative_to(root).parts[0]
                groups[group]=groups.get(group,0)+s.st_size
        total=sum(groups.values())
        return {"schema":1,"scope":"logical file bytes; no automatic cleanup",
                "bytes":total,"limit":worker.PROJECT_LIMIT,"over_limit":total>worker.PROJECT_LIMIT,
                "largest_top_level_entries":sorted(groups.items(),key=lambda kv:(-kv[1],kv[0]))[:100],
                "recent_operations":rows,"retention":"preserve all source, journal, firmware proof and job evidence; manual reviewed archival only"}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("project",type=Path)
    a=p.parse_args()
    print(json.dumps(inspect(a.project),indent=2))

if __name__=="__main__":
    main()
