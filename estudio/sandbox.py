# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

"""Opt-in headless Linux native worker containment, initially ngspice only.

Requires a dedicated delegated cgroup v2 subtree and functioning bubblewrap.
No fallback to unconfined execution. Trusted local coordinator/host only.
"""
from pathlib import Path
import os
import shutil
from .core import ContractError

LIMITS={"memory.max":str(1024**3),"memory.swap.max":"0","pids.max":"64","cpu.max":"100000 100000"}

class Sandbox:
    def __init__(self,project,cgroup,readonly=()):
        self.project=Path(project).resolve(strict=True)
        self.cgroup=Path(cgroup).resolve(strict=True)
        if not self.cgroup.is_relative_to(Path("/sys/fs/cgroup")) or self.cgroup==Path("/sys/fs/cgroup"):
            raise ContractError("dedicated delegated cgroup v2 subtree required")
        self.readonly=tuple(Path(p).resolve(strict=True) for p in readonly)
        for p in self.readonly:
            if not p.is_dir() or p==Path("/") or p in (Path("/home"),Path("/tmp"),Path("/var"),Path("/etc"),Path("/run"),Path("/root")) or p.is_relative_to(self.project) or self.project.is_relative_to(p):
                raise ContractError("unsafe sandbox engine root")
        self.bwrap=shutil.which("bwrap")
        if not self.bwrap:
            raise ContractError("bubblewrap required; no unconfined fallback")

    def command(self,argv,cwd,env):
        cwd=Path(cwd).resolve(strict=True)
        if cwd.parent!=self.project:
            raise ContractError("sandbox requires dedicated direct-child job directory")
        if not {"cpu","memory","pids"}<=set((self.cgroup/"cgroup.subtree_control").read_text().split()):
            raise ContractError("delegated cpu/memory/pids controllers required")
        if any(self.cgroup.glob("estudio-*")):
            raise ContractError("unreconciled sandbox cgroup; operator review required")
        executable=Path(argv[0]).resolve(strict=True)
        if not any(executable.is_relative_to(p) for p in (Path("/usr"),*self.readonly)):
            raise ContractError("engine executable outside allowed read-only roots")
        cmd=[self.bwrap,"--unshare-all","--unshare-user","--disable-userns","--die-with-parent",
             "--new-session","--cap-drop","ALL","--clearenv",
             "--ro-bind","/usr","/usr","--proc","/proc","--dev","/dev",
             "--tmpfs","/tmp","--dir","/tmp/estudio-home","--dir","/etc"]
        for name in ("/bin","/sbin","/lib","/lib64"):
            p=Path(name)
            if p.is_symlink():
                cmd.extend(("--symlink",os.readlink(p),name))
            elif p.is_dir():
                cmd.extend(("--ro-bind",name,name))
        for name in ("/etc/ld.so.cache","/etc/localtime","/etc/fonts"):
            if Path(name).exists():
                cmd.extend(("--ro-bind",name,name))
        for p in self.readonly:
            cmd.extend(("--ro-bind",str(p),str(p)))
        cmd.extend(("--bind",str(cwd),str(cwd),"--chdir",str(cwd)))
        clean={"PATH":"/usr/bin:/bin","HOME":"/tmp/estudio-home","LC_ALL":"C",
               "TMPDIR":"/tmp","XDG_CONFIG_HOME":"/tmp/estudio-home","XDG_CACHE_HOME":"/tmp/estudio-home"}
        for k,v in clean.items():
            cmd.extend(("--setenv",k,v))
        cmd.extend(("--",str(executable),*map(str,argv[1:])))
        return cmd
