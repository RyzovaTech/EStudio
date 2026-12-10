"""E5A: bounded native ngspice DC divider analysis.

Only canonical generated decks are executable. No arbitrary SPICE scripts.
The solver output is staged, never automatically approved.
"""
from dataclasses import dataclass
import math
import os
from pathlib import Path
import subprocess
from .worker import run as supervised_run
from uuid import uuid4

from .bridge import digest, identity, revision
from .core import ContractError
from .transfer import TransferRoot
from .transient import RCTransient, validate_transient_raw


@dataclass(frozen=True)
class Divider:
    volts: float
    upper: float
    lower: float

    def __post_init__(self):
        def numeric(x):
            return type(x) in (int,float) and math.isfinite(x)
        if (not all(numeric(x) for x in (self.volts,self.upper,self.lower))
                or not -100<=self.volts<=100 or not 1<=self.upper<=1e7
                or not 1<=self.lower<=1e7):
            raise ContractError("invalid bounded divider parameters")

    def deck(self):
        return (f"Estudio DC divider\nV1 in 0 {self.volts:.15g}\n"
                f"R1 in mid {self.upper:.15g}\nR2 mid 0 {self.lower:.15g}\n"
                ".control\nset filetype=ascii\nset numdgt=15\nop\n"
                "write result.raw all\nquit\n.endc\n.end\n").encode("ascii")

    def expected(self):
        return {"v(in)":self.volts,
                "v(mid)":self.volts*self.lower/(self.upper+self.lower),
                "i(v1)":-self.volts/(self.upper+self.lower)}


def validate_raw(data, review):
    """Validate the native real ASCII single-point operating-point format."""
    if not isinstance(data,bytes) or not 0<len(data)<=128*1024:
        raise ContractError("invalid raw result length")
    try:
        text=data.decode("ascii")
        header,body=text.split("Variables:\n",1)
        variables,values=body.split("Values:\n",1)
        fields={}
        for line in header.splitlines():
            if ":" in line:
                key,value=line.split(":",1)
                if key in fields and key in {"Plotname","Flags","No. Variables","No. Points"}:
                    raise ValueError("duplicate header")
                fields[key]=value.strip()
        if (fields["Plotname"].lower()!="operating point" or fields["Flags"]!="real"
                or fields["No. Variables"]!="3" or fields["No. Points"]!="1"):
            raise ValueError("not a single real divider operating point")
        names=[]
        for i,line in enumerate(x for x in variables.splitlines() if x.strip()):
            parts=line.split()
            if len(parts)<3 or int(parts[0])!=i:
                raise ValueError("invalid variable index")
            name=parts[1].lower()
            if parts[2].lower()!=("current" if name=="i(v1)" else "voltage"):
                raise ValueError("wrong units")
            names.append(name)
        if len(names)!=3 or set(names)!=set(review.expected()):
            raise ValueError("missing, duplicate or unexpected variable")
        tokens=values.split()
        if len(tokens)!=4 or tokens[0]!="0":
            raise ValueError("invalid point")
        result=dict(zip(names,map(float,tokens[1:])))
        for name,expected in review.expected().items():
            if not math.isfinite(result[name]) or not math.isclose(result[name],expected,rel_tol=1e-7,abs_tol=1e-9):
                raise ValueError("numerical oracle mismatch: "+name)
        return result
    except (ValueError,KeyError,UnicodeError) as e:
        raise ContractError("invalid native simulation evidence: "+str(e)) from e


class NativeSimulation:
    def __init__(self,root,executable):
        self.root=Path(root).resolve(strict=True)
        self.exe=Path(executable).resolve(strict=True)
        if not self.root.is_dir() or not self.exe.is_file() or not os.access(self.exe,os.X_OK):
            raise ContractError("trusted native solver and root required")

    def stage(self,bridge,deck,deck_rev,deck_sha,target,expected,*,review):
        if type(review) not in (Divider, RCTransient):
            raise ContractError("explicit bounded analysis parameters required")
        identity(deck)
        identity(target)
        revision(deck_rev,1)
        revision(expected)
        with bridge.atomic():
            row=bridge.latest(deck)
            if row is None or row["kind"]!="spice-deck" or row["rev"]!=deck_rev or row["digest"]!=deck_sha:
                raise ContractError("source revision/digest mismatch")
            if bridge.read(deck,deck_rev)!=review.deck():
                raise ContractError("only exact canonical divider deck may execute")
            bridge.dependencies(target,"simulation",expected,{deck:deck_rev})
        path=self.root/("sim-"+uuid4().hex)
        path.mkdir(mode=0o700)
        with TransferRoot(path) as files:
            files.export(bridge,deck,deck_rev,"input.cir",expected_digest=deck_sha)
            env=os.environ.copy()
            env.update({"HOME":str(path),"XDG_CONFIG_HOME":str(path),"LC_ALL":"C"})
            with (path/"ngspice.log").open("w") as log:
                proc=supervised_run([str(self.exe),"-n","-b","input.cir"],cwd=path,env=env,
                                    stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,timeout=60)
            if proc.returncode:
                raise ContractError("native ngspice failed: "+str(proc.returncode))
            if digest((path/"input.cir").read_bytes())!=deck_sha:
                raise ContractError("solver modified source snapshot")
            raw=path/"result.raw"
            if not raw.is_file() or raw.stat().st_size>128*1024:
                raise ContractError("missing or oversized native result")
            data=raw.read_bytes()
            values=validate_raw(data,review) if type(review) is Divider else validate_transient_raw(data,review)
            # Stage the exact validated bytes, not a second unchecked file read.
            receipt=bridge.stage(target,"simulation","ngspice",data,
                                 expected=expected,inputs={deck:deck_rev})
        return receipt,values,path
