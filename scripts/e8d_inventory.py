# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Observed local runtime SBOM candidate, not shipping closure or clearance."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import zipfile
from email.parser import BytesParser
from estudio import runtime

ROOTS={"coordinator":"coordinator","kicad":"evidence/build/install",
       "ngspice":"evidence/ngspice/install","freecad-build":"upstream-freecad/build/release",
       "freecad-environment":"upstream-freecad/.pixi/envs","platformio-python":"evidence/pio/venv",
       "platformio-platforms":"evidence/pio/pio-home/platforms",
       "platformio-toolchains":"evidence/pio/pio-home/packages"}
MAX_FILES=1500000

def metadata(path):
    if path.stat().st_size>16*1024*1024:
        raise ValueError("oversized metadata")
    return json.loads(path.read_bytes())

def component(ecosystem,name,version,location,declared=None,kind="library"):
    if not all(isinstance(v,str) and v.strip() for v in (name,version,location)):
        raise ValueError("missing component identity")
    key=json.dumps([ecosystem,name,version,location],separators=(",",":"))
    result={"type":kind,"name":name,"version":version,
            "bom-ref":"urn:estudio:"+hashlib.sha256(key.encode()).hexdigest(),
            "properties":[{"name":"estudio:ecosystem","value":ecosystem},
                          {"name":"estudio:observed-location","value":location},
                          {"name":"estudio:license-conclusion","value":"unreviewed"}]}
    if isinstance(declared,str) and declared.strip():
        result["properties"].append({"name":"estudio:declared-license-text","value":declared[:4096]})
    return result

def scan(root):
    root=Path(root).resolve(strict=True)
    count=0
    for group,relative in ROOTS.items():
        start=root/relative
        if start.is_symlink() or not start.is_dir() or not start.resolve().is_relative_to(root):
            raise ValueError("missing or unsafe runtime inventory root: "+relative)
        for folder,dirs,files in os.walk(start,followlinks=False):
            dirs.sort()
            files.sort()
            for name in sorted(dirs+files):
                p=Path(folder)/name
                s=p.lstat()
                record={"group":group,"path":p.relative_to(root).as_posix(),"mode":stat.S_IMODE(s.st_mode)}
                if stat.S_ISLNK(s.st_mode):
                    try:
                        external=not p.resolve(strict=False).is_relative_to(root)
                    except RuntimeError:
                        external=None
                    record.update(type="symlink",target=os.readlink(p),external=external,exists=p.exists())
                    if name in dirs:
                        dirs.remove(name)
                elif stat.S_ISREG(s.st_mode):
                    checksum=runtime.sha(p)
                    after=p.stat()
                    if (s.st_ino,s.st_size,s.st_mtime_ns)!=(after.st_ino,after.st_size,after.st_mtime_ns):
                        raise ValueError("file changed during inventory: "+record["path"])
                    with p.open("rb") as f:
                        elf=f.read(4)==b"\x7fELF"
                    record.update(type="file",bytes=s.st_size,sha256=checksum,elf=elf)
                elif stat.S_ISDIR(s.st_mode):
                    continue
                else:
                    raise ValueError("unsupported runtime file type")
                count+=1
                if count>MAX_FILES:
                    raise ValueError("runtime inventory count limit")
                yield record

def package_components(root,pins,host):
    rows=[component("estudio","EStudio coordinator",pins["commit"],"coordinator","MPL-2.0","application")]
    for p in pins["engine_pins"]:
        rows.append(component("vendored",p["id"],p["version"],p["commit"],kind="application"))
    for line in host.splitlines():
        name,version=line.split("\t")
        rows.append(component("deb-host",name,version,"host package inventory"))
    for p in sorted((root/ROOTS["freecad-environment"]).glob("*/conda-meta/*.json")):
        o=metadata(p)
        rows.append(component("conda",o["name"],o["version"],p.relative_to(root).as_posix(),o.get("license")))
    for p in sorted((root/ROOTS["platformio-python"]).glob("lib/python*/site-packages/*.dist-info/METADATA")):
        if p.stat().st_size>16*1024*1024:
            raise ValueError("oversized wheel metadata")
        o=BytesParser().parsebytes(p.read_bytes(),headersonly=True)
        rows.append(component("pypi",o["Name"],o["Version"],p.relative_to(root).as_posix(),
                              o.get("License-Expression") or o.get("License")))
    for group in ("platformio-platforms","platformio-toolchains"):
        for d in sorted((root/ROOTS[group]).iterdir()):
            if not d.is_dir():
                continue
            for filename in ("package.json","platform.json"):
                p=d/filename
                if not p.is_file():
                    continue
                o=metadata(p)
                rows.append(component(group,o["name"],o["version"],p.relative_to(root).as_posix(),o.get("license")))
                break
    ecosystems={r["properties"][0]["value"] for r in rows}
    if not {"conda","pypi","platformio-platforms","platformio-toolchains","deb-host"}<=ecosystems:
        raise ValueError("missing package ecosystem evidence")
    if len({r["bom-ref"] for r in rows})!=len(rows):
        raise ValueError("duplicate component identity")
    return sorted(rows,key=lambda r:r["bom-ref"])

def produce(root,out):
    root=Path(root).resolve(strict=True)
    out=Path(out).resolve()
    if out.is_relative_to(root):
        raise ValueError("inventory output must be outside runtime")
    profile=runtime.verify_profile(root)
    pins=metadata(root/"provisioning.json")
    if pins["commit"]!=profile["commit"]:
        raise ValueError("wrong runtime source revision")
    fmt="$"+"{binary:Package}\t$"+"{Version}\n"
    host=subprocess.check_output(["dpkg-query","-W","-f="+fmt],text=True,timeout=120)
    components=package_components(root,pins,host)
    out.mkdir(mode=0o700,exist_ok=False)
    counts={k:{"files":0,"symlinks":0,"elf":0,"bytes":0,"external_or_unresolved_links":0} for k in ROOTS}
    with (out/"files.jsonl").open("x") as f:
        for r in scan(root):
            f.write(json.dumps(r,sort_keys=True,separators=(",",":"))+"\n")
            c=counts[r["group"]]
            if r["type"]=="file":
                c["files"]+=1
                c["elf"]+=int(r["elf"])
                c["bytes"]+=r["bytes"]
            else:
                c["symlinks"]+=1
                c["external_or_unresolved_links"]+=int(r["external"] is not False or not r["exists"])
    if any(not v["files"] for v in counts.values()):
        raise ValueError("empty runtime inventory root")
    bom={"bomFormat":"CycloneDX","specVersion":"1.5","version":1,
         "metadata":{"properties":[{"name":"estudio:scope","value":"observed local runtime and host inventory; shipping scope unresolved"},
                                   {"name":"estudio:commit","value":pins["commit"]}]},
         "components":components}
    (out/"runtime.cdx.json").write_text(json.dumps(bom,indent=2,sort_keys=True)+"\n")
    (out/"host-packages.tsv").write_text(host)
    summary={"schema":1,"commit":pins["commit"],"roots":ROOTS,"counts":counts,
             "components":len(components),"redistribution_qualified":False,
             "unresolved":["shipping payload undefined","dynamic/plugin loading closure unproven",
                           "host packages over-inclusive","licenses unreviewed","CVEs unassessed","source delivery incomplete"],
             "members":{p.name:{"bytes":p.stat().st_size,"sha256":runtime.sha(p)} for p in sorted(out.iterdir())}}
    (out/"inventory-summary.json").write_text(json.dumps(summary,indent=2,sort_keys=True)+"\n")
    with zipfile.ZipFile(out/"inventory-evidence.zip","x",compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for name in (*summary["members"],"inventory-summary.json"):
            z.write(out/name,name)
    return summary

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    print(json.dumps(produce(a.root,a.output),indent=2))

if __name__=="__main__":
    main()
