"""Sharp corner sections, mm. J uses Bredt-Batho for single cells and
the open thin-strip sum for I. Derivatives are exact for these design laws,
not a 3D Saint-Venant solution for thick corners or restrained warping.
"""
from dataclasses import dataclass
from functools import lru_cache
import math
import numpy as np

from ..whole_vehicle_diagnostics import column_stability_phi as legacy_phi


@dataclass(frozen=True)
class Profile:
    family: str
    b: float = 0
    h: float = 0
    t: float = 0
    d: float = 0
    tw: float = 0
    tf: float = 0
    diaphragm_spacing_mm: float = 1500.

    @property
    def dimensions(self):
        return {"RHS": ("b","h","t"), "BOX": ("b","h","tw","tf"),
                "I": ("b","h","tw","tf"), "CHS": ("d","t"), "CSOLID": ("d",)}[self.family]

    def __post_init__(self):
        if self.family not in ("RHS","BOX","CHS","CSOLID","I"):
            raise ValueError("unsupported section")
        if any(not 0 < getattr(self,k) < math.inf for k in self.dimensions):
            raise ValueError("invalid section dimensions")
        if ((self.family == "CHS" and self.d <= 2*self.t)
                or (self.family == "RHS" and min(self.b,self.h) <= 2*self.t)
                or (self.family in ("I","BOX") and
                    (self.h <= 2*self.tf or self.b <= (2 if self.family=="BOX" else 1)*self.tw))
                or (self.family=="BOX" and not 0 < self.diaphragm_spacing_mm < math.inf)):
            raise ValueError("invalid void or diaphragm spacing")


@dataclass(frozen=True)
class Section:
    area: float
    iy: float
    iz: float
    j_torsion: float
    wy: float
    wz: float
    ry: float
    rz: float
    shear_ky: float
    shear_kz: float
    wind_height_mm: float
    wind_cx: float
    # rows A,Iy,Iz,J,Ay,Az,wind height,diaphragm area. Columns in Profile.dimensions
    gradient: np.ndarray
    diaphragm_area: float
    engineering_release: bool = False


class _Dual:
    """Forward product and chain rules on a small section dimension basis."""
    def __init__(self, v, g):
        self.v, self.g = v,g

    def __add__(self, x):
        if isinstance(x,_Dual):
            return _Dual(self.v+x.v,self.g+x.g)
        return _Dual(self.v+x,self.g)

    __radd__ = __add__

    def __sub__(self, x):
        return self + (-1)*x

    def __mul__(self, x):
        if isinstance(x,_Dual):
            return _Dual(self.v*x.v,self.g*x.v+x.g*self.v)
        return _Dual(self.v*x,self.g*x)

    __rmul__ = __mul__

    def __pow__(self, n):
        return _Dual(self.v**n,n*self.v**(n-1)*self.g)

    def __truediv__(self, x):
        return self*x**-1


@lru_cache(2048)
def properties(p: Profile) -> Section:
    args = [_Dual(float(getattr(p,k)),v) for k,v in zip(p.dimensions,np.eye(len(p.dimensions)))]
    family = p.family
    diaphragm = args[0]*0
    if family in ("CHS","CSOLID"):
        b = h = args[0]
        inner = h-2*args[1] if family=="CHS" else h*0
        a = math.pi*(h**2-inner**2)/4
        iy = iz = math.pi*(h**4-inner**4)/64
        j = 2*iy
        ay = az = a*(.5 if family=="CHS" else .9)
        cx = .75
    else:
        b,h,tw = args[:3]
        tf = tw if family=="RHS" else args[3]
        web = h-2*tf
        cx = 1.30
        if family=="I":
            a = 2*b*tf+web*tw
            iy = (2*tf*b**3+web*tw**3)/12
            iz = (b*h**3-(b-tw)*web**3)/12
            j = (2*b*tf**3+web*tw**3)/3
            ay,az = web*tw,2*b*tf
        else:
            clear = b-2*tw
            a = b*h-clear*web
            iy = (h*b**3-web*clear**3)/12
            iz = (b*h**3-clear*web**3)/12
            j = 2*((b-tw)*(h-tf))**2/((b-tw)/tf+(h-tf)/tw)
            ay,az = 2*(h-tf)*tw,2*(b-tw)*tf
            if family=="BOX":
                diaphragm = clear*web
    grad = np.array([q.g for q in (a,iy,iz,j,ay,az,h,diaphragm)])
    grad.flags.writeable = False
    return Section(a.v,iy.v,iz.v,j.v,2*iy.v/b.v,2*iz.v/h.v,
                   math.sqrt(iy.v/a.v),math.sqrt(iz.v/a.v),ay.v/a.v,az.v/a.v,
                   h.v,cx,grad,diaphragm.v)


def column_curve(p):
    if p.family in ("CHS","CSOLID"):
        return "a"  # hot finished
    if p.family in ("RHS","BOX"):
        tw,tf = (p.t,p.t) if p.family=="RHS" else (p.tw,p.tf)
        if max(tw,tf)<40 and min((p.b-2*tw)/tf,(p.h-2*tf)/tw)>20:
            return "b"
    return "c"  # welded I, weak axis and conservative default


def buckling_phi(p, slenderness, elastic_mpa, yield_mpa, material="Q355B"):
    curve = column_curve(p)
    if material=="6061-T6" or curve=="c":
        return legacy_phi(slenderness,elastic_mpa,yield_mpa,"a" if material=="6061-T6" else "c")
    if not (0 <= slenderness < math.inf and min(elastic_mpa,yield_mpa)>0):
        raise ValueError("invalid column")
    x = slenderness/math.pi*math.sqrt(yield_mpa/elastic_mpa)
    a,b,c = (.41,.986,.152) if curve=="a" else (.65,.965,.3)
    if x<=.215:
        return 1-a*x*x
    s = b+c*x+x*x
    return min(1.,2/(s+math.sqrt(s*s-4*x*x)))


def local_stability(p, yield_mpa, slenderness=30.):
    """Axial compression screen. GB50017-02 box wall limit, clear widths.
    I limits use a clamped design slenderness. Steel ratios on Al are
    indicative screens only, not an aluminium code qualification.
    """
    e = math.sqrt(235/yield_mpa)
    ratios = []
    if p.family in ("RHS","BOX"):
        tw,tf = (p.t,p.t) if p.family=="RHS" else (p.tw,p.tf)
        ratios = [("web",(p.h-2*tf)/tw,40*e),("flange",(p.b-2*tw)/tf,40*e)]
    elif p.family=="I":
        l = min(100,max(30,slenderness))
        ratios = [("web",(p.h-2*p.tf)/p.tw,(25+.5*l)*e),
                  ("flange",(p.b-p.tw)/(2*p.tf),(10+.1*l)*e)]
    elif p.family=="CHS":
        ratios = [("diameter",p.d/p.t,100*e**2)]
    u = max((a/b for _,a,b in ratios),default=0.)
    return dict(ratios=ratios,utilization=u,passed=u<=1,engineering_release=False)

