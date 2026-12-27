from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from etf_monitor.config import Config
from etf_monitor.pipeline import run_pipeline
from etf_monitor.synthetic import generate_demo_data

ROOT = Path(__file__).resolve().parents[1]
EVENT_DAY = pd.Timestamp("2026-12-23")
FAKE_DAY = pd.Timestamp("2026-11-18")


@pytest.fixture(scope="module")
def demo():
    cfg = Config.load(ROOT / "config.demo.json")
    panel = generate_demo_data(cfg)
    return cfg, panel


def test_demo_pipeline_outputs(tmp_path, demo):
    cfg, panel = demo
    signals, decomposition = run_pipeline(
        panel,
        cfg,
        tmp_path,
        source_label="合成演示数据（非真实行情）",
    )
    for name in ("signals.csv", "decomposition.csv", "summary.json", "report.html"):
        assert (tmp_path / name).exists()

    summary = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert summary["as_of"] == "2026-12-23"
    assert "不代表成交确认" in summary["disclaimer"]
    html_text = (tmp_path / "report.html").read_text(encoding="utf-8")
    assert "合成演示数据" in html_text
    assert "不代表成交确认" in html_text

    hs300 = signals[signals["bucket"] == "沪深300"].set_index("date")
    event = hs300.loc[EVENT_DAY]
    assert bool(event["suspected"]) is True
    assert event["net_subscription_yi"] == pytest.approx(133.0, abs=1e-6)
    assert event["confidence"] >= 70.0
    assert event["streak"] >= 2
    assert 230.0 < event["estimated_excess_yi"] < 270.0
    assert event["estimate_low_yi"] < event["estimated_excess_yi"]
    assert event["estimated_excess_yi"] < event["estimate_high_yi"]

    fake = hs300.loc[FAKE_DAY]
    assert bool(fake["suspected"]) is False
    assert fake["net_subscription_yi"] == pytest.approx(90.0, abs=1e-6)
    assert fake["co_movement"] == pytest.approx(0.25)
    assert fake["co_movement_value"] == pytest.approx(1.0)
    assert fake["co_movement_count"] == pytest.approx(0.25)
    assert "同向度不足" in fake["reason"]

    csi500 = signals[
        (signals["bucket"] == "中证500") & (signals["date"] == EVENT_DAY)
    ].iloc[0]
    assert bool(csi500["suspected"]) is False
    assert csi500["net_subscription_yi"] == pytest.approx(29.0, abs=1e-6)
    assert csi500["z_score"] < 3.0
    assert csi500["co_movement"] == pytest.approx(1.0 / 3.0)

    cyb = signals[
        (signals["bucket"] == "创业板指") & (signals["date"] == EVENT_DAY)
    ].iloc[0]
    assert bool(cyb["suspected"]) is False
    assert cyb["confidence"] < 70.0
    assert 25.0 <= cyb["confidence"] <= 45.0

    flagged = signals[signals["suspected"].fillna(False)]
    assert flagged["date"].tolist() == [EVENT_DAY]
    assert flagged["bucket"].tolist() == ["沪深300"]

    decomp = decomposition.set_index("bucket")
    cyb_d = decomp.loc["创业板指"]
    assert cyb_d["index_return_pct"] < -0.2
    assert cyb_d["shares_change_pct"] > 0.8
    assert cyb_d["size_change_pct"] > 0.1
    assert cyb_d["cumulative_net_subscription_yi"] > 700.0


def test_demo_is_reproducible():
    cfg = Config.load(ROOT / "config.demo.json")
    assert generate_demo_data(cfg).equals(generate_demo_data(cfg))
