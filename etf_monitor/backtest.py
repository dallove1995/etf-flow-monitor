from __future__ import annotations

from pathlib import Path

import pandas as pd


def load_labels(path: str | Path) -> pd.DataFrame:
    frame = pd.read_csv(path, dtype=str).fillna("")
    required = {"window_id", "start_date", "end_date", "bucket", "label"}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(f"labels 缺列：{', '.join(sorted(missing))}")
    frame["start_date"] = pd.to_datetime(frame["start_date"])
    frame["end_date"] = pd.to_datetime(frame["end_date"])
    return frame


def _as_bool(series: pd.Series) -> pd.Series:
    if pd.api.types.is_bool_dtype(series):
        return series.fillna(False)
    return (
        series.astype(str).str.strip().str.lower().isin(["true", "1", "yes", "y"])
    )


def evaluate_windows(
    signals: pd.DataFrame,
    labels: pd.DataFrame,
    gate: pd.Series | None = None,
) -> pd.DataFrame:
    """对每个已知事件窗口，检查模型是否在该窗口内触发。"""
    signals = signals.copy()
    signals["date"] = pd.to_datetime(signals["date"])
    signals["_flag"] = (
        _as_bool(signals["suspected"]) if gate is None else _as_bool(gate)
    )
    rows = []
    for _, label in labels.iterrows():
        start, end = label["start_date"], label["end_date"]
        scope = str(label["bucket"]).strip()
        sub = signals[
            (signals["date"] >= start) & (signals["date"] <= end)
        ]
        if scope.upper() not in {"ALL", "*", "全部"}:
            sub = sub[sub["bucket"] == scope]
        flagged = sub[sub["_flag"]]
        detail = "; ".join(
            f"{pd.Timestamp(row.date).date()} {row.bucket}"
            f"({row.confidence:.0f})"
            for row in flagged.itertuples()
        )
        rows.append(
            {
                "window_id": label["window_id"],
                "bucket": scope,
                "start_date": start.date().isoformat(),
                "end_date": end.date().isoformat(),
                "label": label["label"],
                "hit": bool(not flagged.empty),
                "flagged_days": int(flagged["date"].nunique()),
                "flagged_buckets": ",".join(sorted(flagged["bucket"].unique())),
                "first_flag": (
                    flagged["date"].min().date().isoformat()
                    if not flagged.empty
                    else ""
                ),
                "max_confidence": (
                    float(flagged["confidence"].max()) if not flagged.empty else None
                ),
                "net_subscription_yi": float(sub["net_subscription_yi"].sum()),
                "estimated_excess_yi": float(
                    flagged["estimated_excess_yi"].sum()
                )
                if not flagged.empty
                else 0.0,
                "flag_detail": detail,
                "source_url": label.get("source_url", ""),
            }
        )
    return pd.DataFrame(rows)


def threshold_grid(
    signals: pd.DataFrame,
    labels: pd.DataFrame,
    suspect_scores: list[float],
    suspect_zs: list[float],
    suspect_co_movement: float = 0.75,
    persistence_confirmed_streak: int = 2,
) -> pd.DataFrame:
    """描述性敏感性表：阈值变化时标记天数与已知窗口命中数如何变化。"""
    signals = signals.copy()
    signals["date"] = pd.to_datetime(signals["date"])
    base = (
        (signals["co_movement"] >= suspect_co_movement)
        & (signals["streak"] >= persistence_confirmed_streak)
    )
    rows = []
    for score in suspect_scores:
        for z_min in suspect_zs:
            gate = (
                base
                & (signals["confidence"] >= score)
                & (signals["z_score"] >= z_min)
            )
            window_result = evaluate_windows(signals, labels, gate=gate)
            rows.append(
                {
                    "suspect_score": score,
                    "suspect_z": z_min,
                    "suspect_co_movement": suspect_co_movement,
                    "persistence_confirmed_streak": persistence_confirmed_streak,
                    "flagged_rows": int(gate.sum()),
                    "flagged_days": int(signals.loc[gate, "date"].nunique()),
                    "windows_hit": int(window_result["hit"].sum()),
                    "windows_total": int(len(window_result)),
                    "window_hits": ",".join(
                        window_result.loc[window_result["hit"], "window_id"]
                    ),
                }
            )
    return pd.DataFrame(rows)
