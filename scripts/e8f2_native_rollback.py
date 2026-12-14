# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Hosted two-revision, two-prefix native upgrade/rollback rehearsal.

Trusted disposable qualification projects only. No migration, OS package
rollback, release authorization or production project modifications.
"""
import argparse
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from estudio import lifecycle,runtime
from estudio.atomic_json import publish
from scripts import e8e_runtime_select as selector
from scripts.e8f1_launcher import one_session,db_check

FILES=("board.kicad_pcb","board.kicad_sch","board.kicad_pro","part.FCStd",
       "candidate.zip","firmware.zip","readiness.json")
EXPORTS=("candidate.zip","firmware.zip","readiness.json")

def snapshot(project):
    with sqlite3.connect((project/"project.sqlite").as_uri()+"?mode=ro",uri=True) as db:
        if db.execute("PRAGMA quick_check").fetchone()[0]!="ok":
            raise RuntimeError("project database integrity failure")
        rows=db.execute("SELECT artifact,rev,digest FROM revisions ORDER BY artifact,rev").fetchall()
    return [list(r) for r in rows]

def copy_fixture(old,source,dest):
    if dest.exists() or dest.is_relative_to(source) or source.is_relative_to(dest):
        raise ValueError("fresh separate disposable project required")
    dest.mkdir(mode=0o700,exist_ok=False)
    with lifecycle.locked(source):
        for name in FILES:
            p=source/name
            if p.is_symlink() or not p.is_file():
                raise ValueError("missing qualification fixture file: "+name)
            shutil.copyfile(p,dest/name)
        # SQLite backup includes committed WAL state; no live DB copying.
        with sqlite3.connect((source/"project.sqlite").as_uri()+"?mode=ro",uri=True) as src:
            with sqlite3.connect(dest/"project.sqlite") as target:
                src.backup(target)
        if snapshot(source)!=snapshot(dest):
            raise RuntimeError("backup revision mismatch")
    # The qualification intentionally appends a newline to its PCB to
    # demonstrate stale refusal. Restore only the known fixture in our copy.
    board=runtime.inside(old,"upstream-kicad/qa/data/cli/basic_test/basic_test.kicad_pcb")
    shutil.copyfile(board,dest/"board.kicad_pcb")
    proof=runtime.json_file(old/"qualification.json")
    if any(runtime.sha(dest/n)!=proof["exports"][n] for n in EXPORTS):
        raise RuntimeError("copied historical exports differ from qualification")

def native(prefix,project,volts=None):
    # The selected installed coordinator and its own native executable paths.
    script="""import sys,json
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from estudio import runtime
from estudio.workspace_service import Workspace
from estudio.bridge import Bridge
from estudio.simulation import Divider,validate_raw
root=Path(sys.argv[2])
profile=runtime.verify_profile(root)
project=Path(sys.argv[3])
w=Workspace(project,**runtime.options(root))
params={'volts':sys.argv[4],'upper':'1000','lower':'1000','fixture':'1','width':'40','depth':'25','height':'3'}
if sys.argv[4]!='read':
    for action in ('stage-divider','simulate'):
        w.stage(action,params)
        pending=w.inspect()['pending']
        if len(pending)!=1 or pending[0]['preview'] is None:
            raise RuntimeError('missing exact receipt')
        r=pending[0]
        w.decide(r['tx'],r['approval'],True)
state=w.inspect()
if state['pending'] or state['manufacturing_authorized'] is not False:
    raise RuntimeError('unexpected pending state or clearance')
if any(r['state']!='current' for r in state['artifacts']):
    raise RuntimeError('stale artifacts in copied fixture')
with Bridge(w.db) as b:
    deck=b.latest('deck')
    wave=b.latest('wave')
    raw=b.read('wave',wave['rev'])
    volts=float(b.read('deck',deck['rev']).decode().splitlines()[1].split()[-1])
    measured=validate_raw(raw,Divider(volts,1000,1000))
    print(json.dumps({'commit':profile['commit'],'deck_revision':deck['rev'],'wave_revision':wave['rev'],
        'wave_sha256':wave['digest'],'values':measured,'artifact_count':len(state['artifacts'])}))
"""
    proc=subprocess.run([sys.executable,"-I","-c",script,str(prefix/"coordinator"),str(prefix),
                         str(project),"read" if volts is None else str(volts)],
                        check=True,stdout=subprocess.PIPE,text=True,timeout=240)
    result=json.loads(proc.stdout)
    if result["commit"]!=runtime.verify_profile(prefix)["commit"]:
        raise RuntimeError("wrong installed coordinator executed")
    return result

def session(registry,project):
    # Same registry lock and selected identity as managed launch; the probe
    # additionally needs the direct launched PID for exact X11 correlation.
    with lifecycle.locked(registry):
        active=selector.verify(selector.read(registry)["active"])
        return one_session(Path(active["prefix"]),project)

def run(old,new,source,output,old_commit,new_commit):
    old,new,source,output=(Path(p).resolve() for p in (old,new,source,output))
    if any(a.is_relative_to(b) for i,a in enumerate((old,new,source,output))
           for j,b in enumerate((old,new,source,output)) if i!=j):
        raise ValueError("independent runtime/project/evidence paths required")
    old_identity,new_identity=selector.identity(old),selector.identity(new)
    if old_identity["commit"]!=old_commit or new_identity["commit"]!=new_commit or old_commit==new_commit:
        raise ValueError("two distinct exact native runtime commits required")
    output.mkdir(mode=0o700,exist_ok=False)
    project=output/"copied-project"
    registry=output/"registry"
    registry.mkdir()
    source_before=snapshot(source)
    source_exports={n:runtime.sha(source/n) for n in EXPORTS}
    copy_fixture(old,source,project)
    historical={n:runtime.sha(project/n) for n in EXPORTS}
    history=snapshot(project)
    initial=selector.select(registry,old,0)
    first_gui=session(registry,project)
    first=native(old,project)
    if snapshot(project)!=history:
        raise RuntimeError("initial open changed approved history")
    updated=selector.select(registry,new,1)
    new_gui=session(registry,project)
    if snapshot(project)!=history or native(new,project)!=dict(first,commit=new_commit):
        raise RuntimeError("upgrade changed historical approved state")
    changed=native(new,project,12)
    if changed["values"]["v(mid)"]!=6 or changed["wave_revision"]<=first["wave_revision"]:
        raise RuntimeError("new native revision not produced")
    after_update=snapshot(project)
    if not all(r in after_update for r in history):
        raise RuntimeError("upgrade lost prior history")
    # An integrity rejection must leave the selected generation unchanged.
    launcher=old/"estudio-launch"
    original=launcher.read_bytes()
    try:
        launcher.write_bytes(original+b"\n# deliberate diagnostic mutation\n")
        try:
            selector.select(registry,None,2,rollback=True)
        except ValueError as exc:
            if "changed" not in str(exc):
                raise
        else:
            raise RuntimeError("changed rollback launcher accepted")
        if selector.read(registry)!=updated:
            raise RuntimeError("rejected rollback changed active selection")
    finally:
        launcher.write_bytes(original)
    rolled=selector.select(registry,None,2,rollback=True)
    rollback_gui=session(registry,project)
    if snapshot(project)!=after_update or native(old,project)!=dict(changed,commit=old_commit):
        raise RuntimeError("rollback failed to reopen upgraded project")
    old_changed=native(old,project,14)
    if old_changed["values"]["v(mid)"]!=7 or old_changed["wave_revision"]<=changed["wave_revision"]:
        raise RuntimeError("rolled-back native solver did not create new revision")
    after_rollback=snapshot(project)
    if not all(r in after_rollback for r in after_update):
        raise RuntimeError("rollback lost approved history")
    reup=selector.select(registry,new,3)
    reup_gui=session(registry,project)
    if snapshot(project)!=after_rollback or native(new,project)!=dict(old_changed,commit=new_commit):
        raise RuntimeError("re-upgrade changed approved state")
    if any(runtime.sha(project/n)!=sha for n,sha in historical.items()):
        raise RuntimeError("historical exports changed")
    if snapshot(source)!=source_before or any(runtime.sha(source/n)!=sha for n,sha in source_exports.items()):
        raise RuntimeError("original qualification project changed")
    if selector.identity(old)!=old_identity or selector.identity(new)!=new_identity:
        raise RuntimeError("runtime identity changed")
    result={"schema":1,"commit":new_commit,"old_commit":old_commit,
            "scope":"hosted exact source-built native prefixes on one shared OS, diagnostic copied project",
            "old_runtime":old_identity,"new_runtime":new_identity,
            "selections":[initial,updated,rolled,reup],
            "sessions":[first_gui,new_gui,rollback_gui,reup_gui],
            "native_results":[first,changed,old_changed],"history_counts":[len(history),len(after_update),len(after_rollback)],
            "historical_exports":historical,"original_project_preserved":True,
            "invalid_rollback_rejected":True,"native_upgrade_rollback":"pass",
            "manufacturing_authorized":False,"commercial_release_authorized":False}
    publish(output/"upgrade-rollback.json",result)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("old","new","source","output"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--old-commit",required=True)
    p.add_argument("--new-commit",required=True)
    a=p.parse_args()
    run(a.old,a.new,a.source,a.output,a.old_commit,a.new_commit)

if __name__=="__main__":
    main()
