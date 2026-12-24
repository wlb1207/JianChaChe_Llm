"""Discrete fabrication variables. All stock dimensions in mm."""
from dataclasses import dataclass,asdict,field
from pathlib import Path
from ..ansys_compiler import require,seal,read

ROOT=Path(r"E:\ANSYS_APDL_Workspace\runs\deep_span_unified_step1_20261224")
CHORDS={(h,80,t) for h in (100,120,140,160,180,200)
        for t in (4,5,6,8,10,12,14,16,18,20)}
CATALOG=dict(root_chord=CHORDS,mid_chord=CHORDS,outer_chord=CHORDS,
    web_section={(50,80,t) for t in (4,5,6,8,10)},
    portal_leg={(w,80,t) for w in (100,120,140,160) for t in (6,8,10,12)},
    portal_header={(160,160,10),(200,160,12)},
    lower_tie={(60,50,4),(80,60,5),(80,80,6),(100,80,8)},
    ballast_bearer={(120,80,8),(140,100,8)},tower_post={(80,80,t) for t in (4,5,6,8)})

@dataclass(frozen=True)
class JointDetails:
    portal_diaphragm_mm:int=0
    portal_cheek_doubler_mm:int=0
    length_mm:int=540
    sway_frame_bays:int=0

    def __post_init__(self):
        require(all(type(v)==int for v in asdict(self).values()) and
            self.portal_diaphragm_mm in (0,10,12) and self.portal_cheek_doubler_mm in (0,8,10,12)
            and 420<=self.length_mm<=600 and self.sway_frame_bays>=0,"detail stock")

@dataclass(frozen=True)
class VehicleDesign:
    fields:dict
    rails:int=2
    portal_style:str="vertical"
    chord_family:str="RHS"
    material_zoning:str="all_steel"
    truss_depth_mm:int=1650
    root_chord:tuple=(140,80,8)
    mid_chord:tuple=(120,80,6)
    outer_chord:tuple=(100,80,5)
    web_section:tuple=(50,80,5)
    portal_leg:tuple=(120,80,8)
    portal_header:tuple=(160,160,10)
    lower_tie:tuple=(80,60,5)
    ballast_bearer:tuple=(120,80,8)
    tower_post:tuple=(80,80,4)
    joint_details:JointDetails=field(default_factory=JointDetails)
    ballast_layers:int=0
    bottom_bays:str="all"

    def __post_init__(self):
        f=self.fields
        require(self.bottom_bays in ("all","landing","ramps","portal","alternate","staggered","odd_ramps"),"bottom layout")
        require(self.rails in (2,3,4) and self.rails==f["rails"] and
                500*(self.rails-1)<=f["gauge_mm"]<=f["bottom_mm"]-270,"rail layout")
        require(self.portal_style in ("vertical","a_frame") and self.chord_family in ("CHS","RHS")
                and self.material_zoning in ("hybrid_al","all_steel"),"architecture")
        require(not (f.get("q355_only") and self.material_zoning!="all_steel"),"owner material")
        require(f["deck"]!="aluminum_checkered" or self.material_zoning=="hybrid_al","deck material")
        require(type(self.truss_depth_mm)==int and 1650<=self.truss_depth_mm<=1900 and
                type(self.ballast_layers)==int and 0<=self.ballast_layers<=12,"depth or trim")
        for k,options in CATALOG.items():
            v=tuple(getattr(self,k))
            require(all(type(x)==int for x in v) and v in options,"catalog "+k)
            object.__setattr__(self,k,v)
        if isinstance(self.joint_details,dict):
            object.__setattr__(self,"joint_details",JointDetails(**self.joint_details))
        if self.chord_family=="CHS":
            require(not (self.joint_details.portal_diaphragm_mm or
                         self.joint_details.portal_cheek_doubler_mm),"RHS detail required")

    @property
    def sub_depth(self):
        return self.truss_depth_mm-1200

    def record(self):
        return asdict(self)

    def digest(self):
        return seal(self.record())

    def layout(self,envelope=None):
        from ..mfg.auto_envelope import section_layout
        return section_layout(dict(self.fields,rails=self.rails,portal=self.portal_style),envelope)

    @classmethod
    def selected(cls,name,fields):
        p=Path(__file__).with_name("selection")/(name+".json")
        if p.exists():
            v=cls(**read(p)["design"])
            require(v.fields==fields,"changed brief")
            return v
        return cls(fields,int(fields["rails"]),fields.get("portal","vertical"),
            fields.get("chord_family","RHS"),"hybrid_al" if fields["deck"]=="aluminum_checkered" else "all_steel")
