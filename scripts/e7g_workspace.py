# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Actual native three-engine manufacturing flow via workspace buttons."""
import argparse
import json
from pathlib import Path
import shutil
import time
import tkinter as tk
from estudio.workspace import WorkspacePanel
from estudio.workspace_service import Workspace
from estudio.mechanical import NativeMechanical,BoxReview

def main():
    p=argparse.ArgumentParser()
    for k in ("root","kicad-install","kicad-source","freecad-source","pio","core-dir"):
        p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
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
        panel.action.set(action)
        if output:
            panel.fields["output"].set(output)
        panel.stage_button.invoke()
        wait(error)
        if error:
            actions.append({"action":action,"rejected":True})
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
        actions.append({"action":action,"approved":approve})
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
        panel.fields["fixture"].set("2")
        run("stage-design")
        run("export-candidate","stale.zip",error=True)
        if (root/"stale.zip").exists():
            raise RuntimeError("stale candidate published")
        (root/"ui-proof.json").write_text(json.dumps({"actions":actions,"state":panel.snapshot,
                      "readiness":meta},indent=2))
    finally:
        if panel.shutdown():
            app.destroy()

if __name__=="__main__":
    main()
