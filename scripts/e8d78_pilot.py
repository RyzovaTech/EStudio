# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Two-revision installed native workspace diagnostic pilot rehearsal; not human acceptance."""
import argparse
import json
import io
import zipfile
from decimal import Decimal
from estudio.bridge import digest
from estudio.fabrication import drill
from estudio.manufacturing import PATHS
from estudio.runtime import verify_profile
from pathlib import Path
import shutil
import time
import tkinter as tk
from estudio.workspace import WorkspacePanel
from estudio.workspace_service import Workspace
from estudio.mechanical import NativeMechanical,BoxReview

def main():
    p=argparse.ArgumentParser()
    for k in ("root","runtime","kicad-install","kicad-source","freecad-source","pio","core-dir"):
        p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    profile=verify_profile(a.runtime)
    import estudio
    if Path(estudio.__file__).resolve().parent!= (a.runtime/"coordinator/estudio").resolve():
        raise RuntimeError("pilot must use installed coordinator")
    a.root.mkdir(parents=True,exist_ok=False)
    root=a.root.resolve()
    src=a.kicad_source/"qa/data/cli/basic_test"
    for ext in ("kicad_pcb","kicad_sch","kicad_pro"):
        shutil.copyfile(src/("basic_test."+ext),root/("board."+ext))
    (root/"part.FCStd").write_bytes(NativeMechanical(root,a.freecad_source).fixture(BoxReview(40,25,3)))
    def controller():
        return Workspace(root,kicad=a.kicad_install,freecad=a.freecad_source,pio=a.pio,core=a.core_dir)
    app=tk.Tk()
    app.geometry("1200x850")
    panel=WorkspacePanel(app,controller())
    panel.pack(fill="both",expand=True)
    actions=[]
    def wait(expect_error=False):
        deadline=time.monotonic()+1000
        while panel.future is not None:
            app.update()
            if time.monotonic()>deadline:
                raise RuntimeError("workspace operation timeout")
            time.sleep(.02)
        app.update()
        if bool(panel.last_error)!=expect_error:
            raise RuntimeError("unexpected operation status: "+str(panel.last_error))
    def run(action,output=None,error=False,approve=True):
        start=time.monotonic()
        panel.action.set(action)
        if output:
            panel.fields["output"].set(output)
        panel.stage_button.invoke()
        wait(error)
        if error:
            actions.append({"action":action,"rejected":True,"error":panel.last_error,"seconds":time.monotonic()-start})
            return
        if action.startswith("export-"):
            if panel.snapshot["pending"] or not (root/output).is_file():
                raise RuntimeError("export failed")
        else:
            pending=panel.snapshot["pending"]
            if len(pending)!=1 or pending[0]["sha256"] not in panel.details.get("1.0","end"):
                raise RuntimeError("receipt not displayed")
            (panel.approve_button if approve else panel.cancel_button).invoke()
            wait()
        actions.append({"action":action,"approved":approve,"seconds":time.monotonic()-start})
    try:
        wait()
        for action in ("stage-design","stage-board","stage-schematic","stage-project","stage-model",
                       "stage-firmware","compile"):
            run(action)
        # Recreate controller to demonstrate that packaging does not depend on
        # the previous controller's memory or a caller-supplied native job.
        panel.controller=controller()
        for action in ("package-firmware","electrical","fabrication","assembly","mechanical","candidate","readiness"):
            run(action)
        run("export-candidate","manufacturing-candidate.zip")
        run("export-readiness","readiness.json")
        run("export-firmware","firmware.zip")
        meta=json.loads((root/"readiness.json").read_bytes())
        if meta["manufacturing_authorized"] is not False or meta["state"]!="blocked":
            raise RuntimeError("unexpected clearance")
        # Keep exported revision 1 bytes immutable. Edit real native source
        # files on disk before staging anything, then test the stale gate.
        first=root/"manufacturing-candidate.zip"
        first_hash=digest(first.read_bytes())
        board=root/"board.kicad_pcb"
        before=board.read_bytes()
        old=b"(via (at 200 148) (size 0.8) (drill 0.4)"
        new=b"(via (at 200 148) (size 0.8) (drill 0.5)"
        if before.count(old)!=1:
            raise RuntimeError("unexpected exact native fixture")
        board.write_bytes(before.replace(old,new,1))
        (root/"part.FCStd").write_bytes(NativeMechanical(root,a.freecad_source).fixture(BoxReview(45,25,3)))
        panel.fields["width"].set("45")
        panel.fields["fixture"].set("2")
        panel.controller=controller()
        panel.refresh()
        wait()
        impact=panel.snapshot["impact"]
        for source in ("board.kicad_pcb","part.FCStd"):
            if "candidate" not in impact.get(source,[]):
                raise RuntimeError("candidate missing from saved source impact")
        run("export-candidate","stale-disk.zip",error=True)
        if "saved source freshness blocked" not in panel.last_error:
            raise RuntimeError("wrong disk-stale refusal")
        run("stage-design")
        run("export-candidate","stale-journal.zip",error=True)
        if any((root/name).exists() for name in ("stale-disk.zip","stale-journal.zip")):
            raise RuntimeError("stale candidate published")
        for action in ("stage-board","stage-schematic","stage-project","stage-model","stage-firmware","compile",
                       "package-firmware","electrical","fabrication","assembly","mechanical","candidate","readiness"):
            run(action)
        run("export-candidate","candidate-v2.zip")
        run("export-readiness","readiness-v2.json")
        run("export-firmware","firmware-v2.zip")
        if digest(first.read_bytes())!=first_hash:
            raise RuntimeError("historical export overwritten")
        def read_candidate(path):
            with zipfile.ZipFile(path) as outer:
                manifest=json.loads(outer.read("manifest.json"))
                for name,info in manifest["members"].items():
                    raw=outer.read(name)
                    if len(raw)!=info["bytes"] or digest(raw)!=info["sha256"]:
                        raise RuntimeError("candidate member hash mismatch")
                with zipfile.ZipFile(io.BytesIO(outer.read(PATHS["fabrication"]))) as fab:
                    holes=drill(fab.read("holes.drl"))
                with zipfile.ZipFile(io.BytesIO(outer.read(PATHS["firmware"]))) as fw:
                    firmware=json.loads(fw.read("manifest.json"))
                    flash=digest(fw.read("flash.bin"))
                return manifest,holes,firmware,flash
        m1,h1,f1,b1=read_candidate(first)
        m2,h2,f2,b2=read_candidate(root/"candidate-v2.zip")
        from collections import Counter
        expected=Counter(h1)
        oldhole=(Decimal("200"),Decimal("-148"),Decimal("0.4"))
        newhole=(Decimal("200"),Decimal("-148"),Decimal("0.5"))
        if expected[oldhole]!=1:
            raise RuntimeError("first drill result mismatch")
        expected[oldhole]-=1
        if not expected[oldhole]:
            del expected[oldhole]
        expected[newhole]+=1
        if Counter(h2)!=expected:
            raise RuntimeError("second drill result mismatch")
        for manifest,width in ((m1,40),(m2,45)):
            if manifest["manufacturing_authorized"] is not False or manifest["summary"]["mesh"]["bounds_mm"]!=[0,width,0,25,0,3]:
                raise RuntimeError("unexpected mechanical bounds or authorization")
        if f1["fixture"]!=1 or f2["fixture"]!=2 or b1==b2:
            raise RuntimeError("firmware revision did not change")
        for key in m1["roles"]:
            if m2["roles"][key]["revision"]<=m1["roles"][key]["revision"]:
                raise RuntimeError("stale role in regenerated candidate: "+key)
        second=json.loads((root/"readiness-v2.json").read_bytes())
        if second["manufacturing_authorized"] is not False or second["state"]!="blocked":
            raise RuntimeError("unexpected second clearance")
        (root/"pilot-rehearsal.json").write_text(json.dumps({
            "schema":1,"commit":profile["commit"],"scope":"scripted installed native UI rehearsal, bounded fixture",
            "human_pilot":"not run","manufacturing_authorized":False,"actions":actions,
            "saved_source_impact":impact,"old_export_preserved":True,
            "changes":{"drill_mm":["0.4","0.5"],"solid_width_mm":[40,45],"avr_fixture":[1,2]},
            "candidate_sha256":[first_hash,digest((root/"candidate-v2.zip").read_bytes())],
            "first_roles":m1["roles"],"second_roles":m2["roles"],
            "flash_sha256":[b1,b2],"readiness":second,"state":panel.snapshot},indent=2))
    finally:
        if panel.shutdown():
            app.destroy()

if __name__=="__main__":
    main()
