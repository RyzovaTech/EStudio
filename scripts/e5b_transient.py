"""Native transient qualification, with independent numerical and revision gates."""
import argparse
import json
from pathlib import Path
from estudio.bridge import Bridge
from estudio.core import ContractError
from estudio.simulation import NativeSimulation
from estudio.transient import RCTransient, waveform_svg


def need(value,message):
    if not value:
        raise RuntimeError(message)


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--ngspice",type=Path,required=True)
    a=p.parse_args()
    a.root.mkdir(parents=True,exist_ok=False)
    native=NativeSimulation(a.root,a.ngspice)
    evidence=[]
    with Bridge(a.root/"project.sqlite") as b:
        for rev,review in enumerate((RCTransient(10,1000,1e-6),RCTransient(5,2200,2.2e-6)),1):
            deck=b.stage("rc","spice-deck","estudio",review.deck(),expected=rev-1)
            need(b.approve(deck.tx,deck.approval)==rev,"source revision")
            receipt,points,job=native.stage(b,"rc",rev,deck.digest,"wave",rev-1,review=review)
            old=b.latest("wave")
            need((old["rev"] if old else 0)==rev-1,"published before approval")
            if rev==2:
                try:
                    b.stage("stale","simulation","ngspice",b.read("wave",1),expected=0,inputs={"rc":1})
                except ContractError as exc:
                    need("stale input" in str(exc),"wrong stale rejection")
                else:
                    raise RuntimeError("stale accepted")
            need(b.approve(receipt.tx,receipt.approval)==rev,"result revision")
            raw=b.read("wave",rev)
            need(raw==(job/"result.raw").read_bytes(),"native byte mismatch")
            (a.root/f"waveform-{rev}.svg").write_text(waveform_svg(raw,review))
            evidence.append({"revision":rev,"input_sha256":deck.digest,"raw_sha256":receipt.digest,
                             "samples":len(points),"tau_seconds":review.tau,"last":points[-1],
                             "max_absolute_error_v":max(abs(v-review.expected(t)) for t,v in points)})
            (a.root/"proof.json").write_text(json.dumps(evidence,indent=2))
    print("Native RC transient and validated waveform export passed",flush=True)


if __name__=="__main__":
    main()
