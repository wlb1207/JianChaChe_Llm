"""Offline publication regression. No COM session, solver, network or rendering."""
import json
import math
import statistics as stats
import subprocess
import sys

import pytest

from IntelligentDesignEngine.deep_span.origin_plots import data_prep as dp
from IntelligentDesignEngine.deep_span.origin_plots import verify_origin_figures as check


@pytest.fixture(scope="module")
def prepared():
    return dp.prepare()


def test_provenance_and_tamper_detection(tmp_path, monkeypatch):
    assert len(dp.SHA) == 7
    for name, expected in dp.SHA.items():
        assert dp.digest(dp.source(name)) == expected
    name = next(iter(dp.SHA))
    path = tmp_path / name
    path.parent.mkdir()
    path.write_bytes(dp.source(name)+b"\r\n")
    monkeypatch.setattr(dp, "DOCS", tmp_path)
    with pytest.raises(ValueError, match="source hash"):
        dp.prepare()


def test_shell_and_utilization(prepared):
    t, s = prepared
    assert len(t["Fig1a"]) == 7
    assert max(r[2] for r in t["Fig1a"][1:]) < 1
    base, improved = t["Fig1b"][1:]
    assert [round(r[4], 2) for r in (base, improved)] == [83.52, 59.39]
    assert improved[5] == 62872
    assert 100*(1-improved[4]/base[4]) == pytest.approx(s["hotspot_drop"])
    assert [round(x, 3) for x in improved[1:4]] == [1.824, 1.161, 1.020]
    assert [round(x, 1) for x in s["drops"]] == [57.7, 55.2]
    assert [round(x, 3) for x in t["Fig6a"][1][1:]] == [1.257, 1.371, .177, 1]
    assert [round(x, 3) for x in t["Fig6a"][2][1:]] == [.532, .615, .023, 0]
    assert all(0 < x < 1 for r in t["Fig6b"][1:] for x in r[1:5])


def test_convergence(prepared):
    t, s = prepared
    _, v, runs, *_ = dp.inputs()
    assert len(runs) == 192*8
    assert len(t["Fig2b"]) == 17
    for i, arm in enumerate(reversed(v["ablation"]), 1):
        for row in t["Fig2a"][1:]:
            sample = [r["HV"] for r in runs if r["arm"] == arm["arm"] and r["evals"] == row[0]]
            assert len(sample) == 48
            assert stats.fmean(sample) == pytest.approx(row[i])
            assert row[i+4] == pytest.approx(stats.stdev(sample)/math.sqrt(48))
        assert t["Fig2a"][-1][i] == pytest.approx(arm["hv96"])
    assert sum(r[1] > r[2] for r in t["Fig2b"][1:]) == s["wins"] == 14
    assert round(s["p"], 4) == .0362


def test_learning_and_negotiation(prepared):
    t, s = prepared
    assert round(s["gain"], 1) == 30.8
    assert [round(r[4]*100, 1) for r in t["Fig3a"][1:]] == [70.6, 83.1, 88.5, 85.2]
    assert t["Fig3b"][-1] == [20, 19, 7, 20]
    assert t["Fig3c"][1:] == [[0, .5], [1, .375], [2, .3]]
    assert len({r[3] for r in t["Fig4a"][1:]}) == 29
    assert sorted(r[2] for r in t["Fig4a"][1:] if r[2]) == ["economy", "light", "stiff", "wheel"]
    assert [round(r[3], 2) for r in t["Fig4b"][1:]] == [14.68, 14.96, 16.22, 8.32, 8.57, 9.02]


def test_fidelity(prepared):
    t, s = prepared
    rows = t["Fig5a"][1:]
    assert len({r[0] for r in rows}) == 9
    assert [r[0] for r in rows if r[-1] == "FAIL"] == ["REPAIR_BEFORE"]
    assert max(abs(x-y)/y*100 for _, x, y, _ in rows) == pytest.approx(s["max_error_pct"])
    assert s["max_error_pct"] < .29 and .9999 < s["r2"] <= 1
    assert [r[0] for r in t["Fig5b"][1:]] == [5, 6, 7, 8, 9]


def test_csv_and_projects(prepared):
    evidence = json.loads(check.EVIDENCE.read_bytes())
    for k, table in prepared[0].items():
        payload = (dp.OUT / "csv" / (k+".csv")).read_bytes()
        assert payload.startswith(b"\xef\xbb\xbf") and payload == dp.csv_bytes(table)
    for f in [dp.MASTER]+[s+".opju" for s in dp.STEMS]:
        raw = (dp.OUT / f).read_bytes()
        assert check.opju(raw) == "CPYUA"
        assert dp.digest(raw) == evidence["artifacts"][f]["sha256"]
    assert len(evidence["reopened"][dp.MASTER]) == 6


@pytest.mark.parametrize("stem", dp.STEMS)
def test_native_exports(stem):
    png = dp.OUT / (stem+".png")
    item = check.png_stats(png)
    assert (item["width"], item["height"], item["dpi"]) == (3840, 1920, 600)
    assert min(item["navy"], item["coral"]) > 1500
    assert min(item["white_margins_ltrb"]) >= 8
    emf = png.with_suffix(".emf").read_bytes()
    assert check.emf_stats(emf)["vectors"] > 100
    with pytest.raises(ValueError):
        check.emf_stats(emf[:-20])


def test_native_replays_and_legend_positions():
    evidence = json.loads(check.EVIDENCE.read_bytes())
    records = evidence["reopened"]
    assert len(records) == 7 and sum(len(value) for value in records.values()) == 12
    for i, stem in enumerate(dp.STEMS, 1):
        name = f"Fig{i}"
        a = records[stem+".opju"][name]
        assert a == records[dp.MASTER][name]
        assert a["pixel_difference"] == 0
        assert evidence["legend_guard_nonwhite_pixels"][name] == [0]*len(a["boxes"])
        layout = evidence["artifacts"][stem+".png"]["layout"]
        assert layout["boxed_legends"] == len(a["boxes"]) == (3 if i == 3 else 2)
        assert layout["frame_y_px"][0] == layout["frame_y_px"][1]
        panels = [p for p in a["panels"] if not any(p[k] for k in ("right", "inset", "hidden"))]
        assert len(panels) == len(a["boxes"])
        for (x, y, w, h), panel in zip(a["boxes"], panels):
            left, top, width, height = panel["rect"]
            assert left < x < x+w < left+width and top < y < y+h < top+height


def test_cli():
    proc = subprocess.run([sys.executable, "-B", "-X", "utf8", "-m", check.__name__, "--offline"],
                          cwd=dp.ROOT, capture_output=True, check=True, encoding="utf-8")
    result = json.loads(proc.stdout)
    assert not proc.stderr and result["status"] == "PASS"
    assert result["zero_diff_reopens"] == 12 and result["clear_legends"] == 13
    assert result["sha256"] == json.loads(check.EVIDENCE.read_bytes())["sha256"]
