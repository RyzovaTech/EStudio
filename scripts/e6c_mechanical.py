"""Two native FCStd box revisions, actual STEP/STL export and guarded ZIP."""
import argparse
import json
from pathlib import Path
from estudio.bridge import Bridge
from estudio.core import ContractError
from estudio.mechanical import BoxReview,NativeMechanical,export_candidate

def need(value,message):
    if not value:
        raise RuntimeError(message)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--freecad-source",type=Path,required=True)
    a=p.parse_args()
    a.root.mkdir(parents=True,exist_ok=False)
    native=NativeMechanical(a.root,a.freecad_source)
    evidence=[]
    with Bridge(a.root/"project.sqlite") as b:
        for rev,review in enumerate((BoxReview(40,25,3),BoxReview(50,25,4)),1):
            src=b.stage("part","enclosure","freecad",native.fixture(review),expected=rev-1)
            need(b.approve(src.tx,src.approval)==rev,"source revision")
            ref=("part",rev,src.digest)
            if rev==2:
                try:
                    export_candidate(b,a.root,"stale.zip","candidate",1,prior,old_ref,old_review)
                except ContractError:
                    need(not (a.root/"stale.zip").exists(),"stale export published")
                else:
                    raise RuntimeError("stale export accepted")
            r,meta,job=native.stage(b,ref,"candidate",rev-1,review=review)
            name=f"mechanical-{rev}.zip"
            try:
                export_candidate(b,a.root,name,"candidate",rev,r.digest,ref,review)
            except ContractError:
                need(not (a.root/name).exists(),"premature publication")
            else:
                raise RuntimeError("unapproved export accepted")
            need(b.approve(r.tx,r.approval)==rev,"candidate revision")
            out=export_candidate(b,a.root,name,"candidate",rev,r.digest,ref,review)
            need(out["sha256"]==r.digest and (a.root/name).read_bytes()==b.read("candidate",rev),"export mismatch")
            export_candidate(b,a.root,name,"candidate",rev,r.digest,ref,review)
            prior,old_ref,old_review=r.digest,ref,review
            evidence.append({"revision":rev,"job":job.name,"sha256":r.digest,"manifest":meta})
            (a.root/"proof.json").write_text(json.dumps(evidence,indent=2))
        need(evidence[0]["manifest"]["mesh"]["volume_mm3"]!=evidence[1]["manifest"]["mesh"]["volume_mm3"],"unchanged geometry")
    print("E6C actual FreeCAD STEP/STL, box oracle and guarded export passed",flush=True)

if __name__=="__main__":
    main()
