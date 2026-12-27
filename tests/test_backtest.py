from __future__ import annotations

import pandas as pd

from etf_monitor.backtest import evaluate_windows, threshold_grid


def _signals() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": pd.to_datetime(
                ["2026-04-07", "2026-04-07", "2026-04-08", "2026-04-10"]
            ),
            "bucket": ["沪深300", "中证500", "沪深300", "沪深300"],
            "suspected": [True, True, False, False],
            "confidence": [94.0, 72.0, 60.0, 80.0],
            "z_score": [8.0, 4.5, 2.0, 5.0],
            "co_movement": [1.0, 1.0, 0.75, 0.75],
            "streak": [2, 2, 2, 2],
            "net_subscription_yi": [120.0, 20.0, 10.0, 30.0],
            "estimated_excess_yi": [100.0, 15.0, float("nan"), float("nan")],
        }
    )


def _labels() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "window_id": ["wb1", "wb2"],
            "start_date": pd.to_datetime(["2026-04-07", "2026-04-07"]),
            "end_date": pd.to_datetime(["2026-04-10", "2026-04-10"]),
            "bucket": ["沪深300", "全部"],
            "label": ["测试窗口", "全市场窗口"],
            "source_url": ["", ""],
        }
    )


def test_evaluate_windows_bucket_scope_and_all():
    result = evaluate_windows(_signals(), _labels())
    assert result.loc[0, "hit"]
    assert result.loc[0, "flagged_days"] == 1
    assert result.loc[0, "flagged_buckets"] == "沪深300"
    assert result.loc[1, "hit"]
    assert result.loc[1, "flagged_days"] == 1
    assert result.loc[1, "max_confidence"] == 94.0
    assert result.loc[0, "net_subscription_yi"] == 160.0


def test_threshold_grid_recomputes_gate():
    grid = threshold_grid(
        _signals(),
        _labels(),
        suspect_scores=[60.0, 95.0],
        suspect_zs=[3.0, 9.0],
        suspect_co_movement=0.75,
        persistence_confirmed_streak=2,
    )
    strict = grid[(grid["suspect_score"] == 95.0) & (grid["suspect_z"] == 9.0)]
    assert strict.iloc[0]["flagged_rows"] == 0
    assert strict.iloc[0]["windows_hit"] == 0

    loose = grid[(grid["suspect_score"] == 60.0) & (grid["suspect_z"] == 3.0)]
    assert loose.iloc[0]["flagged_rows"] == 3
    assert loose.iloc[0]["windows_hit"] == 2
