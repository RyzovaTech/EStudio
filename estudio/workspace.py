# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""E7C local Tk workspace. Native operations run off the event thread."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
import re
from pathlib import Path
import tkinter as tk
from tkinter import ttk,filedialog
from .worker import Job
import time
from .workspace_service import Workspace,ACTIONS

DEFAULTS={"path":"board.kicad_pcb","volts":"10","upper":"1000","lower":"1000",
          "fixture":"1","width":"40","depth":"25","height":"3","origin":"100,80",
          "bounds":"0,40,-25,0","thickness":"1.6","clearance":"2",
          "board_path":"board.kicad_pcb","schematic_path":"board.kicad_sch",
          "project_path":"board.kicad_pro","model_path":"part.FCStd","output":"candidate.zip"}


class WorkspacePanel(ttk.Frame):
    def __init__(self,parent,controller):
        super().__init__(parent,padding=12)
        self.controller=controller
        self.pool=ThreadPoolExecutor(max_workers=1)
        self.future=None
        self.closed=False
        self.snapshot={"artifacts":[],"pending":[]}
        self.last_error=None
        self.review_details={}
        self.job=None
        self.action=tk.StringVar(value=ACTIONS[0])
        self.status=tk.StringVar(value="Trusted local files only. No hardware or manufacturing authorization.")
        ttk.Label(self,text="EStudio | Engineering workspace",font=("TkDefaultFont",16,"bold")).pack(anchor="w")
        ttk.Label(self,textvariable=self.status,wraplength=900).pack(anchor="w",pady=4)
        body=ttk.Frame(self)
        body.pack(fill="both",expand=True)
        left=ttk.Frame(body,padding=5)
        left.pack(side="left",fill="y")
        ttk.Label(left,text="Bounded native workflow").pack(anchor="w")
        selector=ttk.Combobox(left,textvariable=self.action,values=ACTIONS,state="readonly",width=26)
        selector.pack(fill="x")
        selector.bind("<<ComboboxSelected>>",lambda e:self.hint())
        self.hint_text=tk.StringVar(value="Import a trusted saved file under the project root.")
        ttk.Label(left,textvariable=self.hint_text,wraplength=340).pack(fill="x")
        self.fields={}
        for key,value in DEFAULTS.items():
            v=tk.StringVar(value=value)
            self.fields[key]=v
            row=ttk.Frame(left)
            row.pack(fill="x")
            ttk.Label(row,text=key,width=16).pack(side="left")
            ttk.Entry(row,textvariable=v,width=24).pack(side="left")
            if key=="path" or key.endswith("_path"):
                ttk.Button(row,text="…",width=3,command=lambda k=key:self.pick(k)).pack(side="left")
        self.stage_button=ttk.Button(left,text="Run selected operation",command=self.stage)
        self.stage_button.pack(fill="x",pady=4)
        self.refresh_button=ttk.Button(left,text="Refresh project",command=self.refresh)
        self.refresh_button.pack(fill="x")
        self.recovery_button=ttk.Button(left,text="Review interrupted operations",command=self.show_recovery)
        self.recovery_button.pack(fill="x")
        self.stop_button=ttk.Button(left,text="Cancel running native operation",command=self.stop)
        self.stop_button.pack(fill="x")
        right=ttk.Frame(body,padding=5)
        right.pack(side="left",fill="both",expand=True)
        self.tree=ttk.Treeview(right,columns=("kind","rev","state"),show="tree headings",height=10)
        self.tree.heading("#0",text="Artifact")
        for k in ("kind","rev","state"):
            self.tree.heading(k,text=k)
            self.tree.column(k,width=100)
        self.tree.pack(fill="both",expand=True)
        self.tree.bind("<<TreeviewSelect>>",self.show_impact)
        ttk.Label(right,text="Refresh after saving files. Select an artifact for saved-source impact.",wraplength=700).pack(anchor="w")
        ttk.Label(right,text="Select pending receipt; review exact SHA-256 and dependencies").pack(anchor="w")
        self.pending=ttk.Combobox(right,state="readonly")
        self.pending.pack(fill="x")
        self.pending.bind("<<ComboboxSelected>>",lambda event:self.show_receipt())
        self.details=tk.Text(right,height=12,wrap="word")
        self.details.pack(fill="both",expand=True)
        self.details.configure(state="disabled")
        buttons=ttk.Frame(right)
        buttons.pack(fill="x")
        self.approve_button=ttk.Button(buttons,text="Approve exact receipt",command=lambda:self.decide(True))
        self.cancel_button=ttk.Button(buttons,text="Reject receipt",command=lambda:self.decide(False))
        self.approve_button.pack(side="left")
        self.cancel_button.pack(side="left")
        self.refresh()

    def pick(self,key):
        chosen=filedialog.askopenfilename(initialdir=self.controller.root)
        if chosen:
            try:
                relative=Path(chosen).relative_to(self.controller.root)
                self.fields[key].set(relative.as_posix())
            except ValueError:
                self.status.set("Select a trusted saved source inside the project directory.")

    def hint(self):
        name=self.action.get()
        self.hint_text.set("Choose saved paths, approve design, then stage each exact source." if name=="stage-design"
            else "Review and approve the native result; no manufacturing clearance." if not name.startswith("export-")
            else "Export an approved current snapshot to a new relative path.")

    def stop(self):
        if self.job is not None:
            self.job.cancel()
            self.status.set("Cancellation requested; waiting for native process cleanup.")

    def text(self,value):
        self.details.configure(state="normal")
        self.details.delete("1.0","end")
        self.details.insert("1.0",value)
        self.details.configure(state="disabled")

    def show_recovery(self):
        if self.snapshot["pending"]:
            self.status.set("Resolve pending receipt first; recovery does not replay operations.")
            return
        self.text(json.dumps({"recovery":self.snapshot.get("recovery",[]),"scope":"historical observations only; no automatic replay"},indent=2))

    def show_impact(self,event=None):
        if self.snapshot["pending"]:
            return
        selected=self.tree.selection()
        if not selected:
            return
        key=self.tree.item(selected[0],"text")
        item=next((r for r in self.snapshot["artifacts"] if r["id"]==key),None)
        if item:
            self.text(json.dumps({"artifact":item,"affected_outputs":{p:self.snapshot.get("impact_details",{}).get(p,{}) for p in item.get("affected_by",[])}},indent=2))

    def show_receipt(self):
        index=self.pending.current()
        if 0<=index<len(self.snapshot["pending"]):
            r=self.snapshot["pending"][index]
            self.text(json.dumps({"receipt":r,"operation_details":r.get("preview")},indent=2,default=str))
        self.controls()

    def controls(self):
        idle=self.future is None and not self.closed
        selected=0<=self.pending.current()<len(self.snapshot["pending"])
        can_approve=selected and self.snapshot["pending"][self.pending.current()].get("preview") is not None
        self.stop_button.configure(state="normal" if not idle and self.job is not None else "disabled")
        for button,enabled in ((self.stage_button,idle and not self.snapshot["pending"]),
                               (self.refresh_button,idle),(self.recovery_button,idle),(self.approve_button,idle and can_approve),
                               (self.cancel_button,idle and selected)):
            button.configure(state="normal" if enabled else "disabled")

    def submit(self,fn):
        if self.future is not None or self.closed:
            return
        self.last_error=None
        self.status.set("Working on exact saved inputs...")
        self.future=self.pool.submit(fn)
        self.controls()
        self.after(50,self.poll)

    def poll(self):
        if not self.future.done():
            if self.job is not None and not self.job.cancelled.is_set():
                self.status.set(f"Running {self.job.command or 'validation'} — {time.monotonic()-self.job.started:.1f}s")
            self.after(50,self.poll)
            return
        try:
            result,snapshot=self.future.result()
            self.snapshot=snapshot
            if isinstance(result,dict) and "receipt" in result:
                self.review_details={result["receipt"]:result.get("details")}
            elif not snapshot["pending"]:
                self.review_details={}
            for item in self.tree.get_children():
                self.tree.delete(item)
            for item in snapshot["artifacts"]:
                self.tree.insert("","end",text=item["id"],values=(item["kind"],item["revision"],item["journal_state"] if item["journal_state"]!="current" else item["state"]))
            self.pending["values"]=[r["id"]+" | "+r["tx"] for r in snapshot["pending"]]
            self.pending.set("")
            if snapshot["pending"]:
                self.pending.current(0)
                self.show_receipt()
            else:
                self.text(json.dumps(result,indent=2,default=str) if result is not None else "")
            changed=snapshot.get("impact",{})
            self.status.set("Saved-source review required: "+str(len(changed))+" source(s). Select affected artifacts." if changed else "Complete. Saved disk bytes checked; no manufacturing clearance.")
        except Exception as exc:
            self.last_error=str(exc)
            self.status.set("Rejected: "+self.last_error)
        finally:
            self.future=None
            self.job=None
            self.controls()

    def refresh(self):
        self.submit(lambda:(None,self.controller.inspect()))

    def stage(self):
        action=self.action.get()
        params={k:v.get() for k,v in self.fields.items()}
        if self.future is not None or self.closed:
            return
        self.job=None if action.startswith("export-") else Job()
        job=self.job
        self.submit(lambda:(self.controller.stage(action,params,job=job),self.controller.inspect()))

    def decide(self,accept):
        idx=self.pending.current()
        if not 0<=idx<len(self.snapshot["pending"]):
            return
        r=dict(self.snapshot["pending"][idx])
        self.submit(lambda:(self.controller.decide(r["tx"],r["approval"],accept),self.controller.inspect()))

    def shutdown(self):
        if self.future is not None:
            self.status.set("Finish the current operation before closing.")
            return False
        self.closed=True
        self.pool.shutdown(wait=True)
        return True


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("project",type=Path)
    for name in ("kicad","freecad","ngspice","pio","core"):
        p.add_argument("--"+name,type=Path)
    p.add_argument("--sandbox-cgroup",type=Path)
    p.add_argument("--sandbox-engine-root",type=Path,action="append",default=[])
    a=p.parse_args()
    from .sandbox import Sandbox
    if a.sandbox_engine_root and not a.sandbox_cgroup:
        p.error("sandbox engine roots require --sandbox-cgroup")
    sandbox=Sandbox(a.project,a.sandbox_cgroup,a.sandbox_engine_root) if a.sandbox_cgroup else None
    controller=Workspace(a.project,kicad=a.kicad,freecad=a.freecad,ngspice=a.ngspice,pio=a.pio,core=a.core,sandbox=sandbox)
    root=tk.Tk()
    # Diagnostic-only title correlation. Not an authentication boundary.
    token=os.environ.get("ESTUDIO_LAUNCH_PROBE_TOKEN")
    if token is not None:
        if not re.fullmatch(r"[0-9a-f]{32}",token):
            root.destroy()
            raise ValueError("invalid launch probe token")
        root.title(f"EStudio launch probe {os.getpid()} {token}")
    else:
        root.title("EStudio — private engineering candidate")
    root.geometry("1200x850")
    panel=WorkspacePanel(root,controller)
    panel.pack(fill="both",expand=True)
    root.protocol("WM_DELETE_WINDOW",lambda:root.destroy() if panel.shutdown() else None)
    root.mainloop()


if __name__=="__main__":
    main()
