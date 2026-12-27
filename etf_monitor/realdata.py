from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd

from .config import Config
from .sources import (
    fetch_index,
    fetch_nav,
    fetch_quote,
    fetch_sse_shares,
    fetch_szse_shares,
)

FUND_NAMES = {
    "510300": "华泰柏瑞沪深300ETF",
    "510310": "易方达沪深300ETF",
    "510330": "华夏沪深300ETF",
    "159919": "嘉实沪深300ETF",
    "510500": "南方中证500ETF",
    "512500": "华夏中证500ETF",
    "159922": "嘉实中证500ETF",
    "512100": "南方中证1000ETF",
    "159845": "华夏中证1000ETF",
    "159633": "易方达中证1000ETF",
    "159915": "易方达创业板ETF",
    "159952": "广发创业板ETF",
    "159977": "天弘创业板ETF",
}

SOURCE_DESCRIPTION = {
    "shares_sse": "上海证券交易所-ETF基金份额（日频，官方）",
    "shares_szse": "深圳证券交易所-基金规模日频数据（ETF，官方）",
    "nav": "天天基金（东方财富）-历史单位净值",
    "quote": "新浪财经-ETF日行情（成交额）",
    "index": "新浪财经-指数日行情",
}


def build_real_panel(
    cfg: Config,
    start: str | pd.Timestamp,
    end: str | pd.Timestamp,
    cache_dir: str | Path,
    workers: int = 4,
    verbose: bool = True,
    strict: bool = True,
) -> tuple[pd.DataFrame, dict]:
    """拉取交易所份额、净值、行情与指数，组装成系统输入面板。"""
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    start_ts, end_ts = pd.Timestamp(start), pd.Timestamp(end)

    index_frames: dict[str, pd.DataFrame] = {}
    for bucket, spec in cfg.buckets.items():
        if not spec.index_symbol:
            raise ValueError(
                f"{bucket} 缺少 index_symbol，真实数据需要指数代码（如 sh000300）"
            )
        index_frames[bucket] = fetch_index(
            spec.index_symbol,
            start_ts,
            end_ts,
            cache_dir,
            verbose=verbose,
        )

    calendar = pd.DatetimeIndex(
        sorted(
            set().union(
                *[
                    set(frame["date"])
                    for frame in index_frames.values()
                    if not frame.empty
                ]
            )
        )
    )
    if calendar.empty:
        raise ValueError("指数数据为空，无法确定交易日历")
    if verbose:
        print(
            f"[calendar] {len(calendar)} 个交易日 "
            f"{calendar[0].date()} ~ {calendar[-1].date()}"
        )

    codes = sorted(
        {code for spec in cfg.buckets.values() for code in spec.core_codes}
    )
    sse_codes = {code for code in codes if code.startswith("5")}
    szse_codes = set(codes) - sse_codes

    shares_parts = []
    if sse_codes:
        sse = fetch_sse_shares(
            calendar,
            cache_dir / "sse_shares.csv",
            workers=workers,
            verbose=verbose,
        )
        shares_parts.append(sse[sse["code"].isin(sse_codes)])
    if szse_codes:
        szse = fetch_szse_shares(
            start_ts, end_ts, cache_dir, verbose=verbose
        )
        shares_parts.append(szse[szse["code"].isin(szse_codes)])
    if not shares_parts:
        raise ValueError("config 中没有可识别的 ETF 代码")
    shares = pd.concat(shares_parts, ignore_index=True)
    shares = shares.drop_duplicates(["date", "code"], keep="last")
    name_by_code = (
        shares.sort_values("date")
        .drop_duplicates("code", keep="last")
        .set_index("code")["name"]
        .to_dict()
    )

    nav_frames = {}
    quote_frames = {}
    last_trade_date = calendar[-1]
    for code in codes:
        nav_frames[code] = fetch_nav(
            code, cache_dir, start_ts, last_trade_date, verbose=verbose
        )
        quote_frames[code] = fetch_quote(
            code, cache_dir, start_ts, last_trade_date, verbose=verbose
        )

    rows = []
    for bucket, spec in cfg.buckets.items():
        index_close = index_frames[bucket].set_index("date")["close"]
        for code in spec.core_codes:
            base = pd.DataFrame({"date": calendar})
            share_code = shares[shares["code"] == code][["date", "shares"]]
            base = base.merge(share_code, on="date", how="left")
            base = base.merge(
                nav_frames[code], on="date", how="left"
            )
            base = base.merge(
                quote_frames[code][["date", "amount"]], on="date", how="left"
            )
            base["index_close"] = base["date"].map(index_close)
            base["code"] = code
            base["name"] = FUND_NAMES.get(code, name_by_code.get(code, code))
            base["bucket"] = bucket
            rows.append(base)

    panel = pd.concat(rows, ignore_index=True)
    panel = panel[
        [
            "date",
            "code",
            "name",
            "bucket",
            "shares",
            "nav",
            "amount",
            "index_close",
        ]
    ].sort_values(["date", "bucket", "code"])
    panel = panel.reset_index(drop=True)

    missing_shares = int(panel["shares"].isna().sum())
    missing_nav = int(panel["nav"].isna().sum())
    missing_amount = int(panel["amount"].isna().sum())
    missing_index = int(panel["index_close"].isna().sum())
    if strict and (missing_shares or missing_nav):
        bad = panel[panel["shares"].isna() | panel["nav"].isna()]
        sample = (
            bad.groupby("code")
            .size()
            .sort_values(ascending=False)
            .head(10)
            .to_dict()
        )
        raise ValueError(
            "真实面板存在缺口："
            f"shares 缺 {missing_shares} 行，nav 缺 {missing_nav} 行；"
            f"按代码统计（前10）：{sample}"
        )

    meta = {
        "generated_at": datetime.now().astimezone().isoformat(),
        "start": start_ts.date().isoformat(),
        "end": end_ts.date().isoformat(),
        "trading_days": int(len(calendar)),
        "codes": codes,
        "rows": int(len(panel)),
        "missing": {
            "shares": missing_shares,
            "nav": missing_nav,
            "amount": missing_amount,
            "index_close": missing_index,
        },
        "sources": SOURCE_DESCRIPTION,
        "notes": [
            "份额单位为份；净值单位为元/份；成交额单位为元。",
            "上交所份额由官方接口 TOT_VOL×10000 换算；深交所接口直接给出份。",
            "净申购为估算值：Δ份额×当日单位净值，不是交易所披露的申赎金额。",
        ],
    }
    return panel, meta
