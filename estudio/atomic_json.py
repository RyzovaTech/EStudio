# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Durable local JSON publication; trusted Linux directories."""
import json
import os
from pathlib import Path
import tempfile

def publish(path,obj,*,replace=False):
    path=Path(path)
    data=(json.dumps(obj,indent=2,sort_keys=True)+"\n").encode()
    fd,name=tempfile.mkstemp(prefix="."+path.name+".",dir=path.parent)
    tmp=Path(name)
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if replace:
            os.replace(tmp,path)
        else:
            # Atomic no-overwrite, even if another writer created the target.
            os.link(tmp,path)
        directory=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        tmp.unlink(missing_ok=True)
