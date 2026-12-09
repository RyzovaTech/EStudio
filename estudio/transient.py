"""Bounded native RC charge transient and independently validated waveform."""
from dataclasses import dataclass
import math
from .core import ContractError


@dataclass(frozen=True)
class RCTransient:
    volts: float
    resistance: float
    capacitance: float

    def __post_init__(self):
        if (not all(type(x) in (int,float) and math.isfinite(x)
                    for x in (self.volts,self.resistance,self.capacitance))
                or not 0.1<=self.volts<=100 or not 100<=self.resistance<=1e6
                or not 1e-9<=self.capacitance<=1e-3 or not 1e-5<=self.tau<=10):
            raise ContractError("invalid bounded RC parameters")

    @property
    def tau(self):
        return self.resistance*self.capacitance

    @property
    def step(self):
        return self.tau/100

    @property
    def stop(self):
        return 5*self.tau

    def expected(self,t):
        return -self.volts*math.expm1(-t/self.tau)

    def deck(self):
        return (f"Estudio RC charge\nV1 in 0 {self.volts:.15g}\n"
                f"R1 in out {self.resistance:.15g}\nC1 out 0 {self.capacitance:.15g} IC=0\n"
                ".control\nset filetype=ascii\nset numdgt=15\n"
                f"tran {self.step:.15g} {self.stop:.15g} 0 {self.step:.15g} uic\n"
                "write result.raw v(out)\nquit\n.endc\n.end\n").encode("ascii")


def validate_transient_raw(data,review):
    """Return immutable (seconds, volts) samples only after numerical validation."""
    if type(review) is not RCTransient or not isinstance(data,bytes) or not 0<len(data)<=128*1024:
        raise ContractError("invalid transient input or raw result length")
    try:
        header,body=data.decode("ascii").split("Variables:\n",1)
        variables,values=body.split("Values:\n",1)
        fields={}
        for line in header.splitlines():
            if ":" in line:
                key,value=line.split(":",1)
                if key in fields and key in {"Plotname","Flags","No. Variables","No. Points"}:
                    raise ValueError("duplicate header")
                fields[key]=value.strip()
        if (fields["Plotname"].lower()!="transient analysis" or fields["Flags"]!="real"
                or fields["No. Variables"]!="2"):
            raise ValueError("unexpected analysis format")
        n=int(fields["No. Points"])
        if not 500<=n<=2000:
            raise ValueError("invalid sample count")
        rows=[line.split() for line in variables.splitlines() if line.strip()]
        if len(rows)!=2 or any(len(row)<3 for row in rows):
            raise ValueError("invalid variable table")
        if [row[:3] for row in rows] != [["0","time","time"],["1","v(out)","voltage"]]:
            raise ValueError("unexpected variable or units")
        tokens=values.split()
        if len(tokens)!=3*n:
            raise ValueError("truncated or extra samples")
        samples=[]
        previous_t=0.0
        previous_v=0.0
        for i in range(n):
            if tokens[3*i]!=str(i):
                raise ValueError("invalid sample index")
            t,v=map(float,tokens[3*i+1:3*i+3])
            if (not math.isfinite(t) or not math.isfinite(v) or t<0
                    or (i and t<=previous_t) or t-previous_t>review.step*1.01
                    or t>review.stop*(1+1e-8)):
                raise ValueError("invalid time axis")
            if (abs(v-review.expected(t))>review.volts*0.002+1e-8
                    or v<previous_v-review.volts*1e-6):
                raise ValueError("RC numerical oracle or monotonicity mismatch")
            samples.append((t,v))
            previous_t,previous_v=t,v
        if not math.isclose(samples[-1][0],review.stop,rel_tol=1e-8,abs_tol=1e-12):
            raise ValueError("incomplete transient time coverage")
        return tuple(samples)
    except (ValueError,KeyError,UnicodeError,OverflowError) as exc:
        raise ContractError("invalid native transient evidence: "+str(exc)) from exc


def waveform_svg(data,review):
    """Render only independently validated native samples, no external resources."""
    samples=validate_transient_raw(data,review)
    points=" ".join(f"{70+660*t/review.stop:.3f},{310-250*v/review.volts:.3f}" for t,v in samples)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 780 370" role="img">'
            '<title>Native ngspice RC charge waveform</title>'
            '<rect width="780" height="370" fill="white"/>'
            '<path d="M70 35 V310 H745" stroke="#334155" fill="none"/>'
            '<path d="M70 60 H730 M70 185 H730" stroke="#cbd5e1" stroke-dasharray="4 4"/>'
            f'<polyline points="{points}" fill="none" stroke="#1765aa" stroke-width="2"/>'
            '<g font-family="sans-serif" font-size="13" fill="#334155">'
            '<text x="70" y="25">Native RC charge — output voltage</text>'
            f'<text x="8" y="64">{review.volts:.5g} V</text>'
            f'<text x="8" y="189">{review.volts/2:.5g} V</text>'
            '<text x="40" y="314">0 V</text><text x="70" y="330">0 s</text>'
            f'<text x="730" y="330" text-anchor="end">{review.stop:.5g} s</text>'
            f'<text x="400" y="355" text-anchor="middle">Time (s) · {len(samples)} native samples</text>'
            '</g></svg>\n')
