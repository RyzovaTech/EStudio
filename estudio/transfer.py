# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""E3B local artifact transfer. Linux/POSIX, trusted project root and coordinator."""
from contextlib import contextmanager
import hashlib
import os
import re
import stat
import zipfile
import io
from uuid import uuid4

from .bridge import MAX_BYTES, identity, revision, digest
from .core import ContractError

EXT = {"pcb": ".kicad_pcb", "schematic": ".kicad_sch", "step": ".step",
       "enclosure": ".FCStd", "netlist": ".net", "simulation": ".raw", "firmware": ".bin", "spice-deck": ".cir",
       "firmware-source": ".c", "firmware-hex": ".hex", "firmware-bundle": ".zip", "fabrication-bundle": ".zip", "assembly-bundle": ".zip", "mechanical-bundle": ".zip", "manufacturing-bundle": ".zip", "readiness-report": ".json"}
COMPONENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z")


def components(relative):
    if not isinstance(relative, str) or len(relative)>1024:
        raise ContractError("invalid relative path")
    parts = relative.split("/")
    if len(parts)>16 or any(not COMPONENT.fullmatch(p) or p in {".",".."} for p in parts):
        raise ContractError("invalid path component")
    return parts


def check_type(path, kind, data):
    if kind not in EXT or not path.lower().endswith(EXT[kind].lower()):
        raise ContractError("artifact extension mismatch")
    if not 0 < len(data) <= MAX_BYTES:
        raise ContractError("payload size outside bound")
    # Cheap format checks, not domain validation or safe parsing of untrusted CAD.
    if kind in ("pcb","schematic"):
        magic = b"(kicad_pcb" if kind=="pcb" else b"(kicad_sch"
        if not data.lstrip().startswith(magic):
            raise ContractError("KiCad format signature mismatch")
    elif kind=="step":
        if not data.lstrip().startswith(b"ISO-10303-21;") or not data.rstrip().endswith(b"END-ISO-10303-21;"):
            raise ContractError("STEP envelope mismatch")
    elif kind=="enclosure":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                entries=z.infolist()
                if len(entries)>10000 or sum(e.file_size for e in entries)>256*1024*1024:
                    raise ContractError("FCStd expansion exceeds bound")
                if sum(e.filename=="Document.xml" for e in entries)!=1:
                    raise ContractError("missing or ambiguous native document")
                names=set()
                for e in entries:
                    # Check original name as ZipInfo may truncate embedded NUL.
                    raw=e.orig_filename
                    name=e.filename
                    parts=name[:-1].split("/") if e.is_dir() else name.split("/")
                    if (raw!=name or len(name)>1024 or "\\" in name or ":" in name
                            or any(p in ("", ".", "..") for p in parts)
                            or any(ord(c)<32 or ord(c)==127 for c in name)
                            or name.rstrip("/") in names):
                        raise ContractError("unsafe or duplicate FCStd member")
                    names.add(name.rstrip("/"))
                    if e.flag_bits & 1:
                        raise ContractError("encrypted native document")
                    mode=stat.S_IFMT(e.external_attr>>16)
                    if mode not in (0,stat.S_IFREG,stat.S_IFDIR) or (mode==stat.S_IFDIR and not e.is_dir()):
                        raise ContractError("unsupported FCStd member type")
                    if e.compress_type not in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED):
                        raise ContractError("unsupported FCStd compression")
                # Reject file/directory conflicts without extracting anything.
                regular={e.filename for e in entries if not e.is_dir()}
                for e in entries:
                    parts=e.filename.rstrip("/").split("/")
                    if any("/".join(parts[:i]) in regular for i in range(1,len(parts))):
                        raise ContractError("FCStd file/directory conflict")
        except zipfile.BadZipFile as exc:
            raise ContractError("invalid FCStd container") from exc


class TransferRoot:
    """Directory-descriptor anchored access; no symlink traversal.

    The root must be a trusted local directory, with no hostile same-user
    directory renames, mount changes or hardlink writers. No OS sandbox.
    Exports never replace an existing file. File publication is separate from
    the DB commit; identical retry reconciles a lost export acknowledgement.
    """
    def __init__(self, root):
        if not hasattr(os,"O_NOFOLLOW") or not hasattr(os,"O_DIRECTORY"):
            raise ContractError("POSIX no-follow directory access required")
        self.fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)

    def __enter__(self):
        return self

    def __exit__(self,*exc):
        os.close(self.fd)

    @contextmanager
    def parent(self, relative):
        parts=components(relative)
        fd=os.dup(self.fd)
        try:
            for part in parts[:-1]:
                nxt=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
                os.close(fd)
                fd=nxt
            yield fd,parts[-1]
        except OSError as exc:
            raise ContractError("artifact filesystem operation failed: "+str(exc)) from exc
        finally:
            os.close(fd)

    @staticmethod
    def read_at(fd,name):
        f=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
        try:
            a=os.fstat(f)
            if not stat.S_ISREG(a.st_mode) or a.st_nlink!=1 or not 0<a.st_size<=MAX_BYTES:
                raise ContractError("expected bounded single-link regular file")
            with os.fdopen(os.dup(f),"rb") as stream:
                data=stream.read(MAX_BYTES+1)
            b=os.fstat(f)
            key=lambda s:(s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns,s.st_nlink)
            if key(a)!=key(b) or len(data)!=a.st_size:
                raise ContractError("artifact changed during read")
            return data
        finally:
            os.close(f)

    def stage_file(self,bridge,relative,artifact,kind,engine,*,expected,inputs=None):
        with self.parent(relative) as (fd,name):
            data=self.read_at(fd,name)
        check_type(relative,kind,data)
        return bridge.stage(artifact,kind,engine,data,expected=expected,inputs=inputs)

    def export(self,bridge,artifact,rev,relative,*,expected_digest):
        identity(artifact)
        revision(rev,1)
        row=bridge.db.execute("SELECT kind,digest FROM revisions WHERE artifact=? AND rev=?",(artifact,rev)).fetchone()
        if row is None or row["digest"]!=expected_digest:
            raise ContractError("revision/digest acknowledgement mismatch")
        data=bridge.read(artifact,rev)
        check_type(relative,row["kind"],data)
        # Workspace exports opt into saved-file freshness at the final publication boundary.
        guard=getattr(bridge,"workspace_export_guard",None)
        if guard is not None:
            guard(artifact,rev)
        with self.parent(relative) as (fd,name):
            # Identical content already published is an idempotent retry;
            # differing existing content or unsafe file type is rejected.
            try:
                prior=self.read_at(fd,name)
            except FileNotFoundError:
                prior=None
            if prior is not None:
                if prior!=data:
                    raise ContractError("destination exists with different bytes")
                os.fsync(fd)
                return {"version":1,"artifact":artifact,"revision":rev,"sha256":digest(data),"path":relative}
            temp=".estudio-"+uuid4().hex+".tmp"
            f=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=fd)
            try:
                with os.fdopen(f,"wb") as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
                # Same-directory hardlink is atomic no-replace publication.
                os.link(temp,name,src_dir_fd=fd,dst_dir_fd=fd,follow_symlinks=False)
            finally:
                os.unlink(temp,dir_fd=fd)
            os.fsync(fd)
            if self.read_at(fd,name)!=data:
                raise ContractError("export readback mismatch")
        return {"version":1,"artifact":artifact,"revision":rev,"sha256":digest(data),"path":relative}
