from __future__ import annotations

import numpy as np
import pandas as pd

from .config import Config

_BUCKET_PARAMS = {
    "沪深300": {
        "drift": 0.00015,
        "vol": 0.009,
        "start_index": 4000.0,
        "share_base": 150e8,
        "nav0": 2.0,
        "flow_sigma": 8e8,
        "spike_prob": 0.003,
        "reversion": 0.02,
    },
    "中证500": {
        "drift": 0.00010,
        "vol": 0.013,
        "start_index": 6000.0,
        "share_base": 60e8,
        "nav0": 2.0,
        "flow_sigma": 10e8,
        "spike_prob": 0.004,
        "reversion": 0.02,
    },
    "中证1000": {
        "drift": 0.00005,
        "vol": 0.015,
        "start_index": 6500.0,
        "share_base": 40e8,
        "nav0": 2.0,
        "flow_sigma": 5e8,
        "spike_prob": 0.004,
        "reversion": 0.02,
    },
    "创业板指": {
        "drift": -0.00138,
        "vol": 0.016,
        "start_index": 2800.0,
        "share_base": 150e8,
        "start_shares_list": [200e8, 150e8, 80e8],
        "trend_total_ratio": 2.03,
        "nav0": 2.5,
        "flow_sigma": 5e8,
        "spike_prob": 0.0,
    },
}

_FALLBACK_PARAMS = {
    "drift": 0.0001,
    "vol": 0.01,
    "start_index": 1000.0,
    "share_base": 50e8,
    "nav0": 2.0,
    "flow_sigma": 5e8,
    "spike_prob": 0.003,
    "reversion": 0.02,
}


def _params(bucket: str) -> dict:
    return _BUCKET_PARAMS.get(bucket, _FALLBACK_PARAMS)


def _events(start: pd.Timestamp, end: pd.Timestamp) -> dict:
    all_events = {
        ("沪深300", pd.Timestamp("2026-12-22")): ("total", 120e8),
        ("沪深300", pd.Timestamp("2026-12-23")): ("total", 133e8),
        ("中证500", pd.Timestamp("2026-12-23")): ("single", 29e8),
        # 单只基金的天量申购：用来演示“同向度”如何过滤障眼法
        ("沪深300", pd.Timestamp("2026-11-18")): ("single", 90e8),
    }
    return {key: value for key, value in all_events.items() if start <= key[1] <= end}


def generate_demo_data(
    cfg: Config,
    start: str = "2026-01-05",
    end: str = "2026-12-23",
    seed: int = 57,
) -> pd.DataFrame:
    """生成带注入事件的合成 ETF 面板，仅用于跑通流程，不代表真实行情。"""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(start, end)
    n = len(dates)
    if n < 3:
        raise ValueError("区间太短")
    events = _events(dates[0], dates[-1])
    rows: list[dict] = []

    for bucket, spec in cfg.buckets.items():
        params = _params(bucket)
        codes = list(spec.core_codes)
        k = len(codes)

        idx_rets = rng.normal(params["drift"], params["vol"], n)
        idx_close = np.empty(n)
        idx_close[0] = params["start_index"]
        for i in range(1, n):
            idx_close[i] = idx_close[i - 1] * (1.0 + idx_rets[i])

        if (
            "start_shares_list" in params
            and len(params["start_shares_list"]) == k
        ):
            start_shares = list(params["start_shares_list"])
        else:
            start_shares = [params["share_base"]] * k

        trend_g = None
        if params.get("trend_total_ratio"):
            trend_g = float(np.log(params["trend_total_ratio"]) / (n - 1))

        for j, code in enumerate(codes):
            nav = np.empty(n)
            nav[0] = params["nav0"] * (1.0 + rng.normal(0, 0.01))
            for i in range(1, n):
                nav[i] = max(
                    0.05,
                    nav[i - 1] * (1.0 + idx_rets[i] + rng.normal(0, 0.002)),
                )

            s0 = start_shares[j]
            shares = np.empty(n)
            shares[0] = s0
            amount = np.empty(n)
            amount[0] = s0 * nav[0] * rng.uniform(0.012, 0.035)

            for i in range(1, n):
                date = dates[i]
                event = events.get((bucket, date))
                if event is not None:
                    kind, value = event
                    if kind == "total":
                        flow = value / k
                    else:
                        flow = value if j == 0 else 0.0
                elif trend_g is not None:
                    target = s0 * np.exp(trend_g * i)
                    flow = (target - shares[i - 1]) * nav[i] + rng.normal(
                        0, params["flow_sigma"]
                    )
                else:
                    flow = -params.get("reversion", 0.0) * (
                        shares[i - 1] - s0
                    ) * nav[i] + rng.normal(0, params["flow_sigma"])
                    if rng.random() < params["spike_prob"]:
                        flow += rng.choice([-1.0, 1.0]) * rng.uniform(
                            4.0, 8.0
                        ) * params["flow_sigma"]

                shares[i] = shares[i - 1] + flow / nav[i]
                size = shares[i] * nav[i]
                amount[i] = (
                    size * rng.uniform(0.012, 0.035)
                    + abs(flow) * rng.uniform(0.5, 2.0)
                )

            for i in range(n):
                rows.append(
                    {
                        "date": dates[i].date().isoformat(),
                        "code": code,
                        "name": f"演示{bucket}ETF-{chr(65 + j)}",
                        "bucket": bucket,
                        "shares": float(shares[i]),
                        "nav": float(nav[i]),
                        "amount": float(amount[i]),
                        "index_close": float(idx_close[i]),
                    }
                )

    df = pd.DataFrame(rows)
    return df.sort_values(["date", "bucket", "code"]).reset_index(drop=True)
