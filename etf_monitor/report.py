from __future__ import annotations

import html
import json
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from . import DISCLAIMER
from .config import Config

SUMMARY_COLUMNS = [
    "date",
    "bucket",
    "net_subscription_yi",
    "turnover_yi",
    "z_score",
    "robust_z",
    "classic_z",
    "anomaly_score",
    "co_movement",
    "co_movement_count",
    "co_movement_value",
    "streak",
    "persistence_score",
    "confidence",
    "label",
    "reason",
    "suspected",
    "breadth_warning",
    "estimated_excess_yi",
    "estimate_low_yi",
    "estimate_high_yi",
    "n_funds",
    "total_shares_yi",
]

_STYLE = """
:root { color-scheme: light dark; }
* { box-sizing: border-box; }
body {
  margin: 0;
  font-family: -apple-system, "Noto Sans SC", "PingFang SC", "Microsoft YaHei", sans-serif;
  background: #f5f6f8;
  color: #1b1f24;
}
main { max-width: 980px; margin: 0 auto; padding: 16px; }
h1 { font-size: 22px; margin: 0 0 6px; line-height: 1.3; }
h2 { font-size: 17px; margin: 0 0 10px; }
.meta { color: #667085; font-size: 12px; margin: 0 0 12px; }
.warning {
  border: 1px solid #f0b429;
  background: #fff8e1;
  border-radius: 10px;
  padding: 10px 12px;
  font-size: 13px;
  line-height: 1.6;
  margin-bottom: 16px;
}
.tag {
  display: inline-block;
  font-size: 11px;
  padding: 1px 7px;
  border-radius: 999px;
  background: #e8edff;
  color: #2d5bff;
  vertical-align: middle;
}
.tag.warn { background: #ffe9c7; color: #9a5b00; }
section {
  background: #fff;
  border-radius: 12px;
  padding: 14px;
  margin-bottom: 14px;
  overflow-x: auto;
}
table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
th, td {
  padding: 6px 4px;
  border-bottom: 1px solid #eef0f3;
  text-align: left;
  vertical-align: top;
}
th { color: #667085; font-weight: 600; font-size: 11.5px; white-space: nowrap; }
td { font-variant-numeric: tabular-nums; }
.badge {
  display: inline-block;
  padding: 1px 6px;
  border-radius: 999px;
  font-size: 11px;
  white-space: nowrap;
}
.badge.good { background: #ffe3e3; color: #c92a2a; }
.badge.muted { background: #eef0f3; color: #667085; }
.hint { color: #98a2b3; font-size: 10.5px; margin-top: 2px; }
.note { color: #667085; font-size: 11.5px; margin: 8px 0 0; line-height: 1.6; }
.empty { color: #98a2b3; font-size: 12px; padding: 8px 0; }
ul { padding-left: 18px; margin: 0; }
li { margin: 4px 0; font-size: 12.5px; line-height: 1.6; }
@media (prefers-color-scheme: dark) {
  body { background: #0f1216; color: #e6e9ee; }
  section { background: #171b21; }
  .warning { background: #2a2110; border-color: #7a5a17; color: #f5d58a; }
  th { color: #98a2b3; }
  th, td { border-color: #252b33; }
  .badge.muted { background: #252b33; color: #98a2b3; }
  .hint { color: #667085; }
  .note { color: #98a2b3; }
  .tag { background: #1c2a55; color: #9db4ff; }
}
"""


def _jsonable(value):
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return value.isoformat()
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    if isinstance(value, (np.integer, int)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        return None if np.isnan(value) else float(value)
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return value


def _records(df: pd.DataFrame, columns: list[str]) -> list[dict]:
    return [
        {column: _jsonable(row.get(column)) for column in columns}
        for _, row in df.iterrows()
    ]


def _fmt(value, nd: int = 1) -> str:
    if value is None:
        return "—"
    try:
        if pd.isna(value):
            return "—"
    except (TypeError, ValueError):
        return "—"
    return f"{float(value):,.{nd}f}"


def _pct(value, nd: int = 1) -> str:
    if value is None:
        return "—"
    try:
        if pd.isna(value):
            return "—"
    except (TypeError, ValueError):
        return "—"
    return f"{float(value) * 100:,.{nd}f}%"


def _table(headers: list[str], rows: list[list[str]]) -> str:
    if not rows:
        return '<div class="empty">暂无</div>'
    head = "".join(f"<th>{html.escape(str(h))}</th>" for h in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>"
        for row in rows
    )
    return (
        f"<table><thead><tr>{head}</tr></thead>"
        f"<tbody>{body}</tbody></table>"
    )


def _render_html(
    latest: pd.DataFrame,
    events: pd.DataFrame,
    decomposition: pd.DataFrame,
    cfg: Config,
    source_label: str,
    as_of: str,
    generated_at: datetime,
) -> str:
    mc = cfg.metrics
    if mc.baseline_mode == "fixed":
        baseline_desc = f"固定基线 {mc.baseline_start} ~ {mc.baseline_end}"
    else:
        baseline_desc = f"前 {mc.baseline_window} 个交易日"
    source_text = source_label or "未标注"
    demo_badge = (
        ' <span class="tag warn">合成演示数据</span>'
        if "合成" in source_text
        else ""
    )

    latest_rows = []
    for _, row in latest.iterrows():
        is_suspect = bool(row["suspected"])
        badge_class = "good" if is_suspect else "muted"
        latest_rows.append(
            [
                html.escape(pd.Timestamp(row["date"]).date().isoformat()),
                html.escape(str(row["bucket"])),
                _fmt(row["net_subscription_yi"]),
                _fmt(row["turnover_yi"]),
                _fmt(row["z_score"], 1),
                _fmt(row["co_movement_value"], 2),
                _fmt(row["co_movement_count"], 2),
                str(int(row["streak"])),
                _fmt(row["confidence"], 0),
                f'<span class="badge {badge_class}">'
                f'{html.escape(str(row["label"]))}</span>'
                f'<div class="hint">{html.escape(str(row["reason"]))}</div>',
            ]
        )

    event_rows = []
    for _, row in events.iterrows():
        event_rows.append(
            [
                html.escape(pd.Timestamp(row["date"]).date().isoformat()),
                html.escape(str(row["bucket"])),
                _fmt(row["net_subscription_yi"]),
                _fmt(row["z_score"], 1),
                _fmt(row["co_movement_value"], 2),
                _fmt(row["co_movement_count"], 2),
                str(int(row["streak"])),
                _fmt(row["confidence"], 0),
                _fmt(row["estimated_excess_yi"]),
                f'{_fmt(row["estimate_low_yi"])} ~ {_fmt(row["estimate_high_yi"])}',
            ]
        )

    decomp_rows = []
    for _, row in decomposition.iterrows():
        decomp_rows.append(
            [
                html.escape(str(row["bucket"])),
                _pct(row["index_return_pct"]),
                _pct(row["shares_change_pct"]),
                _pct(row["size_change_pct"]),
                _fmt(row["cumulative_net_subscription_yi"], 0),
            ]
        )

    latest_table = _table(
        [
            "日期",
            "宽基",
            "净申购(亿)",
            "成交额(亿)",
            "异常度(z)",
            "同向金额",
            "同向只数",
            "连续天数",
            "可信度",
            "标签/依据",
        ],
        latest_rows,
    )
    events_table = _table(
        [
            "日期",
            "宽基",
            "净申购(亿)",
            "异常度(z)",
            "同向金额",
            "同向只数",
            "连续天数",
            "可信度",
            "估算超额(亿)",
            "区间(亿)",
        ],
        event_rows,
    )
    decomp_table = _table(
        ["宽基", "指数涨跌", "份额变化", "规模变化", "累计净申购(亿)"],
        decomp_rows,
    )

    disclaimer = html.escape(DISCLAIMER)
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ETF 公开份额资金流监测（原型）</title>
<style>{_STYLE}</style>
</head>
<body>
<main>
  <header>
    <h1>ETF 公开份额资金流监测 <span class="tag">原型</span>{demo_badge}</h1>
    <p class="meta">数据来源：{html.escape(source_text)} · 截至 {as_of} · 生成时间 {generated_at:%Y-%m-%d %H:%M}</p>
  </header>
  <div class="warning">
    <strong>{disclaimer}</strong><br>
    非投资建议。可信度是规则加权分，用于排序和复盘，不是经过校准的概率。
  </div>

  <section>
    <h2>最新一日读数</h2>
    {latest_table}
    <p class="note">异常度为相对{baseline_desc}（中位数/MAD）的稳健 z 值；同向金额 = 正向净申购合计 / 全部净申购绝对值合计，同向只数 = 净申购为正的核心 ETF 占比（本配置评分口径：{mc.co_movement_mode}）；连续天数为连续满足“z ≥ {mc.persistence_min_z:g} 且净流入”的天数。可信度权重：异常 {mc.weight_anomaly:.0%} / 同向 {mc.weight_co_movement:.0%} / 持续 {mc.weight_persistence:.0%}。</p>
  </section>

  <section>
    <h2>疑似大资金集中申购</h2>
    {events_table}
    <p class="note">样本区间内共 {len(events)} 个桶-日、{events['date'].nunique()} 个交易日触发。</p>
    <p class="note">判定条件：可信度 ≥ {mc.suspect_score:g}，稳健 z ≥ {mc.suspect_z:g}，同向度 ≥ {mc.suspect_co_movement:g}，且连续 {mc.persistence_confirmed_streak} 个交易日满足。若同向只数也低于 {mc.suspect_co_movement:g}，报告会标注“存在单只主导”。估算超额 = 事件窗口（最近 {mc.estimate_window} 日）内各核心 ETF 当日净申购减去各自基线的中位数后求和；区间下限/上限分别用基线 P75/P25 做扣减。</p>
  </section>

  <section>
    <h2>规模 = 份额 × 净值：样本区间拆解</h2>
    {decomp_table}
    <p class="note">指数涨跌取样本区间指数收盘变化；份额为配置的核心 ETF 份额合计；规模为份额 × 单位净值合计；累计净申购按份额变动 × 当日净值估算。规模变化可能来自净值涨跌，并不等于资金流。</p>
  </section>

  <section>
    <h2>口径与边界</h2>
    <ul>
      <li>净申购估算 = 份额变动 × 当日单位净值。份额是盘后数据，通常 T+1 可见，不能用于盘中的“尾盘”判定。</li>
      <li>份额拆分/合并、基金分红会造成份额或净值跳变，接入真实数据前必须复权或剔除。</li>
      <li>模型只能观察“通过所配置核心 ETF 通道的异常集体申购”，无法覆盖专户、联接、直接持股等其他渠道，也不确认资金来源。</li>
      <li>同向度会被套利、做市、普通机构调仓触发；异常度会被数据缺口和极端值影响。</li>
      <li>{disclaimer}</li>
    </ul>
  </section>
</main>
</body>
</html>
"""


def write_outputs(
    signals: pd.DataFrame,
    decomposition: pd.DataFrame,
    cfg: Config,
    out_dir: str | Path,
    source_label: str = "",
    generated_at: datetime | None = None,
) -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    generated_at = generated_at or datetime.now().astimezone()
    as_of = pd.Timestamp(signals["date"].max()).date().isoformat()

    signals.to_csv(out / "signals.csv", index=False)
    decomposition.to_csv(out / "decomposition.csv", index=False)

    latest = (
        signals.sort_values(["bucket", "date"])
        .groupby("bucket", sort=False)
        .tail(1)
        .sort_values("confidence", ascending=False, na_position="last")
    )
    events = signals[
        signals["suspected"].fillna(False).astype(bool)
    ].sort_values(["date", "confidence"], ascending=[False, False])

    summary = {
        "source_label": source_label,
        "generated_at": generated_at.isoformat(),
        "as_of": as_of,
        "disclaimer": DISCLAIMER,
        "thresholds": {
            "baseline_window": cfg.metrics.baseline_window,
            "min_history": cfg.metrics.min_history,
            "baseline_mode": cfg.metrics.baseline_mode,
            "baseline_start": cfg.metrics.baseline_start,
            "baseline_end": cfg.metrics.baseline_end,
            "persistence_min_z": cfg.metrics.persistence_min_z,
            "persistence_confirmed_streak": cfg.metrics.persistence_confirmed_streak,
            "suspect_z": cfg.metrics.suspect_z,
            "suspect_score": cfg.metrics.suspect_score,
            "suspect_co_movement": cfg.metrics.suspect_co_movement,
            "estimate_window": cfg.metrics.estimate_window,
        },
        "latest": _records(latest, SUMMARY_COLUMNS),
        "suspected_events": _records(events, SUMMARY_COLUMNS),
        "decomposition": _records(
            decomposition,
            [
                "bucket",
                "start_date",
                "end_date",
                "index_return_pct",
                "shares_change_pct",
                "size_change_pct",
                "cumulative_net_subscription_yi",
            ],
        ),
    }
    (out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (out / "report.html").write_text(
        _render_html(
            latest, events, decomposition, cfg, source_label, as_of, generated_at
        ),
        encoding="utf-8",
    )
