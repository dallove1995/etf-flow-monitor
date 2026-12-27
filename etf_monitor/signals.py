from __future__ import annotations

import numpy as np
import pandas as pd

from .config import Config, MetricConfig

MAX_FINITE_Z = 99.0
YI = 1e8

_SPLIT_CANDIDATES = np.array(
    [0.1, 0.2, 0.25, 0.5, 0.75, 1.0, 1.1, 1.2, 1.25, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 10.0]
)


def _infer_split_factor(share_ratio: float, nav_ratio: float) -> float:
    """从份额/净值同日跳变推断拆分或合并倍数（只用于把人工跳变从流量中剔除）。"""
    if not np.isfinite(share_ratio) or not np.isfinite(nav_ratio):
        return 1.0
    if share_ratio <= 0 or nav_ratio <= 0:
        return 1.0
    score = np.abs(np.log(_SPLIT_CANDIDATES / share_ratio)) + np.abs(
        np.log((1.0 / _SPLIT_CANDIDATES) / nav_ratio)
    )
    return float(_SPLIT_CANDIDATES[int(np.argmin(score))])


def compute_fund_flows(panel: pd.DataFrame) -> pd.DataFrame:
    """Attach Δ份额 and approximate net subscription (Δ份额 × 当日净值).

    对份额拆分/合并做识别：份额与净值同日反向大幅跳变且乘积接近 1 时，
    先把前一日份额换算到拆分后的口径，再计算净申购。
    """
    df = panel.copy()
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values(["code", "date"]).reset_index(drop=True)
    prev_shares = df.groupby("code", sort=False)["shares"].shift(1)
    prev_nav = df.groupby("code", sort=False)["nav"].shift(1)
    share_ratio = df["shares"] / prev_shares
    nav_ratio = df["nav"] / prev_nav
    product = share_ratio * nav_ratio
    is_split = (
        ((share_ratio >= 1.20) | (share_ratio <= 0.80))
        & ((nav_ratio <= 0.85) | (nav_ratio >= 1.20))
        & ((product - 1.0).abs() < 0.08)
    )
    split_factor = np.ones(len(df))
    for i in np.flatnonzero(is_split.to_numpy()):
        split_factor[i] = _infer_split_factor(
            float(share_ratio.iloc[i]), float(nav_ratio.iloc[i])
        )
    df["split_factor"] = split_factor
    delta_shares = df["shares"] - prev_shares * df["split_factor"]
    df["delta_shares"] = delta_shares
    # 把历史份额也换算到最新口径，用于跨期份额变化；规模仍用原始 shares×nav。
    future_factor = np.ones(len(df))
    for _, group in df.groupby("code", sort=False):
        f = group["split_factor"].to_numpy()
        future = f[::-1].copy()
        future = np.concatenate(([1.0], np.cumprod(future[:-1])))
        future_factor[group.index.to_numpy()] = future[::-1]
    df["shares_adjusted"] = df["shares"] * future_factor
    df["net_subscription"] = df["delta_shares"] * df["nav"]
    return df


def _baseline_stats(values: np.ndarray, window: int, min_history: int) -> pd.DataFrame:
    """Rolling statistics using only the strictly prior `window` observations."""
    x = np.asarray(values, dtype=float)
    n = x.size
    cols = {
        name: np.full(n, np.nan)
        for name in ("median", "mad", "mean", "std", "p25", "p75")
    }
    for i in range(n):
        lo = max(0, i - window)
        hist = x[lo:i]
        hist = hist[np.isfinite(hist)]
        if hist.size < min_history:
            continue
        med = float(np.median(hist))
        cols["median"][i] = med
        cols["mad"][i] = float(np.median(np.abs(hist - med)))
        cols["mean"][i] = float(hist.mean())
        cols["std"][i] = float(hist.std(ddof=1)) if hist.size > 1 else np.nan
        cols["p25"][i] = float(np.percentile(hist, 25))
        cols["p75"][i] = float(np.percentile(hist, 75))
    return pd.DataFrame(cols)


def _baseline_stats_for_index(
    values, index: pd.DatetimeIndex, mc: MetricConfig
) -> pd.DataFrame:
    """回滚动基线或固定基线（固定基线只用于其结束日之后的日期）。"""
    x = np.asarray(values, dtype=float)
    if mc.baseline_mode == "fixed":
        start = pd.Timestamp(mc.baseline_start)
        end = pd.Timestamp(mc.baseline_end)
        hist = x[(index >= start) & (index <= end)]
        hist = hist[np.isfinite(hist)]
        if hist.size < mc.min_history:
            raise ValueError(
                f"固定基线 {start.date()}~{end.date()} 只有 {hist.size} 个有效样本，"
                f"少于 min_history={mc.min_history}"
            )
        med = float(np.median(hist))
        stats = pd.DataFrame(
            np.nan,
            index=index,
            columns=["median", "mad", "mean", "std", "p25", "p75"],
        )
        future = index > end
        stats.loc[future, "median"] = med
        stats.loc[future, "mad"] = float(np.median(np.abs(hist - med)))
        stats.loc[future, "mean"] = float(hist.mean())
        stats.loc[future, "std"] = float(hist.std(ddof=1))
        stats.loc[future, "p25"] = float(np.percentile(hist, 25))
        stats.loc[future, "p75"] = float(np.percentile(hist, 75))
        return stats
    return _baseline_stats(
        x, mc.baseline_window, mc.min_history
    ).set_axis(index)


def _z_scores(current, stats: pd.DataFrame):
    x = np.asarray(current, dtype=float)
    med = stats["median"].to_numpy()
    mad = stats["mad"].to_numpy()
    mean = stats["mean"].to_numpy()
    std = stats["std"].to_numpy()

    robust_sigma = 1.4826 * mad
    fallback = np.where(np.isfinite(std) & (std > 0), std, np.nan)
    scale = np.where(robust_sigma > 0, robust_sigma, fallback)
    with np.errstate(divide="ignore", invalid="ignore"):
        z_robust = np.where(
            np.isfinite(scale) & (scale > 0),
            (x - med) / scale,
            np.where(x == med, 0.0, np.sign(x - med) * MAX_FINITE_Z),
        )
        z_classic = np.where(
            np.isfinite(std) & (std > 0),
            (x - mean) / std,
            np.where(x == mean, 0.0, np.sign(x - mean) * MAX_FINITE_Z),
        )
    z_robust = np.where(np.isfinite(x) & np.isfinite(med), z_robust, np.nan)
    z_classic = np.where(np.isfinite(x) & np.isfinite(mean), z_classic, np.nan)
    return z_robust, z_classic


def _bucket_signal_frame(
    flows: pd.DataFrame,
    bucket: str,
    core_codes: tuple[str, ...],
    cfg: Config,
) -> pd.DataFrame:
    mc: MetricConfig = cfg.metrics
    sub = flows[flows["code"].isin(core_codes)]
    if sub.empty:
        return pd.DataFrame()

    codes = [c for c in core_codes if c in set(sub["code"])]
    piv = sub.pivot_table(
        index="date", columns="code", values="net_subscription", aggfunc="sum"
    ).reindex(columns=codes)
    idx = piv.index
    n = len(idx)
    if n == 0:
        return pd.DataFrame()

    total = piv.sum(axis=1, min_count=1)
    stats = _baseline_stats_for_index(total.to_numpy(), idx, mc)
    z_robust, z_classic = _z_scores(total.to_numpy(), stats)
    z = z_robust if mc.use_robust_z else z_classic

    active = piv.notna().sum(axis=1)
    co_count = (
        piv.gt(0).sum(axis=1) / active.where(active > 0)
    ).fillna(0.0).to_numpy(dtype=float)
    gross = piv.abs().sum(axis=1)
    co_value = (
        piv.clip(lower=0.0).sum(axis=1) / gross.where(gross > 0)
    ).fillna(0.0).to_numpy(dtype=float)
    co = co_value if mc.co_movement_mode == "value" else co_count

    streak = np.zeros(n, dtype=int)
    cur = 0
    for i in range(n):
        if np.isfinite(z[i]) and z[i] >= mc.persistence_min_z and total.iloc[i] > 0:
            cur += 1
        else:
            cur = 0
        streak[i] = cur

    span = mc.anomaly_z_cap - mc.anomaly_z_floor
    anomaly = np.clip((z - mc.anomaly_z_floor) / span, 0.0, 1.0)
    anomaly = np.where(np.isfinite(z), anomaly, np.nan)
    co_score = np.clip(
        (co - mc.co_movement_floor) / (1.0 - mc.co_movement_floor), 0.0, 1.0
    )
    pers = np.where(
        streak >= mc.persistence_confirmed_streak,
        0.8,
        0.0,
    )
    confidence = 100.0 * (
        mc.weight_anomaly * anomaly
        + mc.weight_co_movement * co_score
        + mc.weight_persistence * pers
    )
    confidence = np.where(np.isfinite(anomaly), confidence, np.nan)

    suspected = (
        np.isfinite(confidence)
        & (confidence >= mc.suspect_score)
        & (z >= mc.suspect_z)
        & (co >= mc.suspect_co_movement)
        & (streak >= mc.persistence_confirmed_streak)
    )

    labels = np.full(n, "样本不足", dtype=object)
    reasons = np.full(n, "历史基线不足", dtype=object)
    for i in range(n):
        if not np.isfinite(confidence[i]):
            continue
        if suspected[i]:
            labels[i] = "疑似大资金集中申购"
            if co_count[i] < mc.suspect_co_movement:
                reasons[i] = (
                    "金额同向度与持续性确认；"
                    f"同向只数不足（{int(round(co_count[i] * active.iloc[i]))}"
                    f"/{int(active.iloc[i])}），存在单只主导"
                )
            else:
                reasons[i] = "异常度、同向度、持续性均确认"
            continue
        labels[i] = "常态波动"
        parts: list[str] = []
        if co[i] < mc.suspect_co_movement:
            parts.append("同向度不足")
        if streak[i] < mc.persistence_confirmed_streak:
            parts.append("持续性未确认")
        if not np.isfinite(z[i]) or z[i] < mc.suspect_z:
            parts.append("异常度不足")
        if confidence[i] < mc.suspect_score:
            parts.append("综合可信度未达标")
        reasons[i] = "、".join(parts) if parts else "未满足置信规则"

    # Per-fund baseline quantiles for excess-inflow estimation.
    med_f = np.full((n, len(codes)), np.nan)
    p25_f = np.full((n, len(codes)), np.nan)
    p75_f = np.full((n, len(codes)), np.nan)
    for k, code in enumerate(codes):
        st = _baseline_stats_for_index(piv[code].to_numpy(), idx, mc)
        med_f[:, k] = st["median"].to_numpy()
        p25_f[:, k] = st["p25"].to_numpy()
        p75_f[:, k] = st["p75"].to_numpy()

    flow_mat = piv.to_numpy()
    excess_point = np.clip(flow_mat - med_f, 0.0, None)
    excess_low = np.clip(flow_mat - p75_f, 0.0, None)
    excess_high = np.clip(flow_mat - p25_f, 0.0, None)

    est_point = np.full(n, np.nan)
    est_low = np.full(n, np.nan)
    est_high = np.full(n, np.nan)
    for i in np.flatnonzero(suspected):
        lo = max(0, i - mc.estimate_window + 1)
        est_point[i] = np.nansum(excess_point[lo : i + 1])
        est_low[i] = np.nansum(excess_low[lo : i + 1])
        est_high[i] = np.nansum(excess_high[lo : i + 1])

    turnover = np.full(n, np.nan)
    if "amount" in sub.columns:
        amt = (
            sub.pivot_table(
                index="date", columns="code", values="amount", aggfunc="sum"
            )
            .reindex(index=idx, columns=codes)
            .sum(axis=1, min_count=1)
        )
        turnover = amt.to_numpy() / YI

    shares = (
        sub.pivot_table(
            index="date", columns="code", values="shares_adjusted", aggfunc="sum"
        )
        .reindex(index=idx, columns=codes)
        .sum(axis=1)
    )

    return pd.DataFrame(
        {
            "date": idx,
            "bucket": bucket,
            "net_subscription_yi": total.to_numpy() / YI,
            "turnover_yi": turnover,
            "z_score": z,
            "classic_z": z_classic,
            "robust_z": z_robust,
            "anomaly_score": anomaly,
            "co_movement": co,
            "co_movement_count": co_count,
            "co_movement_value": co_value,
            "streak": streak,
            "persistence_score": pers,
            "confidence": confidence,
            "label": labels,
            "reason": reasons,
            "suspected": suspected,
            "breadth_warning": suspected
            & (co_count < mc.suspect_co_movement),
            "estimated_excess_yi": est_point / YI,
            "estimate_low_yi": est_low / YI,
            "estimate_high_yi": est_high / YI,
            "n_funds": active.to_numpy(),
            "total_shares_yi": shares.to_numpy() / YI,
        }
    )


def build_bucket_signals(
    flows: pd.DataFrame,
    bucket: str,
    core_codes: tuple[str, ...],
    cfg: Config,
) -> pd.DataFrame:
    return _bucket_signal_frame(flows, bucket, core_codes, cfg)


def build_signals(flows: pd.DataFrame, cfg: Config) -> pd.DataFrame:
    frames = []
    for bucket, spec in cfg.buckets.items():
        frame = _bucket_signal_frame(flows, bucket, spec.core_codes, cfg)
        if not frame.empty:
            frames.append(frame)
    if not frames:
        raise ValueError("没有可计算的宽基分组：请检查 config 的 core_codes 与数据 code")
    return (
        pd.concat(frames, ignore_index=True)
        .sort_values(["date", "bucket"])
        .reset_index(drop=True)
    )


def build_decomposition(panel: pd.DataFrame, cfg: Config) -> pd.DataFrame:
    """规模、份额、指数三条线的区间拆解。"""
    flows = compute_fund_flows(panel)
    requested_start = cfg.analysis.decomposition_start
    rows = []
    for bucket, spec in cfg.buckets.items():
        sub = flows[flows["code"].isin(spec.core_codes)]
        if sub.empty:
            continue
        if requested_start:
            base = pd.Timestamp(requested_start)
            eligible = sub[sub["date"] <= base]
            if eligible.empty:
                raise ValueError(
                    f"{bucket} 的 decomposition_start={requested_start} 早于数据起点"
                )
            d0 = eligible["date"].max()
            sub = sub[sub["date"] >= d0]
        else:
            d0 = sub["date"].min()
        d1 = sub["date"].max()
        first = sub[sub["date"] == d0]
        last = sub[sub["date"] == d1]
        shares0 = float(first["shares_adjusted"].sum())
        shares1 = float(last["shares_adjusted"].sum())
        size0 = float((first["shares"] * first["nav"]).sum())
        size1 = float((last["shares"] * last["nav"]).sum())

        index_return = np.nan
        if "index_close" in sub.columns:
            i0 = first["index_close"].dropna()
            i1 = last["index_close"].dropna()
            if not i0.empty and not i1.empty and i0.iloc[0] != 0:
                index_return = float(i1.iloc[0] / i0.iloc[0] - 1.0)

        rows.append(
            {
                "bucket": bucket,
                "start_date": pd.Timestamp(d0).date().isoformat(),
                "end_date": pd.Timestamp(d1).date().isoformat(),
                "index_return_pct": index_return,
                "shares_change_pct": shares1 / shares0 - 1.0,
                "size_change_pct": size1 / size0 - 1.0,
                "cumulative_net_subscription_yi": float(
                    sub.loc[sub["date"] > d0, "net_subscription"].sum()
                )
                / YI,
            }
        )
    return pd.DataFrame(rows)
