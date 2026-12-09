"""Joint native E5E fixture: all four engines, one project and review graph."""
import argparse
import json
from pathlib import Path
from estudio.bridge import Bridge, KINDS
from estudio.core import ContractError
from estudio.native_link import NativeLink, GeometryReview, require
from estudio.simulation import NativeSimulation
from estudio.transient import waveform_svg
from estudio.firmware import NativeFirmware
from estudio.firmware_bundle import stage_bundle, validate_bundle
from estudio.workflow import DesignReview, GRAPH, status, stage_review, read_current_review


def approve(b,r,expected):
    prior=b.latest(r.artifact)
    require((prior["rev"] if prior else 0)==expected-1,"publication before approval")
    require(b.approve(r.tx,r.approval)==expected,"unexpected revision")
    return r.digest


def main():
    p=argparse.ArgumentParser()
    for key in ("root","kicad-install","freecad-source","ngspice","pio","core-dir"):
        p.add_argument("--"+key,type=Path,required=True)
    a=p.parse_args()
    a.root.mkdir(parents=True,exist_ok=False)
    link=NativeLink(a.root,a.kicad_install,a.freecad_source)
    sim=NativeSimulation(a.root,a.ngspice)
    fw=NativeFirmware(a.root,a.pio,a.core_dir)
    mapping={k:k for k in GRAPH}
    evidence=[]
    with Bridge(a.root/"project.sqlite") as b:
        for rev,review in enumerate((DesignReview(1,40,10,1000,1000),DesignReview(2,50,5,2200,2200)),1):
            def put(role,data,inputs=None):
                kind,_=GRAPH[role]
                return approve(b,b.stage(role,kind,KINDS[kind],data,expected=rev-1,inputs=inputs),rev)
            put("design",review.payload())
            if rev==2:
                try:
                    read_current_review(b,mapping,"report",1,prior_digest,review=prior_review)
                except ContractError:
                    pass
                else:
                    raise RuntimeError("old workflow review accepted")
            board_sha=put("board",review.board(),{"design":rev})
            step,_=link.stage_step(b,"board",rev,board_sha,"step",rev-1,origin=(100,80))
            approve(b,step,rev)
            model,geometry,_=link.stage_model(b,"step",rev,step.digest,"model",rev-1,
                review=GeometryReview((0,review.width_mm,-25,0),1.6,2))
            approve(b,model,rev)
            circuit_sha=put("circuit",review.circuit().deck(),{"design":rev})
            wave,points,_=sim.stage(b,"circuit",rev,circuit_sha,"wave",rev-1,review=review.circuit())
            approve(b,wave,rev)
            (a.root/f"waveform-{rev}.svg").write_text(waveform_svg(b.read("wave",rev),review.circuit()))
            source_sha=put("source",review.firmware().source(),{"design":rev})
            hx,fw_proof,job=fw.stage(b,"source",rev,source_sha,"hex",rev-1,review=review.firmware())
            approve(b,hx,rev)
            pkg=stage_bundle(b,job,fw_proof,"source",rev,"hex",rev,"package",rev-1,review=review.firmware())
            approve(b,pkg,rev)
            package=b.read("package",rev)
            validate_bundle(package,"source",rev,"hex",rev,review.firmware())
            (a.root/f"firmware-{rev}.zip").write_bytes(package)
            require(status(b,mapping,review)["state"]=="current","joint workflow incomplete")
            report=stage_review(b,mapping,"report",rev-1,review=review)
            approve(b,report,rev)
            raw=read_current_review(b,mapping,"report",rev,report.digest,review=review)
            (a.root/f"review-{rev}.json").write_bytes(raw)
            prior_digest,prior_review=report.digest,review
            evidence.append({"revision":rev,"geometry":geometry,"waveform_points":len(points),
                             "firmware":fw_proof,"review_sha256":report.digest,
                             "stale_review_rejected":rev==2})
            (a.root/"proof.json").write_text(json.dumps(evidence,indent=2))
    print("E5E four native engines, two design revisions, explicit review and stale rejection passed",flush=True)


if __name__=="__main__":
    main()
