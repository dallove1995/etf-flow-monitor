from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from etf_monitor.config import BucketConfig, Config, MetricConfig
from etf_monitor.signals import (
    _baseline_stats,
    _z_scores,
    build_bucket_signals,
    compute_fund_flows,
)


def _make_panel(flows_by_code: dict[str, np.ndarray]) -> pd.DataFrame:
    n = len(next(iter(flows_by_code.values())))
    dates = pd.bdate_range("2026-01-05", periods=n)
    rows = []
    for code, flows in flows_by_code.items():
        shares = np.empty(n)
        shares[0] = 100.0
        for i in range(1, n):
            shares[i] = shares[i - 1] + flows[i]
        for i, date in enumerate(dates):
            rows.append(
                {
                    "date": date,
                    "code": code,
                    "name": f"ETF-{code}",
                    "bucket": "测试",
                    "shares": shares[i],
                    "nav": 1.0,
                }
            )
    return pd.DataFrame(rows)


def _cfg(*codes: str, **metric_overrides) -> Config:
    metrics = MetricConfig(
        baseline_window=20,
        min_history=10,
        **metric_overrides,
    )
    return Config(
        buckets={"测试": BucketConfig("测试", tuple(codes))},
        metrics=metrics,
    )


def test_net_subscription_is_share_delta_times_nav():
    panel = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-01-05", "2026-01-06", "2026-01-07"]),
            "code": ["A", "A", "A"],
            "name": ["ETF-A"] * 3,
            "bucket": ["测试"] * 3,
            "shares": [100.0, 110.0, 110.0],
            "nav": [2.0, 2.1, 2.2],
        }
    )
    flows = compute_fund_flows(panel)
    assert np.isnan(flows.loc[0, "net_subscription"])
    assert flows.loc[1, "net_subscription"] == pytest.approx(21.0)
    assert flows.loc[2, "net_subscription"] == pytest.approx(0.0)


def test_split_is_removed_from_flow_and_shares_are_rebased():
    panel = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-01-05", "2026-01-06", "2026-01-07"]),
            "code": ["A", "A", "A"],
            "name": ["ETF-A"] * 3,
            "bucket": ["测试"] * 3,
            "shares": [100.0, 200.0, 200.0],
            "nav": [2.0, 1.0, 1.0],
        }
    )
    flows = compute_fund_flows(panel)
    assert flows.loc[1, "split_factor"] == pytest.approx(2.0)
    assert flows.loc[1, "delta_shares"] == pytest.approx(0.0)
    assert flows.loc[1, "net_subscription"] == pytest.approx(0.0)
    assert flows.loc[0, "shares_adjusted"] == pytest.approx(200.0)
    assert flows.loc[1, "shares_adjusted"] == pytest.approx(200.0)


def test_large_inflow_on_a_down_day_is_not_treated_as_split():
    panel = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-07-16", "2026-07-17"]),
            "code": ["A", "A"],
            "name": ["ETF-A"] * 2,
            "bucket": ["测试"] * 2,
            "shares": [100.0, 114.5],
            "nav": [2.0, 1.86],
        }
    )
    flows = compute_fund_flows(panel)
    assert flows.loc[1, "split_factor"] == pytest.approx(1.0)
    assert flows.loc[1, "net_subscription"] > 0


def test_robust_z_uses_prior_median_and_mad():
    values = np.array([-1.0, 1.0] * 10 + [5.0])
    stats = _baseline_stats(values, window=20, min_history=20)
    z_robust, z_classic = _z_scores(values, stats)
    assert stats.loc[20, "median"] == pytest.approx(0.0)
    assert stats.loc[20, "mad"] == pytest.approx(1.0)
    assert z_robust[20] == pytest.approx(5.0 / 1.4826)
    assert z_classic[20] > z_robust[20]
    assert np.isnan(z_robust[0])


def test_two_day_collective_inflow_triggers_after_persistence_confirms():
    n = 17
    base = np.array([1e8 if i % 2 == 0 else -1e8 for i in range(n)])
    flows = {
        "A": base.copy(),
        "B": base.copy(),
        "C": -base.copy(),
        "D": -base.copy(),
    }
    for code in flows:
        flows[code][-2:] = 100e8
    panel = _make_panel(flows)
    cfg = _cfg("A", "B", "C", "D")
    signals = build_bucket_signals(
        compute_fund_flows(panel), "测试", ("A", "B", "C", "D"), cfg
    )

    first = signals.iloc[-2]
    second = signals.iloc[-1]
    assert first["confidence"] == pytest.approx(70.0)
    assert not bool(first["suspected"])
    assert "持续性未确认" in first["reason"]

    assert second["streak"] == 2
    assert bool(second["suspected"])
    assert second["confidence"] >= 70.0
    assert second["confidence"] > first["confidence"]
    assert second["co_movement"] == pytest.approx(1.0)
    # 前一日的大额流入会进入后一日的基线，所以估算值略低于 800。
    assert 790.0 <= second["estimated_excess_yi"] <= 800.0
    assert second["estimate_low_yi"] < second["estimated_excess_yi"]
    assert second["estimated_excess_yi"] < second["estimate_high_yi"]


def test_single_fund_spike_does_not_pass_co_movement_gate():
    n = 17
    base = np.array([1e8 if i % 2 == 0 else -1e8 for i in range(n)])
    flows = {
        "A": base.copy(),
        "B": base.copy(),
        "C": -base.copy(),
        "D": -base.copy(),
    }
    flows["A"][-1] = 100e8
    flows["B"][-1] = 0.0
    flows["C"][-1] = 0.0
    flows["D"][-1] = 0.0
    panel = _make_panel(flows)
    cfg = _cfg("A", "B", "C", "D")
    signals = build_bucket_signals(
        compute_fund_flows(panel), "测试", ("A", "B", "C", "D"), cfg
    )
    last = signals.iloc[-1]
    # 默认是金额口径：单只 +100 亿、其余为 0 时，金额同向度为 100%，
    # 所以必须同时看“同向只数”，不能只看金额。
    assert last["co_movement"] == pytest.approx(1.0)
    assert last["co_movement_count"] == pytest.approx(0.25)
    assert not bool(last["suspected"])
    assert "持续性未确认" in last["reason"]
    assert last["confidence"] == pytest.approx(70.0)
    assert np.isnan(last["estimated_excess_yi"])


def test_count_mode_filters_single_fund_spike_by_breadth():
    n = 17
    base = np.array([1e8 if i % 2 == 0 else -1e8 for i in range(n)])
    flows = {
        "A": base.copy(),
        "B": base.copy(),
        "C": -base.copy(),
        "D": -base.copy(),
    }
    flows["A"][-1] = 100e8
    flows["B"][-1] = 0.0
    flows["C"][-1] = 0.0
    flows["D"][-1] = 0.0
    panel = _make_panel(flows)
    cfg = _cfg("A", "B", "C", "D", co_movement_mode="count")
    signals = build_bucket_signals(
        compute_fund_flows(panel), "测试", ("A", "B", "C", "D"), cfg
    )
    last = signals.iloc[-1]
    assert last["co_movement"] == pytest.approx(0.25)
    assert last["co_movement_value"] == pytest.approx(1.0)
    assert not bool(last["suspected"])
    assert "同向度不足" in last["reason"]
