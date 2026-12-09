"""E4C local saved-file Live Link panel. Native conversion runs off the UI thread.

Trusted project, explicit receipt approval; no unsaved editor state observation.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import tkinter as tk
from tkinter import ttk

from .bridge import Bridge
from .core import ContractError
from .native_link import GeometryReview, NativeLink, link_status
from .transfer import TransferRoot, components


class LinkPanel(ttk.Frame):
    def __init__(self, parent, project_root, saved_board, adapter):
        super().__init__(parent, padding=10)
        self.project = Path(project_root).resolve(strict=True)
        components(saved_board)
        self.board_path = saved_board
        self.database = self.project/"project.sqlite"
        self.adapter = adapter
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.future = None
        self.receipt = None
        self.after_id = None
        self.closed = False
        self.last_error = None
        self.last_export = None
        self.state_text = tk.StringVar(self)
        self.message = tk.StringVar(self,value="Save the PCB in KiCad before staging. Unsaved edits are not observed.")
        self.details = tk.StringVar(self,value="")
        ttk.Label(self,text="PCB → Mechanical Live Link",font=("TkDefaultFont",12,"bold")).pack(anchor="w")
        ttk.Label(self,textvariable=self.state_text,wraplength=255).pack(anchor="w",pady=6)
        ttk.Label(self,text="Reviewed origin / bounds / thickness / clearance (mm)",wraplength=255).pack(anchor="w")
        self.fields={}
        for label, initial in (("Origin X,Y","100,80"),("Xmin,Xmax,Ymin,Ymax","0,40,-25,0"),
                               ("Thickness","1.6"),("Clearance","2")):
            ttk.Label(self,text=label).pack(anchor="w")
            v=tk.StringVar(self,value=initial)
            ttk.Entry(self,textvariable=v,width=27).pack(fill="x")
            self.fields[label]=v
        self.buttons={}
        for key,label,action in (("board","Stage saved PCB",self.stage_board),
                                 ("step","Generate STEP for review",self.stage_step),
                                 ("model","Generate mechanical reference",self.stage_model),
                                 ("approve","Approve exact receipt",self.approve),
                                 ("cancel","Reject staged receipt",self.cancel),
                                 ("export","Export approved FCStd copy",self.export_model)):
            b=ttk.Button(self,text=label,command=action)
            b.pack(fill="x",pady=2)
            self.buttons[key]=b
        ttk.Label(self,textvariable=self.details,wraplength=255).pack(anchor="w",pady=4)
        ttk.Label(self,textvariable=self.message,wraplength=255).pack(anchor="w",pady=4)
        self.refresh()

    def refresh(self):
        with Bridge(self.database) as b:
            status=link_status(b,"board","step","model")
            pending=b.pending()
            # A single pending receipt can be reviewed again after panel restart.
            # Never guess among competing transactions.
            self.receipt=pending[0] if len(pending)==1 and pending[0].artifact in {"board","step","model"} else None
            if self.receipt:
                row=b.lookup(self.receipt.tx)
                self.details.set("Staged "+self.receipt.artifact+" · tx "+self.receipt.tx+
                                 "\nExpected revision: "+str(self.receipt.expected)+
                                 "\nInputs: "+row["inputs"]+"\nSHA-256: "+self.receipt.digest)
            else:
                self.details.set("Multiple or unrelated pending transfers; resolve in project coordinator." if pending else "")
            self.state_text.set(status["state"].upper()+" · "+", ".join(k+" "+str(v or "—") for k,v in status["revisions"].items()))
            board=b.latest("board")
            step=b.latest("step")
            enabled={"board":not pending,"step":bool(board) and not pending,
                     "model":bool(step) and not pending,"approve":self.receipt is not None,
                     "cancel":self.receipt is not None,"export":status["state"]=="current" and not pending}
        for key,button in self.buttons.items():
            button.configure(state="normal" if enabled[key] and self.future is None else "disabled")
        return status

    def submit(self, operation):
        if self.closed or self.future is not None:
            return
        self.last_error=None
        self.message.set("Working on saved snapshot…")
        for button in self.buttons.values():
            button.configure(state="disabled")
        def work():
            with Bridge(self.database) as b:
                return operation(b)
        self.future=self.executor.submit(work)
        self.after_id=self.after(50,self.poll)

    def poll(self):
        self.after_id=None
        if not self.future.done():
            self.after_id=self.after(50,self.poll)
            return
        try:
            result=self.future.result()
            if isinstance(result,dict) and "path" in result:
                self.last_export=result
            self.message.set(str(result) if isinstance(result,str) else "Operation complete. Review staged receipt before approval.")
        except Exception as exc:
            self.last_error=str(exc)
            self.message.set("Rejected: "+self.last_error)
        finally:
            self.future=None
            self.refresh()

    @staticmethod
    def expected(b,key):
        row=b.latest(key)
        return row["rev"] if row else 0

    def stage_board(self):
        def op(b):
            with TransferRoot(self.project) as t:
                return t.stage_file(b,self.board_path,"board","pcb","kicad",expected=self.expected(b,"board"))
        self.submit(op)

    def stage_step(self):
        try:
            origin=tuple(float(x.strip()) for x in self.fields["Origin X,Y"].get().split(","))
        except ValueError as exc:
            self.last_error=str(exc)
            self.message.set("Invalid origin")
            return
        def op(b):
            source=b.latest("board")
            if source is None:
                raise ContractError("approve saved PCB first")
            return self.adapter.stage_step(b,"board",source["rev"],source["digest"],"step",self.expected(b,"step"),origin=origin)[0]
        self.submit(op)

    def stage_model(self):
        try:
            review=GeometryReview(tuple(float(x.strip()) for x in self.fields["Xmin,Xmax,Ymin,Ymax"].get().split(",")),
                                  float(self.fields["Thickness"].get()),float(self.fields["Clearance"].get()))
        except (ValueError,ContractError) as exc:
            self.last_error=str(exc)
            self.message.set("Invalid geometry review: "+str(exc))
            return
        def op(b):
            source=b.latest("step")
            if source is None:
                raise ContractError("approve STEP first")
            return self.adapter.stage_model(b,"step",source["rev"],source["digest"],"model",self.expected(b,"model"),review=review)[0]
        self.submit(op)

    def approve(self):
        r=self.receipt
        if r is not None:
            self.submit(lambda b:"Approved "+r.artifact+" revision "+str(b.approve(r.tx,r.approval)))

    def cancel(self):
        r=self.receipt
        if r is not None:
            def op(b):
                b.cancel(r.tx)
                return "Rejected "+r.artifact+"; no revision published"
            self.submit(op)

    def export_model(self):
        def op(b):
            # Hold the DB write lock through status verification and export so
            # another coordinator cannot advance a dependency in between.
            with b.atomic():
                model=b.latest("model")
                if model is None:
                    raise ContractError("no approved mechanical model")
                # Inline freshness verification avoids nested atomic contexts.
                if model["kind"]!="enclosure":
                    raise ContractError("wrong model kind")
                inputs=json.loads(model["inputs"])
                step=b.latest("step")
                board=b.latest("board")
                if (not step or not board or step["kind"]!="step" or board["kind"]!="pcb"
                    or inputs!={"step":step["rev"]} or json.loads(step["inputs"])!={"board":board["rev"]}):
                    raise ContractError("stale or wrong-lineage mechanical model")
                b.dependencies("model","enclosure",model["rev"],inputs)
                b.read("board",board["rev"])
                b.read("step",step["rev"])
                with TransferRoot(self.project) as t:
                    return t.export(b,"model",model["rev"],f"reference-r{model['rev']}.FCStd",expected_digest=model["digest"])
        self.submit(op)

    def shutdown(self):
        if self.future is not None:
            return False
        self.closed=True
        if self.after_id is not None:
            self.after_cancel(self.after_id)
        self.executor.shutdown(wait=True)
        return True
