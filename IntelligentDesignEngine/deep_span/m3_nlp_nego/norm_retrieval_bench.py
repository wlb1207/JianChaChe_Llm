"""Eight controlled pairs. Document recall, applicability, arithmetic and omissions are separate."""
from collections import Counter
from dataclasses import dataclass, asdict, replace
import math
import re
import numpy as np
from ...normative_hierarchy import KnowledgeBase, NormativeHierarchy
from ..elevation_v1 import MAIN
from .ledger import require,ll

DIM,LOAD="JT1430-01","JT1430-02"
CURRENT="JT_T_1430_2022"
DISTRACTORS=[
 ("X1","draft","suspended","检查车桁架竖向挠度限值 简支跨中最大挠度 悬臂端最大挠度 L/300"),
 ("X2",CURRENT,"crane","检查车桁架竖向挠度限值 简支跨中最大挠度 悬臂端最大挠度 L/350"),
 ("X3","superseded","suspended","检查车额定承载能力 全车承受额定载荷 作业载荷 12 kN"),
 ("X4",CURRENT,"crane","检查车桁架净高尺寸边界 通行净高 1600 mm")]
POINTS={DIM:("height",),LOAD:("arm","bay","rated")}


def corpus(kb):
    keys={v:k for k,v in kb.rule_ids.items()}
    docs={}
    for row in kb.records:
        key=keys.get(row.SourceId,row.SourceId)
        page=re.search(r"Page:\s*(\S+)",row.Snippet)
        version=row.SourceId.split("/")[2] if key in kb.rule_ids else None
        text=row.Title+" "+row.Snippet
        if key in POINTS:
            raw=(MAIN/row.SourceId).read_bytes()
            require(ll.sha(raw) in row.Provenance,"verified clause digest")
            text=row.Title+" "+raw.decode("utf8")
        docs[key]=dict(text=text,structure_type="suspended" if version==CURRENT else "generic",
            material_family=["steel","aluminum"] if key==LOAD else ["any"],
            measurement_point=POINTS.get(key,("any",)),load_case=["rated","operation"] if key==LOAD else ["any"],
            standard_version=version,provenance_page=page[1] if page else None,
            provenance=row.Provenance,store=row.StoreId)
    for k,ver,cat,text in DISTRACTORS:
        docs[k]=dict(text=text,structure_type=cat,material_family=["any"],
            measurement_point=["any"],load_case=["any"],standard_version=ver,
            provenance_page=None,provenance="synthetic",store="standards")
    return docs


def grams(s,n):
    clean=re.sub(r"[^a-z0-9\u4e00-\u9fff]","",s.lower())
    return Counter(clean[j:j+n] for j in range(len(clean)-n+1))


class Hybrid:
    """Corpus-wide IDF; eligibility precedes both rankings. No neural embedding claims."""
    def __init__(self,docs):
        self.docs=docs
        self.keys=list(docs)
        self.terms=[grams(docs[k]["text"],2) for k in docs]
        self.df=Counter(w for bag in self.terms for w in bag)
        self.size=np.array([sum(bag.values()) for bag in self.terms])
        self.tri=[grams(docs[k]["text"],3) for k in docs]
        self.vocab={w:i for i,w in enumerate(sorted({w for bag in self.tri for w in bag}))}
        self.matrix=np.vstack([self.dense(b) for b in self.tri])

    def dense(self,counts):
        x=np.zeros(len(self.vocab),dtype=np.float32)
        for w,n in counts.items():
            if w in self.vocab:
                x[self.vocab[w]]=math.log1p(n)
        return x/max(1e-9,np.linalg.norm(x))

    def rank(self,q,filtered=True):
        # Render the single structured perturbation into retrieval text as well.
        material={"steel":"钢桁架","aluminum":"铝合金桁架"}[q.material]
        text=(f"{q.text} {material} {q.rails}轨 "
              f"作业{q.operation} kN 额定{q.rated} kN 通道{q.height} mm {q.noise}")
        idx=[i for i,k in enumerate(self.keys) if not filtered or eligible(self.docs[k],q)]
        bm=np.zeros(len(idx))
        for w in grams(text,2):
            df=self.df[w]
            idf=math.log(1+(len(self.keys)-df+.5)/(df+.5))
            tf=np.array([self.terms[i][w] for i in idx])
            bm+=idf*2.2*tf/(tf+1.2*(.25+.75*self.size[idx]/self.size.mean()))
        sim=self.matrix[idx]@self.dense(grams(text,3))
        fusion=Counter()
        for scores in (bm,sim):
            for rank,j in enumerate(np.argsort(-scores,kind="stable"),1):
                if scores[j]>0:
                    fusion[self.keys[idx[j]]]+=1/(60+rank)
        return [k for k,_ in fusion.most_common(5)]


@dataclass(frozen=True)
class Query:
    text:str
    point:str
    material:str="steel"
    rails:int=2
    operation:int=12
    rated:int=15
    height:int=1800
    noise:str=""


def eligible(doc,q):
    def matches(k,v):
        return "any" in doc[k] or v in doc[k]
    return (doc["store"]=="standards" and doc["structure_type"] in ("suspended","generic")
        and doc["standard_version"] not in ("draft","superseded")
        and matches("measurement_point",q.point) and matches("material_family",q.material)
        and matches("load_case","operation" if q.point=="rated" else "rated"))


@dataclass(frozen=True)
class Gate:
    source:str
    point:str
    unit:str
    low:float|None=None
    high:float|None=None
    divisor:float|None=None
    review:bool=False

    def measure(self,x):
        if self.review:
            return None
        return (self.low is None or self.low<=x) and (self.high is None or x<=self.high)

    def explain(self):
        if self.review:
            return f"{self.source} 仅列简支跨中，连续支承需另行复核"
        terms=[]
        if self.low is not None:terms.append(f"≥{self.low:g} {self.unit}")
        if self.high is not None:terms.append(f"≤{self.high:g} {self.unit}")
        expr=(("L'" if self.point=="arm" else "L")+f"/{self.divisor:g} ") if self.divisor else ""
        return self.source+" "+expr+" 且 ".join(terms)


def compile_gate(q,hits,norm):
    source=next((k for k in hits if q.point in POINTS.get(k,())),None)
    if not source:
        return None
    if q.point=="height":
        return Gate(source,q.point,"mm",norm.limit("headroom_min_mm"),norm.limit("headroom_max_mm"))
    if q.point=="rated":
        return Gate(source,q.point,"kN",low=norm.limit("rated_payload_min_kn"))
    if q.point=="bay" and q.rails>2:
        return Gate(source,q.point,"mm",review=True)
    arm=q.point=="arm"
    key=("al_" if q.material=="aluminum" else "")+("cantilever_divisor" if arm else "midspan_divisor")
    divisor=norm.limit(key)
    return Gate(source,q.point,"mm",high=(4000 if arm else 8000)/divisor,divisor=divisor)


def pairs():
    arm=Query("悬挂式检查车额定载荷下悬臂端最大竖向挠度限值","arm")
    bay=Query("桥梁检查车桁架跨中最大挠度限值与支承适用性","bay")
    rated=Query("检查车全车额定承载能力与作业载荷如何校核","rated")
    height=Query("检查车桁架通行净高尺寸边界","height")
    # Independent expected records. Tuple = source, review, low, high, divisor, unit, gate.
    s=(LOAD,False,None,10,400,"mm",False)
    b=(LOAD,False,None,10,800,"mm",False)
    review=(LOAD,True,None,None,None,"mm",None)
    r=(LOAD,False,15,None,None,"kN",True)
    h=(DIM,False,1800,2200,None,"mm",True)
    return [
        ("arm_material",arm,dict(material="aluminum"),s,(LOAD,False,None,16,250,"mm",True)),
        ("bay_material",bay,dict(material="aluminum"),b,(LOAD,False,None,16,500,"mm",True)),
        ("three_rail",bay,dict(rails=3),b,review),
        ("four_rail",replace(bay,text="多吊点检查车跨中挠度按简支表3核算吗"),dict(rails=4),b,review),
        ("contamination",replace(arm,text="检查车桁架竖向挠度限值"),dict(noise=" ".join(d[-1] for d in DISTRACTORS[:2])),s,s),
        ("operation",replace(rated,noise=DISTRACTORS[2][-1]),dict(operation=13),r,r),
        ("capacity",rated,dict(rated=12),r,(*r[:-1],False)),
        ("height",replace(height,noise=DISTRACTORS[3][-1]),dict(height=2201),h,(*h[:-1],False))]


def exact_explanation(g):
    numbers=re.findall(r"([≥≤])(\d+(?:\.\d+)?) (mm|kN)",g.explain())
    expected=[(op,str(f"{value:g}"),g.unit) for op,value in [("≥",g.low),("≤",g.high)] if value is not None]
    return numbers==expected and (not g.divisor or f"/{g.divisor:g} " in g.explain())


def evaluate():
    kb=KnowledgeBase.load(MAIN)
    norm=NormativeHierarchy(kb).adjudicate()
    docs=corpus(kb)
    index=Hybrid(docs)
    rows=[]
    for label,base,change,a,b in pairs():
        require(len(change)==1,"only one input may change")
        for suffix,q,gold in [("A",base,a),("B",replace(base,**change),b)]:
            unfiltered=index.rank(q,False)
            hits=index.rank(q)
            gate=compile_gate(q,hits,norm)
            measured={"arm":12,"bay":12,"rated":q.rated,"height":q.height}[q.point]
            if gate:
                values=(gate.source,gate.review,gate.low,gate.high,gate.divisor,gate.unit,gate.measure(measured))
            else:
                values=(None,)*7
            # Required items retrieved separately even for a deflection-only query.
            mandatory=[]
            for point,text in [("height","检查车桁架净高尺寸"),("rated","检查车全车额定承载能力")]:
                check=replace(q,text=text,point=point)
                g=compile_gate(check,index.rank(check),norm)
                if g and not g.review:
                    mandatory.append(dict(source=g.source,point=point,
                        passed=g.measure(q.rated if point=="rated" else q.height),rule=g.explain()))
            missed=2-len(mandatory)
            rows.append(dict(pair=label,variant=suffix,query=asdict(q),unfiltered=unfiltered,top5=hits,
                gold=gold,observed=values,reading=measured,explanation=gate.explain() if gate else None,
                mandatory=mandatory,L1=gold[0] in hits,
                L2=values[:2]==gold[:2] and not any(k.startswith("X") for k in hits),
                L3=values[2:]==gold[2:] and gate is not None and exact_explanation(gate),
                L4=missed))
    return dict(inventory=kb.audit(),metadata={k:{a:b for a,b in v.items() if a!="text"}
        for k,v in docs.items() if v["store"]=="standards"},distractors=DISTRACTORS,
        rows=rows,counts={k:sum(row[k] for row in rows) for k in ("L1","L2","L3","L4")},
        unfiltered_recall=sum(row["gold"][0] in row["unfiltered"] for row in rows),
        distractor_exposure=sum(any(k.startswith("X") for k in row["unfiltered"]) for row in rows))
