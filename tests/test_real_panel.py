from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from etf_monitor.config import Config
from etf_monitor.data import load_panel
from etf_monitor.signals import build_decomposition, build_signals, compute_fund_flows

ROOT = Path(__file__).resolve().parents[1]
EVENT_DAY = pd.Timestamp("2026-12-23")


def test_real_panel_reproduces_key_event_numbers():
    cfg = Config.load(ROOT / "config.json")
    panel = load_panel(ROOT / "data" / "real_etf_panel.csv")
    flows = compute_fund_flows(panel)
    signals = build_signals(flows, cfg)

    day = signals[signals["date"] == EVENT_DAY].set_index("bucket")
    hs300 = day.loc["沪深300"]
    assert hs300["net_subscription_yi"] == pytest.approx(133.530890, abs=0.02)
    assert hs300["z_score"] == pytest.approx(9.415315, abs=0.01)
    assert hs300["co_movement"] == pytest.approx(0.922435, abs=0.001)
    assert hs300["co_movement_count"] == pytest.approx(0.25)
    assert hs300["confidence"] == pytest.approx(89.346088, abs=0.05)
    assert bool(hs300["suspected"]) is True
    assert bool(hs300["breadth_warning"]) is True

    csi500 = day.loc["中证500"]
    assert csi500["net_subscription_yi"] == pytest.approx(28.907334, abs=0.02)
    assert csi500["confidence"] == pytest.approx(55.891995, abs=0.05)
    assert bool(csi500["suspected"]) is False

    cyb = day.loc["创业板指"]
    assert cyb["confidence"] == pytest.approx(38.472783, abs=0.05)
    assert bool(cyb["suspected"]) is False

    splits = flows[flows["split_factor"] != 1.0]
    assert splits["code"].tolist() == ["159977"]
    assert splits["date"].tolist() == [pd.Timestamp("2025-09-12")]
    assert splits["split_factor"].iloc[0] == pytest.approx(2.0)

    decomposition = build_decomposition(panel, cfg).set_index("bucket")
    cyb_year = decomposition.loc["创业板指"]
    assert cyb_year["index_return_pct"] == pytest.approx(-0.316511, abs=0.005)
    assert cyb_year["shares_change_pct"] == pytest.approx(1.078052, abs=0.005)
    assert cyb_year["cumulative_net_subscription_yi"] > 900.0
