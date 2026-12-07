"""Prepare isolated, pre-existing native document fixtures for E2A."""
import argparse
import json
from pathlib import Path
import shutil

def main():
    p=argparse.ArgumentParser()
    p.add_argument("engine",choices=["kicad","freecad"])
    p.add_argument("source",type=Path)
    p.add_argument("build_evidence",type=Path)
    p.add_argument("fixture",type=Path)
    a=p.parse_args()
    src=a.source.resolve()
    out=a.build_evidence.resolve()
    fixture=a.fixture.resolve()
    fixture.mkdir(parents=True,exist_ok=False)
    config=fixture/"config"
    config.mkdir()
    env={"XDG_CONFIG_HOME":str(config),"XDG_CACHE_HOME":str(fixture/"cache"),
         "XDG_DATA_HOME":str(fixture/"data"),"QT_QPA_PLATFORM":"xcb",
         "LIBGL_ALWAYS_SOFTWARE":"1","GDK_BACKEND":"x11"}
    if a.engine=="kicad":
        project=fixture/"ecc83"
        shutil.copytree(src/"demos/ecc83",project,symlinks=True)
        board=project/"ecc83-pp.kicad_pcb"
        exe=out/"install/bin/pcbnew"
        env["LD_LIBRARY_PATH"]=str(out/"install/lib")
        env["KICAD_CONFIG_HOME"]=str(config/"kicad")
        # Provide explicit empty global tables for this standalone board fixture.
        for base in (config/"kicad",config/"kicad/10.0"):
            base.mkdir(parents=True,exist_ok=True)
            (base/"fp-lib-table").write_text("(fp_lib_table (version 7))\n")
            (base/"sym-lib-table").write_text("(sym_lib_table (version 7))\n")
        spec={"name":"KiCad PCB","argv":[str(exe),str(board)],"cwd":str(project),
              "title_pattern":"ecc83-pp.*(PCB|KiCad)|PCB Editor.*ecc83-pp","env":env}
        assert board.is_file() and exe.is_file()
    else:
        doc=fixture/"EngineBlock.FCStd"
        shutil.copy2(src/"data/examples/EngineBlock.FCStd",doc)
        exe=src/"build/release/bin/FreeCAD"
        spec={"name":"FreeCAD","argv":["pixi","run","--locked",str(exe),str(doc)],
              "cwd":str(src),"title_pattern":"EngineBlock|Engine Block","env":env}
        assert doc.is_file() and exe.is_file()
    (fixture/"spec.json").write_text(json.dumps([spec],indent=2)+"\n")

if __name__=="__main__":
    main()
