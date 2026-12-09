"""E4A: actual KiCad STEP -> FreeCAD reference model, with revision binding.

Only generated disposable boards, explicit test approval. No user file changes.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import math

from estudio.bridge import Bridge, digest
from estudio.transfer import TransferRoot
from estudio.core import ContractError


def board(width):
    # Layer IDs match the pinned KiCad example, not legacy KiCad IDs.
    return f'''(kicad_pcb (version 20241229) (generator "pcbnew")
 (general (thickness 1.6)) (paper "A4")
 (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
 (setup (pad_to_mask_clearance 0))
 (gr_rect (start 100 80) (end {100+width} 105)
  (stroke (width 0.05) (type default)) (fill none) (layer "Edge.Cuts"))
)'''.encode()


def run(argv, cwd, env, log, timeout=240):
    with log.open("w") as out:
        result=subprocess.run(argv,cwd=cwd,env=env,stdout=out,stderr=subprocess.STDOUT,timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"native engine exit {result.returncode}: {log.read_text(errors='replace')[-5000:]}")


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def native_model(root, step, output, width, freecad, freecad_src, env, revision):
    """Generate the FCStd using the actual Part/OCC engine, then reopen it."""
    report=root/f"geometry-{revision}.json"
    macro=root/f"import-{revision}.FCMacro"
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
    target=[0.0,{float(width)!r},-25.0,0.0]
    assert all(abs(a-c)<0.06 for a,c in zip(bounds[:4],target)), bounds
    assert abs(b.ZLength-1.6)<0.2, bounds
    assert shape.Volume>0
    doc=App.newDocument("EstudioReference")
    pcb=doc.addObject("Part::Feature","PCBReference")
    pcb.Shape=shape
    pcb.addProperty("App::PropertyString","SourceSHA256","Estudio")
    pcb.SourceSHA256={digest(step.read_bytes())!r}
    pcb.addProperty("App::PropertyInteger","SourceRevision","Estudio")
    pcb.SourceRevision={revision}
    clearance=doc.addObject("Part::Feature","ClearanceEnvelope")
    clearance.Shape=Part.makeBox(b.XLength+4,b.YLength+4,b.ZLength+4,App.Vector(b.XMin-2,b.YMin-2,b.ZMin-2))
    assert clearance.Shape.isValid()
    assert abs(clearance.Shape.common(shape).Volume-shape.Volume)<0.001
    clearance.ViewObject.Visibility=False
    doc.recompute()
    doc.saveAs({str(output)!r})
    assert Gui.activeDocument().save()
    App.closeDocument(doc.Name)
    reopened=App.openDocument({str(output)!r})
    ref=reopened.getObject("PCBReference")
    assert ref.SourceRevision=={revision} and ref.SourceSHA256=={digest(step.read_bytes())!r}
    assert ref.Shape.isValid() and len(ref.Shape.Solids)>0
    rb=ref.Shape.BoundBox
    assert all(abs(a-c)<0.0001 for a,c in zip(bounds,[rb.XMin,rb.XMax,rb.YMin,rb.YMax,rb.ZMin,rb.ZMax]))
    assert reopened.getObject("ClearanceEnvelope").Shape.isValid()
    with open({str(report)!r},"w") as f:
        json.dump({{"ok":True,"bounds_mm":bounds,"volume_mm3":shape.Volume,"solids":len(shape.Solids),"revision":{revision},"reopened":True,"clearance_mm":2}},f)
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
    return proof


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--kicad-install",type=Path,required=True)
    p.add_argument("--freecad-source",type=Path,required=True)
    args=p.parse_args()
    root=args.root.resolve()
    root.mkdir(parents=True,exist_ok=False)
    ki=args.kicad_install.resolve()
    fc=args.freecad_source.resolve()
    cli=ki/"bin/kicad-cli"
    freecad=fc/"build/release/bin/FreeCAD"
    require(cli.is_file() and freecad.is_file(),"qualified native executables required")
    env=os.environ.copy()
    env.update({"XDG_CONFIG_HOME":str(root/"config"),"XDG_CACHE_HOME":str(root/"cache"),
                "XDG_DATA_HOME":str(root/"data"),"QT_QPA_PLATFORM":"xcb","LIBGL_ALWAYS_SOFTWARE":"1",
                "GDK_BACKEND":"x11"})
    kenv=dict(env,LD_LIBRARY_PATH=str(ki/"lib"))
    proof={"scope":"board-only native reference and clearance envelope; no component clearance or fabrication approval","revisions":[]}
    with Bridge(root/"project.sqlite") as bridge, TransferRoot(root) as transfer:
        def publish(path,key,kind,engine,expected,inputs=None):
            receipt=transfer.stage_file(bridge,path,key,kind,engine,expected=expected,inputs=inputs)
            # Explicit test-only approval of generated fixture, not production auto-approval.
            rev=bridge.approve(receipt.tx,receipt.approval)
            require(rev==expected+1,"unexpected native revision")
            return rev,receipt.digest
        for r,width in enumerate((40,50),1):
            name=f"input-{r}.kicad_pcb"
            (root/name).write_bytes(board(width))
            rev,checksum=publish(name,"board","pcb","kicad",r-1)
            if r==2:
                # Prior geometry must not be accepted against updated PCB.
                try:
                    bridge.stage("stale-case","enclosure","freecad",bridge.read("model",1),
                                 expected=0,inputs={"step":1})
                except ContractError as e:
                    require("stale input" in str(e),"unexpected rejection reason")
                    proof["stale_previous_link_rejected"]=True
                else:
                    raise RuntimeError("stale derived model was accepted")
            snap=f"snapshot-{r}.kicad_pcb"
            transfer.export(bridge,"board",rev,snap,expected_digest=checksum)
            step=root/f"native-{r}.step"
            run([str(cli),"pcb","export","step","--board-only","--user-origin","100x80mm",
                 "-o",str(step),str(root/snap)],root,kenv,root/f"kicad-{r}.log")
            require(digest((root/snap).read_bytes())==checksum,"native exporter changed source snapshot")
            step_rev,step_sha=publish(step.name,"step","step","kicad",r-1,{"board":rev})
            imported=root/f"imported-{r}.step"
            transfer.export(bridge,"step",step_rev,imported.name,expected_digest=step_sha)
            output=root/f"model-{r}.FCStd"
            native=native_model(root,imported,output,width,freecad,fc,env,step_rev)
            require(digest(imported.read_bytes())==step_sha,"native importer changed STEP")
            model_rev,model_sha=publish(output.name,"model","enclosure","freecad",r-1,{"step":step_rev})
            proof["revisions"].append({"board":rev,"board_sha256":checksum,"step":step_rev,
                                       "step_sha256":step_sha,"model":model_rev,"model_sha256":model_sha,
                                       "geometry":native})
            (root/"proof.json").write_text(json.dumps(proof,indent=2))
        require(proof.get("stale_previous_link_rejected"),"missing stale link proof")
        require(bridge.latest("model")["rev"]==2,"new model missing")
    print("E4A real native STEP export/import, geometry, FCStd reopen and stale revision gate passed",flush=True)


if __name__=="__main__":
    main()
