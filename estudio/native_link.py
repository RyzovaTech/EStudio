"""Local board-only native Live Link adapter. Trusted project root, Linux X11.

Staging and publication are separate. Callers must obtain approval for each
exact receipt. This is not a sandbox, interactive editor or release gate.
"""
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import subprocess
from .worker import run as supervised_run
from uuid import uuid4

from .bridge import digest, identity, revision
from .transfer import TransferRoot
from .core import ContractError


@dataclass(frozen=True)
class GeometryReview:
    bounds: tuple
    thickness: float
    clearance: float

    def __post_init__(self):
        def number(x):
            return type(x) in (int,float) and math.isfinite(x) and abs(x)<=10000
        if (not isinstance(self.bounds,tuple) or len(self.bounds)!=4
                or not all(number(x) for x in self.bounds)
                or not self.bounds[0]<self.bounds[1] or not self.bounds[2]<self.bounds[3]
                or not number(self.thickness) or not 0.2<=self.thickness<=20
                or not number(self.clearance) or not 0<self.clearance<=100):
            raise ContractError("invalid geometry review")


def link_status(bridge, board, step, model):
    """Read a consistent snapshot; distinguish missing, stale, wrong lineage."""
    for key in (board,step,model):
        identity(key)
    if len({board,step,model})!=3:
        raise ContractError("distinct artifact identities required")
    with bridge.atomic():
        rows=[bridge.latest(key) for key in (board,step,model)]
        versions={key:row["rev"] if row else None for key,row in zip((board,step,model),rows)}
        if any(row is None for row in rows):
            return {"state":"missing","revisions":versions}
        b,s,m=rows
        if [r["kind"] for r in rows]!=["pcb","step","enclosure"]:
            return {"state":"wrong-lineage","revisions":versions}
        si,mi=json.loads(s["inputs"]),json.loads(m["inputs"])
        if set(si)!={board} or set(mi)!={step}:
            return {"state":"wrong-lineage","revisions":versions}
        if si[board]!=b["rev"] or mi[step]!=s["rev"]:
            return {"state":"stale","revisions":versions}
        # Check upstream transitive freshness and byte integrity, too.
        try:
            bridge.dependencies(model,"enclosure",m["rev"],mi)
        except ContractError:
            return {"state":"stale","revisions":versions}
        for row in rows:
            bridge.read(row["artifact"],row["rev"])
        return {"state":"current","revisions":versions}


def run(argv, cwd, env, log, timeout=240):
    with log.open("w") as out:
        result=supervised_run(argv,cwd=cwd,env=env,stdout=out,stderr=subprocess.STDOUT,timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"native engine exit {result.returncode}: {log.read_text(errors='replace')[-5000:]}")


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def native_model(root, step, output, review, freecad, freecad_src, env, revision):
    """Generate the FCStd using the actual Part/OCC engine, then reopen it."""
    report=root/f"geometry-{revision}.json"
    macro=root/f"import-{revision}.FCMacro"
    source_sha=digest(step.read_bytes())
    # Run in the actual compiled FreeCAD GUI process, not a substitute Python CAD library.
    macro.write_text(f'''
import FreeCAD as App, FreeCADGui as Gui, Part, json, traceback
from PySide import QtCore
try:
    shape=Part.Shape()
    shape.read({str(step)!r})
    assert not shape.isNull() and shape.isValid() and len(shape.Solids)>0
    b=shape.BoundBox
    bounds=[b.XMin,b.XMax,b.YMin,b.YMax,b.ZMin,b.ZMax]
    target={list(review.bounds)!r}
    assert all(abs(a-c)<0.06 for a,c in zip(bounds[:4],target)), bounds
    assert abs(b.ZLength-{review.thickness!r})<0.2, bounds
    assert shape.Volume>0
    doc=App.newDocument("EstudioReference")
    pcb=doc.addObject("Part::Feature","PCBReference")
    pcb.Shape=shape
    pcb.addProperty("App::PropertyString","SourceSHA256","Estudio")
    pcb.SourceSHA256={source_sha!r}
    pcb.addProperty("App::PropertyInteger","SourceRevision","Estudio")
    pcb.SourceRevision={revision}
    clearance=doc.addObject("Part::Feature","ClearanceEnvelope")
    c={review.clearance!r}
    clearance.Shape=Part.makeBox(b.XLength+2*c,b.YLength+2*c,b.ZLength+2*c,App.Vector(b.XMin-c,b.YMin-c,b.ZMin-c))
    assert clearance.Shape.isValid()
    assert abs(clearance.Shape.common(shape).Volume-shape.Volume)<0.001
    clearance.ViewObject.Visibility=False
    doc.recompute()
    doc.saveAs({str(output)!r})
    assert Gui.activeDocument().save()
    App.closeDocument(doc.Name)
    reopened=App.openDocument({str(output)!r})
    ref=reopened.getObject("PCBReference")
    assert ref.SourceRevision=={revision} and ref.SourceSHA256=={source_sha!r}
    assert ref.Shape.isValid() and len(ref.Shape.Solids)>0
    rb=ref.Shape.BoundBox
    assert all(abs(a-c)<0.0001 for a,c in zip(bounds,[rb.XMin,rb.XMax,rb.YMin,rb.YMax,rb.ZMin,rb.ZMax]))
    assert reopened.getObject("ClearanceEnvelope").Shape.isValid()
    with open({str(report)!r},"w") as f:
        json.dump({{"ok":True,"bounds_mm":bounds,"volume_mm3":shape.Volume,"solids":len(shape.Solids),"revision":{revision},"reopened":True,"clearance_mm":{review.clearance!r}}},f)
except Exception:
    with open({str(report)!r},"w") as f:
        json.dump({{"ok":False,"error":traceback.format_exc()}},f)
finally:
    QtCore.QTimer.singleShot(0, Gui.getMainWindow().close)
''')
    run(["pixi","run","--locked",str(freecad),str(macro)],freecad_src,env,root/f"freecad-{revision}.log")
    require(report.is_file(),"FreeCAD emitted no native receipt")
    proof=json.loads(report.read_text())
    require(proof.get("ok") is True and proof.get("revision")==revision and proof.get("reopened") is True,str(proof))
    require(output.is_file(),"missing native FCStd")
    require(digest(step.read_bytes())==source_sha,"native importer changed STEP snapshot")
    return proof


class NativeLink:
    def __init__(self,root,kicad_install,freecad_source):
        self.root=Path(root).resolve(strict=True)
        ki=Path(kicad_install).resolve(strict=True)
        self.fc=Path(freecad_source).resolve(strict=True)
        self.cli=ki/"bin/kicad-cli"
        self.lib=ki/"lib"
        self.freecad=self.fc/"build/release/bin/FreeCAD"
        require(self.root.is_dir() and self.cli.is_file() and self.freecad.is_file(),
                "qualified native executables and trusted root required")

    def workspace(self):
        path=self.root/("link-"+uuid4().hex)
        path.mkdir(mode=0o700)
        env=os.environ.copy()
        env.pop("PYTHONOPTIMIZE",None)
        env.update({"XDG_CONFIG_HOME":str(path/"config"),"XDG_CACHE_HOME":str(path/"cache"),
                    "XDG_DATA_HOME":str(path/"data"),"QT_QPA_PLATFORM":"xcb",
                    "LIBGL_ALWAYS_SOFTWARE":"1","GDK_BACKEND":"x11"})
        return path,env

    @staticmethod
    def preflight(bridge, source, source_rev, source_digest, source_kind, target, target_kind, expected):
        identity(source)
        identity(target)
        revision(source_rev,1)
        revision(expected)
        with bridge.atomic():
            row=bridge.latest(source)
            if (row is None or row["rev"]!=source_rev or row["digest"]!=source_digest
                    or row["kind"]!=source_kind):
                raise ContractError("source revision/digest mismatch")
            bridge.read(source,source_rev)
            bridge.dependencies(target,target_kind,expected,{source:source_rev})

    def stage_step(self,bridge,board,board_rev,board_sha,step,expected,*,origin):
        if (not isinstance(origin,tuple) or len(origin)!=2
                or not all(type(v) in (int,float) and math.isfinite(v) and abs(v)<=10000 for v in origin)):
            raise ContractError("invalid millimetre origin")
        self.preflight(bridge,board,board_rev,board_sha,"pcb",step,"step",expected)
        path,env=self.workspace()
        with TransferRoot(path) as transfer:
            transfer.export(bridge,board,board_rev,"snapshot.kicad_pcb",expected_digest=board_sha)
            src=path/"snapshot.kicad_pcb"
            out=path/"native.step"
            run([str(self.cli),"pcb","export","step","--board-only","--user-origin",
                 f"{origin[0]:.6f}x{origin[1]:.6f}mm","-o",str(out),str(src)],
                path,dict(env,LD_LIBRARY_PATH=str(self.lib)),path/"kicad.log")
            require(digest(src.read_bytes())==board_sha,"native exporter changed source snapshot")
            # Recheck target and dependencies in Bridge.stage after native execution.
            receipt=transfer.stage_file(bridge,out.name,step,"step","kicad",
                                        expected=expected,inputs={board:board_rev})
        return receipt,path

    def stage_model(self,bridge,step,step_rev,step_sha,model,expected,*,review):
        if not isinstance(review,GeometryReview):
            raise ContractError("explicit geometry review required")
        self.preflight(bridge,step,step_rev,step_sha,"step",model,"enclosure",expected)
        path,env=self.workspace()
        with TransferRoot(path) as transfer:
            transfer.export(bridge,step,step_rev,"imported.step",expected_digest=step_sha)
            src=path/"imported.step"
            out=path/"model.FCStd"
            evidence=native_model(path,src,out,review,self.freecad,self.fc,env,step_rev)
            receipt=transfer.stage_file(bridge,out.name,model,"enclosure","freecad",
                                        expected=expected,inputs={step:step_rev})
        return receipt,evidence,path
