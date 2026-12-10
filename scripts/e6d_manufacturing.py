"""Real KiCad, FreeCAD and PlatformIO artifacts in one durable E6D project."""
import argparse
import json
from pathlib import Path
from estudio.bridge import Bridge,KINDS
from estudio.core import ContractError
from estudio import fabrication,assembly,mechanical,manufacturing,readiness
from estudio.electrical import ElectricalCheck
from estudio.firmware import AVRFixture,NativeFirmware
from estudio.firmware_bundle import stage_bundle


def need(value,message):
    if not value:
        raise RuntimeError(message)


def main():
    p=argparse.ArgumentParser()
    for key in ("root","kicad-install","kicad-source","freecad-source","pio","core-dir"):
        p.add_argument("--"+key,type=Path,required=True)
    a=p.parse_args()
    a.root.mkdir(parents=True,exist_ok=False)
    root=a.root.resolve()
    upstream=a.kicad_source/"qa/data/cli/basic_test"
    box=mechanical.BoxReview(40,25,3)
    fw=AVRFixture(1)
    mech=mechanical.NativeMechanical(root,a.freecad_source)
    sources={"board":(upstream/"basic_test.kicad_pcb").read_bytes(),
             "schematic":(upstream/"basic_test.kicad_sch").read_bytes(),
             "project":(upstream/"basic_test.kicad_pro").read_bytes(),
             "model":mech.fixture(box),"source":fw.source()}
    refs={}
    with Bridge(root/"project.sqlite") as b:
        def approve(role,r):
            need(b.latest(role) is None,"premature publication: "+role)
            need(b.approve(r.tx,r.approval)==1,"unexpected revision: "+role)
            refs[role]=(role,1,r.digest)
        def put(role,data):
            kind,parents=manufacturing.GRAPH[role]
            approve(role,b.stage(role,kind,KINDS[kind],data,expected=0,
                                 inputs={refs[k][0]:refs[k][1] for k in parents}))
        put("design",manufacturing.design_plan(sources,box,fw))
        for role,data in sources.items():
            put(role,data)
        fab_refs={k:refs[k] for k in ("board","project")}
        asm_refs={k:refs[k] for k in ("board","schematic","project")}
        r,_,_=fabrication.NativeFabrication(root,a.kicad_install).stage(b,fab_refs,"fabrication",0)
        approve("fabrication",r)
        r,_,_=assembly.NativeAssembly(root,a.kicad_install).stage(b,asm_refs,"assembly",0)
        approve("assembly",r)
        r,_,_=mech.stage(b,refs["model"],"mechanical",0,review=box)
        approve("mechanical",r)
        r,proof,job=NativeFirmware(root,a.pio,a.core_dir).stage(b,*refs["source"],"hex",0,review=fw)
        approve("hex",r)
        r=stage_bundle(b,job,proof,"source",1,"hex",1,"firmware",0,review=fw)
        approve("firmware",r)
        r,report,_=ElectricalCheck(root,a.kicad_install).stage(b,asm_refs,"electrical",0)
        approve("electrical",r)
        need(report["blocked"],"known diagnostic findings disappeared")
        r,meta=manufacturing.stage_candidate(b,refs,"candidate",0,box=box,fw=fw)
        need(meta["manufacturing_authorized"] is False and meta["summary"]["electrical"]["blocked"],
             "diagnostic package incorrectly cleared")
        def export(name):
            return manufacturing.export_candidate(b,root,name,refs,"candidate",1,r.digest,box=box,fw=fw)
        try:
            export("unapproved.zip")
        except ContractError:
            need(not (root/"unapproved.zip").exists(),"unapproved file published")
        else:
            raise RuntimeError("unapproved export accepted")
        need(b.approve(r.tx,r.approval)==1,"candidate revision")
        out=export("manufacturing-candidate.zip")
        need(out["sha256"]==r.digest and (root/"manufacturing-candidate.zip").read_bytes()==b.read("candidate",1),
             "candidate export mismatch")
        export("manufacturing-candidate.zip")
        (root/"conflict.zip").write_bytes(b"existing")
        try:
            export("conflict.zip")
        except ContractError:
            need((root/"conflict.zip").read_bytes()==b"existing","conflict overwritten")
        else:
            raise RuntimeError("conflicting file overwritten")
        candidate=("candidate",1,r.digest)
        rr,assessment=readiness.stage_report(b,refs,candidate,{},"readiness",0,box=box,fw=fw)
        need(assessment["gates"]["package_integrity"]["status"]=="pass","integrity gate failed")
        need(assessment["gates"]["electrical_rules"]["status"]=="blocked","electrical findings lost")
        need(assessment["manufacturing_authorized"] is False,"invalid clearance")
        review_ref=("readiness",1,rr.digest)
        need(b.approve(rr.tx,rr.approval)==1,"readiness approval")
        readiness.export_report(b,root,"readiness.json",refs,candidate,{},review_ref,box=box,fw=fw)
        # A new source plan invalidates all descendant packages, even if their
        # approved bytes remain present in the durable database.
        new_sources=dict(sources,source=AVRFixture(2).source())
        changed=b.stage("design","design-review","estudio",
                        manufacturing.design_plan(new_sources,box,AVRFixture(2)),expected=1)
        need(b.approve(changed.tx,changed.approval)==2,"new source plan")
        try:
            export("stale.zip")
        except ContractError:
            need(not (root/"stale.zip").exists(),"stale file published")
        else:
            raise RuntimeError("stale candidate exported")
        try:
            readiness.export_report(b,root,"stale-readiness.json",refs,candidate,{},review_ref,box=box,fw=fw)
        except ContractError:
            need(not (root/"stale-readiness.json").exists(),"stale readiness published")
        else:
            raise RuntimeError("stale readiness export accepted")
        (root/"proof.json").write_text(json.dumps({"candidate_sha256":r.digest,"manifest":meta,
             "unapproved_rejected":True,"overwrite_rejected":True,"stale_rejected":True,
             "native_firmware":proof},indent=2))
    print("E6D real three-engine unified package and non-authorization gates passed",flush=True)

if __name__=="__main__":
    main()
