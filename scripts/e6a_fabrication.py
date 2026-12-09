"""Native E6A qualification on the vendored KiCad basic_test board."""
import argparse
import json
from pathlib import Path
from estudio.bridge import Bridge
from estudio.core import ContractError
from estudio.fabrication import NativeFabrication, drill, expected_holes, export_candidate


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
    board=(fixture/"basic_test.kicad_pcb").read_bytes()
    project=(fixture/"basic_test.kicad_pro").read_bytes()
    need(expected_holes(board)==drill((fixture/"basic_test_excellon_default.drl").read_bytes()),
         "upstream drill oracle mismatch")
    native=NativeFabrication(a.root,a.kicad_install)
    evidence=[]
    with Bridge(a.root/"project.sqlite") as b:
        def put(key,kind,data,expected=0):
            r=b.stage(key,kind,"kicad",data,expected=expected)
            rev=b.approve(r.tx,r.approval)
            need(rev==expected+1,"input revision")
            return (key,rev,r.digest)
        inputs={"board":put("board","pcb",board),"project":put("project","kicad-project",project)}
        for rev in (1,2):
            if rev==2:
                changed=board.replace(b"(via (at 200 148) (size 0.8) (drill 0.4)",
                                      b"(via (at 200 148) (size 0.8) (drill 0.5)",1)
                need(changed!=board,"negative anchor missing")
                old=dict(inputs)
                inputs["board"]=put("board","pcb",changed,1)
                try:
                    export_candidate(b,a.root,"stale.zip","candidate",1,prior,old)
                except ContractError:
                    need(not (a.root/"stale.zip").exists(),"stale export written")
                else:
                    raise RuntimeError("stale candidate exported")
            r,meta,job=native.stage(b,inputs,"candidate",rev-1)
            need(meta["drill_hits"]==4,"wrong hole count")
            name=f"candidate-{rev}.zip"
            try:
                export_candidate(b,a.root,name,"candidate",rev,r.digest,inputs)
            except ContractError:
                need(not (a.root/name).exists(),"unapproved export written")
            else:
                raise RuntimeError("unapproved candidate exported")
            need(b.approve(r.tx,r.approval)==rev,"candidate approval")
            out=export_candidate(b,a.root,name,"candidate",rev,r.digest,inputs)
            need(out["sha256"]==r.digest and (a.root/name).read_bytes()==b.read("candidate",rev),
                 "export integrity")
            export_candidate(b,a.root,name,"candidate",rev,r.digest,inputs)
            if rev==2:
                need(meta["members"]["holes.drl"]["sha256"]!=evidence[0]["manifest"]["members"]["holes.drl"]["sha256"],
                     "changed drill did not affect output")
            prior=r.digest
            evidence.append({"revision":rev,"candidate_sha256":r.digest,"job":job.name,"manifest":meta})
            (a.root/"proof.json").write_text(json.dumps(evidence,indent=2))
    print("E6A native Gerber and round-via Excellon export, independent oracle and approval gate passed",flush=True)


if __name__=="__main__":
    main()
