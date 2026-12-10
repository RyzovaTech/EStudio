# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Drive actual GUI buttons with actual native solver and compiler."""
import argparse
import json
from pathlib import Path
import time
import tkinter as tk
from estudio.workspace import WorkspacePanel
from estudio.workspace_service import Workspace

def main():
    p=argparse.ArgumentParser()
    for key in ("root","ngspice","pio","core"):
        p.add_argument("--"+key,type=Path,required=True)
    a=p.parse_args()
    a.root.mkdir(parents=True,exist_ok=False)
    w=Workspace(a.root,ngspice=a.ngspice,pio=a.pio,core=a.core)
    root=tk.Tk()
    panel=WorkspacePanel(root,w)
    panel.pack(fill="both",expand=True)
    timings={}
    def wait():
        deadline=time.monotonic()+1000
        while panel.future is not None:
            root.update()
            if time.monotonic()>deadline:
                raise RuntimeError("UI operation timeout")
            time.sleep(.02)
        root.update()
        if panel.last_error:
            raise RuntimeError(panel.last_error)
    def action(name,approve=True):
        panel.action.set(name)
        t=time.monotonic()
        panel.stage_button.invoke()
        wait()
        if len(panel.snapshot["pending"])!=1:
            raise RuntimeError("receipt missing")
        r=panel.snapshot["pending"][0]
        if r["sha256"] not in panel.details.get("1.0","end"):
            raise RuntimeError("receipt not displayed")
        if any(i["id"]==r["id"] for i in panel.snapshot["artifacts"]):
            raise RuntimeError("premature revision")
        (panel.approve_button if approve else panel.cancel_button).invoke()
        wait()
        timings[name]=time.monotonic()-t
    try:
        wait()
        action("stage-divider",False)
        action("stage-divider")
        action("simulate")
        action("stage-firmware")
        action("compile")
        state=w.inspect()
        if {r["id"] for r in state["artifacts"]}!={"deck","wave","source","hex"} or state["pending"]:
            raise RuntimeError("native workspace state mismatch")
        (a.root/"ui-proof.json").write_text(json.dumps({"state":state,"operation_seconds":timings},indent=2))
    finally:
        if panel.shutdown():
            root.destroy()

if __name__=="__main__":
    main()
