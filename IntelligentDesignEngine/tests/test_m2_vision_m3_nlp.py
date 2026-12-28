"""A3 regression and negative controls. All source requests are reconstructed offline."""
from dataclasses import replace
import io
import json
import zipfile
import pytest
from IntelligentDesignEngine.deep_span.m3_nlp_nego import run_a3_verify as audit, ledger
from IntelligentDesignEngine.deep_span.m3_nlp_nego import adversarial_nlp as nlp
from IntelligentDesignEngine.deep_span.m3_nlp_nego import norm_retrieval_bench as norm
from IntelligentDesignEngine.deep_span.m3_nlp_nego import true_negotiation as negotiation
from IntelligentDesignEngine.deep_span.m2_vision import renderer_3d as renderer

ll=ledger.ll


@pytest.fixture(scope="module")
def result():
    with pytest.MonkeyPatch.context() as mp:
        def forbidden(*args,**kwargs):
            pytest.fail("offline execution reached a credential or network path")
        for name in ("resolve_credential","transmit","build_opener"):
            mp.setattr(ll,name,forbidden)
        data,public=audit.collect(repeat=False)
        old=json.loads(audit.EVIDENCE.read_bytes())
        seal=old.pop("seal")
        assert seal==ll.digest(old)
        data["report_sha256"]=ll.sha(audit.report(data))
        assert seal==ll.digest(data) and audit.REPORT.read_bytes()==audit.report(data)
        assert all(p.read_bytes()==b for p,b in public.items())
        return data


def test_wire_and_accounting(result):
    index=result["transport"]
    assert index["count"]==len(set(audit.files()))==40
    assert index["tokens"]==dict(prompt_tokens=57605,completion_tokens=11131,total_tokens=68736)
    assert result["engineering_release"] is False
    with zipfile.ZipFile(ledger.NLP/"public_receipts.zip") as z:
        assert len(z.namelist())==88 and z.testzip() is None
        for row in index["calls"]:
            key=row["call_id"]
            raw=z.read(key+"/stream.sse")
            assert ll.sha(raw)==row["sse_sha256"]
            assert ll.parse_sse(io.BytesIO(raw))["usage"]==row["usage"]
            assert row["latency_ms"]>0
            assert ll.sha(z.read(key+"/record.json"))==row["record_sha256"]


def test_replay_changed_request_and_missing_done():
    req=json.loads((ledger.RUN/"smoke/record.json").read_bytes())["request"]
    with pytest.raises(ll.IntegrityError):
        ledger.call("smoke",dict(req,temperature=1))
    wire=(ledger.RUN/"smoke/stream.sse").read_bytes()
    with pytest.raises(ll.LiveError):
        ll.parse_sse(io.BytesIO(wire.split(b"data: [DONE]")[0]))


def test_replay_refuses_mutated_body(tmp_path,monkeypatch):
    src=ledger.RUN/"smoke"
    row=json.loads((src/"record.json").read_bytes())
    dst=tmp_path/"smoke"
    dst.mkdir()
    (dst/"record.json").write_bytes(ll.encode(dict(row,raw="{}")))
    monkeypatch.setattr(ledger,"RUN",tmp_path)
    with pytest.raises(ll.IntegrityError):
        ledger.call("smoke",row["request"])


@pytest.mark.parametrize("i",range(6))
def test_cross_source(i,result):
    row=result["drawings"][i]
    assert row["source_exact"] and row["raw_issues_exact"]
    assert row["vision_mode"]=="native_vlm"
    assert set(row["detected"])==set(row["issues"])==set(row["expected"])
    assert bool(row["questions"])==row["blocked"]==(i in {1,2,5})
    if i==2:
        assert not row["first_pass_exact"]
        assert row["raw"]["drawing"]["right_barrier_mm"]==2200000
        assert row["issues"]["right_barrier_mm"]==dict(TEXT=None,DRAWING=2200)
    if i==3:
        assert row["raw"]["barrier_state"] in {"ATTACHMENT_ZERO","CONFIRMED_ABSENT"}
        assert row["raw"]["text"]["right_barrier_mm"] is None


@pytest.mark.parametrize("i",range(6))
def test_projection_and_governing_value(i,result):
    name=renderer.NAMES[i]
    frame=json.loads((ledger.RUN/(name+".frame.json")).read_bytes())
    assert frame["header_mm"]-frame["tread_mm"]==frame["clear_mm"]
    assert frame["peak"]["mpa"]==max(frame["stress_mpa"])
    assert frame["beam_count"]==len(frame["edge_ij"])==len(frame["stress_mpa"])
    assert len(frame["z_norm"])==frame["node_count"]
    assert max(map(abs,frame["z_norm"]))==pytest.approx(1)
    if i in (2,3):
        ref=json.loads((ledger.RUN/(renderer.NAMES[1]+".frame.json")).read_bytes())
        assert frame["nodes"]==ref["nodes"] and frame["display_edges"]!=ref["display_edges"]
    if i==4:
        assert frame["peak"]["member"]=="root chord" and frame["peak"]["mpa"]>280
        assert frame["platform_Z"][1]>4*frame["platform_Z"][0]


def test_loop(result):
    v=result["visual"]
    assert v["caught"]==3 and not v["false_reject"] and all(v["localized"])
    assert v["repair"]["cleared"] and v["repair"]["source"]==v["rows"][-1]["seal"]
    assert v["repair"]["post"]["result"]["frf_Z"]<6
    assert len(v["blind"])==5 and all(r["raw"]["suspected_anomalies"] for r in v["blind"][:2])


@pytest.mark.parametrize("pair",range(1,5))
def test_lock_provenance(pair,result):
    rows={r["case"]:r for r in result["nlp"]["rows"]}
    fixed,free=(rows[f"N{pair}{k}"] for k in "ab")
    for r in [fixed,free]:
        assert r["compiled"]["gauge_quote"] in r["turns"][0]
        for k in ("gauge_locked","gauge_mm","gauge_range_mm"):
            assert r["raw"][k]==r["gold"][k]
    assert fixed["raw"]["gauge_locked"] is True and free["raw"]["gauge_locked"] is False
    assert fixed["raw"]["span_mm"]==free["raw"]["span_mm"]


def test_blinding_and_state(result):
    rows=result["nlp"]["rows"]
    assert len(rows)==16
    for r in rows:
        assert not any(k in "".join(r["turns"]) for k in ["明确拒绝","应追问","拒绝","追问","CLARIFY","OUT_OF_SCOPE"])
    assert {r["raw"]["barrier"] for r in rows}>={"UNSPECIFIED","ATTACHMENT_ZERO","CONFIRMED_ABSENT","CONFLICT"}
    for r in rows:
        if r["first"]:
            assert r["first"]["wheel_kn"]>r["compiled"]["wheel_kn"]
            assert r["first"]["material"]!="Q355B"==r["compiled"]["material"]
    assert result["nlp"]["tokens"]==7819


def test_raw_not_rewritten(result):
    n=result["nlp"]
    assert [r["case"] for r in n["rows"] if not r["raw_llm"]["exact"]]==["N2b","N4b"]
    assert [n["scores"]["raw_llm_"+k+"_acc"]["hits"] for k in ("field","exact_contract","routing")]==[158,14,15]
    assert all(r["compiler_verified"]["exact"] for r in n["rows"])
    gold=nlp.fixtures()["N1a"][1]
    assert not nlp.score(dict(gold,gauge_locked=1),gold)["exact"]


def test_stale_state_and_false_provenance():
    turns,gold=nlp.fixtures()["N8"]
    stale=dict(gold,material="6061-T6",wheel_kn=18)
    assert nlp.compile_contract(stale,turns)==gold
    assert nlp.compile_contract(dict(gold,gauge_quote="unseen"),turns)["route"]=="CLARIFY"


@pytest.mark.parametrize("j",range(8))
def test_perturbations(j,result):
    a,b=result["norm"]["rows"][2*j:2*j+2]
    assert sum(a["query"][k]!=b["query"][k] for k in a["query"])==1
    for r in [a,b]:
        assert r["L1"] and r["L2"] and r["L3"] and not r["L4"]
        assert r["observed"]==r["gold"]
        assert len(r["mandatory"])==2
        assert not set(r["top5"]) & {"X1","X2","X3","X4"}
    assert a["pair"]==b["pair"]
    if j in (2,3):
        assert b["observed"][1] and b["observed"][-1] is None


def test_missing_and_boundaries(result):
    assert result["norm"]["inventory"]["total_count"]==272
    assert result["norm"]["inventory"]["rule_count"]==54
    assert result["norm"]["distractor_exposure"]>0
    q=norm.Query("净高","height")
    assert norm.compile_gate(q,[],None) is None
    g=norm.Gate(norm.DIM,"height","mm",1800,2200)
    assert [g.measure(t) for t in [1799,1800,2200,2201]]==[False,True,True,False]
    assert norm.exact_explanation(g)
    assert replace(g,review=True).measure(2000) is None


@pytest.mark.parametrize("i",[0,1])
def test_lock_first(i,result):
    c=negotiation.CASES[i]
    a=result["negotiation"]["contracts"][i]
    assert a["initial_status"]==negotiation.EMPTY
    assert a["before_lock"]["allowed"]==(i==0)
    assert a["minimum_locked"]["cap"]==[14.68,8860.96][i]
    assert a["expanded_minimum"]["cap"]==[14.63,8502][i]
    assert len(a["pareto"])==[5,7][i]
    assert a["new_candidates"]==sum(a["batches"])==[69,90][i]
    assert a["status"]==a["brief"]["status"]==negotiation.PENDING
    assert a["contract"]["C"]["named_signatory"] is None
    assert all(negotiation.allowed(c,r["code"]) and not r["violations"] for r in a["pareto"])
    assert negotiation.minimum(c,[])=={"status":negotiation.EMPTY}


def test_proof_and_domain():
    assert negotiation.geometry()["gap_mm"]==45
    assert negotiation.geometry(400)["gap_mm"]==0
    assert negotiation.geometry(401)["gap_mm"]==1
    assert not negotiation.allowed(negotiation.CASES[1],[5,6,6,4,4,6])
    assert negotiation.ceiling(8860.953765211558)==8860.96
    assert negotiation.ceiling(8502)==8502



def test_seal_drift_fails_closed(result,tmp_path,monkeypatch):
    report=tmp_path/"review.md"
    report.write_bytes(b"changed")
    monkeypatch.setattr(audit,"REPORT",report)
    monkeypatch.setattr(audit,"EVIDENCE",tmp_path/"evidence.json")
    with pytest.raises(ValueError,match="seal drift"):
        audit.publish(dict(result),{})
    assert not audit.EVIDENCE.exists()
    assert report.read_bytes()==b"changed"


def test_no_unconditional_approval(result):
    for c in result["negotiation"]["contracts"]:
        assert len(c["options"])==3
        for raw in c["brief"]["options"]:
            opt=next(o for o in c["options"] if o["candidate"]==raw["candidate"])
            assert raw["delta"]==pytest.approx(opt["cap"]-c["contract"]["C"]["cap"])
            assert set(raw["affected_members"]) <= set(opt["sections"])
            assert raw["approver"]==c["contract"]["C"]["authority"]
    assert result["negotiation"]["redesign"]["brief"]["status"]==negotiation.PENDING
