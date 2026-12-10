# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Trusted local workspace controller. Native bounded adapters, explicit receipts."""
import json
from pathlib import Path
from .bridge import Bridge,KINDS
from .core import ContractError
from .transfer import TransferRoot
from .simulation import Divider,NativeSimulation
from .firmware import AVRFixture,NativeFirmware
from .electrical import ElectricalCheck
from .fabrication import NativeFabrication
from .assembly import NativeAssembly
from .mechanical import BoxReview,NativeMechanical
from .native_link import NativeLink,GeometryReview
from . import manufacturing,readiness

IMPORTS={"board":("pcb",".kicad_pcb"),"schematic":("schematic",".kicad_sch"),
         "project":("kicad-project",".kicad_pro"),"part":("enclosure",".FCStd")}
ACTIONS=("stage-board","stage-schematic","stage-project","stage-part","stage-divider",
         "simulate","stage-firmware","compile","electrical","fabrication","assembly",
         "mechanical","step","reference","candidate","readiness")


class Workspace:
    def __init__(self,root,*,kicad=None,freecad=None,ngspice=None,pio=None,core=None):
        self.root=Path(root).resolve(strict=True)
        if not self.root.is_dir():
            raise ContractError("existing trusted project directory required")
        self.db=self.root/"project.sqlite"
        self.kicad,self.freecad,self.ngspice,self.pio,self.core=kicad,freecad,ngspice,pio,core

    @staticmethod
    def ref(b,key,kind=None):
        row=b.latest(key)
        if row is None or (kind is not None and row["kind"]!=kind):
            raise ContractError("missing approved input: "+key)
        b.dependencies(key,row["kind"],row["rev"],json.loads(row["inputs"]))
        return key,row["rev"],row["digest"]

    @staticmethod
    def expected(b,key):
        row=b.latest(key)
        return row["rev"] if row else 0

    def inspect(self):
        with Bridge(self.db) as b,b.atomic():
            items=[]
            for row in b.db.execute("SELECT artifact,MAX(rev) AS rev FROM revisions GROUP BY artifact ORDER BY artifact"):
                r=b.latest(row["artifact"])
                state="current"
                try:
                    self.ref(b,r["artifact"])
                except ContractError:
                    state="stale or corrupt"
                items.append(dict(id=r["artifact"],kind=r["kind"],revision=r["rev"],sha256=r["digest"],state=state))
            pending=[]
            for r in b.pending():
                pending.append(dict(tx=r.tx,approval=r.approval,id=r.artifact,kind=r.kind,
                                    expected=r.expected,sha256=r.digest,inputs=json.loads(b.lookup(r.tx)["inputs"])))
            return {"artifacts":items,"pending":pending,"manufacturing_authorized":False}

    def stage(self,action,params):
        if action not in ACTIONS:
            raise ContractError("unsupported action")
        with Bridge(self.db) as b:
            if b.pending():
                raise ContractError("resolve staged receipts first")
            def put(key,kind,raw):
                return b.stage(key,kind,KINDS[kind],raw,expected=self.expected(b,key))
            def refs(*keys):
                return {k:self.ref(b,k) for k in keys}
            def result(receipt,detail=None):
                return {"receipt":receipt.tx,"details":detail}
            if action.startswith("stage-") and action[6:] in IMPORTS:
                key=action[6:]
                kind,ext=IMPORTS[key]
                path=params["path"]
                with TransferRoot(self.root) as t:
                    if kind=="kicad-project":
                        # Project settings have no executable import path here.
                        if not path.lower().endswith(ext):
                            raise ContractError("expected KiCad project settings")
                        with t.parent(path) as (fd,name):
                            raw=t.read_at(fd,name)
                        if not isinstance(json.loads(raw),dict):
                            raise ContractError("expected JSON project settings")
                        return result(put(key,kind,raw))
                    return result(t.stage_file(b,path,key,kind,KINDS[kind],expected=self.expected(b,key)))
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
                r,detail,_=NativeFirmware(self.root,self.pio,self.core).stage(
                    b,*self.ref(b,"source","firmware-source"),"hex",self.expected(b,"hex"),review=review)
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
                    b,self.ref(b,"part","enclosure"),"mechanical",self.expected(b,"mechanical"),review=box)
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
        with Bridge(self.db) as b:
            # Match the displayed receipt, even on rejection.
            row=b.lookup(tx)
            if row["approval"]!=approval or row["state"]!="staged":
                raise ContractError("receipt no longer staged or changed")
            if accept:
                return b.approve(tx,approval)
            b.cancel(tx)
            return "rejected"
