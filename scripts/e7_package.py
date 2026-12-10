# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Private offline first-party source kit; engines intentionally excluded."""
import argparse
import hashlib
import io
import json
from pathlib import Path,PurePosixPath
import shutil
import zipfile
import sys

LIMIT=8*1024*1024
ROOT_FILES={"LICENSE","LICENSING.md","SECURITY.md","README.md"}
SCOPE="private coordinator source kit; no upstream binaries; not a public release"

def sha(data):
    return hashlib.sha256(data).hexdigest()

def allowed(name):
    p=PurePosixPath(name)
    return (name in ROOT_FILES or (len(p.parts)==2 and p.parts[0]=="estudio"
            and (p.name=="LICENSE-NOTICE" or (p.suffix==".py" and p.stem.isidentifier()))))

def canonical(obj):
    return json.dumps(obj,sort_keys=True,separators=(",",":")).encode()

def build(root,output,commit):
    if len(commit) not in (40,64) or any(c not in "0123456789abcdef" for c in commit):
        raise ValueError("exact commit required")
    root=Path(root)
    names=sorted(ROOT_FILES|{"estudio/"+p.name for p in (root/"estudio").iterdir()
                             if allowed("estudio/"+p.name)})
    files={}
    for name in names:
        p=root/name
        if p.is_symlink() or not p.is_file():
            raise ValueError("unsafe source file")
        files[name]=p.read_bytes()
    if sum(map(len,files.values()))>LIMIT-65536:
        raise ValueError("kit size")
    files["manifest.json"]=canonical({"schema":1,"scope":SCOPE,"commit":commit,
                         "members":{n:{"sha256":sha(d),"bytes":len(d)} for n,d in files.items()}})
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w",compression=zipfile.ZIP_STORED) as z:
        for name,data in sorted(files.items()):
            info=zipfile.ZipInfo(name,(1980,1,1,0,0,0))
            info.create_system=3
            info.external_attr=0o100644<<16
            z.writestr(info,data)
    raw=out.getvalue()
    with Path(output).open("xb") as f:
        f.write(raw)
    return sha(raw)

def install(archive,dest,expected):
    archive=Path(archive)
    if archive.stat().st_size>LIMIT:
        raise ValueError("kit size")
    raw=archive.read_bytes()
    if sha(raw)!=expected:
        raise ValueError("kit checksum mismatch")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        entries=z.infolist()
        names={e.filename for e in entries}
        if (len(names)!=len(entries) or "manifest.json" not in names or len(entries)>100
                or sum(e.file_size for e in entries)>LIMIT
                or any(e.orig_filename!=e.filename or e.compress_type!=zipfile.ZIP_STORED or e.flag_bits&1
                       or e.file_size!=e.compress_size or e.is_dir()
                       or not (e.filename=="manifest.json" or allowed(e.filename))
                       for e in entries)):
            raise ValueError("invalid kit inventory")
        meta=json.loads(z.read("manifest.json"))
        files={n:z.read(n) for n in names-{"manifest.json"}}
        if (meta["schema"]!=1 or meta["scope"]!=SCOPE or not ROOT_FILES<=set(files)
                or not {"estudio/__init__.py","estudio/workspace.py","estudio/LICENSE-NOTICE"}<=set(files)
                or meta["members"]!={n:{"sha256":sha(d),"bytes":len(d)} for n,d in files.items()}):
            raise ValueError("manifest mismatch")
    dest=Path(dest)
    dest.mkdir(mode=0o700,parents=False,exist_ok=False)
    try:
        for name,data in sorted(files.items()):
            p=dest/name
            p.parent.mkdir(exist_ok=True)
            with p.open("xb") as f:
                f.write(data)
            if p.read_bytes()!=data:
                raise ValueError("installation readback mismatch")
        (dest/"manifest.json").write_bytes(canonical(meta))
    except BaseException:
        shutil.rmtree(dest)
        raise
    return meta

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="action",required=True)
    b=sub.add_parser("build")
    b.add_argument("--root",type=Path,required=True)
    b.add_argument("--output",type=Path,required=True)
    b.add_argument("--commit",required=True)
    i=sub.add_parser("install")
    i.add_argument("archive",type=Path)
    i.add_argument("destination",type=Path)
    i.add_argument("--sha256",required=True)
    a=p.parse_args()
    if a.action=="build":
        print(build(a.root,a.output,a.commit))
    else:
        print(json.dumps(install(a.archive,a.destination,a.sha256),indent=2))
        print("From installed directory: python -m estudio.workspace PROJECT [engine paths]")

if __name__=="__main__":
    main()
