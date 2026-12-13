# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""PID/token-correlated visible launch and normal close/reopen on trusted X11.

The diagnostic token is not a security boundary. WM_DELETE_WINDOW is sent
only to the exact visible diagnostic window of the launched process.
No forced termination may count as success.
"""
import argparse
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import time
from uuid import uuid4
from estudio import runtime
from estudio.atomic_json import publish

def title(pid,token):
    if type(pid)!=int or pid<=0 or not re.fullmatch(r"[0-9a-f]{32}",token):
        raise ValueError("invalid diagnostic launch identity")
    return f"EStudio launch probe {pid} {token}"

def find_window(display,expected):
    from Xlib import X
    matches=[]
    todo=list(display.screen().root.query_tree().children)
    while todo:
        window=todo.pop()
        try:
            if window.get_wm_name()==expected and window.get_attributes().map_state==X.IsViewable:
                matches.append(window)
            todo.extend(window.query_tree().children)
        except Exception as exc:
            from Xlib.error import BadWindow
            if not isinstance(exc,BadWindow):
                raise
    if len(matches)>1:
        raise RuntimeError("ambiguous exact diagnostic window")
    return matches[0] if matches else None

def one_session(root,project):
    from Xlib import X,display,protocol
    token=uuid4().hex
    env=dict(os.environ,ESTUDIO_LAUNCH_PROBE_TOKEN=token)
    proc=subprocess.Popen([str(root/"estudio-launch"),str(project)],env=env,start_new_session=True)
    expected=title(proc.pid,token)
    d=None
    start=time.monotonic()
    try:
        d=display.Display()
        window=None
        deadline=start+60
        while time.monotonic()<deadline:
            if proc.poll() is not None:
                raise RuntimeError("launcher exited before expected visible window")
            window=find_window(d,expected)
            if window is not None:
                break
            time.sleep(.2)
        if window is None:
            raise RuntimeError("PID/token-correlated workspace not visible")
        visible=time.monotonic()-start
        wm_protocols=d.intern_atom("WM_PROTOCOLS")
        wm_delete=d.intern_atom("WM_DELETE_WINDOW")
        # Tk owns its WM wrapper and processes WM_DELETE_WINDOW even with no WM.
        protocols=window.get_wm_protocols() or []
        if wm_delete not in protocols:
            raise RuntimeError("expected window does not advertise graceful close")
        deadline=time.monotonic()+20
        while proc.poll() is None and time.monotonic()<deadline:
            live=find_window(d,expected)
            if live is not None:
                live.send_event(protocol.event.ClientMessage(window=live,client_type=wm_protocols,
                               data=(32,[wm_delete,X.CurrentTime,0,0,0])),event_mask=0)
                d.flush()
            try:
                proc.wait(timeout=.5)
            except subprocess.TimeoutExpired:
                pass
        if proc.poll() is None or proc.returncode!=0:
            raise RuntimeError("graceful workspace close failed")
        return {"pid":proc.pid,"visible_seconds":round(visible,3),"graceful_close":True,"exit_code":0}
    finally:
        if d is not None:
            d.close()
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

def db_check(project):
    with sqlite3.connect((project/"project.sqlite").as_uri()+"?mode=ro",uri=True) as db:
        if db.execute("PRAGMA quick_check").fetchone()[0]!="ok":
            raise RuntimeError("project database integrity failure")
        return db.execute("SELECT COUNT(*) FROM revisions").fetchone()[0]

def launch_smoke(root,project):
    root=Path(root).resolve(strict=True)
    project=Path(project).resolve()
    if project.is_relative_to(root) or root.is_relative_to(project):
        raise ValueError("separate project required")
    profile=runtime.verify_profile(root)
    project.mkdir(mode=0o700,exist_ok=False)
    first=one_session(root,project)
    if db_check(project)!=0:
        raise RuntimeError("fresh launch unexpectedly has revisions")
    # Persist a bounded approved divider via installed coordinator, not direct SQL.
    script=("import sys;sys.path.insert(0,sys.argv[1]);"
            "from estudio.workspace_service import Workspace;"
            "w=Workspace(sys.argv[2]);w.stage('stage-divider',{'volts':'10','upper':'1000','lower':'1000'});"
            "r=w.inspect()['pending'][0];w.decide(r['tx'],r['approval'],True)")
    import sys
    subprocess.run([sys.executable,"-I","-c",script,str(root/"coordinator"),str(project)],check=True,timeout=60)
    with sqlite3.connect((project/"project.sqlite").as_uri()+"?mode=ro",uri=True) as db:
        before=db.execute("SELECT artifact,rev,digest FROM revisions ORDER BY artifact,rev").fetchall()
    if len(before)!=1 or before[0][0]!="deck":
        raise RuntimeError("expected approved divider")
    second=one_session(root,project)
    with sqlite3.connect((project/"project.sqlite").as_uri()+"?mode=ro",uri=True) as db:
        after=db.execute("SELECT artifact,rev,digest FROM revisions ORDER BY artifact,rev").fetchall()
    if before!=after or db_check(project)!=1:
        raise RuntimeError("reopen changed approved project state")
    return {"schema":1,"commit":profile["commit"],"visible_workspace":True,
            "pid_token_correlated":True,"first":first,"reopen":second,
            "approved_revision_preserved":True,"approved_revisions":after,
            "scope":"trusted isolated X11 launch/normal close/reopen; not human acceptance",
            "commercial_release_authorized":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("root","project","output"):
        p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    publish(a.output,launch_smoke(a.root,a.project))

if __name__=="__main__":
    main()
