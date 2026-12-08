"""E2CDE real-editor acceptance proof; only disposable qualification files."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import time
import tkinter as tk
from tkinter import ttk
import uuid
import xml.etree.ElementTree as ET
import zipfile

from Xlib import X, display
from native_host import Session, wait, belongs


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def atomic_json(p, value):
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, indent=2)+"\n")
    tmp.replace(p)


def board_items(p):
    text = p.read_text()
    if not text.lstrip().startswith("(kicad_pcb"):
        raise RuntimeError("invalid native board signature")
    return len(re.findall(r"(?m)^\s*\((?:footprint|segment|via|zone|gr_line|gr_arc|gr_text)\s", text))


def fc_object_label(p, name, expected):
    with zipfile.ZipFile(p) as z:
        if z.testzip() is not None:
            raise RuntimeError("invalid native FreeCAD file")
        doc = ET.fromstring(z.read("Document.xml"))
        objects = [o for o in doc.findall("./ObjectData/Object") if o.get("name")==name]
        if len(objects)!=1:
            return False
        labels = [v.get("value") for prop in objects[0].findall("./Properties/Property[@name='Label']")
                  for v in prop.findall("String")]
        return labels == [expected]


def live_object(probe, path, name, expected):
    state = read_probe(probe)
    return state.get("document")==str(path) and state.get("object_labels",{}).get(name)==expected


def keys(*seq):
    subprocess.run(["xdotool","key","--clearmodifiers","--delay","120",*seq],
                   check=True,timeout=15)


def clipboard_set(text):
    subprocess.run(["xclip","-selection","clipboard","-i"],
        input=text.encode(),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
        check=True,timeout=10)


def clipboard_read():
    return subprocess.check_output(["xclip","-selection","clipboard","-o"],timeout=10).decode("utf-8","replace")


def focus(s, root, click=False):
    s.activate(root)
    if click:
        g=s.window.get_geometry()
        subprocess.run(["xdotool","mousemove","--window",str(s.window.id),
            str(g.width//2),str(g.height//2),"click","1"],check=True,timeout=10)
    root.update()
    # Keep the acceptance gate after the actual pointer interaction; do not
    # force focus a second time to conceal an unintended focus transfer.
    wait(root,s.owns_focus,10,"focus belongs to selected editor after input")
    print(f"Native focus verified: {s.spec['name']} window={s.window.id}",flush=True)


def launch(s, root):
    s.frame.master.select(s.frame)
    root.update()
    s.start()
    wait(root,s.attach,120,s.spec["name"]+" native window")
    root.update()
    s.resize()
    return s.snapshot()


def close(s, root):
    s.frame.master.select(s.frame)
    root.update()
    s.close_request()
    wait(root,lambda:s.process.poll() is not None,45,s.spec["name"]+" clean shutdown")
    if s.process.returncode != 0:
        raise RuntimeError("nonzero native close")
    s.window=None
    s.log.close()


def freecad_boot(spec, fixture, probe):
    """Use the real GUI's supported FCMacro entry point; no replacement engine."""
    path=Path(spec["save_fixture"]).resolve()
    macro=fixture/"estudio-probe.FCMacro"
    # A GUI-native observer reports actual document, clipboard and focus state.
    # It never edits or saves; edit commands must arrive through the native console.
    macro.write_text(
        "import FreeCAD as App, FreeCADGui as Gui, json, os\n"
        "from PySide import QtCore, QtWidgets\n"
        "d=App.openDocument("+repr(str(path))+")\n"
        "Gui.activeDocument().activeView().fitAll()\n"
        "def observe():\n"
        "    try:\n"
        "        m=Gui.getMainWindow()\n"
        "        c=m.findChild(QtWidgets.QPlainTextEdit,'Python console')\n"
        "        w=QtWidgets.QApplication.focusWidget()\n"
        "        q=QtWidgets.QApplication.activeModalWidget()\n"
        "        a=App.ActiveDocument\n"
        "        data={'document':a.FileName if a else '', 'label':a.Label if a else '', "
        "'objects':[o.Name for o in a.Objects] if a else [], "
        "'object_labels':{o.Name:o.Label for o in a.Objects} if a else {}, "
        "'focus':w.objectName() if w else '', 'console_visible':bool(c and c.isVisible()), "
        "'modal':q.windowTitle() if q else '', "
        "'clipboard':QtWidgets.QApplication.clipboard().text()[:4096]}\n"
        "        target="+repr(str(probe))+"\n"
        "        with open(target+'.tmp','w') as f: json.dump(data,f)\n"
        "        os.replace(target+'.tmp',target)\n"
        "    except Exception as e: App.Console.PrintError(str(e)+'\\n')\n"
        "def show_console():\n"
        "    c=Gui.getMainWindow().findChild(QtWidgets.QPlainTextEdit,'Python console')\n"
        "    if c:\n"
        "        dock=c.parentWidget()\n"
        "        while dock and not isinstance(dock,QtWidgets.QDockWidget): dock=dock.parentWidget()\n"
        "        if not dock: raise RuntimeError('native Python console dock unavailable')\n"
        "        dock.setFloating(False)\n"
        "        if not dock.isVisible(): dock.toggleViewAction().trigger()\n"
        "        dock.raise_(); c.show(); c.setFocus()\n"
        "QtCore.QTimer.singleShot(1500,show_console)\n"
        "estudio_probe_timer=QtCore.QTimer(Gui.getMainWindow())\n"
        "estudio_probe_timer.timeout.connect(observe)\n"
        "estudio_probe_timer.start(200)\n"
    )
    spec["argv"][-1]=str(macro)


def read_probe(p):
    try:
        return json.loads(p.read_text())
    except (OSError,ValueError):
        return {}


def console(s, root, probe, command):
    focus(s,root)
    # Native Qt console has focus after its startup macro. If the focus was
    # restored to the main window, click the bottom console region.
    if read_probe(probe).get("focus")!="Python console":
        g=s.window.get_geometry()
        subprocess.run(["xdotool","mousemove","--window",str(s.window.id),
            str(g.width//2),str(g.height-60),"click","1"],check=True,timeout=10)
    wait(root,lambda:read_probe(probe).get("focus")=="Python console",15,"FreeCAD console focus")
    if len(command)>4096:
        raise RuntimeError("test console command exceeds observer bound")
    clipboard_set(command)
    wait(root,lambda:read_probe(probe).get("clipboard")==command,10,"native Qt clipboard receipt")
    keys("ctrl+v","Return")


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--spec",type=Path,required=True)
    ap.add_argument("--evidence",type=Path,required=True)
    args=ap.parse_args()
    evidence=args.evidence.resolve()
    evidence.mkdir(parents=True,exist_ok=True)
    specs={s["name"]:s for s in json.loads(args.spec.read_text())}
    if set(specs)!={"KiCad PCB","FreeCAD"}:
        raise RuntimeError("two actual engine specs required")
    kspec,fspec=specs["KiCad PCB"],specs["FreeCAD"]
    board=Path(kspec["argv"][-1]).resolve()
    fc=Path(fspec["save_fixture"]).resolve()
    if board.name!="ecc83-pp.kicad_pcb" or fc.name!="EngineBlock.FCStd" or \
       board.parent.parent.name!="e2a-fixture" or fc.parent.name!="e2a-fixture":
        raise RuntimeError("not disposable native test documents")
    probe=evidence/"freecad-live.json"
    freecad_boot(fspec,fc.parent,probe)
    root=tk.Tk()
    root.title("Estudio — E2CDE native document acceptance")
    root.geometry("1100x780")
    notebook=ttk.Notebook(root)
    notebook.pack(fill="both",expand=True)
    conn=display.Display()
    k=Session(notebook,conn,kspec,evidence)
    f=Session(notebook,conn,fspec,evidence)
    proof={}
    try:
        proof["initial_kicad"]=launch(k,root)
        proof["initial_freecad"]=launch(f,root)
        wait(root,lambda:read_probe(probe).get("document")==str(fc)
             and read_probe(probe).get("console_visible"),45,"FreeCAD native observer")
        # E2C/D: actual native KiCad selection, clipboard copy, delete, save.
        start_count=board_items(board)
        start_hash=digest(board)
        peer_hash=digest(fc)
        if start_count<=0:
            raise RuntimeError("empty initial PCB")
        focus(k,root,click=True)
        keys("Escape","Escape","ctrl+a")
        sentinel="ESTUDIO_CLIPBOARD_"+uuid.uuid4().hex
        clipboard_set(sentinel)
        keys("ctrl+c")
        def copied():
            try:
                data=clipboard_read()
                return data if data!=sentinel and re.search(r"\((?:kicad_pcb|footprint|segment|via|zone|gr_line|gr_text)\b",data) else False
            except (subprocess.SubprocessError,UnicodeError):
                return False
        payload=wait(root,copied,15,"native KiCad clipboard data")
        keys("Delete","ctrl+s")
        wait(root,lambda:digest(board)!=start_hash and board_items(board)<start_count,45,"native PCB deletion saved")
        deleted_count=board_items(board)
        if digest(fc)!=peer_hash or f.process.poll() is not None:
            raise RuntimeError("PCB edit changed peer document or killed peer")
        proof["E2C_kicad_edit"]={"before":start_count,"after_delete":deleted_count,
                                "before_sha256":start_hash,"saved_sha256":digest(board)}
        proof["E2D_kicad_copy"]={"bytes":len(payload.encode()),"sha256":hashlib.sha256(payload.encode()).hexdigest()}
        close(k,root)
        proof["kicad_reopen"]=launch(k,root)
        if board_items(board)!=deleted_count:
            raise RuntimeError("native PCB reopened with unexpected persisted objects")
        # Restore copied native objects through actual paste/place and save.
        focus(k,root,click=True)
        keys("Escape","Escape")
        clipboard_set(payload)
        keys("ctrl+v")
        time.sleep(.8)
        subprocess.run(["xdotool","click","1"],check=True,timeout=10)
        keys("Escape","Escape","ctrl+s")
        wait(root,lambda:board_items(board)>deleted_count,45,"native PCB paste saved")
        proof["E2D_kicad_paste"]={"after_paste":board_items(board),"sha256":digest(board)}
        if digest(fc)!=peer_hash:
            raise RuntimeError("PCB paste changed FreeCAD document")
        # E2C/D: native Qt console paste, real FreeCAD document edit and save.
        marker="Estudio_"+uuid.uuid4().hex[:12]
        # FreeCAD resets the document label from its filename during Restore.
        # Existing object labels, in contrast, belong to the native model.
        original=read_probe(probe).get("object_labels",{})
        candidates=sorted(name for name,label in original.items()
                          if label!=marker and fc_object_label(fc,name,label))
        if not candidates:
            raise RuntimeError("no persisted native object available for edit")
        target=candidates[0]
        board_hash=digest(board)
        before=digest(fc)
        # App.Document.save writes bytes but does not clear Gui::Document's
        # modified flag. Use the real GUI document save, which does both.
        # The vendored example is a disposable copy; explicitly authorize its
        # format upgrade in this isolated test profile only.
        label_cmd=("App.ParamGet('User parameter:BaseApp/Preferences/Document').SetBool('DisableVersionCheckOnSave',True); "
                   "App.ActiveDocument.getObject("+repr(target)+").Label = "+repr(marker)+
                   "; App.ActiveDocument.recompute(); assert Gui.activeDocument().save()")
        console(f,root,probe,label_cmd)
        wait(root,lambda:digest(fc)!=before and fc_object_label(fc,target,marker)
             and live_object(probe,fc,target,marker)
             and not f.current_title().lstrip().startswith("*")
             and not read_probe(probe).get("modal"),45,"FreeCAD GUI save with marker and clean state")
        print(f"FreeCAD native GUI save verified: object {target} label persisted and dirty state cleared",flush=True)
        proof["E2C_freecad_edit"]={"object":target,"old_label":original[target],"label":marker,"before_sha256":before,"saved_sha256":digest(fc),
                                 "clean_gui_title":f.current_title()}
        proof["E2D_freecad_clipboard"]={"command_sha256":hashlib.sha256(label_cmd.encode()).hexdigest(),"native_focus":read_probe(probe).get("focus")}
        if digest(board)!=board_hash or k.process.poll() is not None:
            raise RuntimeError("FreeCAD edit changed PCB or killed peer")
        # Reopen the actual saved model, not merely a matching window title.
        persisted=digest(fc)
        close(f,root)
        if digest(fc)!=persisted:
            raise RuntimeError("clean close changed saved FreeCAD bytes")
        probe.unlink(missing_ok=True)
        proof["freecad_reopen"]=launch(f,root)
        wait(root,lambda:live_object(probe,fc,target,marker),45,"reopened native FreeCAD object label")
        if digest(fc)!=persisted or not fc_object_label(fc,target,marker):
            raise RuntimeError("reopen changed persisted model")
        print("FreeCAD reopen verified: same native object and saved bytes",flush=True)
        # E2E: controlled crash after a successful save. Keep other editor alive.
        # A new clean fixture profile on restart intentionally tests persisted
        # state recovery, not recovery of unsaved work.
        saved_hash=digest(fc)
        saved_board=digest(board)
        crashed_pid=f.process.pid
        os.killpg(crashed_pid,signal.SIGKILL)
        f.process.wait(timeout=15)
        if f.process.returncode==0 or digest(fc)!=saved_hash:
            raise RuntimeError("crash did not preserve committed FreeCAD file")
        f.window=None
        f.log.close()
        focus(k,root)
        survivor=k.snapshot()
        if digest(board)!=saved_board:
            raise RuntimeError("peer PCB modified by crash")
        for key in ("XDG_CONFIG_HOME","XDG_CACHE_HOME","XDG_DATA_HOME"):
            fspec["env"][key]=str(fc.parent/("recovery-"+key.lower()))
        probe.unlink(missing_ok=True)
        recovered=launch(f,root)
        wait(root,lambda:live_object(probe,fc,target,marker),45,"recovery saved native object")
        if digest(fc)!=saved_hash or f.process.pid==crashed_pid:
            raise RuntimeError("recovery did not preserve saved document")
        print("FreeCAD saved-state crash recovery verified",flush=True)
        proof["E2E_crash_recovery"]={"crashed_pid":crashed_pid,"new_pid":f.process.pid,
            "persisted_sha256":saved_hash,"surviving_peer":survivor,"recovered":recovered}
        # Invalid native document must not replace the active saved model.
        bad=fc.parent/"invalid.FCStd"
        bad.write_bytes(b"not a FreeCAD document")
        witness=evidence/"invalid-open.json"
        script=("import json\ntry:\n App.openDocument("+repr(str(bad))+")\nexcept Exception as e:\n"
                " open("+repr(str(witness))+",'w').write(json.dumps({'error':str(e),'active':App.ActiveDocument.FileName if App.ActiveDocument else ''}))\n")
        console(f,root,probe,"exec("+repr(script)+")")
        wait(root,lambda:witness.is_file() and bool(read_probe(witness).get("error"))
             and read_probe(witness).get("active")==str(fc)
             and live_object(probe,fc,target,marker),45,"native invalid file rejection")
        if digest(fc)!=saved_hash or digest(board)!=saved_board:
            raise RuntimeError("invalid file changed saved documents")
        proof["E2E_invalid_open"]=read_probe(witness)
        # A native restore/view operation can mark the disposable model dirty.
        # Never silently discard it or clear the flag ourselves. If needed,
        # explicitly save through the same verified GUI API before normal close.
        if f.current_title().lstrip().startswith("*"):
            console(f,root,probe,"App.ParamGet('User parameter:BaseApp/Preferences/Document').SetBool('DisableVersionCheckOnSave',True); assert Gui.activeDocument().save()")
            wait(root,lambda:not f.current_title().lstrip().startswith("*")
                 and not read_probe(probe).get("modal") and fc_object_label(fc,target,marker)
                 and live_object(probe,fc,target,marker),
                 45,"recovered native GUI clean save")
            proof["final_fixture_save"]={"before":saved_hash,"after":digest(fc)}
        close(f,root)
        if digest(board)!=saved_board or not fc_object_label(fc,target,marker):
            raise RuntimeError("final close did not preserve native documents")
        focus(k,root)
        close(k,root)
        proof["clean_close_both"]=True
        atomic_json(evidence/"e2cde-proof.json",proof)
        print("E2CDE actual native edit/save/reopen, clipboard and saved-state crash recovery passed",flush=True)
    except Exception:
        atomic_json(evidence/"partial-proof.json",proof)
        for s in (k,f):
            s.diagnostics()
        raise
    finally:
        for s in (k,f):
            s.dispose_fixture()
        conn.close()
        root.destroy()


if __name__=="__main__":
    main()
