# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Reproduce E8B-01 using actual native KiCad outputs, then verify correction."""
import argparse
import json
from pathlib import Path
import shutil
from estudio.workspace_service import Workspace
from estudio.core import ContractError
from estudio.bridge import digest

def main():
    p=argparse.ArgumentParser()
    for key in ("root","kicad-install","kicad-source"):
        p.add_argument("--"+key,type=Path,required=True)
    a=p.parse_args()
    a.root.mkdir(parents=True,exist_ok=False)
    root=a.root.resolve()
    fixture=a.kicad_source/"qa/data/cli/basic_test"
    for ext in ("kicad_pcb","kicad_pro","kicad_sch"):
        shutil.copyfile(fixture/("basic_test."+ext),root/("board."+ext))
    w=Workspace(root,kicad=a.kicad_install)
    def stage(action,params):
        w.stage(action,params)
        r=w.inspect()["pending"][0]
        w.decide(r["tx"],r["approval"],True)
    for key,ext in (("board","kicad_pcb"),("project","kicad_pro"),("schematic","kicad_sch")):
        stage("stage-"+key,{"path":"board."+ext})
    for action in ("electrical","fabrication","assembly"):
        stage(action,{})
    w.stage("export-fabrication",{"output":"approved.zip"})
    before=digest((root/"approved.zip").read_bytes())
    with (root/"board.kicad_pcb").open("ab") as f:
        f.write(b"\n")
    w=Workspace(root,kicad=a.kicad_install)
    state=w.inspect()
    assert {"board","electrical","fabrication","assembly"}<=set(state["impact"]["board.kicad_pcb"])
    assert all(r["state"]=="saved source changed" for r in state["artifacts"]
               if r["id"] in ("board","electrical","fabrication","assembly"))
    for action in ("export-fabrication","export-assembly"):
        try:
            w.stage(action,{"output":"blocked.zip"})
        except ContractError as exc:
            assert "saved source freshness blocked" in str(exc)
        else:
            raise RuntimeError("E8B-01 reproduced: stale saved source export accepted")
        assert not (root/"blocked.zip").exists()
    assert digest((root/"approved.zip").read_bytes())==before
    stage("stage-board",{"path":"board.kicad_pcb"})
    after=w.inspect()
    assert {r["id"]:r["journal_state"] for r in after["artifacts"]}["fabrication"]=="stale"
    stage("fabrication",{})
    w.stage("export-fabrication",{"output":"regenerated.zip"})
    assert (root/"regenerated.zip").is_file()
    (root/"proof.json").write_text(json.dumps({"audit_finding":"E8B-01",
        "saved_edit_detected":True,"restart_preserved":True,"old_exports_blocked":True,
        "original_export_preserved":True,"regenerated_export_pass":True,
        "before_approval":state,"after_board_approval":after,"final":w.inspect()},indent=2))
    print("E8C.1-C.2 native saved-file freshness regression passed",flush=True)

if __name__=="__main__":
    main()
