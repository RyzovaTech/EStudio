"""E4C acceptance: actual panel actions with compiled native editors and adapter.

Test-only generated working copies and explicit button invocations.
"""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tkinter as tk
from tkinter import ttk
from Xlib import display

from estudio.bridge import Bridge,digest
from estudio.link_panel import LinkPanel
from estudio.native_host import Session,wait
from estudio.native_link import NativeLink,require,link_status
from scripts.e4a_live_link import board


def fixture(engine,src,build,dest):
    subprocess.run([sys.executable,"scripts/e2a_fixture.py",engine,str(src),str(build),str(dest)],check=True)
    return json.loads((dest/"spec.json").read_text())[0]


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--kicad-source",type=Path,required=True)
    p.add_argument("--kicad-build",type=Path,required=True)
    p.add_argument("--freecad-source",type=Path,required=True)
    p.add_argument("--freecad-build",type=Path,required=True)
    a=p.parse_args()
    project=a.root.resolve()
    project.mkdir(parents=True,exist_ok=False)
    kspec=fixture("kicad",a.kicad_source,a.kicad_build,project/"ki"/"e2a-fixture")
    fspec=fixture("freecad",a.freecad_source,a.freecad_build,project/"fc"/"e2a-fixture")
    saved=Path(kspec["argv"][-1])
    saved.write_bytes(board(40))
    initial=digest(saved.read_bytes())
    root=tk.Tk()
    root.geometry("1380x900")
    root.title("Estudio — Native workspace and Live Link")
    d=display.Display()
    evidence=project/"evidence"
    evidence.mkdir()
    panel=LinkPanel(root,project,saved.relative_to(project).as_posix(),
                    NativeLink(project,a.kicad_build/"install",a.freecad_source))
    panel.pack(side="right",fill="y")
    notebook=ttk.Notebook(root)
    notebook.pack(side="left",fill="both",expand=True)
    k=Session(notebook,d,kspec,evidence)
    f=Session(notebook,d,fspec,evidence)
    result={}
    def launch(s):
        notebook.select(s.frame)
        root.update()
        s.start()
        wait(root,s.attach,120,s.spec["name"]+" native host")
        root.update()
        s.resize()
        return s.snapshot()
    def close(s):
        notebook.select(s.frame)
        root.update()
        s.save_fixture_if_dirty(root)
        s.close_request()
        wait(root,lambda:s.process.poll() is not None,45,s.spec["name"]+" normal close")
        require(s.process.returncode==0,"native close failed")
        s.window=None
        s.log.close()
    def action(key):
        require(str(panel.buttons[key].cget("state"))=="normal","button disabled: "+key)
        panel.buttons[key].invoke()
        wait(root,lambda:panel.future is None,300,"panel "+key)
        require(panel.last_error is None,str(panel.last_error))
    def state():
        with Bridge(panel.database) as b:
            return link_status(b,"board","step","model")
    def pending(key,rev):
        with Bridge(panel.database) as b:
            rows=b.pending()
            require(len(rows)==1 and rows[0].artifact==key,"wrong staged receipt")
            require(panel.receipt==rows[0] and rows[0].digest in panel.details.get(),"receipt not shown in UI")
            prior=b.latest(key)
            require((prior["rev"] if prior else 0)==rev,"unapproved publication")
    try:
        result["ki_host"]=launch(k)
        action("board")
        pending("board",0)
        action("cancel")
        with Bridge(panel.database) as b:
            require(not b.pending() and b.latest("board") is None,"rejected board was published")
        result["explicit_rejection"]=True
        action("board")
        pending("board",0)
        action("approve")
        action("step")
        pending("step",0)
        action("approve")
        action("model")
        pending("model",0)
        action("approve")
        require(state()["state"]=="current" and "CURRENT" in panel.state_text.get(),"current link not shown")
        action("export")
        exported=project/panel.last_export["path"]
        with Bridge(panel.database) as b:
            require(exported.read_bytes()==b.read("model",1),"approved model export mismatch")
        require(digest(saved.read_bytes())==initial,"source board changed by panel")
        require(k.process.poll() is None,"KiCad died during native transfer")
        # Open only a disposable copy of the exact approved native file.
        target=Path(fspec["save_fixture"])
        shutil.copyfile(exported,target)
        require(target.read_bytes()==exported.read_bytes(),"view copy differs from approved model")
        result["freecad_host"]=launch(f)
        require(k.process.poll() is None,"KiCad peer lost")
        result["approved_model_sha256"]=digest(exported.read_bytes())
        result["current"]=state()
        close(k)
        # Change a closed fixture, not a live native document. E2 covers native edits.
        saved.write_bytes(board(50))
        result["ki_reopen"]=launch(k)
        action("board")
        pending("board",1)
        action("approve")
        require(state()["state"]=="stale" and "STALE" in panel.state_text.get(),"stale state not displayed")
        require(str(panel.buttons["export"].cget("state"))=="disabled","stale model export enabled")
        require(f.process.poll() is None,"mechanical peer lost after source revision")
        require(digest(exported.read_bytes())==result["approved_model_sha256"],"previous approved artifact overwritten")
        result["stale"]=state()
        close(k)
        close(f)
        result["clean_close"]=True
        print("E4C actual workspace panel approval, rejection, native model hosting and stale-link controls passed",flush=True)
    finally:
        (evidence/"panel-proof.json").write_text(json.dumps(result,indent=2))
        for s in (k,f):
            if s.process and s.process.poll() is None:
                s.diagnostics()
            s.dispose_fixture()
        if panel.future is not None:
            try:
                wait(root,lambda:panel.future is None,300,"pending conversion completion")
            except Exception:
                pass
        panel.shutdown()
        d.close()
        root.destroy()


if __name__=="__main__":
    main()
