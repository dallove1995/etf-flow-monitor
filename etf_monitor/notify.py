from __future__ import annotations

import os
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import requests

MAX_BYTES = 3800
SHANGHAI = ZoneInfo("Asia/Shanghai")
DISCLAIMER = "模型代理估算不代表成交确认；公开份额倒推的是概率，不是实盘底牌。"


def _fmt(value, nd: int = 1) -> str:
    try:
        if value is None or pd.isna(value):
            return "—"
        return f"{float(value):,.{nd}f}"
    except (TypeError, ValueError):
        return "—"


def _pct(value, nd: int = 1) -> str:
    try:
        if value is None or pd.isna(value):
            return "—"
        return f"{float(value) * 100:,.{nd}f}%"
    except (TypeError, ValueError):
        return "—"


def _as_bool(series: pd.Series) -> pd.Series:
    if pd.api.types.is_bool_dtype(series):
        return series.fillna(False)
    return (
        series.astype(str).str.strip().str.lower().isin(["true", "1", "yes", "y"])
    )


def truncate_markdown(text: str, limit: int = MAX_BYTES) -> str:
    """企业微信群机器人 markdown 单条内容上限 4096 字节。"""
    suffix = "\n\n…（内容过长，已截断，完整内容见看板）"
    suffix_bytes = len(suffix.encode("utf-8"))
    raw = text.encode("utf-8")
    if len(raw) <= limit:
        return text
    body = raw[: max(0, limit - suffix_bytes)].decode("utf-8", errors="ignore")
    return body + suffix


def build_daily_markdown(
    signals: pd.DataFrame,
    decomposition: pd.DataFrame,
    run_url: str | None = None,
) -> str:
    signals = signals.copy()
    signals["date"] = pd.to_datetime(signals["date"])
    as_of = signals["date"].max()
    latest = (
        signals.sort_values(["bucket", "date"])
        .groupby("bucket", sort=False)
        .tail(1)
        .sort_values("confidence", ascending=False, na_position="last")
    )

    lines = [
        f"**ETF 资金流日报 · {as_of.date().isoformat()}**",
        f"> {DISCLAIMER}",
        "",
        "**最新读数**",
    ]
    for _, row in latest.iterrows():
        suspected = bool(_as_bool(pd.Series([row.get("suspected", False)])).iloc[0])
        breadth = bool(_as_bool(pd.Series([row.get("breadth_warning", False)])).iloc[0])
        label = "疑似大资金集中申购" if suspected else "常态波动"
        if suspected and breadth:
            label += " ⚠单只主导"
        n_funds = int(row.get("n_funds", 0) or 0)
        positive = int(round(float(row.get("co_movement_count", 0)) * n_funds))
        lines.append(
            f"- **{row['bucket']}**：净申购 {_fmt(row.get('net_subscription_yi'))} 亿"
            f"｜z {_fmt(row.get('z_score'))}｜同向金额 {_fmt(row.get('co_movement_value'), 2)}"
            f"｜只数 {positive}/{n_funds}｜可信度 {_fmt(row.get('confidence'), 0)}｜{label}"
        )

    events = signals[_as_bool(signals["suspected"])].copy()
    last_dates = (
        pd.Series(signals["date"].drop_duplicates().sort_values()).tail(5).tolist()
    )
    recent = events[events["date"].isin(last_dates)].sort_values(
        ["date", "confidence"], ascending=[False, False]
    )
    lines += ["", "**近 5 个交易日触发**"]
    if recent.empty:
        lines.append("- 无")
    else:
        for _, row in recent.head(8).iterrows():
            warn = "（单只主导）" if bool(
                _as_bool(pd.Series([row.get("breadth_warning", False)])).iloc[0]
            ) else ""
            lines.append(
                f"- {row['date'].date().isoformat()} {row['bucket']}"
                f"（可信度 {_fmt(row.get('confidence'), 0)}）{warn}"
            )
        if len(recent) > 8:
            lines.append(f"- 另有 {len(recent) - 8} 条，见完整看板")

    if decomposition is not None and not decomposition.empty:
        lines += ["", f"**年度拆解（截至 {as_of.date()}）**"]
        for _, row in decomposition.iterrows():
            lines.append(
                f"- {row['bucket']}：指数 {_pct(row.get('index_return_pct'))}"
                f"｜份额 {_pct(row.get('shares_change_pct'))}"
                f"｜累计净申购 {_fmt(row.get('cumulative_net_subscription_yi'), 0)} 亿"
            )

    if run_url:
        lines += ["", f"[查看完整看板与数据]({run_url})"]
    lines += ["", "> 份额为 T+1 盘后数据；非投资建议。"]
    return truncate_markdown("\n".join(lines))


def send_wecom_markdown(
    webhook_url: str, content: str, timeout: int = 20
) -> dict:
    response = requests.post(
        webhook_url,
        json={"msgtype": "markdown", "markdown": {"content": content}},
        timeout=timeout,
    )
    response.raise_for_status()
    payload = response.json()
    if payload.get("errcode", 0) != 0:
        raise RuntimeError(
            f"企业微信返回错误：errcode={payload.get('errcode')} "
            f"errmsg={payload.get('errmsg')}"
        )
    return payload


def notify(
    signals_path: str | Path,
    decomposition_path: str | Path,
    *,
    webhook_env: str = "WECOM_WEBHOOK",
    require_today: bool = False,
    expect_date: str | date | None = None,
    dry_run: bool = False,
    run_url: str | None = None,
    now: datetime | None = None,
) -> str:
    signals = pd.read_csv(signals_path)
    signals["date"] = pd.to_datetime(signals["date"])
    decomposition = pd.read_csv(decomposition_path)
    as_of = signals["date"].max().date()
    today = (now or datetime.now(SHANGHAI)).date()
    target_date = date.fromisoformat(str(expect_date)) if expect_date else today
    if require_today and as_of != target_date:
        print(f"最新份额日期 {as_of} 不是预期日期 {target_date}，跳过推送")
        return "skipped"
    content = build_daily_markdown(signals, decomposition, run_url=run_url)
    if dry_run:
        print(content)
        return "dry_run"
    webhook_url = os.environ.get(webhook_env, "").strip()
    if not webhook_url:
        raise RuntimeError(f"环境变量 {webhook_env} 未设置")
    send_wecom_markdown(webhook_url, content)
    print(f"企业微信推送成功：{as_of}")
    return "sent"
