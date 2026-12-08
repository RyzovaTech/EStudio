"""E2A native X11 editor hosting experiment (Linux/Xvfb, disposable documents only).

The real editor process draws into a child X11 window. This is not a screenshot
or web imitation. No production sandbox, Wayland/Windows/macOS support or
native document transaction guarantee is implied.
"""
import argparse
import hashlib
import zipfile
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import time
import tkinter as tk
from tkinter import ttk
from Xlib import X, Xatom, display, error, protocol


def belongs(pid, leader):
    """Check live process ancestry, not merely a matching window title."""
    seen = set()
    while pid > 1 and pid not in seen:
        if pid == leader:
            return True
        seen.add(pid)
        try:
            status = Path(f"/proc/{pid}/status").read_text()
            pid = int(re.search(r"^PPid:\s+(\d+)", status, re.M).group(1))
        except (OSError, AttributeError, ValueError):
            return False
    return False


class Session:
    def __init__(self, notebook, connection, spec, evidence):
        self.spec, self.d, self.evidence = spec, connection, evidence
        self.frame = ttk.Frame(notebook)
        notebook.add(self.frame, text=spec["name"])
        self.frame.bind("<Configure>", self.resize)
        self.window = None
        self.process = None
        self.old_parent = None
        self.old_geometry = None
        self.log = None

    def start(self):
        env = os.environ.copy()
        env.update(self.spec.get("env", {}))
        self.log = open(self.evidence / (self.spec["name"] + ".log"), "w")
        self.process = subprocess.Popen(self.spec["argv"], cwd=self.spec["cwd"],
            env=env, stdout=self.log, stderr=subprocess.STDOUT, start_new_session=True)

    def candidates(self):
        root = self.d.screen().root
        pid_atom = self.d.intern_atom("_NET_WM_PID")
        name_atom = self.d.intern_atom("_NET_WM_NAME")
        type_atom = self.d.intern_atom("_NET_WM_WINDOW_TYPE")
        normal = self.d.intern_atom("_NET_WM_WINDOW_TYPE_NORMAL")
        result = []
        for w in root.query_tree().children:
            try:
                p = w.get_full_property(pid_atom, Xatom.CARDINAL)
                if p is None or not len(p.value) or not belongs(int(p.value[0]), self.process.pid):
                    continue
                if w.get_attributes().map_state != X.IsViewable or w.get_wm_transient_for():
                    continue
                types = w.get_full_property(type_atom, Xatom.ATOM)
                if types is not None and len(types.value) and normal not in types.value:
                    continue
                n = w.get_full_property(name_atom, X.AnyPropertyType)
                title = n.value.decode("utf-8", "replace") if n is not None and isinstance(n.value, bytes) else (w.get_wm_name() or "")
                if isinstance(title, bytes):
                    title = title.decode("utf-8", "replace")
                result.append((w, str(title), int(p.value[0])))
            except error.XError:
                continue
        return result

    def attach(self):
        if self.process.poll() is not None:
            raise RuntimeError(f"editor exited before hosting: {self.process.returncode}")
        matches = [(w, t, p) for w, t, p in self.candidates()
                   if re.search(self.spec["title_pattern"], t, re.I)]
        if len(matches) != 1:
            return False
        w, title, pid = matches[0]
        self.frame.update_idletasks()
        parent = self.d.create_resource_object("window", self.frame.winfo_id())
        self.old_parent = w.query_tree().parent
        g = w.get_geometry()
        self.old_geometry = (g.x, g.y, g.width, g.height)
        self.window = w
        self.title, self.pid = title, pid
        w.reparent(parent, 0, 0)
        w.map()
        self.resize()
        self.d.sync()
        if w.query_tree().parent.id != parent.id:
            raise RuntimeError("native reparent verification failed")
        print(f"Hosted real editor {self.spec['name']} pid={pid} window={w.id} title={title!r}", flush=True)
        return True

    def resize(self, event=None):
        if self.window is None:
            return
        self.window.configure(x=0, y=0, width=max(1,self.frame.winfo_width()),
                              height=max(1,self.frame.winfo_height()), border_width=0)
        self.d.sync()

    def snapshot(self):
        w = self.window
        if w is None or self.process.poll() is not None:
            raise RuntimeError("editor not running in workspace")
        self.d.sync()
        g = w.get_geometry()
        parent = w.query_tree().parent.id
        size = (self.frame.winfo_width(), self.frame.winfo_height())
        if parent != self.frame.winfo_id() or (g.width,g.height) != size:
            raise RuntimeError("host geometry or parent mismatch")
        if w.get_attributes().map_state != X.IsViewable:
            raise RuntimeError("native editor window is not viewable")
        return {"engine":self.spec["name"], "pid":self.pid, "window":w.id,
                "parent":parent, "title":self.title, "size":list(size)}

    def owns_focus(self):
        """The selected native window or one of its actual X11 descendants."""
        w = self.d.get_input_focus().focus
        seen = set()
        while hasattr(w, "id") and w.id not in seen:
            if self.window is not None and w.id == self.window.id:
                return True
            seen.add(w.id)
            try:
                w = w.query_tree().parent
            except error.XError:
                return False
        return False

    def activate(self, root):
        """Transfer keyboard focus after the host tab has actually mapped.

        Xvfb has no window manager to perform this handoff automatically.
        Native applications still receive normal keyboard and pointer events.
        """
        self.frame.master.select(self.frame)
        root.update()
        self.resize()
        wait(root, lambda: self.window.get_attributes().map_state == X.IsViewable,
             10, "selected native editor mapped")
        self.snapshot()
        if not belongs(self.pid, self.process.pid):
            raise RuntimeError("native editor ownership changed")
        if not self.owns_focus():
            self.window.set_input_focus(X.RevertToParent, X.CurrentTime)
            self.d.sync()
        wait(root, self.owns_focus, 10, "native host focus handoff")
        print(f"Activated {self.spec['name']} focus={self.d.get_input_focus().focus}", flush=True)

    def current_title(self):
        n = self.window.get_full_property(self.d.intern_atom("_NET_WM_NAME"), X.AnyPropertyType)
        if n is not None and isinstance(n.value, bytes):
            return n.value.decode("utf-8","replace")
        title = self.window.get_wm_name() or ""
        return title.decode("utf-8","replace") if isinstance(title, bytes) else str(title)

    def save_fixture_if_dirty(self, root):
        path = self.spec.get("save_fixture")
        if not path:
            return None
        path = Path(path).resolve()
        if path.parent != self.evidence.parent.parent / "e2a-fixture":
            # Fixture is explicitly specified by our disposable proof generator.
            # Require the actual working fixture filename, not an arbitrary path.
            if path.name != "EngineBlock.FCStd" or path.parent.name != "e2a-fixture":
                raise RuntimeError("unexpected fixture save path")
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        if not self.current_title().lstrip().startswith("*"):
            return {"dirty":False,"sha256":before}
        self.window.set_input_focus(X.RevertToParent, X.CurrentTime)
        self.d.sync()
        subprocess.run(["xdotool","key","--clearmodifiers","ctrl+s"],check=True,timeout=10)
        def saved():
            if self.process.poll() is not None:
                raise RuntimeError("editor exited during save")
            if self.current_title().lstrip().startswith("*"):
                return False
            return hashlib.sha256(path.read_bytes()).hexdigest() != before
        wait(root,saved,45,"native FreeCAD fixture save")
        with zipfile.ZipFile(path) as z:
            if "Document.xml" not in z.namelist() or z.testzip() is not None:
                raise RuntimeError("saved FCStd failed native container integrity")
        print("Native FreeCAD fixture saved; dirty title cleared and bytes changed",flush=True)
        return {"dirty":True,"before":before,"after":hashlib.sha256(path.read_bytes()).hexdigest()}

    def diagnostics(self):
        try:
            r = subprocess.run(["xwininfo","-root","-tree"],capture_output=True,text=True,timeout=10)
            (self.evidence/(self.spec["name"]+"-windows.txt")).write_text(r.stdout+r.stderr)
            print("X11 window tree:",r.stdout[-16000:],flush=True)
            if self.log:
                self.log.flush()
                print("Engine output:",Path(self.log.name).read_text(errors="replace")[-10000:],flush=True)
        except Exception as exc:
            print("Diagnostic collection failed:",exc,flush=True)

    def close_request(self):
        if self.window is None or self.process.poll() is not None:
            return
        delete = self.d.intern_atom("WM_DELETE_WINDOW")
        if delete not in (self.window.get_wm_protocols() or []):
            raise RuntimeError("editor does not support WM_DELETE_WINDOW")
        self.window.send_event(protocol.event.ClientMessage(window=self.window,
            client_type=self.d.intern_atom("WM_PROTOCOLS"), data=(32,[delete,X.CurrentTime,0,0,0])))
        self.d.flush()

    def dispose_fixture(self):
        # Only for this expressly disposable qualification process, never live user documents.
        if self.process and self.process.poll() is None:
            try:
                os.killpg(self.process.pid, signal.SIGTERM)
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(self.process.pid, signal.SIGKILL)
                self.process.wait()
            except ProcessLookupError:
                pass
        if self.log:
            self.log.close()


def wait(root, condition, timeout, label):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        root.update()
        value = condition()
        if value:
            return value
        time.sleep(.1)
    raise RuntimeError(f"timeout: {label}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--spec", type=Path, required=True)
    p.add_argument("--evidence", type=Path, required=True)
    p.add_argument("--disposable-proof", action="store_true", required=True)
    p.add_argument("--require-joint", action="store_true")
    args = p.parse_args()
    specs = json.loads(args.spec.read_text())
    if not specs or len({s["name"] for s in specs}) != len(specs):
        raise ValueError("unique fixture sessions required")
    if args.require_joint and {s["name"] for s in specs} != {"KiCad PCB","FreeCAD"}:
        raise RuntimeError("joint proof requires both real engine fixtures")
    args.evidence.mkdir(parents=True,exist_ok=True)
    root = tk.Tk()
    root.title("Estudio — Native Engine Workspace (E2A qualification)")
    root.geometry("1100x780")
    ttk.Label(root,text="ESTUDIO  |  Engineering workspace",padding=12).pack(fill="x")
    notebook = ttk.Notebook(root)
    notebook.pack(fill="both", expand=True)
    d = display.Display()
    sessions = [Session(notebook,d,s,args.evidence) for s in specs]
    results = []
    switches = []
    def check_joint(active):
        active_snapshot = active.snapshot()
        if not re.search(active.spec["title_pattern"],active.current_title(),re.I):
            raise RuntimeError("active native document identity changed")
        peers = []
        for peer in sessions:
            if peer is active:
                continue
            if peer.process is None or peer.process.poll() is not None or peer.window is None:
                raise RuntimeError("peer editor is not alive")
            if peer.window.id == active.window.id or peer.pid == active.pid:
                raise RuntimeError("sessions do not have independent native identity")
            if not belongs(peer.pid,peer.process.pid):
                raise RuntimeError("peer process ownership changed")
            if peer.window.query_tree().parent.id != peer.frame.winfo_id():
                raise RuntimeError("peer window escaped its workspace tab")
            if not re.search(peer.spec["title_pattern"],peer.current_title(),re.I):
                raise RuntimeError("peer native document identity changed")
            if peer.window.get_attributes().map_state == X.IsViewable:
                raise RuntimeError("inactive editor remains visible")
            peers.append({"engine":peer.spec["name"],"pid":peer.pid,"window":peer.window.id,
                          "title":peer.current_title(),"alive":True,"hidden":True})
        switches.append({"active":active_snapshot,"peers":peers})
    try:
        for s in sessions:
            notebook.select(s.frame)
            root.update()
            s.start()
            try:
                wait(root,s.attach,120,f"{s.spec['name']} editor window")
            except Exception:
                print("Candidate windows:",[(w.id,t,p) for w,t,p in s.candidates()],flush=True)
                s.diagnostics()
                raise
            root.update()
            s.resize()
            results.append({"initial":s.snapshot()})
        if args.require_joint:
            # Verify both independent processes throughout repeated real tab switches.
            for _ in range(3):
                for s in sessions:
                    notebook.select(s.frame)
                    root.update()
                    s.resize()
                    root.update()
                    check_joint(s)
            print("Joint proof: both real editors alive through six tab switches",flush=True)
        for i,s in enumerate(sessions):
            notebook.select(s.frame)
            root.geometry("960x680")
            root.update()
            s.resize()
            results[i]["resized"] = s.snapshot()
            if results[i]["initial"]["size"] == results[i]["resized"]["size"]:
                raise RuntimeError("resize not demonstrated")
            root.geometry("1100x780")
            root.update()
            s.resize()
        for i,s in enumerate(sessions):
            notebook.select(s.frame)
            root.update()
            try:
                saved = s.save_fixture_if_dirty(root)
                if saved is not None:
                    results[i]["fixture_save"] = saved
                s.close_request()
                wait(root,lambda:s.process.poll() is not None,45,f"{s.spec['name']} clean close")
            except Exception:
                s.diagnostics()
                raise
            if s.process.returncode != 0:
                raise RuntimeError(f"nonzero editor close: {s.process.returncode}")
            s.window = None
            results[i]["close_exit_code"] = 0
            if args.require_joint:
                for peer in sessions[i+1:]:
                    notebook.select(peer.frame)
                    root.update()
                    peer.resize()
                    results[i]["surviving_peer"] = peer.snapshot()
                    if not re.search(peer.spec["title_pattern"],peer.current_title(),re.I):
                        raise RuntimeError("peer document changed after independent close")
        (args.evidence/"native-host-proof.json").write_text(json.dumps({
            "scope":"joint X11 hosting, independent document identity, tab switching and close" if args.require_joint else "real X11 editor hosting, resize and clean fixture process close only",
            "sessions":results,"joint_switches":switches},indent=2)+"\n")
        print("E2B joint native workspace proof passed" if args.require_joint else "E2A native editor host proof passed",flush=True)
    finally:
        for s in sessions:
            s.dispose_fixture()
        d.close()
        root.destroy()


if __name__ == "__main__":
    main()
