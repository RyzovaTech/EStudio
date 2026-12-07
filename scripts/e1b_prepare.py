"""Materialize a verified ordinary vendored tree into an isolated build directory."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from e1a_vendor import ROOT, Batch, git, verify, safe_path

def main():
    p = argparse.ArgumentParser()
    p.add_argument("engine", choices=["kicad","freecad","ngspice","platformio"])
    p.add_argument("destination", type=Path)
    p.add_argument("evidence", type=Path)
    a = p.parse_args()
    rev = git(ROOT, "rev-parse", "HEAD").decode().strip()
    verify(rev)
    manifest = json.loads(git(ROOT, "show", rev+":upstream/vendor-manifest.json"))
    prefix = "apps/" + a.engine
    records = [r for r in manifest["files"] if r["path"].startswith(prefix+"/")]
    if not records:
        raise RuntimeError("no vendored files")
    dest = a.destination.resolve()
    dest.mkdir(parents=True, exist_ok=False)
    links = []
    with Batch(ROOT) as reader:
        for r in records:
            relative = safe_path(r["path"][len(prefix)+1:])
            path = dest / relative
            data = reader.read(r["target_blob"])
            if hashlib.sha256(data).hexdigest() != r["sha256"]:
                raise RuntimeError("source byte mismatch")
            path.parent.mkdir(parents=True, exist_ok=True)
            if r["mode"] == "120000":
                links.append((path, os.fsdecode(data)))
            else:
                path.write_bytes(data)
                path.chmod(0o755 if r["mode"] == "100755" else 0o644)
    # Create symlinks only after regular files, rejecting paths outside this source tree.
    relocations = []
    for path, link in links:
        original = link
        relative = path.relative_to(dest).as_posix()
        # Upstream KiCad's QA container uses /work as its source mount.
        # Relocate only this exact verified link in the disposable build copy.
        if a.engine == "kicad" and relative == "qa/tests/resources" and link == "/work/qa/resources":
            target = dest / "qa/resources"
            if not target.is_dir():
                raise RuntimeError("missing vendored KiCad QA resources")
            link = os.path.relpath(target, path.parent)
            relocations.append({"path": relative, "original": original, "build_copy": link})
        if os.path.isabs(link) or not (path.parent / link).resolve().is_relative_to(dest):
            raise RuntimeError(f"unsafe symlink: {path}")
        path.symlink_to(link)
    # Check again after all links exist so chains cannot escape the build root.
    for path, _ in links:
        if not path.resolve().is_relative_to(dest):
            raise RuntimeError(f"unsafe symlink chain: {path}")
    a.evidence.parent.mkdir(parents=True, exist_ok=True)
    a.evidence.write_text(json.dumps({"estudio_commit":rev, "engine":a.engine,
        "source":"ordinary Estudio Git blobs, no upstream clone",
        "roots":[r for r in manifest["upstream_roots"] if r["engine"]==a.engine],
        "files":len(records), "build_copy_symlink_relocations":relocations}, indent=2)+"\n")
    print(f"Prepared {len(records)} verified vendored files for {a.engine}")

if __name__ == "__main__":
    main()
