"""Native BOM and placement from vendored KiCad fixture, with changed placement."""
import argparse
import json
from pathlib import Path
from estudio.bridge import Bridge
from estudio.core import ContractError
from estudio.assembly import NativeAssembly,ROLES,xml_inventory,export_candidate


def need(value,message):
    if not value:
        raise RuntimeError(message)


def main():
    p=argparse.ArgumentParser()
    for key in ("root","kicad-install","kicad-source"):
        p.add_argument("--"+key,type=Path,required=True)
    a=p.parse_args()
    a.root.mkdir(parents=True,exist_ok=False)
    fixture=a.kicad_source/"qa/data/cli/basic_test"
    names={"schematic":"basic_test.kicad_sch","board":"basic_test.kicad_pcb","project":"basic_test.kicad_pro"}
    src={role:(fixture/name).read_bytes() for role,name in names.items()}
    oracle=xml_inventory((fixture/"basic_test.netlist.kicadxml").read_bytes())
    native=NativeAssembly(a.root,a.kicad_install)
    evidence=[]
    with Bridge(a.root/"project.sqlite") as b:
        def put(role,data,expected=0):
            r=b.stage(role,ROLES[role],"kicad",data,expected=expected)
            need(b.approve(r.tx,r.approval)==expected+1,"input revision")
            return role,expected+1,r.digest
        inputs={k:put(k,v) for k,v in src.items()}
        for rev in (1,2):
            if rev==2:
                old=dict(inputs)
                changed=src["board"].replace(b"(at 198 145 -90)",b"(at 198.5 145 -90)",1)
                need(changed!=src["board"],"placement fixture anchor missing")
                inputs["board"]=put("board",changed,1)
                try:
                    export_candidate(b,a.root,"stale.zip","assembly",1,prior,old)
                except ContractError:
                    need(not (a.root/"stale.zip").exists(),"stale output published")
                else:
                    raise RuntimeError("stale export accepted")
            r,meta,job=native.stage(b,inputs,"assembly",rev-1)
            need(xml_inventory((job/"netlist.xml").read_bytes())==oracle,"native inventory differs from reference")
            validation=meta["validation"]
            need(validation["bom_components"]==9 and validation["placed_components"]==5,
                 "unexpected BOM/placement counts")
            need(validation["not_placed"]==["J1","J2","J3","J4"],"test-point exclusions lost")
            name=f"assembly-{rev}.zip"
            try:
                export_candidate(b,a.root,name,"assembly",rev,r.digest,inputs)
            except ContractError:
                need(not (a.root/name).exists(),"unapproved output published")
            else:
                raise RuntimeError("unapproved export accepted")
            need(b.approve(r.tx,r.approval)==rev,"package revision")
            out=export_candidate(b,a.root,name,"assembly",rev,r.digest,inputs)
            need(out["sha256"]==r.digest and (a.root/name).read_bytes()==b.read("assembly",rev),"export mismatch")
            export_candidate(b,a.root,name,"assembly",rev,r.digest,inputs)
            if rev==2:
                old_meta=evidence[0]["manifest"]["members"]
                need(meta["members"]["placement.csv"]["sha256"]!=old_meta["placement.csv"]["sha256"],
                     "changed location did not affect native placement")
                need(meta["members"]["bom.csv"]["sha256"]==old_meta["bom.csv"]["sha256"],
                     "placement edit unexpectedly changed BOM")
            prior=r.digest
            evidence.append({"revision":rev,"sha256":r.digest,"job":job.name,"manifest":meta})
            (a.root/"proof.json").write_text(json.dumps(evidence,indent=2))
    print("E6B native BOM/placement, source oracle and revision/export gates passed",flush=True)


if __name__=="__main__":
    main()
