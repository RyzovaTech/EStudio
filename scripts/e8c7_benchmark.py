# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Native two-layer revision-change comparison, not a human productivity trial."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
from estudio.workspace_service import Workspace
from estudio.bridge import digest
from estudio.core import ContractError
from estudio.fabrication import LAYERS

def main():
    p=argparse.ArgumentParser()
    for k in ("root","kicad-install","kicad-source"):
        p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    a.root.mkdir(parents=True,exist_ok=False)
    root=a.root.resolve()
    upstream=a.kicad_source/"qa/data/cli/basic_test"
    direct=root/"manual"
    coordinated=root/"workspace"
    for folder in (direct,coordinated):
        folder.mkdir()
        for ext in ("kicad_pcb","kicad_sch","kicad_pro"):
            shutil.copyfile(upstream/("basic_test."+ext),folder/("board."+ext))
    cli=a.kicad_install/"bin/kicad-cli"
    env=dict(os.environ,LC_ALL="C",LD_LIBRARY_PATH=str(a.kicad_install/"lib"))
    def manual_export(rev):
        start=time.monotonic()
        dest=direct/("output-"+str(rev))
        dest.mkdir()
        for layer in LAYERS:
            sub=dest/layer
            sub.mkdir()
            subprocess.run([str(cli),"pcb","export","gerbers","--layers",layer,"-o",str(sub)+"/",
                            str(direct/"board.kicad_pcb")],env=env,cwd=direct,check=True,timeout=180)
        sub=dest/"drill"
        sub.mkdir()
        subprocess.run([str(cli),"pcb","export","drill","--format","excellon","--drill-origin","absolute",
                        "--excellon-units","mm","--excellon-zeros-format","decimal","-o",str(sub)+"/",
                        str(direct/"board.kicad_pcb")],env=env,cwd=direct,check=True,timeout=180)
        return time.monotonic()-start
    w=Workspace(coordinated,kicad=a.kicad_install)
    def approved(action,params):
        w.stage(action,params)
        r=w.inspect()["pending"][0]
        assert r["preview"] is not None
        w.decide(r["tx"],r["approval"],True)
    def integrated_export(rev):
        approved("fabrication",{})
        w.stage("export-fabrication",{"output":"output-"+str(rev)+".zip"})
    t=time.monotonic()
    approved("stage-board",{"path":"board.kicad_pcb"})
    approved("stage-project",{"path":"board.kicad_pro"})
    integrated_export(1)
    first=time.monotonic()-t
    m1=manual_export(1)
    ledger=digest((direct/"board.kicad_pcb").read_bytes())
    for folder in (direct,coordinated):
        board=folder/"board.kicad_pcb"
        old=board.read_bytes()
        changed=old.replace(b"(via (at 200 148) (size 0.8) (drill 0.4)",
                            b"(via (at 200 148) (size 0.8) (drill 0.5)",1)
        assert changed!=old
        board.write_bytes(changed)
    t=time.monotonic()
    manual_detected=ledger!=digest((direct/"board.kicad_pcb").read_bytes())
    manual_check=time.monotonic()-t
    t=time.monotonic()
    try:
        w.stage("export-fabrication",{"output":"stale.zip"})
    except ContractError as exc:
        assert "saved source freshness blocked" in str(exc)
    else:
        raise RuntimeError("stale export accepted")
    assert not (coordinated/"stale.zip").exists()
    integrated_check=time.monotonic()-t
    t=time.monotonic()
    approved("stage-board",{"path":"board.kicad_pcb"})
    integrated_export(2)
    second=time.monotonic()-t
    m2=manual_export(2)
    assert manual_detected
    report={"scope":"one native fixture, scripted comparison; no human timing or willingness-to-pay",
            "change":"one actual via drill diameter, 0.4 to 0.5 mm",
            "manual":{"first_export_seconds":m1,"second_export_seconds":m2,"hash_check_seconds":manual_check,
                      "manual_ledger_detected_change":manual_detected},
            "workspace":{"first_import_approve_export_seconds":first,"restage_approve_export_seconds":second,
                         "stale_rejection_seconds":integrated_check,"stale_export_rejected":True},
            "comparability":"same seven layer and drill commands; workspace includes validation, journal and ZIP; manual baseline does not",
            "human_pilot":"not run","commercial_release_authorized":False}
    (root/"benchmark.json").write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))

if __name__=="__main__":
    main()
