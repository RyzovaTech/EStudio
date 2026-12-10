"""E6A: bounded two-layer PCB artwork and round-via drill export.

Trusted local KiCad and project. Output is a diagnostic fabrication candidate,
not design clearance, manufacturing approval or a complete Gerber interpreter.
"""
from collections import Counter
from decimal import Decimal, InvalidOperation
import io
import json
import os
from pathlib import Path
import re
import subprocess
from .worker import run as supervised_run
from uuid import uuid4
import zipfile

from .bridge import digest, encode, identity, revision
from .core import ContractError
from .electrical import parse_board, children
from .transfer import TransferRoot

LAYERS={"F.Cu":"Copper,L1,Top","B.Cu":"Copper,L2,Bot",
        "F.Mask":"Soldermask,Top","B.Mask":"Soldermask,Bot",
        "F.SilkS":"Legend,Top","B.SilkS":"Legend,Bot","Edge.Cuts":"Profile"}
LIMIT=2*1024*1024
MEMBERS={name+".gbr" for name in LAYERS}|{"holes.drl"}
MAX_ZIP=20*1024*1024
SCOPE="two-layer round-via fabrication candidate; NOT approved for manufacture"


def ascii_text(data):
    if not isinstance(data,bytes) or not 0<len(data)<=LIMIT:
        raise ContractError("invalid native output size")
    try:
        return data.decode("ascii")
    except UnicodeError as exc:
        raise ContractError("non-ASCII native output") from exc


def gerber(data,layer):
    text=ascii_text(data)
    if layer not in LAYERS:
        raise ContractError("unsupported Gerber layer")
    fields=re.findall(r"%TF\.FileFunction,([^*%]+)\*%",text)
    expected=LAYERS[layer]
    if (len(fields)!=1 or not (fields[0]==expected or fields[0].startswith(expected+","))
            or "%MOMM*%" not in text or not re.search(r"%FSLAX[0-9]{2}Y[0-9]{2}\*%",text)
            or not text.rstrip().endswith("M02*") or text.count("M02*")!=1):
        raise ContractError("wrong Gerber identity, units or termination: "+layer)
    # For mandatory conductive and outline artwork, reject header-only output.
    marks=len(re.findall(r"(?:X-?\d+Y-?\d+|X-?\d+|Y-?\d+)D0[13]\*",text))
    if layer in ("F.Cu","B.Cu","Edge.Cuts") and marks==0:
        raise ContractError("empty required artwork: "+layer)
    return {"file_function":fields[0],"draw_or_flash_records":marks}


def decimal(value):
    n=Decimal(value)
    if not n.is_finite() or abs(n)>10000:
        raise ValueError("coordinate out of range")
    return n


def drill(data):
    """Strict metric decimal Excellon subset: circular round holes only."""
    text=ascii_text(data)
    lines=[line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith(";")]
    if not lines or lines[0]!="M48" or lines[-1]!="M30" or lines.count("M30")!=1:
        raise ContractError("invalid Excellon envelope")
    tools={}
    selected=None
    holes=[]
    header=True
    metric=False
    absolute=False
    try:
        for line in lines[1:-1]:
            if header:
                if line=="METRIC":
                    metric=True
                elif line=="FMAT,2":
                    pass
                elif line=="%":
                    header=False
                else:
                    m=re.fullmatch(r"T(\d+)C(\d+(?:\.\d+)?)",line)
                    if not m or m[1] in tools:
                        raise ValueError("unsupported drill tool")
                    size=decimal(m[2])
                    if not 0<size<=10:
                        raise ValueError("invalid drill diameter")
                    tools[m[1]]=size
            elif line=="G90":
                absolute=True
            elif line=="G05":
                pass
            elif re.fullmatch(r"T\d+",line):
                selected=line[1:]
                if selected not in tools:
                    raise ValueError("unknown drill tool")
            else:
                m=re.fullmatch(r"X([+-]?\d+(?:\.\d+)?)Y([+-]?\d+(?:\.\d+)?)",line)
                if not m or selected is None or not absolute:
                    raise ValueError("unsupported drill coordinate")
                holes.append((decimal(m[1]),decimal(m[2]),tools[selected]))
        if header or not metric or not absolute or not holes:
            raise ValueError("missing metric absolute round holes")
    except (ValueError,InvalidOperation) as exc:
        raise ContractError("invalid Excellon: "+str(exc)) from exc
    return Counter(holes)


def expected_holes(board):
    """Independent saved-board oracle for round through vias; reject pad drills."""
    root=parse_board(board)
    stack=children(root,"layers")
    if len(stack)!=1 or {item[1] for item in stack[0][1:] if len(item)>=3 and item[2]=="signal"}!={"F.Cu","B.Cu"}:
        raise ContractError("only two-layer signal PCB supported")
    for fp in children(root,"footprint"):
        for pad in children(fp,"pad"):
            if children(pad,"drill") or (len(pad)>2 and pad[2] in ("thru_hole","np_thru_hole")):
                raise ContractError("pad drills outside E6A round-via scope")
    holes=[]
    try:
        for via in children(root,"via"):
            at=children(via,"at")
            d=children(via,"drill")
            layers=children(via,"layers")
            if len(at)!=1 or len(at[0])!=3 or len(d)!=1 or len(d[0])!=2 or layers!=[["layers","F.Cu","B.Cu"]]:
                raise ValueError("unsupported via")
            x,y=map(decimal,at[0][1:])
            diameter=decimal(d[0][1])
            if not 0<diameter<=10:
                raise ValueError("via diameter")
            holes.append((x,-y,diameter))
        if not holes:
            raise ValueError("no round vias")
    except (ValueError,InvalidOperation,IndexError) as exc:
        raise ContractError("invalid source via geometry: "+str(exc)) from exc
    return Counter(holes)


def metadata(files,board,project,inputs):
    if set(files)!=MEMBERS:
        raise ContractError("wrong fabrication member inventory")
    artwork={layer:gerber(files[layer+".gbr"],layer) for layer in LAYERS}
    actual=drill(files["holes.drl"])
    if actual!=expected_holes(board):
        raise ContractError("native drill locations or diameters differ from saved PCB")
    return {"schema":1,"scope":SCOPE,"inputs":inputs,"layers":artwork,
            "drill_hits":sum(actual.values()),
            "source_sha256":digest(board),"project_sha256":digest(project),
            "members":{name:{"bytes":len(data),"sha256":digest(data)} for name,data in files.items()}}


def make_bundle(files,board,project,inputs):
    meta=metadata(files,board,project,inputs)
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w",compression=zipfile.ZIP_STORED) as z:
        for name,data in sorted(dict(files,**{"manifest.json":encode(meta).encode()}).items()):
            info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0))
            info.create_system=3
            info.external_attr=0o100644<<16
            z.writestr(info,data)
    return out.getvalue(),meta


def validate_bundle(data,board,project,inputs):
    if not isinstance(data,bytes) or not 0<len(data)<=MAX_ZIP:
        raise ContractError("fabrication package size")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            entries=z.infolist()
            names=MEMBERS|{"manifest.json"}
            if len(entries)!=len(names) or {e.filename for e in entries}!=names:
                raise ContractError("unexpected or duplicate package member")
            for e in entries:
                if (e.compress_type!=zipfile.ZIP_STORED or e.flag_bits&1 or
                        not 0<e.file_size<=LIMIT or e.compress_size!=e.file_size):
                    raise ContractError("unsupported ZIP member")
            files={name:z.read(name) for name in MEMBERS}
            meta=metadata(files,board,project,inputs)
            if z.read("manifest.json")!=encode(meta).encode():
                raise ContractError("manifest differs from native members")
            return meta
    except (zipfile.BadZipFile,RuntimeError,OSError,ValueError) as exc:
        raise ContractError("invalid fabrication bundle: "+str(exc)) from exc


def snapshot(bridge,inputs):
    if not isinstance(inputs,dict) or set(inputs)!={"board","project"}:
        raise ContractError("exact board and project required")
    result={}
    for role,kind in (("board","pcb"),("project","kicad-project")):
        key,rev,sha=inputs[role]
        identity(key)
        revision(rev,1)
        row=bridge.latest(key)
        if row is None or row["kind"]!=kind or row["rev"]!=rev or row["digest"]!=sha:
            raise ContractError("stale or wrong fabrication input")
        bridge.dependencies(key,kind,rev,json.loads(row["inputs"]))
        result[role]=bridge.read(key,rev)
    if inputs["board"][0]==inputs["project"][0]:
        raise ContractError("distinct input identities required")
    return result


class NativeFabrication:
    def __init__(self,root,install):
        self.root=Path(root).resolve(strict=True)
        self.install=Path(install).resolve(strict=True)
        self.cli=self.install/"bin/kicad-cli"
        if not self.root.is_dir() or not self.cli.is_file():
            raise ContractError("trusted native KiCad install required")

    def stage(self,bridge,inputs,target,expected):
        identity(target)
        revision(expected)
        with bridge.atomic():
            src=snapshot(bridge,inputs)
            deps={v[0]:v[1] for v in inputs.values()}
            bridge.dependencies(target,"fabrication-bundle",expected,deps)
        expected_holes(src["board"])
        job=self.root/("fab-"+uuid4().hex)
        job.mkdir(mode=0o700)
        board=job/"review.kicad_pcb"
        project=job/"review.kicad_pro"
        board.write_bytes(src["board"])
        project.write_bytes(src["project"])
        env=dict(os.environ,LC_ALL="C",LD_LIBRARY_PATH=str(self.install/"lib"),
                 XDG_CONFIG_HOME=str(job/"config"),XDG_CACHE_HOME=str(job/"cache"))
        def run(args,label):
            with (job/(label+".log")).open("w") as log:
                supervised_run([str(self.cli),*args],cwd=job,env=env,stdin=subprocess.DEVNULL,
                               stdout=log,stderr=subprocess.STDOUT,check=True,timeout=180)
        files={}
        # Use plural CLI's known directory interface, one explicitly selected layer per call.
        for layer in LAYERS:
            dest=job/("plot-"+layer)
            dest.mkdir()
            run(["pcb","export","gerbers","--layers",layer,"-o",str(dest)+"/",str(board)],layer)
            outputs=[p for p in dest.iterdir() if p.is_file() and not p.name.endswith(".gbrjob")]
            if len(outputs)!=1 or outputs[0].stat().st_size>LIMIT:
                raise ContractError("ambiguous or oversized artwork")
            files[layer+".gbr"]=outputs[0].read_bytes()
        dest=job/"drill"
        dest.mkdir()
        run(["pcb","export","drill","--format","excellon","--drill-origin","absolute",
             "--excellon-units","mm","--excellon-zeros-format","decimal",
             "-o",str(dest)+"/",str(board)],"drill")
        outputs=list(dest.glob("*.drl"))
        if len(outputs)!=1 or outputs[0].stat().st_size>LIMIT:
            raise ContractError("expected one bounded combined drill output")
        files["holes.drl"]=outputs[0].read_bytes()
        if board.read_bytes()!=src["board"] or project.read_bytes()!=src["project"]:
            raise ContractError("native exporter mutated input")
        # Normalize tuples to JSON lists so revalidation uses exactly the same metadata.
        refs={role:list(v) for role,v in inputs.items()}
        data,meta=make_bundle(files,src["board"],src["project"],refs)
        r=bridge.stage(target,"fabrication-bundle","estudio",data,expected=expected,inputs=deps)
        return r,meta,job


def export_candidate(bridge,root,name,target,rev,sha,inputs):
    identity(target)
    revision(rev,1)
    with bridge.atomic():
        src=snapshot(bridge,inputs)
        deps={v[0]:v[1] for v in inputs.values()}
        row=bridge.latest(target)
        if (row is None or row["kind"]!="fabrication-bundle" or row["rev"]!=rev
                or row["digest"]!=sha or json.loads(row["inputs"])!=deps):
            raise ContractError("not an approved current fabrication candidate")
        bridge.dependencies(target,"fabrication-bundle",rev,deps)
        validate_bundle(bridge.read(target,rev),src["board"],src["project"],
                        {role:list(v) for role,v in inputs.items()})
        with TransferRoot(root) as files:
            return files.export(bridge,target,rev,name,expected_digest=sha)
