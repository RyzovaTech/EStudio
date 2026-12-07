"""Import exact upstream tracked blobs as ordinary Estudio Git trees.

Handles SHA-1 upstreams and SHA-256 Estudio without relying on cross-format
Git tree hashes. No upstream build or application code is executed.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PINS = ROOT / "upstream/lock.json"
MANIFEST = "upstream/vendor-manifest.json"
LFS = b"version https://git-lfs.github.com/spec/v1"


def git(where, *args, data=None):
    return subprocess.check_output(["git", "-C", str(where), *args], input=data)


def entries(where, rev):
    for row in git(where, "ls-tree", "-r", "-z", rev).split(b"\0"):
        if row:
            header, path = row.split(b"\t", 1)
            mode, kind, oid = header.decode().split()
            yield mode, kind, oid, os.fsdecode(path)


def safe_path(path):
    if any(p in ("", ".", "..") or p.casefold() == ".git" for p in path.split("/")):
        raise ValueError(f"unsafe source path: {path!r}")
    return path


def blob_digest(data, fmt):
    h = hashlib.new(fmt)
    h.update(f"blob {len(data)}\0".encode())
    h.update(data)
    return h.hexdigest()


class Batch:
    def __init__(self, where):
        self.p = subprocess.Popen(["git", "-C", str(where), "cat-file", "--batch"],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    def __enter__(self):
        return self
    def __exit__(self, *exc):
        self.p.stdin.close()
        self.p.stdout.close()
        self.p.wait()
    def read(self, oid):
        self.p.stdin.write(oid.encode() + b"\n")
        self.p.stdin.flush()
        fields = self.p.stdout.readline().split()
        if len(fields) != 3 or fields[1] != b"blob" or fields[0].decode() != oid:
            raise ValueError(f"unexpected blob response {fields!r}")
        size = int(fields[2])
        data = self.p.stdout.read(size)
        if len(data) != size or self.p.stdout.read(1) != b"\n":
            raise ValueError("truncated blob")
        return data


def import_sources(temp):
    if git(ROOT, "status", "--porcelain").strip():
        raise RuntimeError("clean checkout required")
    if git(ROOT, "ls-files", "apps", MANIFEST).strip():
        raise RuntimeError("refusing to overwrite existing vendored sources")
    fmt = git(ROOT, "rev-parse", "--show-object-format").decode().strip()
    pins = json.loads(PINS.read_text())["engines"]
    records, roots, mapped = [], [], {}
    def visit(src, prefix, expected, engine):
        actual = git(src, "rev-parse", "HEAD").decode().strip()
        if actual != expected:
            raise RuntimeError(f"unexpected commit for {prefix}")
        source_fmt = git(src, "rev-parse", "--show-object-format").decode().strip()
        roots.append({"path": prefix, "engine": engine, "commit": actual,
                      "tree": git(src, "rev-parse", "HEAD^{tree}").decode().strip(),
                      "object_format": source_fmt})
        with Batch(src) as reader:
            for mode, kind, oid, relative in entries(src, "HEAD"):
                path = prefix + "/" + safe_path(relative)
                if mode == "160000" and kind == "commit":
                    visit(src / relative, path, oid, engine)
                    continue
                if mode not in ("100644", "100755", "120000") or kind != "blob":
                    raise ValueError(f"unsupported tree entry: {path}")
                key = (source_fmt, oid)
                if key not in mapped:
                    data = reader.read(oid)
                    if data.startswith(LFS):
                        raise RuntimeError(f"unresolved Git LFS pointer: {path}")
                    if blob_digest(data, source_fmt) != oid:
                        raise RuntimeError(f"upstream blob mismatch: {path}")
                    target = git(ROOT, "hash-object", "-w", "--stdin", data=data).decode().strip()
                    if target != blob_digest(data, fmt):
                        raise RuntimeError(f"target blob mismatch: {path}")
                    mapped[key] = (target, hashlib.sha256(data).hexdigest(), len(data))
                target, digest, size = mapped[key]
                records.append({"path": path, "mode": mode, "source_blob": oid,
                                "source_format": source_fmt, "target_blob": target,
                                "sha256": digest, "bytes": size})
    for pin in pins:
        src = temp / pin["id"]
        src.mkdir()
        git(src, "init", "--object-format=sha1")
        git(src, "remote", "add", "origin", pin["url"])
        git(src, "fetch", "--depth=1", "origin", "refs/tags/" + pin["tag"])
        actual = git(src, "rev-parse", "FETCH_HEAD^{commit}").decode().strip()
        if actual != pin["commit"]:
            raise RuntimeError(f"pin mismatch: {pin['id']}")
        git(src, "-c", "core.hooksPath=/dev/null", "checkout", "--detach", actual)
        git(src, "-c", "protocol.file.allow=never", "-c", "protocol.ext.allow=never",
            "-c", "core.hooksPath=/dev/null", "submodule", "update", "--init", "--recursive")
        visit(src, "apps/" + pin["id"], actual, pin["id"])
        if not any(r["path"] == "apps/" + pin["id"] + "/" + pin["license"] for r in records):
            raise RuntimeError(f"missing root license: {pin['id']}")
        print(f"Imported {pin['id']}: {sum(r['path'].startswith('apps/'+pin['id']+'/') for r in records)} tracked blobs", flush=True)
    records.sort(key=lambda r: r["path"])
    if len({r["path"] for r in records}) != len(records):
        raise RuntimeError("duplicate vendored paths")
    manifest = {"schema": 1, "target_format": fmt, "pins": pins,
                "upstream_roots": roots, "files": records}
    data = (json.dumps(manifest, ensure_ascii=True, separators=(",", ":"))+"\n").encode()
    manifest_oid = git(ROOT, "hash-object", "-w", "--stdin", data=data).decode().strip()
    rows = [f"{r['mode']} {r['target_blob']}\t".encode()+os.fsencode(r["path"])+b"\0" for r in records]
    rows.append(f"100644 {manifest_oid}\t{MANIFEST}\0".encode())
    git(ROOT, "update-index", "-z", "--index-info", data=b"".join(rows))
    tree = git(ROOT, "write-tree").decode().strip()
    verify(tree)
    print(f"Staged and verified {len(records)} ordinary source blobs", flush=True)


def verify(rev):
    manifest = json.loads(git(ROOT, "show", rev+":"+MANIFEST))
    if manifest["pins"] != json.loads(PINS.read_text())["engines"]:
        raise RuntimeError("manifest pins differ")
    if manifest["target_format"] != git(ROOT, "rev-parse", "--show-object-format").decode().strip():
        raise RuntimeError("manifest target format differs")
    expected = {r["path"]: r for r in manifest["files"]}
    actual = {p: (m,k,o) for m,k,o,p in entries(ROOT, rev) if p.startswith("apps/")}
    if not expected or len(expected) != len(manifest["files"]) or actual.keys() != expected.keys():
        raise RuntimeError("vendor tree differs from manifest")
    if {p.split("/")[1] for p in expected} != {p["id"] for p in manifest["pins"]}:
        raise RuntimeError("engine inventory differs")
    checked = {}
    with Batch(ROOT) as reader:
        for path, record in expected.items():
            mode, kind, oid = actual[path]
            if (mode,kind,oid) != (record["mode"],"blob",record["target_blob"]) or mode not in ("100644","100755","120000"):
                raise RuntimeError(f"tree mismatch: {path}")
            if oid not in checked:
                data = reader.read(oid)
                if data.startswith(LFS):
                    raise RuntimeError(f"LFS pointer: {path}")
                checked[oid] = (hashlib.sha256(data).hexdigest(), len(data),
                                blob_digest(data,"sha1"), blob_digest(data,"sha256"))
            digest,size,sha1,sha256 = checked[oid]
            if (digest,size) != (record["sha256"],record["bytes"]) or record["source_blob"] != (sha1 if record["source_format"]=="sha1" else sha256):
                raise RuntimeError(f"content mismatch: {path}")
    print(f"Verified {len(expected)} vendored files, no Gitlinks or unresolved LFS pointers", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=["import","verify"])
    parser.add_argument("--rev", default="HEAD")
    args = parser.parse_args()
    if args.operation == "import":
        with tempfile.TemporaryDirectory(prefix="estudio-vendor-") as temp:
            import_sources(Path(temp))
    else:
        verify(args.rev)
