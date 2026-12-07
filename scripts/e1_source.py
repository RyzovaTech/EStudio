"""Fetch one pinned upstream into a new directory and inventory tracked legal files.
No upstream execution, source modification, or implicit fallback to newer revisions.
"""
import argparse
import hashlib
import json
import pathlib
import re
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[1]
PINS = ROOT / "upstream" / "lock.json"

def git(where, *args):
    return subprocess.check_output(["git", "-C", str(where), *args], timeout=1200)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("engine", choices=["kicad", "freecad", "ngspice", "platformio"])
    parser.add_argument("destination", type=pathlib.Path)
    parser.add_argument("evidence", type=pathlib.Path)
    args = parser.parse_args()
    pins = json.loads(PINS.read_text())
    pin = next(p for p in pins["engines"] if p["id"] == args.engine)
    if not re.fullmatch(r"[0-9a-f]{40}", pin["commit"]):
        raise ValueError("invalid pinned commit")
    dest = args.destination.resolve()
    dest.mkdir(parents=True, exist_ok=False)
    git(dest, "init", "--object-format=sha1")
    git(dest, "remote", "add", "origin", pin["url"])
    git(dest, "fetch", "--depth=1", "origin", "refs/tags/" + pin["tag"])
    actual = git(dest, "rev-parse", "FETCH_HEAD^{commit}").decode().strip()
    if actual != pin["commit"]:
        raise RuntimeError("upstream tag does not resolve to expected commit")
    git(dest, "checkout", "--detach", actual)
    # Inspect tracked tree entries. Symlinks and gitlinks are never followed.
    tree = git(dest, "ls-tree", "-r", "-z", "HEAD")
    notices, submodules, assets = [], [], []
    for record in tree.split(b"\0"):
        if not record:
            continue
        header, raw_path = record.split(b"\t", 1)
        mode, kind, oid = header.decode().split()
        path = raw_path.decode("utf-8", errors="surrogateescape")
        name = path.rsplit("/", 1)[-1]
        if mode == "160000":
            submodules.append({"path": path, "commit": oid})
        if mode.startswith("100") and re.match(r"(?i)^(license|licence|copying|copyright|notice|authors)([._-].*|$)", name):
            data = git(dest, "cat-file", "blob", oid)
            notices.append({"path": path, "git_blob": oid, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)})
        if re.search(r"(?i)\.(png|svg|ico|jpg|jpeg|webp|ttf|otf|step|stp|wrl|kicad_sym|kicad_mod)$", path):
            assets.append({"path": path, "git_object": oid, "mode": mode})
    if not any(n["path"] == pin["license"] for n in notices):
        raise RuntimeError("expected root license missing")
    evidence = args.evidence.resolve()
    evidence.parent.mkdir(parents=True, exist_ok=True)
    evidence.write_text(json.dumps({"pin": pin, "verified_commit": actual,
        "tree": git(dest, "rev-parse", "HEAD^{tree}").decode().strip(),
        "notices": notices, "assets": assets, "gitlinks": submodules,
        "scope": "Tracked root repository only. Inventory is not legal clearance or recursive dependency audit."}, indent=2)+"\n")
    print(f"Verified {args.engine} {actual}; {len(notices)} notice files, {len(assets)} candidate assets, {len(submodules)} gitlinks")

if __name__ == "__main__":
    main()
