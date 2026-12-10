"""E6C bounded native solid export, with an independent rectangular mesh oracle.

Trusted local FreeCAD documents and coordinator. Not a CAD sandbox, general
mesh repair tool, CNC toolpath generator or manufacturing clearance.
"""
from collections import Counter
from dataclasses import dataclass
import io
import json
import math
import os
from pathlib import Path
import re
import struct
from uuid import uuid4
import zipfile
from .bridge import digest, encode, identity, revision
from .core import ContractError
from .native_link import run
from .transfer import TransferRoot, check_type

LIMIT=4*1024*1024
SCOPE="rectangular solid mechanical candidate; NOT approved for manufacture"
MEMBERS={"part.step","part.stl","geometry.json"}


@dataclass(frozen=True)
class BoxReview:
    width: int
    depth: int
    height: int

    def __post_init__(self):
        if any(type(v) is not int or not 1<=v<=200 for v in self.dimensions):
            raise ContractError("bounded integer millimetre dimensions required")

    @property
    def dimensions(self):
        return (self.width,self.depth,self.height)

    @property
    def volume(self):
        return self.width*self.depth*self.height


def triangles(data):
    if not isinstance(data,bytes) or not 0<len(data)<=LIMIT:
        raise ContractError("invalid STL size")
    try:
        count=struct.unpack_from("<I",data,80)[0] if len(data)>=84 else 0
        if 0<count<=50000 and len(data)==84+50*count:
            result=[]
            for i in range(count):
                fields=struct.unpack_from("<12fH",data,84+50*i)
                if not all(math.isfinite(n) for n in fields[:12]):
                    raise ValueError("nonfinite mesh")
                result.append(tuple(tuple(fields[j:j+3]) for j in (3,6,9)))
            return result
        lines=[s.strip() for s in data.decode("ascii").splitlines() if s.strip()]
        if not lines or not lines[0].startswith("solid") or not lines[-1].startswith("endsolid"):
            raise ValueError("invalid STL envelope")
        body=lines[1:-1]
        if not body or len(body)%7 or len(body)//7>50000:
            raise ValueError("invalid facet count")
        result=[]
        for i in range(0,len(body),7):
            f=body[i:i+7]
            normal=f[0].split()
            if (len(normal)!=5 or normal[:2]!=["facet","normal"]
                    or not all(math.isfinite(float(n)) for n in normal[2:])
                    or f[1]!="outer loop" or f[5:]!=["endloop","endfacet"]):
                raise ValueError("invalid facet")
            verts=[]
            for line in f[2:5]:
                parts=line.split()
                if len(parts)!=4 or parts[0]!="vertex":
                    raise ValueError("invalid vertex")
                verts.append(tuple(map(float,parts[1:])))
            result.append(tuple(verts))
        return result
    except (ValueError,UnicodeError,struct.error,OverflowError) as exc:
        raise ContractError("malformed STL: "+str(exc)) from exc


def mesh_oracle(data,review):
    if type(review) is not BoxReview:
        raise ContractError("explicit box review required")
    faces=triangles(data)
    dims=review.dimensions
    edges=Counter()
    oriented=Counter()
    vertices=set()
    volume=0.0
    for face in faces:
        if not all(math.isfinite(v) for p in face for v in p):
            raise ContractError("nonfinite STL vertex")
        # Exact fixture dimensions are integers. Quantization only tolerates
        # native floating-point roundoff, not arbitrary mesh repair.
        a,b,c=(tuple(round(v,6) for v in p) for p in face)
        if len({a,b,c})!=3 or any(not 0<=p[i]<=dims[i] for p in (a,b,c) for i in range(3)):
            raise ContractError("invalid mesh bounds or repeated vertex")
        if not any(a[i]==b[i]==c[i] and a[i] in (0,dims[i]) for i in range(3)):
            raise ContractError("facet off rectangular boundary")
        ab=tuple(b[i]-a[i] for i in range(3))
        ac=tuple(c[i]-a[i] for i in range(3))
        cross=(ab[1]*ac[2]-ab[2]*ac[1],ab[2]*ac[0]-ab[0]*ac[2],ab[0]*ac[1]-ab[1]*ac[0])
        if not any(cross):
            raise ContractError("degenerate facet")
        # Outward face orientation, including faces at origin.
        axis=next(i for i,v in enumerate(cross) if v)
        if (a[axis]==0 and cross[axis]>=0) or (a[axis]==dims[axis] and cross[axis]<=0):
            raise ContractError("incorrect mesh winding")
        vertices.update((a,b,c))
        for u,v in ((a,b),(b,c),(c,a)):
            edges[tuple(sorted((u,v)))]+=1
            oriented[(u,v)]+=1
        volume+=(a[0]*(b[1]*c[2]-b[2]*c[1])+a[1]*(b[2]*c[0]-b[0]*c[2])+a[2]*(b[0]*c[1]-b[1]*c[0]))/6
    if (any(n!=2 for n in edges.values()) or any(n!=1 or oriented[(v,u)]!=1 for (u,v),n in oriented.items())
            or len(vertices)-len(edges)+len(faces)!=2):
        raise ContractError("mesh not closed oriented genus-zero surface")
    bounds=[v for i in range(3) for v in (min(p[i] for p in vertices),max(p[i] for p in vertices))]
    if bounds!=[v for d in dims for v in (0,d)] or not math.isclose(volume,review.volume,abs_tol=1e-5,rel_tol=1e-6):
        raise ContractError("mesh dimension or volume mismatch")
    return {"triangles":len(faces),"vertices":len(vertices),"bounds_mm":bounds,"volume_mm3":volume}


def geometry(raw,review):
    if not isinstance(raw,bytes) or not 0<len(raw)<=16384:
        raise ContractError("invalid geometry evidence size")
    try:
        obj=json.loads(raw)
        if obj["ok"] is not True or obj["source_sha256"] is None:
            raise ValueError("native export failed")
        for key in ("source","step"):
            item=obj[key]
            if item["valid"] is not True or type(item["solids"]) is not int or item["solids"]!=1:
                raise ValueError("invalid native solid")
            bounds=item["bounds_mm"]
            want=[v for d in review.dimensions for v in (0,d)]
            if (len(bounds)!=6 or any(type(v) not in (int,float) or not math.isfinite(v)
                    or abs(v-t)>1e-5 for v,t in zip(bounds,want))
                    or type(item["volume_mm3"]) not in (int,float)
                    or not math.isclose(item["volume_mm3"],review.volume,rel_tol=1e-7,abs_tol=1e-5)):
                raise ValueError("native dimensional oracle mismatch")
        return obj
    except (ValueError,KeyError,TypeError) as exc:
        raise ContractError("invalid native geometry evidence: "+str(exc)) from exc


def metadata(files,source,ref,review):
    if set(files)!=MEMBERS or any(not isinstance(v,bytes) or not 0<len(v)<=LIMIT for v in files.values()):
        raise ContractError("wrong mechanical member inventory")
    check_type("part.step","step",files["part.step"])
    report=geometry(files["geometry.json"],review)
    if (report["source_sha256"]!=digest(source) or report.get("step_sha256")!=digest(files["part.step"])
            or report.get("stl_sha256")!=digest(files["part.stl"])):
        raise ContractError("native report digest mismatch")
    return {"schema":1,"scope":SCOPE,"source":list(ref),"dimensions_mm":list(review.dimensions),
            "mesh":mesh_oracle(files["part.stl"],review),
            "members":{k:{"bytes":len(v),"sha256":digest(v)} for k,v in files.items()}}


def make_bundle(files,source,ref,review):
    meta=metadata(files,source,ref,review)
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w",compression=zipfile.ZIP_STORED) as z:
        for name,data in sorted(dict(files,**{"manifest.json":encode(meta).encode()}).items()):
            info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0))
            info.create_system=3
            info.external_attr=0o100644<<16
            z.writestr(info,data)
    return out.getvalue(),meta


def validate_bundle(raw,source,ref,review):
    if not isinstance(raw,bytes) or not 0<len(raw)<=16*1024*1024:
        raise ContractError("invalid mechanical bundle size")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            entries=z.infolist()
            if len(entries)!=4 or {e.filename for e in entries}!=MEMBERS|{"manifest.json"}:
                raise ContractError("wrong ZIP inventory")
            if any(e.compress_type!=zipfile.ZIP_STORED or e.flag_bits&1 or
                   not 0<e.file_size<=LIMIT or e.compress_size!=e.file_size for e in entries):
                raise ContractError("invalid ZIP member")
            meta=metadata({k:z.read(k) for k in MEMBERS},source,ref,review)
            if z.read("manifest.json")!=encode(meta).encode():
                raise ContractError("manifest mismatch")
            return meta
    except (zipfile.BadZipFile,RuntimeError,OSError,ValueError) as exc:
        raise ContractError("invalid mechanical ZIP: "+str(exc)) from exc


def snapshot(b,ref):
    key,rev,sha=ref
    identity(key)
    revision(rev,1)
    row=b.latest(key)
    if row is None or row["kind"]!="enclosure" or row["rev"]!=rev or row["digest"]!=sha:
        raise ContractError("stale or wrong mechanical source")
    b.dependencies(key,"enclosure",rev,json.loads(row["inputs"]))
    return b.read(key,rev)


class NativeMechanical:
    def __init__(self,root,freecad_source):
        self.root=Path(root).resolve(strict=True)
        self.src=Path(freecad_source).resolve(strict=True)
        self.exe=self.src/"build/release/bin/FreeCAD"
        if not self.root.is_dir() or not self.exe.is_file():
            raise ContractError("trusted native FreeCAD required")

    def workspace(self):
        job=self.root/("mechanical-"+uuid4().hex)
        job.mkdir(mode=0o700)
        return job

    def macro(self,job,text):
        path=job/"native.FCMacro"
        path.write_text(text)
        env=dict(os.environ,XDG_CONFIG_HOME=str(job/"config"),XDG_CACHE_HOME=str(job/"cache"),
                 XDG_DATA_HOME=str(job/"data"),QT_QPA_PLATFORM="xcb",LIBGL_ALWAYS_SOFTWARE="1")
        env.pop("PYTHONOPTIMIZE",None)
        run(["pixi","run","--locked",str(self.exe),str(path)],self.src,env,job/"native.log")

    def fixture(self,review):
        """Create actual FCStd bytes using the native engine, test fixture only."""
        job=self.workspace()
        output=job/"fixture.FCStd"
        self.macro(job,f"""
import FreeCAD as App, FreeCADGui as Gui, Part
from PySide import QtCore
try:
    doc=App.newDocument("EstudioBox")
    obj=doc.addObject("Part::Feature","ManufacturingPart")
    obj.Shape=Part.makeBox(*{review.dimensions!r})
    doc.recompute()
    doc.saveAs({str(output)!r})
    App.closeDocument(doc.Name)
finally:
    QtCore.QTimer.singleShot(0, Gui.getMainWindow().close)
""")
        return output.read_bytes()

    def stage(self,b,ref,target,expected,*,review):
        if type(review) is not BoxReview:
            raise ContractError("explicit bounded mechanical review required")
        identity(target)
        revision(expected)
        with b.atomic():
            source=snapshot(b,ref)
            b.dependencies(target,"mechanical-bundle",expected,{ref[0]:ref[1]})
        job=self.workspace()
        path=job/"source.FCStd"
        with TransferRoot(job) as root:
            root.export(b,ref[0],ref[1],path.name,expected_digest=ref[2])
        step,stl,report=(job/n for n in ("part.step","part.stl","geometry.json"))
        self.macro(job,f"""
import FreeCAD as App, FreeCADGui as Gui, Part, Mesh, MeshPart, json, hashlib, traceback
from PySide import QtCore
def sha(path):
    with open(path,"rb") as f:
        return hashlib.sha256(f.read()).hexdigest()
def measure(shape):
    box=shape.BoundBox
    return {{"valid":bool(not shape.isNull() and shape.isValid()),"solids":len(shape.Solids),
             "bounds_mm":[box.XMin,box.XMax,box.YMin,box.YMax,box.ZMin,box.ZMax],
             "volume_mm3":shape.Volume}}
try:
    doc=App.openDocument({str(path)!r})
    obj=doc.getObject("ManufacturingPart")
    assert obj is not None and len(doc.Objects)==1
    original=measure(obj.Shape)
    Part.export([obj],{str(step)!r})
    mesh=MeshPart.meshFromShape(Shape=obj.Shape,LinearDeflection=0.05,AngularDeflection=0.1,Relative=False)
    mesh.write({str(stl)!r})
    imported=Part.Shape()
    imported.read({str(step)!r})
    result={{"ok":True,"source":original,"step":measure(imported),
            "source_sha256":sha({str(path)!r}),"step_sha256":sha({str(step)!r}),"stl_sha256":sha({str(stl)!r})}}
    App.closeDocument(doc.Name)
except Exception:
    result={{"ok":False,"error":traceback.format_exc()}}
finally:
    with open({str(report)!r},"w") as f:
        json.dump(result,f)
    QtCore.QTimer.singleShot(0, Gui.getMainWindow().close)
""")
        files={}
        with TransferRoot(job) as root:
            for name in MEMBERS:
                with root.parent(name) as (fd,leaf):
                    files[name]=root.read_at(fd,leaf)
        if path.read_bytes()!=source:
            raise ContractError("native export changed FCStd")
        raw,meta=make_bundle(files,source,ref,review)
        return b.stage(target,"mechanical-bundle","estudio",raw,expected=expected,
                       inputs={ref[0]:ref[1]}),meta,job


def export_candidate(b,root,name,target,rev,sha,ref,review):
    identity(target)
    revision(rev,1)
    with b.atomic():
        source=snapshot(b,ref)
        row=b.latest(target)
        deps={ref[0]:ref[1]}
        if (row is None or row["kind"]!="mechanical-bundle" or row["rev"]!=rev
                or row["digest"]!=sha or json.loads(row["inputs"])!=deps):
            raise ContractError("not an approved current mechanical candidate")
        b.dependencies(target,"mechanical-bundle",rev,deps)
        validate_bundle(b.read(target,rev),source,ref,review)
        with TransferRoot(root) as transfer:
            return transfer.export(b,target,rev,name,expected_digest=sha)
