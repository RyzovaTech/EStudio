"""E4A: actual KiCad STEP -> FreeCAD reference model, with revision binding.

Only generated disposable boards, explicit test approval. No user file changes.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import math

from estudio.bridge import Bridge, digest
from estudio.transfer import TransferRoot
from estudio.core import ContractError
from estudio.native_link import NativeLink, GeometryReview, link_status, require


def board(width):
    # Layer IDs match the pinned KiCad example, not legacy KiCad IDs.
    return f'''(kicad_pcb (version 20241229) (generator "pcbnew")
 (general (thickness 1.6)) (paper "A4")
 (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))
 (setup (pad_to_mask_clearance 0))
 (gr_rect (start 100 80) (end {100+width} 105)
  (stroke (width 0.05) (type default)) (fill none) (layer "Edge.Cuts"))
)'''.encode()


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--kicad-install",type=Path,required=True)
    p.add_argument("--freecad-source",type=Path,required=True)
    args=p.parse_args()
    root=args.root.resolve()
    root.mkdir(parents=True,exist_ok=False)
    adapter=NativeLink(root,args.kicad_install,args.freecad_source)
    proof={"scope":"board-only native reference and clearance envelope; no component clearance or fabrication approval","revisions":[]}
    with Bridge(root/"project.sqlite") as bridge, TransferRoot(root) as transfer:
        def publish(path,key,kind,engine,expected,inputs=None):
            receipt=transfer.stage_file(bridge,path,key,kind,engine,expected=expected,inputs=inputs)
            # Explicit test-only approval of generated fixture, not production auto-approval.
            rev=bridge.approve(receipt.tx,receipt.approval)
            require(rev==expected+1,"unexpected native revision")
            return rev,receipt.digest
        for r,width in enumerate((40,50),1):
            name=f"input-{r}.kicad_pcb"
            (root/name).write_bytes(board(width))
            rev,checksum=publish(name,"board","pcb","kicad",r-1)
            if r==2:
                # Prior geometry must not be accepted against updated PCB.
                try:
                    bridge.stage("stale-case","enclosure","freecad",bridge.read("model",1),
                                 expected=0,inputs={"step":1})
                except ContractError as e:
                    require("stale input" in str(e),"unexpected rejection reason")
                    proof["stale_previous_link_rejected"]=True
                else:
                    raise RuntimeError("stale derived model was accepted")
            require(link_status(bridge,"board","step","model")["state"]==("missing" if r==1 else "stale"),
                    "incorrect link status before conversion")
            step_receipt,step_dir=adapter.stage_step(bridge,"board",rev,checksum,"step",r-1,origin=(100,80))
            require(bridge.latest("step") is None if r==1 else bridge.latest("step")["rev"]==r-1,
                    "staging published step before approval")
            step_rev=bridge.approve(step_receipt.tx,step_receipt.approval)
            step_sha=step_receipt.digest
            review=GeometryReview((0,width,-25,0),1.6,2)
            model_receipt,native,model_dir=adapter.stage_model(bridge,"step",step_rev,step_sha,"model",r-1,review=review)
            require(bridge.latest("model") is None if r==1 else bridge.latest("model")["rev"]==r-1,
                    "staging published model before approval")
            model_rev=bridge.approve(model_receipt.tx,model_receipt.approval)
            model_sha=model_receipt.digest
            require(link_status(bridge,"board","step","model")["state"]=="current",
                    "approved link is not current")
            proof["revisions"].append({"board":rev,"board_sha256":checksum,"step":step_rev,
                                       "step_sha256":step_sha,"model":model_rev,"model_sha256":model_sha,
                                       "geometry":native,"step_evidence":step_dir.name,"model_evidence":model_dir.name})
            (root/"proof.json").write_text(json.dumps(proof,indent=2))
        require(proof.get("stale_previous_link_rejected"),"missing stale link proof")
        require(bridge.latest("model")["rev"]==2,"new model missing")
    print("E4A real native STEP export/import, geometry, FCStd reopen and stale revision gate passed",flush=True)


if __name__=="__main__":
    main()
