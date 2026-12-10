"""Bounded local KiCad electrical review: native ERC/DRC and pin connectivity.

Trusted flat project snapshots only, no arbitrary hierarchy or rule scripts.
A report with violations is diagnostic evidence, never fabrication approval.
"""
from collections import Counter
import json
import os
from pathlib import Path
import re
import subprocess
from .worker import run as supervised_run
import xml.etree.ElementTree as ET
from uuid import uuid4
from .bridge import digest, encode, identity, revision
from .core import ContractError

LIMIT=4*1024*1024
TOKEN=re.compile(r'\s*("(?:\\.|[^"\\])*"|[()]|[^\s()"]+)')
ROLES={"schematic":"schematic","board":"pcb","project":"kicad-project"}


def parse_board(data):
    if not isinstance(data,bytes) or not 0<len(data)<=LIMIT:
        raise ContractError("invalid board size")
    try:
        src=data.decode("utf-8").strip()
        stack=[]
        root=None
        pos=0
        count=0
        while pos<len(src):
            m=TOKEN.match(src,pos)
            if m is None:
                raise ValueError("invalid token")
            pos=m.end()
            t=m.group(1)
            count+=1
            if count>300000:
                raise ValueError("token bound")
            if t=="(":
                if len(stack)>=64:
                    raise ValueError("nesting bound")
                item=[]
                if stack:
                    stack[-1].append(item)
                elif root is None:
                    root=item
                else:
                    raise ValueError("multiple roots")
                stack.append(item)
            elif t==")":
                if not stack:
                    raise ValueError("unmatched close")
                stack.pop()
            else:
                if not stack:
                    raise ValueError("atom outside root")
                stack[-1].append(json.loads(t) if t.startswith('"') else t)
        if stack or not root or root[0]!="kicad_pcb":
            raise ValueError("invalid PCB root")
        return root
    except (ValueError,UnicodeError) as exc:
        raise ContractError("invalid bounded PCB: "+str(exc)) from exc


def children(item,key):
    return [x for x in item[1:] if isinstance(x,list) and x and x[0]==key]


def board_pins(data):
    """Read saved footprint/pad assignments, independently of native parity."""
    root=parse_board(data)
    pins={}
    for fp in children(root,"footprint"):
        refs=[x[2] for x in children(fp,"property") if len(x)>=3 and x[1]=="Reference"]
        refs+= [x[2] for x in children(fp,"fp_text") if len(x)>=3 and x[1]=="reference"]
        if len(set(refs))!=1:
            raise ContractError("missing or ambiguous reference")
        ref=refs[0]
        for pad in children(fp,"pad"):
            if len(pad)<2:
                raise ContractError("invalid pad")
            nets=children(pad,"net")
            if not nets:
                continue
            if len(nets)!=1 or len(nets[0]) not in (2,3):
                raise ContractError("invalid pad net")
            name=nets[0][-1]
            if len(nets[0])==2 and name.isdigit():
                raise ContractError("legacy net missing name")
            if not name:
                continue
            key=(ref,pad[1])
            if key in pins and pins[key]!=name:
                raise ContractError("conflicting pad assignments")
            pins[key]=name
    if not pins:
        raise ContractError("empty board connectivity")
    return pins


def schematic_pins(data):
    if (not isinstance(data,bytes) or not 0<len(data)<=LIMIT
            or b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper()):
        raise ContractError("invalid XML netlist")
    try:
        root=ET.fromstring(data)
        if root.tag!="export":
            raise ValueError("not KiCad export")
        pins={}
        for net in root.findall("./nets/net"):
            name=net.attrib["name"]
            if not name:
                raise ValueError("empty net")
            for node in net.findall("node"):
                key=(node.attrib["ref"],node.attrib["pin"])
                if not all(key) or key in pins:
                    raise ValueError("missing or duplicate pin")
                pins[key]=name
        if not pins:
            raise ValueError("empty netlist")
        return pins
    except (ET.ParseError,KeyError,ValueError) as exc:
        raise ContractError("invalid KiCad XML netlist: "+str(exc)) from exc


def groups(pins):
    bynet={}
    for pin,name in pins.items():
        bynet.setdefault(name,[]).append(pin)
    return sorted(tuple(sorted(p)) for p in bynet.values())


def compare_pins(schematic,board):
    """Exact connected pin sets and net partition, independent of net renaming."""
    a=schematic_pins(schematic)
    b=board_pins(board)
    return {"schematic_pins":len(a),"board_pins":len(b),
            "missing":[list(p) for p in sorted(a.keys()-b.keys())],
            "extra":[list(p) for p in sorted(b.keys()-a.keys())],
            "partition_match":groups(a)==groups(b),
            "match":a.keys()==b.keys() and groups(a)==groups(b)}


def parse_report(data,kind,source,code):
    if not isinstance(data,bytes) or not 0<len(data)<=LIMIT or kind not in ("erc","drc"):
        raise ContractError("invalid native report")
    try:
        obj=json.loads(data)
        if (obj["$schema"]!=f"https://schemas.kicad.org/{kind}.v1.json"
                or obj["source"]!=source or not obj["kicad_version"] or obj["coordinate_units"]!="mm"):
            raise ValueError("wrong report identity")
        if kind=="erc":
            lists=[s["violations"] for s in obj["sheets"]]
            if not lists:
                raise ValueError("missing schematic sheets")
        else:
            lists=[obj[k] for k in ("violations","unconnected_items","schematic_parity")]
        if any(not isinstance(x,list) for x in lists):
            raise ValueError("invalid violation collections")
        counts=Counter()
        types=Counter()
        for items in lists:
            for item in items:
                severity=item["severity"]
                typ=item["type"]
                if severity not in ("error","warning","exclusion") or not isinstance(typ,str) or not typ:
                    raise ValueError("invalid violation")
                counts[severity]+=1
                types[typ]+=1
        if code!=(5 if sum(counts.values()) else 0):
            raise ValueError("native exit code contradicts report")
        return {"counts":dict(counts),"types":dict(types),
                "parity":len(lists[2]) if kind=="drc" else None,
                "blocked":bool(counts)}
    except (KeyError,ValueError,TypeError,AttributeError) as exc:
        raise ContractError("malformed native report: "+str(exc)) from exc


class ElectricalCheck:
    def __init__(self,root,kicad_install):
        self.root=Path(root).resolve(strict=True)
        install=Path(kicad_install).resolve(strict=True)
        self.cli=install/"bin/kicad-cli"
        self.lib=install/"lib"
        if not self.cli.is_file() or not self.root.is_dir():
            raise ContractError("native KiCad install required")

    def stage(self,bridge,inputs,target,expected):
        identity(target)
        revision(expected)
        if set(inputs)!=set(ROLES) or len({v[0] for v in inputs.values()})!=3:
            raise ContractError("exact distinct electrical inputs required")
        deps={}
        snapshots={}
        with bridge.atomic():
            for role,kind in ROLES.items():
                key,rev,sha=inputs[role]
                identity(key)
                revision(rev,1)
                row=bridge.latest(key)
                if (row is None or row["kind"]!=kind or row["rev"]!=rev or row["digest"]!=sha):
                    raise ContractError("wrong input revision or digest")
                data=bridge.read(key,rev)
                if len(data)>LIMIT:
                    raise ContractError("input exceeds fixture scope")
                snapshots[role]=data
                deps[key]=rev
            bridge.dependencies(target,"electrical-report",expected,deps)
        job=self.root/("electrical-"+uuid4().hex)
        job.mkdir(mode=0o700)
        names={"schematic":"review.kicad_sch","board":"review.kicad_pcb","project":"review.kicad_pro"}
        for role,name in names.items():
            (job/name).write_bytes(snapshots[role])
        env=dict(os.environ,LD_LIBRARY_PATH=str(self.lib),LC_ALL="C",
                 XDG_CONFIG_HOME=str(job/"config"),XDG_CACHE_HOME=str(job/"cache"),
                 XDG_DATA_HOME=str(job/"data"))
        def run(args,label,allowed):
            with (job/(label+".log")).open("w") as log:
                p=supervised_run([str(self.cli),*args],cwd=job,env=env,stdin=subprocess.DEVNULL,
                                 stdout=log,stderr=subprocess.STDOUT,timeout=180)
            if p.returncode not in allowed:
                raise ContractError("native KiCad failure: "+label+" "+str(p.returncode))
            return p.returncode
        erc=run(["sch","erc","--format=json","--severity-all","--exit-code-violations",
                 "-o","erc.json",names["schematic"]],"erc",(0,5))
        drc=run(["pcb","drc","--format=json","--severity-all","--schematic-parity","--exit-code-violations",
                 "-o","drc.json",names["board"]],"drc",(0,5))
        run(["sch","export","netlist","--format=kicadxml","-o","netlist.xml",names["schematic"]],"netlist",(0,))
        # The pinned CLI prints this only if schematic parity actually ran.
        log=(job/"drc.log").read_text(errors="replace")
        m=re.search(r"Found (\d+) schematic parity issues",log)
        if not m:
            raise ContractError("native schematic parity did not run")
        raw={name:(job/name).read_bytes() for name in ("erc.json","drc.json","netlist.xml")}
        e=parse_report(raw["erc.json"],"erc",names["schematic"],erc)
        d=parse_report(raw["drc.json"],"drc",names["board"],drc)
        if int(m.group(1))!=d["parity"]:
            raise ContractError("parity report/log mismatch")
        mapping=compare_pins(raw["netlist.xml"],snapshots["board"])
        for role,name in names.items():
            if (job/name).read_bytes()!=snapshots[role]:
                raise ContractError("native tool mutated snapshot")
        result={"schema":1,"scope":"diagnostic only; no manufacturing approval",
                "inputs":{role:{"id":v[0],"revision":v[1],"sha256":v[2]} for role,v in inputs.items()},
                "erc":e,"drc":d,"connectivity":mapping,
                "blocked":e["blocked"] or d["blocked"] or not mapping["match"],
                "native_sha256":{name:digest(data) for name,data in raw.items()}}
        # Include raw reports and netlist bytes in the approved diagnostic record.
        result["native"]={name:data.decode("utf-8") for name,data in raw.items()}
        receipt=bridge.stage(target,"electrical-report","estudio",encode(result).encode(),
                             expected=expected,inputs=deps)
        return receipt,result,job
