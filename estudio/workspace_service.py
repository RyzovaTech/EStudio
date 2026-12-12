# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Trusted local workspace controller. Native bounded adapters, explicit receipts."""
import json
import re
from pathlib import Path
from .bridge import Bridge,KINDS,digest,encode
from .core import ContractError
from .transfer import TransferRoot,check_type
from .simulation import Divider,NativeSimulation
from .firmware import AVRFixture,NativeFirmware
from .electrical import ElectricalCheck
from .fabrication import NativeFabrication
from .assembly import NativeAssembly
from .mechanical import BoxReview,NativeMechanical
from .native_link import NativeLink,GeometryReview
from . import manufacturing,readiness,firmware_bundle,fabrication,assembly,mechanical,freshness,preview,worker,lifecycle

IMPORTS={"board":("pcb",".kicad_pcb"),"schematic":("schematic",".kicad_sch"),
         "project":("kicad-project",".kicad_pro"),"part":("enclosure",".FCStd"),"model":("enclosure",".FCStd")}
ACTIONS=("stage-board","stage-schematic","stage-project","stage-part","stage-divider",
         "simulate","stage-firmware","compile","electrical","fabrication","assembly",
         "mechanical","step","reference","candidate","readiness","stage-design","stage-model",
         "package-firmware","export-fabrication","export-assembly","export-mechanical",
         "export-firmware","export-candidate","export-readiness")


class Workspace:
    def __init__(self,root,*,kicad=None,freecad=None,ngspice=None,pio=None,core=None,sandbox=None):
        self.root=Path(root).resolve(strict=True)
        if not self.root.is_dir():
            raise ContractError("existing trusted project directory required")
        self.db=self.root/"project.sqlite"
        self.sandbox=sandbox
        if sandbox is not None and sandbox.project!=self.root:
            raise ContractError("sandbox project mismatch")
        self.kicad,self.freecad,self.ngspice,self.pio,self.core=kicad,freecad,ngspice,pio,core
        with lifecycle.locked(self.root),Bridge(self.db) as b,b.atomic():
            freshness.initialize(b)
            preview.initialize(b)
            lifecycle.initialize(b)
            lifecycle.recover(b)

    @staticmethod
    def journal_ref(b,key,kind=None):
        row=b.latest(key)
        if row is None or (kind is not None and row["kind"]!=kind):
            raise ContractError("missing approved input: "+key)
        b.dependencies(key,row["kind"],row["rev"],json.loads(row["inputs"]))
        return key,row["rev"],row["digest"]

    def ref(self,b,key,kind=None):
        ref=self.journal_ref(b,key,kind)
        freshness.require_current(b,self.root,key,ref[1])
        return ref

    @staticmethod
    def expected(b,key):
        row=b.latest(key)
        return row["rev"] if row else 0

    def inspect(self):
        with Bridge(self.db) as b,b.atomic():
            items=[]
            cache={}
            impact={}
            direct={}
            for row in b.db.execute("SELECT artifact,MAX(rev) AS rev FROM revisions GROUP BY artifact ORDER BY artifact"):
                r=b.latest(row["artifact"])
                state="current"
                journal_state="current"
                try:
                    self.journal_ref(b,r["artifact"])
                except ContractError as exc:
                    state="stale or corrupt"  # legacy API compatibility
                    journal_state="stale" if "stale input" in str(exc) else "integrity or dependency failure"
                sources=freshness.assess(b,self.root,{r["artifact"]:r["rev"]},cache)
                bad=[v for v in sources if v["status"]!="matched"]
                if journal_state=="current" and bad:
                    state=("saved source changed" if any(v["status"]=="changed" for v in bad)
                           else "saved source unverified")
                for v in bad:
                    origin=v.get("path",v["artifact"])
                    impact.setdefault(origin,set()).add(r["artifact"])
                    if v.get("artifact")==r["artifact"] and v.get("role")==r["artifact"]:
                        direct.setdefault(origin,set()).add(r["artifact"])
                items.append(dict(id=r["artifact"],kind=r["kind"],revision=r["rev"],sha256=r["digest"],
                                  state=state,journal_state=journal_state,saved_sources=sources,
                                  affected_by=sorted({v.get("path",v["artifact"]) for v in bad})))
            pending=[]
            for r in b.pending():
                row=b.lookup(r.tx)
                try:
                    review=preview.load(b,row)
                    error=None
                except ContractError as exc:
                    review=None
                    error=str(exc)
                pending.append(dict(tx=r.tx,approval=r.approval,id=r.artifact,kind=r.kind,
                                    expected=r.expected,sha256=r.digest,inputs=json.loads(row["inputs"]),
                                    preview=review,preview_error=error))
            return {"artifacts":items,"pending":pending,"impact":{k:sorted(v) for k,v in sorted(impact.items())},
                    "freshness_scope":"saved disk bytes only; refresh or run an operation to recheck",
                    "impact_details":{p:{"direct_source_artifacts":sorted(direct.get(p,set())),
                                          "requires_review":sorted(affected-direct.get(p,set()))}
                                      for p,affected in sorted(impact.items())},
                    "recovery":lifecycle.reconcile(b,self.root),
                    "sandbox_scope":"strict headless ngspice only" if self.sandbox else "trusted local; not sandboxed",
                    "operations":lifecycle.recent(b),
                    "manufacturing_authorized":False}


    @staticmethod
    def reviews(params):
        return BoxReview(*(int(params[k]) for k in ("width","depth","height"))),AVRFixture(int(params["fixture"]))

    def saved(self,role,path):
        kind,ext=IMPORTS[role]
        if not isinstance(path,str) or not path.lower().endswith(ext.lower()):
            raise ContractError("wrong saved source extension: "+role)
        with TransferRoot(self.root) as t:
            with t.parent(path) as (fd,name):
                raw=t.read_at(fd,name)
        if kind=="kicad-project":
            if not isinstance(json.loads(raw),dict):
                raise ContractError("expected JSON project settings")
        else:
            check_type(path,kind,raw)
        return raw

    def source_parents(self,b,key,raw):
        if key not in manufacturing.SOURCES or b.latest("design") is None:
            return {}
        ref=self.ref(b,"design","design-review")
        plan=json.loads(b.read(ref[0],ref[1]))
        if plan.get("source_sha256",{}).get(key)!=digest(raw):
            raise ContractError("saved source differs from approved design plan; stage a new plan")
        return {"design":ref[1]}

    def write_build_proof(self,b,r,job,proof,source):
        # Trusted local coordinator evidence; not a signature. Bind to receipt
        # and approved source, not a mutable "latest job" pointer.
        if job.parent.resolve()!=self.root or not re.fullmatch(r"fw-[0-9a-f]{32}",job.name):
            raise ContractError("unexpected native build job")
        data={"schema":1,"tx":r.tx,"hex_sha256":r.digest,"source":list(source),
              "job":job.name,"proof":proof}
        try:
            with (self.root/("build-"+r.tx+".json")).open("xb") as f:
                f.write(encode(data).encode())
                f.flush()
                import os
                os.fsync(f.fileno())
        except BaseException:
            b.cancel(r.tx)
            raise

    def package_firmware(self,b,review):
        source=self.ref(b,"source","firmware-source")
        hx=self.ref(b,"hex","firmware-hex")
        # Several receipts may deduplicate to the same revision. Only a
        # committed exact matching receipt with its own evidence is eligible.
        rows=b.db.execute("SELECT tx FROM transfers WHERE artifact='hex' AND state='committed' AND result_rev=? AND digest=? ORDER BY tx",
                          (hx[1],hx[2])).fetchall()
        for row in rows:
            tx=row["tx"]
            try:
                with TransferRoot(self.root) as t:
                    with t.parent("build-"+tx+".json") as (fd,name):
                        raw=t.read_at(fd,name)
            except ContractError:
                continue
            try:
                if len(raw)>16384:
                    raise ValueError("build evidence size")
                obj=json.loads(raw)
                if (obj["schema"]!=1 or obj["tx"]!=tx or obj["hex_sha256"]!=hx[2]
                        or obj["source"]!=list(source) or not re.fullmatch(r"fw-[0-9a-f]{32}",obj["job"])):
                    raise ValueError("wrong build evidence lineage")
                job=self.root/obj["job"]
                if job.is_symlink() or not job.is_dir():
                    raise ValueError("unsafe build job")
                return firmware_bundle.stage_bundle(b,job,obj["proof"],"source",source[1],
                                                    "hex",hx[1],"firmware",self.expected(b,"firmware"),review=review)
            except (ValueError,KeyError,TypeError,OSError):
                continue
        raise ContractError("no matching approved native build evidence; compile again")

    def export(self,b,action,params,operation):
        name=params["output"]
        def refs(*keys):
            return {k:self.ref(b,k) for k in keys}
        target=action[7:]
        ref=self.ref(b,target)
        lifecycle.export_intent(b,operation,ref,name)
        b.workspace_export_guard=lambda key,rev:freshness.require_current(b,self.root,key,rev)
        if target=="fabrication":
            return fabrication.export_candidate(b,self.root,name,*ref,refs("board","project"))
        if target=="assembly":
            return assembly.export_candidate(b,self.root,name,*ref,refs("board","schematic","project"))
        if target=="firmware":
            fw=AVRFixture(int(params["fixture"]))
            return firmware_bundle.export_bundle(b,self.root,name,*ref,source="source",
                    source_rev=self.ref(b,"source")[1],hex_id="hex",hex_rev=self.ref(b,"hex")[1],review=fw)
        box,fw=self.reviews(params)
        if target=="mechanical":
            model="model" if b.latest("design") else "part"
            return mechanical.export_candidate(b,self.root,name,*ref,self.ref(b,model),box)
        graph={k:self.ref(b,k,kind) for k,(kind,_) in manufacturing.GRAPH.items()}
        if target=="candidate":
            return manufacturing.export_candidate(b,self.root,name,graph,*ref,box=box,fw=fw)
        return readiness.export_report(b,self.root,name,graph,self.ref(b,"candidate"),{},ref,box=box,fw=fw)

    def stage(self,action,params,*,job=None):
        if action not in ACTIONS:
            raise ContractError("unsupported action")
        if self.sandbox is not None and action!="simulate" and not action.startswith(("stage-","export-")):
            raise ContractError("strict sandbox supports only headless simulation; no unconfined fallback")
        with lifecycle.locked(self.root) as fd:
            with Bridge(self.db) as b,b.atomic():
                lifecycle.recover(b)
                operation=lifecycle.begin(b,action)
            try:
                if action.startswith("export-"):
                    result=self._stage(action,params,operation)
                else:
                    job=job or worker.Job()
                    job.check()
                    worker.storage(self.root)
                    job.lock_fd=fd
                    job.sandbox=self.sandbox
                    try:
                        with worker.activate(job):
                            result=self._stage(action,params,operation)
                    finally:
                        job.lock_fd=None
                        job.sandbox=None
            except BaseException as exc:
                with Bridge(self.db) as b,b.atomic():
                    lifecycle.finish(b,operation,"failed",str(exc))
                raise
            with Bridge(self.db) as b,b.atomic():
                lifecycle.finish(b,operation,"exported" if action.startswith("export-") else "staged")
            return result

    def _stage(self,action,params,operation):
        with Bridge(self.db) as b:
            def capture(journal,tx):
                job=worker.ACTIVE.get()
                if job is not None:
                    job.check()
                    worker.storage(self.root)
                preview.attach(journal,tx)
                lifecycle.attach(journal,operation,tx)
            b.workspace_stage_hook=capture
            if b.pending():
                raise ContractError("resolve staged receipts first")
            def put(key,kind,raw,paths=None):
                records=freshness.records_for(key,raw,paths) if paths is not None else None
                return b.stage(key,kind,KINDS[kind],raw,expected=self.expected(b,key),
                               inputs=self.source_parents(b,key,raw),
                               on_stage=(lambda journal,tx:freshness.attach(journal,tx,records)) if records is not None else None)
            def refs(*keys):
                return {k:self.ref(b,k) for k in keys}
            def result(receipt,detail=None):
                return {"receipt":receipt.tx,"details":detail}
            if action.startswith("export-"):
                return self.export(b,action,params,operation)
            if action=="stage-design":
                box,fw=self.reviews(params)
                paths={k:params[k+"_path"] for k in ("board","schematic","project","model")}
                sources={k:self.saved(k,path) for k,path in paths.items()}
                sources["source"]=fw.source()
                raw=manufacturing.design_plan(sources,box,fw)
                return result(put("design","design-review",raw,paths),json.loads(raw))
            if action.startswith("stage-") and action[6:] in IMPORTS:
                key=action[6:]
                kind,_=IMPORTS[key]
                path=params.get(key+"_path") if b.latest("design") and key in manufacturing.SOURCES else params["path"]
                return result(put(key,kind,self.saved(key,path),{key:path}))
            if action=="package-firmware":
                return result(self.package_firmware(b,AVRFixture(int(params["fixture"]))))
            if action in ("stage-divider","simulate"):
                review=Divider(float(params["volts"]),float(params["upper"]),float(params["lower"]))
                if action=="stage-divider":
                    return result(put("deck","spice-deck",review.deck()))
                r,detail,_=NativeSimulation(self.root,self.ngspice).stage(
                    b,*self.ref(b,"deck","spice-deck"),"wave",self.expected(b,"wave"),review=review)
                return result(r,detail)
            if action in ("stage-firmware","compile"):
                review=AVRFixture(int(params["fixture"]))
                if action=="stage-firmware":
                    return result(put("source","firmware-source",review.source()))
                source=self.ref(b,"source","firmware-source")
                r,detail,job=NativeFirmware(self.root,self.pio,self.core).stage(
                    b,*source,"hex",self.expected(b,"hex"),review=review)
                self.write_build_proof(b,r,job,detail,source)
                return result(r,detail)
            if action in ("electrical","fabrication","assembly"):
                if action=="fabrication":
                    native=NativeFabrication(self.root,self.kicad)
                    inputs=refs("board","project")
                else:
                    native=(ElectricalCheck if action=="electrical" else NativeAssembly)(self.root,self.kicad)
                    inputs=refs("board","schematic","project")
                r,detail,_=native.stage(b,inputs,action,self.expected(b,action))
                return result(r,detail)
            if action=="mechanical":
                box=BoxReview(*(int(params[k]) for k in ("width","depth","height")))
                r,detail,_=NativeMechanical(self.root,self.freecad).stage(
                    b,self.ref(b,"model" if b.latest("design") else "part","enclosure"),"mechanical",self.expected(b,"mechanical"),review=box)
                return result(r,detail)
            if action in ("step","reference"):
                link=NativeLink(self.root,self.kicad,self.freecad)
                if action=="step":
                    r,_=link.stage_step(b,*self.ref(b,"board","pcb"),"step",self.expected(b,"step"),
                                        origin=tuple(map(float,params["origin"].split(","))))
                    return result(r)
                g=GeometryReview(tuple(map(float,params["bounds"].split(","))),float(params["thickness"]),float(params["clearance"]))
                r,detail,_=link.stage_model(b,*self.ref(b,"step","step"),"reference",self.expected(b,"reference"),review=g)
                return result(r,detail)
            # Existing E6D graph: no inference or automatic fabrication clearance.
            graph={k:self.ref(b,k,kind) for k,(kind,_) in manufacturing.GRAPH.items()}
            box=BoxReview(*(int(params[k]) for k in ("width","depth","height")))
            fw=AVRFixture(int(params["fixture"]))
            if action=="candidate":
                r,detail=manufacturing.stage_candidate(b,graph,"candidate",self.expected(b,"candidate"),box=box,fw=fw)
            else:
                r,detail=readiness.stage_report(b,graph,self.ref(b,"candidate","manufacturing-bundle"),{},
                                                "readiness",self.expected(b,"readiness"),box=box,fw=fw)
            return result(r,detail)

    def decide(self,tx,approval,accept):
        with lifecycle.locked(self.root),Bridge(self.db) as b:
            # Match the displayed receipt, even on rejection.
            row=b.lookup(tx)
            if row["approval"]!=approval or row["state"]!="staged":
                raise ContractError("receipt no longer staged or changed")
            if accept:
                def verify(journal,receipt,rev):
                    freshness.approve_context(journal,self.root,receipt,rev)
                    preview.load(journal,receipt)
                return b.approve(tx,approval,on_approve=verify)
            b.cancel(tx)
            return "rejected"
