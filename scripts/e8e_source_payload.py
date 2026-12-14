# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Private source-payload qualification, not authorization to convey it.

The exact checkout remains the bootstrap input. The archive is a review
candidate, NOT a self-contained Git checkout or safe-to-extract installer.
No Git history, credentials, runtime builds or external dependencies included.
"""
import argparse
from collections import Counter
from datetime import datetime,timezone
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile
from estudio import runtime
from estudio.atomic_json import publish
from scripts.e1a_vendor import Batch, entries, git, safe_path, verify
from scripts.e7b_license_inventory import inventory

REPO=Path(__file__).resolve().parents[1]
ROOT_FILES={"LICENSE","LICENSING.md","README.md","SECURITY.md"}
ROOTS={"estudio","scripts","upstream","apps","docs","tests"}
REQUIRED={"LICENSE","LICENSING.md","README.md","SECURITY.md","estudio/LICENSE-NOTICE",
          "estudio/runtime.py","scripts/e1a_vendor.py","scripts/e1b_prepare.py",
          "scripts/e1_build.sh","scripts/e8d_provision.py","upstream/lock.json",
          "upstream/vendor-manifest.json","docs/e8e12-install.md"}

def selected(path):
    return path in ROOT_FILES or path.split("/",1)[0] in ROOTS

def sha(data):
    return hashlib.sha256(data).hexdigest()

def collect(repo,rev):
    manifest=json.loads(git(repo,"show",rev+":upstream/vendor-manifest.json"))
    vendor={r["path"]:r for r in manifest["files"]}
    rows=[]
    excluded=[]
    for mode,kind,oid,path in entries(repo,rev):
        safe_path(path)
        if not selected(path):
            excluded.append(path)
            continue
        if kind!="blob" or mode not in ("100644","100755","120000"):
            raise ValueError("non-blob shipping input: "+path)
        if path.startswith("apps/"):
            rec=vendor.get(path)
            if not rec or (mode,oid)!=(rec["mode"],rec["target_blob"]):
                raise ValueError("vendor record mismatch: "+path)
        elif mode=="120000":
            raise ValueError("unexpected first-party symlink: "+path)
        rows.append((path,mode,oid))
    paths={r[0] for r in rows}
    if len(paths)!=len(rows) or not REQUIRED<=paths or set(vendor)!= {p for p in paths if p.startswith("apps/")}:
        raise ValueError("source payload inventory incomplete")
    return sorted(rows),sorted(excluded),vendor

def member(name,mode,data):
    # Preserve Git blob bytes. Symlink target bytes are NOT followed.
    t=tarfile.TarInfo(name)
    t.uid=t.gid=t.mtime=0
    t.uname=t.gname=""
    if mode=="120000":
        t.type=tarfile.SYMTYPE
        t.mode=0o777
        t.linkname=os.fsdecode(data)
        return t,None
    t.mode=0o755 if mode=="100755" else 0o644
    t.size=len(data)
    return t,io.BytesIO(data)

def build(repo,rev,archive):
    rows,excluded,vendor=collect(repo,rev)
    files={}
    with Batch(repo) as reader,tarfile.open(archive,"x",format=tarfile.PAX_FORMAT) as tar:
        for name,mode,oid in rows:
            raw=reader.read(oid)
            digest=sha(raw)
            if name in vendor and (digest,len(raw))!=(vendor[name]["sha256"],vendor[name]["bytes"]):
                raise ValueError("vendored blob mismatch: "+name)
            files[name]={"mode":mode,"bytes":len(raw),"sha256":digest,"sha1":hashlib.sha1(raw).hexdigest(),"git_blob":oid,
                         "component":name.split("/")[1] if name.startswith("apps/") else "estudio-first-party"}
            info,payload=member(name,mode,raw)
            tar.addfile(info,payload)
    return files,excluded

def verify_archive(archive,files):
    seen=set()
    with tarfile.open(archive,"r:") as tar:
        for item in tar:
            name=item.name
            safe_path(name)
            if name in seen or name not in files:
                raise ValueError("unexpected archive member: "+name)
            seen.add(name)
            row=files[name]
            if row["mode"]=="120000":
                if not item.issym():
                    raise ValueError("expected symlink: "+name)
                raw=os.fsencode(item.linkname)
                if (len(raw),sha(raw),hashlib.sha1(raw).hexdigest())!=(row["bytes"],row["sha256"],row["sha1"]):
                    raise ValueError("symlink target mismatch: "+name)
            else:
                expected_mode=0o755 if row["mode"]=="100755" else 0o644
                if not item.isreg() or item.mode!=expected_mode or item.size!=row["bytes"]:
                    raise ValueError("archive type, mode or size mismatch: "+name)
                h=hashlib.sha256()
                h1=hashlib.sha1()
                with tar.extractfile(item) as f:
                    for block in iter(lambda:f.read(1024*1024),b""):
                        h.update(block)
                        h1.update(block)
                if (h.hexdigest(),h1.hexdigest())!=(row["sha256"],row["sha1"]):
                    raise ValueError("archive digest mismatch: "+name)
    if seen!=set(files):
        raise ValueError("missing archive members")
    return len(seen)

def verify_spdx_files(doc,files):
    """Cross-check raw blob checksums and coverage, not full SPDX schema certification."""
    rows=doc["files"]
    if len(rows)!=len(files) or len({r["SPDXID"] for r in rows})!=len(rows):
        raise ValueError("SPDX file inventory count or identity mismatch")
    seen=set()
    for r in rows:
        name=r["fileName"]
        if not name.startswith("./") or name[2:] not in files or name in seen:
            raise ValueError("SPDX path coverage mismatch")
        seen.add(name)
        checks=r["checksums"]
        f=files[name[2:]]
        expected={"SHA1":f["sha1"],"SHA256":f["sha256"]}
        if len(checks)!=2 or {c["algorithm"]:c["checksumValue"] for c in checks}!=expected:
            raise ValueError("SPDX file checksum mismatch: "+name)
    return len(seen)

def make(repo,output,rev):
    repo=Path(repo).resolve(strict=True)
    output=Path(output).resolve()
    if output.is_relative_to(repo) or repo.is_relative_to(output):
        raise ValueError("separate output directory required")
    if git(repo,"rev-parse","HEAD").decode().strip()!=rev or git(repo,"status","--porcelain","--untracked-files=all").strip():
        raise ValueError("clean exact checkout required")
    # Existing full vendor verifier uses the actual repository's checked-out pins.
    if repo!=REPO:
        raise ValueError("run from the exact repository checkout")
    verify(rev)
    notices=inventory(repo)
    output.mkdir(mode=0o700,exist_ok=False)
    archive=output/"source-review.tar"
    files,excluded=build(repo,rev,archive)
    count=verify_archive(archive,files)
    for notice in notices["notice_candidates"]:
        if files[notice["path"]]["sha256"]!=notice["sha256"]:
            raise ValueError("source notice differs from delivered payload")
    # Candidate SPDX file-level inventory, grouped by source provenance.
    # License conclusions deliberately NOASSERTION pending per-file review.
    components=Counter(r["component"] for r in files.values())
    manifest={"schema":1,"commit":rev,"tree":git(repo,"rev-parse","HEAD^{tree}").decode().strip(),
              "scope":"source-only review archive; not a public installer",
              "files":files,"excluded_tracked_paths":excluded,
              "archive":{"bytes":archive.stat().st_size,"sha256":runtime.sha(archive)},
              "commercial_release_authorized":False}
    publish(output/"source-payload.json",manifest)
    created=datetime.fromisoformat(subprocess.check_output(["git","-C",str(repo),"show","-s","--format=%cI",rev],text=True).strip()).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    spdx={"spdxVersion":"SPDX-2.3","dataLicense":"CC0-1.0","SPDXID":"SPDXRef-DOCUMENT",
          "name":"EStudio source review "+rev,
          "documentNamespace":"https://ryzova.com/sbom/source-review/"+rev,
          "creationInfo":{"created":created,
                          "creators":["Tool: EStudio source payload inventory"]},
          "files":[{"SPDXID":"SPDXRef-File-"+str(i),"fileName":"./"+name,
                    "checksums":[{"algorithm":"SHA1","checksumValue":r["sha1"]},{"algorithm":"SHA256","checksumValue":r["sha256"]}],
                    "licenseConcluded":"NOASSERTION","licenseInfoInFiles":["NOASSERTION"],"copyrightText":"NOASSERTION"}
                   for i,(name,r) in enumerate(files.items(),1)]}
    # SPDX candidate: raw Git symlink blobs, not resolved targets. No package
    # ownership/dependency or license conclusions are claimed.
    verify_spdx_files(spdx,files)
    publish(output/"source-files.spdx.json",spdx)
    report={"schema":1,"commit":rev,"source_archive_verified":True,"members":count,"spdx_file_checksum_crosscheck":True,
            "components":dict(components),"notice_candidates":len(notices["notice_candidates"]),
            "archive":manifest["archive"],"excluded_paths_count":len(excluded),
            "delivery_modes":{
                "source_built":{"payload":"scoped exact Git blob review archive","status":"partial",
                    "unresolved":["recipient exact checkout delivery","source notice and license review",
                        "external dependency locks and corresponding source","independent install/support","founder approval"]},
                "precompiled":{"payload":None,"status":"blocked",
                    "unresolved":["shipping binary scope","dependency closure","artifact SBOM","license/source delivery","signed updates"]}},
            "source_archive_is_installer":False,"source_archive_publication_authorized":False,
            "redistribution_qualified":False,"commercial_release_authorized":False}
    publish(output/"source-distribution-review.json",report)
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--commit",required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    print(json.dumps(make(REPO,a.output,a.commit),indent=2))

if __name__=="__main__":
    main()
