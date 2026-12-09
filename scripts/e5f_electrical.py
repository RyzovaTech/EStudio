"""Native electrical QA against the original vendored KiCad basic_test project."""
import argparse
import json
from pathlib import Path
from estudio.bridge import Bridge, digest
from estudio.core import ContractError
from estudio.electrical import ElectricalCheck, ROLES, schematic_pins, groups


def need(value,message):
    if not value:
        raise RuntimeError(message)


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--kicad-install",type=Path,required=True)
    p.add_argument("--kicad-source",type=Path,required=True)
    a=p.parse_args()
    a.root.mkdir(parents=True,exist_ok=False)
    fixture=a.kicad_source/"qa/data/cli/basic_test"
    names={"schematic":"basic_test.kicad_sch","board":"basic_test.kicad_pcb","project":"basic_test.kicad_pro"}
    expected=groups(schematic_pins((fixture/"basic_test.netlist.kicadxml").read_bytes()))
    snapshots={role:(fixture/name).read_bytes() for role,name in names.items()}
    native=ElectricalCheck(a.root,a.kicad_install)
    evidence=[]
    with Bridge(a.root/"project.sqlite") as b:
        inputs={}
        for role,kind in ROLES.items():
            r=b.stage(role,kind,"kicad",snapshots[role],expected=0)
            need(b.approve(r.tx,r.approval)==1,"input revision")
            inputs[role]=(role,1,r.digest)
        for rev in (1,2):
            if rev==2:
                # J1 is the first footprint; deliberately reassign its VCC pad to IN.
                old=b'(net 4 "/VCC") (pinfunction "Pin_1")'
                new=b'(net 5 "/IN") (pinfunction "Pin_1")'
                need(old in snapshots["board"],"negative fixture anchor missing")
                bad=snapshots["board"].replace(old,new,1)
                r=b.stage("board","pcb","kicad",bad,expected=1)
                need(b.approve(r.tx,r.approval)==2,"board revision")
                inputs["board"]=("board",2,r.digest)
                try:
                    b.stage("stale","electrical-report","estudio",b.read("report",1),
                            expected=0,inputs={"board":1})
                except ContractError as exc:
                    need("stale input" in str(exc),"wrong stale rejection")
                else:
                    raise RuntimeError("stale report accepted")
            r,report,job=native.stage(b,inputs,"report",rev-1)
            prior=b.latest("report")
            need((prior["rev"] if prior else 0)==rev-1,"published without approval")
            need(report["erc"]["types"].get("power_pin_not_driven",0)>=2,"known ERC errors missing")
            need(groups(schematic_pins(report["native"]["netlist.xml"].encode()))==expected,
                 "native schematic net partition differs from reference")
            need(report["connectivity"]["match"]==(rev==1),"incorrect board pin mapping")
            need(report["blocked"],"diagnostic fixture incorrectly cleared")
            if rev==2:
                need(report["drc"]["parity"]>evidence[0]["drc_parity"],
                     "native parity did not detect new mismatch")
            need(b.approve(r.tx,r.approval)==rev,"report approval")
            need(digest(b.read("report",rev))==r.digest,"approved report integrity")
            evidence.append({"revision":rev,"report_sha256":r.digest,"job":job.name,
                             "erc":report["erc"],"drc_parity":report["drc"]["parity"],
                             "connectivity":report["connectivity"],"blocked":report["blocked"]})
            (a.root/"proof.json").write_text(json.dumps(evidence,indent=2))
    print("Native ERC/DRC, schematic netlist, pin parity and negative fixture passed",flush=True)


if __name__=="__main__":
    main()
