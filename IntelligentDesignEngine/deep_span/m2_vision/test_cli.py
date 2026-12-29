"""Offline image CLI checks. No network access or writes to a frozen ledger."""
import json
from unittest.mock import patch

from PIL import Image
import pytest

from IntelligentDesignEngine.deep_span.m2_vision import cli, ledger


@pytest.mark.parametrize("flag,kind", [("--review-drawing", "drawing"), ("--review-3d", "3d")])
def test_one_image(flag, kind, tmp_path, capsys):
    path = tmp_path / "复核.png"
    Image.new("RGB", (256, 130), "white").save(path)
    with patch.object(cli, "NativeVlmLedger", side_effect=AssertionError("offline")):
        assert cli.main([flag, str(path)]) == 0
    meta = json.loads(capsys.readouterr().out)
    assert meta["kind"] == kind and meta["image"]["sha256"] == ledger.sha256_file(path)
    assert meta["offline_check"]["issues"] == ["LOW_CONTRAST_OR_EMPTY"]
    assert meta["engineering_release"] is False and meta["live_vlm"] is None
    assert ledger.DEFAULT_ROOT.name == "deep_span_m2_vision_t2_r6_20261226"
    path.write_bytes(b"not a PNG")
    assert cli.main([flag, str(path)]) == 2
    assert json.loads(capsys.readouterr().out)["engineering_release"] is False


def test_live_requires_explicit_opt_in(tmp_path, monkeypatch):
    path = tmp_path / "input.jpg"
    Image.new("RGB", (256, 160)).save(path)
    monkeypatch.setattr(cli, "_LIVE_ROOT", tmp_path / "reviews")
    with patch.object(cli, "NativeVlmLedger") as ledger_mock:
        ledger_mock.return_value.ask.return_value = {"response": {"engineering_release": False}}
        result = cli.review_image(path, "3d", live=True)
        assert result["live_vlm"] and ledger_mock.call_args.kwargs["live"] is True
        assert ledger_mock.return_value.ask.call_args.args[0].read_bytes().startswith(b"\x89PNG")


def test_receipt_neutrality_and_nested_release_guard(tmp_path, monkeypatch):
    path = tmp_path / "三六重工-SanLiu.png"
    Image.new("RGB", (150, 150)).save(path)
    monkeypatch.setattr(cli, "_LIVE_ROOT", tmp_path / "reviews")
    with patch.object(cli, "NativeVlmLedger") as client:
        assert cli.review_image(path, "drawing")["image"]["name"] == "项目单位-项目单位.png"
        with pytest.raises(ValueError):
            cli.review_image(path, "drawing", live="false")
        assert client.call_count == 0
        client.return_value.ask.return_value = {"response": {"findings": [{"engineering_release": True}]}}
        with pytest.raises(ValueError, match="release"):
            cli.review_image(path, "drawing", live=True)
