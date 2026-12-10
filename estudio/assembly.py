"""E6B: native BOM and position CSV candidate for a bounded flat KiCad project."""
import csv
import io
import json
from decimal import Decimal, InvalidOperation
import os
from pathlib import Path
import subprocess
from .worker import run as supervised_run
import xml.etree.ElementTree as ET
from uuid import uuid4
import zipfile
from .bridge import digest, encode, identity, revision
from .core import ContractError
from .electrical import parse_board, children, compare_pins
from .transfer import TransferRoot

LIMIT=2*1024*1024
ROLES={"schematic":"schematic","board":"pcb","project":"kicad-project"}
NAMES={"schematic":"review.kicad_sch","board":"review.kicad_pcb","project":"review.kicad_pro"}
MEMBERS={"bom.csv","placement.csv","netlist.xml"}
SCOPE="bounded assembly candidate; NOT approved for manufacture"


def records(raw,header):
    if not isinstance(raw,bytes) or not 0<len(raw)<=LIMIT:
        raise ContractError("invalid CSV size")
    try:
        rows=list(csv.reader(io.StringIO(raw.decode("utf-8-sig"),newline=""),strict=True))
        if not rows or rows[0]!=header or len(rows)>10001:
            raise ValueError("unexpected CSV header or row count")
        if any(len(row)!=len(header) for row in rows[1:]):
            raise ValueError("invalid CSV row")
        return rows[1:]
    except (ValueError,UnicodeError,csv.Error) as exc:
        raise ContractError("invalid CSV: "+str(exc)) from exc


def number(value):
    n=Decimal(value)
    if not n.is_finite() or abs(n)>10000:
        raise ValueError("numeric bound")
    return n


def footprint_inventory(board):
    out={}
    try:
        for fp in children(parse_board(board),"footprint"):
            def field(label):
                vals=[x[2] for x in children(fp,"property") if len(x)>=3 and x[1]==label]
                vals += [x[2] for x in children(fp,"fp_text") if len(x)>=3 and x[1]==label.lower()]
                if len(set(vals))!=1 or not vals[0]:
                    raise ValueError("ambiguous footprint field")
                return vals[0]
            ref,val=field("Reference"),field("Value")
            at,layer=children(fp,"at"),children(fp,"layer")
            if (ref in out or len(at)!=1 or len(at[0]) not in (3,4)
                    or len(layer)!=1 or layer[0][1] not in ("F.Cu","B.Cu")
                    or ":" not in fp[1]):
                raise ValueError("unsupported footprint")
            attrs={v for a in children(fp,"attr") for v in a[1:]}
            if attrs-{"smd","exclude_from_pos_files","dnp","exclude_from_bom"}:
                raise ValueError("unsupported assembly attribute")
            x,y=map(number,at[0][1:3])
            rot=number(at[0][3]) if len(at[0])==4 else Decimal(0)
            out[ref]={"value":val,"footprint":fp[1],"x":x,"y":-y,"rot":rot,
                      "side":"top" if layer[0][1]=="F.Cu" else "bottom",
                      "place":"smd" in attrs and not attrs&{"exclude_from_pos_files","dnp","exclude_from_bom"},
                      "bom":not attrs&{"dnp","exclude_from_bom"}}
        if not out:
            raise ValueError("empty assembly")
    except (ValueError,IndexError,InvalidOperation) as exc:
        raise ContractError("invalid bounded footprint inventory: "+str(exc)) from exc
    return out


def xml_inventory(raw):
    if (not isinstance(raw,bytes) or not 0<len(raw)<=LIMIT
            or b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper()):
        raise ContractError("invalid native netlist size or declaration")
    try:
        root=ET.fromstring(raw)
        if root.tag!="export":
            raise ValueError("not KiCad XML")
        out={}
        for comp in root.findall("./components/comp"):
            ref=comp.attrib["ref"]
            val,fp=comp.findtext("value"),comp.findtext("footprint")
            if ref in out or not ref or not val or not fp:
                raise ValueError("duplicate or incomplete component")
            # This bounded profile rejects nondefault schematic population policies.
            if any(p.attrib.get("name","").lower() in ("dnp","exclude_from_bom")
                   for p in comp.findall("property")):
                raise ValueError("nondefault schematic population policy")
            out[ref]=(val,fp)
        if not out:
            raise ValueError("empty schematic inventory")
        return out
    except (ValueError,KeyError,ET.ParseError) as exc:
        raise ContractError("invalid schematic inventory: "+str(exc)) from exc


def validate_outputs(files,board):
    if set(files)!=MEMBERS:
        raise ContractError("wrong assembly inventory")
    pcb=footprint_inventory(board)
    sch=xml_inventory(files["netlist.xml"])
    if (sch!={ref:(v["value"],v["footprint"]) for ref,v in pcb.items()}
            or not compare_pins(files["netlist.xml"],board)["match"]):
        raise ContractError("schematic/PCB component or connectivity mismatch")
    bom={}
    for ref,val,fp,qty in records(files["bom.csv"],["Refs","Value","Footprint","Qty"]):
        if ref in bom or qty!="1":
            raise ContractError("expected one unique component per BOM row")
        bom[ref]=(val,fp)
    if bom!={ref:(v["value"],v["footprint"]) for ref,v in pcb.items() if v["bom"]}:
        raise ContractError("native BOM differs from source inventory")
    placed=set()
    for ref,val,fp,x,y,rot,side in records(files["placement.csv"],
                                          ["Ref","Val","Package","PosX","PosY","Rot","Side"]):
        v=pcb.get(ref)
        if ref in placed or v is None or not v["place"]:
            raise ContractError("unexpected or duplicate placement reference")
        try:
            delta=(number(rot)-v["rot"])%Decimal(360)
            if ((val,fp,side)!=(v["value"],v["footprint"].split(":",1)[1],v["side"])
                    or abs(number(x)-v["x"])>Decimal("0.000001")
                    or abs(number(y)-v["y"])>Decimal("0.000001")
                    or min(abs(delta),abs(abs(delta)-360))>Decimal("0.000001")):
                raise ValueError("placement geometry or identity differs")
        except (ValueError,InvalidOperation) as exc:
            raise ContractError("invalid native placement: "+str(exc)) from exc
        placed.add(ref)
    if not placed or placed!={ref for ref,v in pcb.items() if v["place"]}:
        raise ContractError("incomplete placement inventory")
    return {"bom_components":len(bom),"placed_components":len(placed),
            "not_placed":sorted(set(bom)-placed),"position_units":"mm",
            "origin":"absolute; Y inverted; bottom X not mirrored","rotation_units":"degrees"}


def metadata(files,snap,inputs):
    return {"schema":1,"scope":SCOPE,"inputs":{k:list(v) for k,v in inputs.items()},
            "sources":{k:digest(v) for k,v in snap.items()},
            "validation":validate_outputs(files,snap["board"]),
            "members":{k:{"sha256":digest(v),"bytes":len(v)} for k,v in files.items()}}


def make_bundle(files,snap,inputs):
    meta=metadata(files,snap,inputs)
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w",compression=zipfile.ZIP_STORED) as z:
        for name,data in sorted(dict(files,**{"manifest.json":encode(meta).encode()}).items()):
            info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0))
            info.create_system=3
            info.external_attr=0o100644<<16
            z.writestr(info,data)
    return out.getvalue(),meta


def validate_bundle(raw,snap,inputs):
    if not isinstance(raw,bytes) or not 0<len(raw)<=8*1024*1024:
        raise ContractError("invalid assembly bundle size")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            entries=z.infolist()
            if len(entries)!=4 or {e.filename for e in entries}!=MEMBERS|{"manifest.json"}:
                raise ContractError("unexpected assembly member")
            if any(e.compress_type!=zipfile.ZIP_STORED or e.flag_bits&1 or
                   not 0<e.file_size<=LIMIT or e.compress_size!=e.file_size for e in entries):
                raise ContractError("invalid assembly member bounds")
            meta=metadata({k:z.read(k) for k in MEMBERS},snap,inputs)
            if z.read("manifest.json")!=encode(meta).encode():
                raise ContractError("assembly manifest mismatch")
            return meta
    except (zipfile.BadZipFile,RuntimeError,OSError,ValueError) as exc:
        raise ContractError("invalid assembly ZIP: "+str(exc)) from exc


def snapshot(b,inputs):
    if set(inputs)!=set(ROLES) or len({v[0] for v in inputs.values()})!=3:
        raise ContractError("exact distinct assembly inputs required")
    snap={}
    for role,kind in ROLES.items():
        key,rev,sha=inputs[role]
        identity(key)
        revision(rev,1)
        row=b.latest(key)
        if row is None or row["kind"]!=kind or row["rev"]!=rev or row["digest"]!=sha:
            raise ContractError("stale assembly input")
        b.dependencies(key,kind,rev,json.loads(row["inputs"]))
        snap[role]=b.read(key,rev)
        if len(snap[role])>LIMIT:
            raise ContractError("assembly input size")
    return snap


class NativeAssembly:
    def __init__(self,root,install):
        self.root=Path(root).resolve(strict=True)
        self.install=Path(install).resolve(strict=True)
        self.cli=self.install/"bin/kicad-cli"
        if not self.root.is_dir() or not self.cli.is_file():
            raise ContractError("native KiCad required")

    def stage(self,b,inputs,target,expected):
        identity(target)
        revision(expected)
        with b.atomic():
            snap=snapshot(b,inputs)
            deps={v[0]:v[1] for v in inputs.values()}
            b.dependencies(target,"assembly-bundle",expected,deps)
        job=self.root/("assembly-"+uuid4().hex)
        job.mkdir(mode=0o700)
        for role,name in NAMES.items():
            (job/name).write_bytes(snap[role])
        env=dict(os.environ,LC_ALL="C",LD_LIBRARY_PATH=str(self.install/"lib"),
                 XDG_CONFIG_HOME=str(job/"config"),XDG_CACHE_HOME=str(job/"cache"))
        def run(args,name):
            with (job/(name+".log")).open("w") as log:
                supervised_run([str(self.cli),*args],cwd=job,env=env,stdin=subprocess.DEVNULL,
                               stdout=log,stderr=subprocess.STDOUT,check=True,timeout=180)
        run(["sch","export","bom","--fields","Reference,Value,Footprint,QUANTITY",
             "--labels","Refs,Value,Footprint,Qty","--exclude-dnp","-o","bom.csv",NAMES["schematic"]],"bom")
        run(["pcb","export","pos","--format","csv","--units","mm","--side","both",
             "--smd-only","--exclude-dnp","-o","placement.csv",NAMES["board"]],"placement")
        run(["sch","export","netlist","--format=kicadxml","-o","netlist.xml",NAMES["schematic"]],"netlist")
        for role,name in NAMES.items():
            if (job/name).read_bytes()!=snap[role]:
                raise ContractError("native exporter mutated source")
        files={}
        with TransferRoot(job) as root:
            for name in MEMBERS:
                with root.parent(name) as (fd,leaf):
                    files[name]=root.read_at(fd,leaf)
        raw,meta=make_bundle(files,snap,inputs)
        return b.stage(target,"assembly-bundle","estudio",raw,expected=expected,inputs=deps),meta,job


def export_candidate(b,root,name,target,rev,sha,inputs):
    identity(target)
    revision(rev,1)
    with b.atomic():
        snap=snapshot(b,inputs)
        deps={v[0]:v[1] for v in inputs.values()}
        row=b.latest(target)
        if (row is None or row["kind"]!="assembly-bundle" or row["rev"]!=rev
                or row["digest"]!=sha or json.loads(row["inputs"])!=deps):
            raise ContractError("not an approved current assembly candidate")
        b.dependencies(target,"assembly-bundle",rev,deps)
        validate_bundle(b.read(target,rev),snap,inputs)
        with TransferRoot(root) as files:
            return files.export(b,target,rev,name,expected_digest=sha)
