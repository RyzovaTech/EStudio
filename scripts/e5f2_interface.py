"""Native KiCad XML -> bounded RC model -> native ngspice and AVR compiler."""
import argparse
import json
import os
from pathlib import Path
import subprocess
from estudio.bridge import Bridge, KINDS
from estudio.core import ContractError
from estudio.interface import stage_interface,stage_result
from estudio.simulation import NativeSimulation
from estudio.firmware import NativeFirmware
from scripts.e5f2_fixture import schematic,pcb


def need(value,message):
    if not value:
        raise RuntimeError(message)


def main():
    p=argparse.ArgumentParser()
    for arg in ("root","kicad-install","ngspice","pio","core-dir"):
        p.add_argument("--"+arg,type=Path,required=True)
    a=p.parse_args()
    a.root.mkdir(parents=True,exist_ok=False)
    root=a.root.resolve()
    ki=a.kicad_install.resolve()
    sch=root/"fixture.kicad_sch"
    sch.write_bytes(schematic())
    board=pcb()
    (root/"fixture.kicad_pcb").write_bytes(board)
    xml=root/"fixture.xml"
    with (root/"netlist.log").open("w") as log:
        subprocess.run([str(ki/"bin/kicad-cli"),"sch","export","netlist","--format=kicadxml",
                        "-o",str(xml),str(sch)],cwd=root,
                       env=dict(os.environ,LD_LIBRARY_PATH=str(ki/"lib"),LC_ALL="C"),
                       stdout=log,stderr=subprocess.STDOUT,check=True,timeout=180)
    need(sch.read_bytes()==schematic(),"source changed")
    with Bridge(root/"project.sqlite") as b:
        def publish(key,kind,data,inputs=None,expected=0):
            r=b.stage(key,kind,KINDS[kind],data,expected=expected,inputs=inputs)
            need(b.approve(r.tx,r.approval)==expected+1,"revision mismatch")
            return r.digest
        inputs={"schematic":("sch",1,publish("sch","schematic",sch.read_bytes())),
                "board":("pcb",1,publish("pcb","pcb",board)),
                "netlist":("net",1,publish("net","netlist",xml.read_bytes(),{"sch":1}))}
        review,rc,fw=stage_interface(b,inputs,"interface",0,number=1)
        need(b.latest("interface") is None,"premature approval")
        need(b.approve(review.tx,review.approval)==1,"interface revision")
        ds=publish("deck","spice-deck",rc.deck(),{"interface":1})
        fs=publish("source","firmware-source",fw.source(),{"interface":1})
        wave,points,sim_job=NativeSimulation(root,a.ngspice).stage(b,"deck",1,ds,"wave",0,review=rc)
        need(b.approve(wave.tx,wave.approval)==1,"wave revision")
        hx,proof,job=NativeFirmware(root,a.pio,a.core_dir).stage(b,"source",1,fs,"hex",0,review=fw)
        need(b.approve(hx.tx,hx.approval)==1,"firmware revision")
        elf=job/".pio/build/uno/firmware.elf"
        dis=subprocess.check_output([str(a.core_dir/"packages/toolchain-atmelavr/bin/avr-objdump"),"-d",str(elf)],text=True,timeout=60)
        (root/"firmware-disassembly.txt").write_text(dis)
        result=stage_result(b,"interface",1,"deck",1,"wave",1,"source",1,"hex",1,"result",0,
                            rc=rc,fw=fw,disassembly=dis)
        need(b.latest("result") is None,"premature result publication")
        b.approve(result.tx,result.approval)
        (root/"result.json").write_bytes(b.read("result",1))
        # Change an actual PCB value without changing topology; reject the mismatch
        # and invalidate all dependent results even with otherwise valid native bytes.
        bad=board.replace(b'(fp_text value "1000"',b'(fp_text value "2000"',1)
        need(bad!=board,"negative anchor missing")
        inputs["board"]=("pcb",2,publish("pcb","pcb",bad,expected=1))
        try:
            stage_interface(b,inputs,"interface",1,number=2)
        except ContractError as exc:
            need("value mismatch" in str(exc),"wrong mismatch reason")
        else:
            raise RuntimeError("wrong PCB component value accepted")
        try:
            stage_result(b,"interface",1,"deck",1,"wave",1,"source",1,"hex",1,"result",1,
                         rc=rc,fw=fw,disassembly=dis)
        except ContractError as exc:
            need("stale input" in str(exc),"wrong stale reason")
        else:
            raise RuntimeError("stale result accepted")
        (root/"proof.json").write_text(json.dumps({"native_points":len(points),"firmware":proof,
                  "result_sha256":result.digest,"value_mismatch_rejected":True,
                  "stale_result_rejected":True,"scope":"software-only fixture"},indent=2))
    print("Native schematic, RC simulation and compiled AVR interface mapping passed",flush=True)


if __name__=="__main__":
    main()
