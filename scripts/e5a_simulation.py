"""Actual vendored ngspice qualification, two approved circuit revisions."""
import argparse
import json
from pathlib import Path
from estudio.bridge import Bridge
from estudio.core import ContractError
from estudio.simulation import Divider, NativeSimulation


def need(condition,message):
    if not condition:
        raise RuntimeError(message)


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--ngspice",type=Path,required=True)
    a=p.parse_args()
    a.root.mkdir(parents=True,exist_ok=False)
    adapter=NativeSimulation(a.root,a.ngspice)
    proof=[]
    with Bridge(a.root/"project.sqlite") as b:
        for r,review in enumerate((Divider(10,1000,1000),Divider(10,1000,3000)),1):
            inp=b.stage("circuit","spice-deck","estudio",review.deck(),expected=r-1)
            need(b.approve(inp.tx,inp.approval)==r,"deck revision mismatch")
            if r==2:
                try:
                    b.stage("stale-result","simulation","ngspice",b.read("result",1),expected=0,inputs={"circuit":1})
                except ContractError as exc:
                    need("stale input" in str(exc),"unexpected stale rejection")
                else:
                    raise RuntimeError("stale result accepted")
            out,values,path=adapter.stage(b,"circuit",r,inp.digest,"result",r-1,review=review)
            previous=b.latest("result")
            need((previous["rev"] if previous else 0)==r-1,"published before approval")
            need(b.approve(out.tx,out.approval)==r,"result revision mismatch")
            need(b.read("result",r)==(path/"result.raw").read_bytes(),"native bytes mismatch")
            proof.append({"revision":r,"input_sha256":inp.digest,"result_sha256":out.digest,
                          "native_values":values,"expected":review.expected(),"job":path.name})
            (a.root/"proof.json").write_text(json.dumps(proof,indent=2))
        need(len(proof)==2,"missing analysis")
    print("E5A native ngspice operating point, independent numerical oracle and revision gate passed",flush=True)


if __name__=="__main__":
    main()
