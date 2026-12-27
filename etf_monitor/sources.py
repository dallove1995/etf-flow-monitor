from __future__ import annotations

import io
import random
import time
import warnings
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
from pathlib import Path
from typing import Callable, Iterable

import pandas as pd
import requests

SSE_URL = "https://query.sse.com.cn/commonQuery.do"
SZSE_URL = "https://www.szse.cn/api/report/ShowReport"

SSE_HEADERS = {
    "Referer": "https://www.sse.com.cn/",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
    ),
}
SZSE_HEADERS = {
    "Host": "www.szse.cn",
    "Referer": "https://www.szse.cn/market/fund/volume/etf/index.html",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/132 Safari/537.36"
    ),
}

SHARE_COLUMNS = ["date", "code", "name", "shares"]


class SourceError(RuntimeError):
    """外部数据源请求失败。"""


def _request(
    url: str,
    *,
    params: dict,
    headers: dict,
    timeout: int,
    retries: int,
    expect_json: bool = True,
):
    last_error: Exception | None = None
    for attempt in range(retries):
        try:
            response = requests.get(
                url, params=params, headers=headers, timeout=timeout
            )
            response.raise_for_status()
            return response.json() if expect_json else response.content
        except Exception as exc:  # noqa: BLE001 - 网络错误需要重试
            last_error = exc
            if attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
    raise SourceError(f"{url} 请求失败：{last_error!r}") from last_error


def _retry_call(fn: Callable[[], pd.DataFrame], retries: int = 3) -> pd.DataFrame:
    last_error: Exception | None = None
    for attempt in range(retries):
        try:
            frame = fn()
            if frame is None or frame.empty:
                raise SourceError("接口返回空数据")
            return frame
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            if attempt < retries - 1:
                time.sleep(2.0 * (attempt + 1))
    raise SourceError(f"akshare 调用失败：{last_error!r}") from last_error


def fetch_sse_day(trade_date: str | date | pd.Timestamp) -> pd.DataFrame:
    ts = pd.Timestamp(trade_date)
    params = {
        "isPagination": "true",
        "pageHelp.pageSize": "10000",
        "pageHelp.pageNo": "1",
        "pageHelp.beginPage": "1",
        "pageHelp.cacheSize": "1",
        "pageHelp.endPage": "1",
        "sqlId": "COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L",
        "STAT_DATE": ts.strftime("%Y-%m-%d"),
    }
    payload = _request(
        SSE_URL,
        params=params,
        headers=SSE_HEADERS,
        timeout=45,
        retries=5,
    )
    rows = payload.get("result") or []
    if not rows:
        raise SourceError(f"上交所 {ts.date()} ETF 份额返回空")
    raw = pd.DataFrame(rows)
    frame = pd.DataFrame(
        {
            "date": pd.to_datetime(raw["STAT_DATE"]),
            "code": raw["SEC_CODE"].astype(str).str.zfill(6),
            "name": raw["SEC_NAME"].astype(str),
            # 交易所返回单位是万份，统一换算成“份”。
            "shares": pd.to_numeric(raw["TOT_VOL"], errors="coerce") * 10000.0,
        }
    )
    return frame.dropna(subset=["shares"]).sort_values("code")


def _save_sse_cache(frame: pd.DataFrame, path: Path) -> None:
    frame = frame.drop_duplicates(["date", "code"], keep="last").sort_values(
        ["date", "code"]
    )
    frame.to_csv(path, index=False)


def fetch_sse_shares(
    dates: Iterable[str | date | pd.Timestamp],
    cache_path: str | Path,
    workers: int = 4,
    verbose: bool = True,
) -> pd.DataFrame:
    """从上交所逐交易日拉取全部 ETF 份额，支持断点续跑与本地缓存。"""
    cache_path = Path(cache_path)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    wanted = sorted({pd.Timestamp(d).normalize() for d in dates})
    wanted_set = set(wanted)

    if cache_path.exists():
        cached = pd.read_csv(cache_path, dtype={"code": str}, parse_dates=["date"])
    else:
        cached = pd.DataFrame(columns=SHARE_COLUMNS)
    cached["date"] = pd.to_datetime(cached["date"])
    have = set(cached["date"].unique())
    missing = [d for d in wanted if d not in have]
    if verbose:
        print(
            f"[sse] 交易日 {len(wanted)} 天，已缓存 {len(have)} 天，"
            f"待抓取 {len(missing)} 天"
        )

    if missing:
        pending: list[pd.DataFrame] = []
        failed: list[tuple[pd.Timestamp, str]] = []

        def flush() -> None:
            nonlocal cached, pending
            if not pending:
                return
            cached = pd.concat([cached] + pending, ignore_index=True)
            cached = cached.drop_duplicates(["date", "code"], keep="last")
            cached["date"] = pd.to_datetime(cached["date"])
            _save_sse_cache(cached, cache_path)
            pending = []

        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            futures = {pool.submit(fetch_sse_day, d): d for d in missing}
            for done, future in enumerate(as_completed(futures), 1):
                trade_date = futures[future]
                try:
                    pending.append(future.result())
                except Exception as exc:  # noqa: BLE001
                    failed.append((trade_date, repr(exc)))
                if done % 20 == 0:
                    flush()
                    if verbose:
                        print(f"[sse] 已完成 {done}/{len(missing)}")
            flush()

        if failed:
            if verbose:
                print(f"[sse] 重试 {len(failed)} 个失败交易日")
            still_failed: list[tuple[pd.Timestamp, str]] = []
            for trade_date, _ in failed:
                try:
                    pending.append(fetch_sse_day(trade_date))
                except Exception as exc:  # noqa: BLE001
                    still_failed.append((trade_date, repr(exc)))
            flush()
            if still_failed:
                days = ", ".join(str(d.date()) for d, _ in still_failed[:10])
                raise SourceError(
                    f"上交所份额仍有 {len(still_failed)} 天抓取失败：{days}"
                )

    cached = cached[cached["date"].isin(wanted_set)]
    cached["date"] = pd.to_datetime(cached["date"])
    return cached[SHARE_COLUMNS].reset_index(drop=True)


def _date_windows(start: pd.Timestamp, end: pd.Timestamp, days: int):
    cursor = start
    while cursor <= end:
        window_end = min(cursor + timedelta(days=days - 1), end)
        yield cursor, window_end
        cursor = window_end + timedelta(days=1)


def _fetch_szse_window(start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    params = {
        "SHOWTYPE": "xlsx",
        "CATALOGID": "scsj_fund_jjgm",
        "TABKEY": "tab1",
        "txtStart": start.strftime("%Y-%m-%d"),
        "txtEnd": end.strftime("%Y-%m-%d"),
        "jjlb": "ETF",
        "random": str(random.random()),
    }
    content = _request(
        SZSE_URL,
        params=params,
        headers=SZSE_HEADERS,
        timeout=240,
        retries=4,
        expect_json=False,
    )
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        raw = pd.read_excel(io.BytesIO(content), engine="openpyxl")
    if raw.empty:
        raise SourceError(f"深交所 {start.date()}~{end.date()} ETF 份额返回空")

    share_col = next(
        (
            column
            for column in raw.columns
            if "基金规模" in str(column) or "份额" in str(column)
        ),
        None,
    )
    if share_col is None:
        raise SourceError(f"深交所字段变化，未找到份额列：{list(raw.columns)}")
    frame = raw.rename(
        columns={
            "日期": "date",
            "基金代码": "code",
            "基金简称": "name",
            share_col: "shares",
        }
    )
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
    frame["code"] = pd.to_numeric(frame["code"], errors="coerce")
    frame = frame.dropna(subset=["code"])
    frame["code"] = frame["code"].astype(int).astype(str).str.zfill(6)
    frame["name"] = frame["name"].astype(str)
    frame["shares"] = pd.to_numeric(
        frame["shares"].astype(str).str.replace(",", "", regex=False),
        errors="coerce",
    )
    frame = frame.dropna(subset=["date", "shares"])
    if len(frame) >= 65_000:
        raise SourceError(
            "深交所窗口行数接近 xlsx 的 65,536 行上限，可能被截断；"
            "请缩小 window_days（例如 90 天）后重试"
        )
    return frame[SHARE_COLUMNS].sort_values(["date", "code"])


def fetch_szse_shares(
    start: str | date | pd.Timestamp,
    end: str | date | pd.Timestamp,
    cache_dir: str | Path,
    window_days: int = 90,
    verbose: bool = True,
) -> pd.DataFrame:
    """按 <=150 天的窗口拉取深交所全部 ETF 份额并缓存。"""
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    start_ts, end_ts = pd.Timestamp(start), pd.Timestamp(end)
    frames = []
    for window_start, window_end in _date_windows(
        start_ts, end_ts, window_days
    ):
        path = cache_dir / (
            f"szse_shares_{window_start:%Y%m%d}_{window_end:%Y%m%d}.csv"
        )
        if path.exists():
            frame = pd.read_csv(path, dtype={"code": str}, parse_dates=["date"])
        else:
            if verbose:
                print(f"[szse] 抓取 {window_start.date()} ~ {window_end.date()}")
            frame = _fetch_szse_window(window_start, window_end)
            frame.to_csv(path, index=False)
        frames.append(frame)
    if not frames:
        return pd.DataFrame(columns=SHARE_COLUMNS)
    combined = pd.concat(frames, ignore_index=True)
    combined = combined[
        (combined["date"] >= start_ts) & (combined["date"] <= end_ts)
    ]
    return (
        combined.drop_duplicates(["date", "code"], keep="last")
        .sort_values(["date", "code"])
        .reset_index(drop=True)
    )


def _cached_series(
    path: Path,
    fetch_fn: Callable[[], pd.DataFrame],
    end: pd.Timestamp,
    verbose: bool,
    label: str,
) -> pd.DataFrame:
    """读取或刷新一个“全历史”序列缓存。"""
    frame = None
    if path.exists():
        frame = pd.read_csv(path, parse_dates=["date"])
        if not frame.empty and frame["date"].max() >= end - pd.Timedelta(days=7):
            return frame
    if verbose:
        print(f"[系列] 抓取 {label}")
    frame = fetch_fn()
    frame = frame.sort_values("date").drop_duplicates("date", keep="last")
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False)
    return frame


def fetch_nav(
    code: str,
    cache_dir: str | Path,
    start: str | date | pd.Timestamp | None = None,
    end: str | date | pd.Timestamp | None = None,
    verbose: bool = True,
) -> pd.DataFrame:
    """单位净值：天天基金（东方财富）历史净值。"""
    cache_dir = Path(cache_dir)
    path = cache_dir / f"nav_{code}.csv"
    end_ts = pd.Timestamp(end) if end is not None else pd.Timestamp.today()

    def _fetch() -> pd.DataFrame:
        import akshare as ak

        raw = _retry_call(
            lambda: ak.fund_open_fund_info_em(
                symbol=code, indicator="单位净值走势", period="成立来"
            )
        )
        frame = raw.rename(
            columns={"净值日期": "date", "单位净值": "nav"}
        )[["date", "nav"]]
        frame["date"] = pd.to_datetime(frame["date"])
        frame["nav"] = pd.to_numeric(frame["nav"], errors="coerce")
        time.sleep(0.3)
        return frame.dropna()

    frame = _cached_series(path, _fetch, end_ts, verbose, f"NAV {code}")
    if start is not None:
        frame = frame[frame["date"] >= pd.Timestamp(start)]
    if end is not None:
        frame = frame[frame["date"] <= end_ts]
    return frame[["date", "nav"]].reset_index(drop=True)


def fetch_quote(
    code: str,
    cache_dir: str | Path,
    start: str | date | pd.Timestamp | None = None,
    end: str | date | pd.Timestamp | None = None,
    verbose: bool = True,
) -> pd.DataFrame:
    """场内日行情（成交额）：新浪财经 ETF 历史行情。"""
    cache_dir = Path(cache_dir)
    path = cache_dir / f"quote_{code}.csv"
    end_ts = pd.Timestamp(end) if end is not None else pd.Timestamp.today()
    prefix = "sh" if code.startswith("5") else "sz"

    def _fetch() -> pd.DataFrame:
        import akshare as ak

        raw = _retry_call(
            lambda: ak.fund_etf_hist_sina(symbol=f"{prefix}{code}")
        )
        frame = raw.rename(columns={"amount": "amount", "close": "price"})
        frame["date"] = pd.to_datetime(frame["date"])
        frame["amount"] = pd.to_numeric(frame["amount"], errors="coerce")
        frame["price"] = pd.to_numeric(frame["price"], errors="coerce")
        time.sleep(0.3)
        return frame[["date", "amount", "price"]]

    frame = _cached_series(path, _fetch, end_ts, verbose, f"行情 {code}")
    if start is not None:
        frame = frame[frame["date"] >= pd.Timestamp(start)]
    if end is not None:
        frame = frame[frame["date"] <= end_ts]
    return frame[["date", "amount", "price"]].reset_index(drop=True)


def fetch_index(
    symbol: str,
    start: str | date | pd.Timestamp,
    end: str | date | pd.Timestamp,
    cache_dir: str | Path,
    verbose: bool = True,
) -> pd.DataFrame:
    """指数日收盘：新浪财经。symbol 形如 sh000300 / sz399006。"""
    cache_dir = Path(cache_dir)
    path = cache_dir / f"index_{symbol}.csv"
    end_ts = pd.Timestamp(end)

    def _fetch() -> pd.DataFrame:
        import akshare as ak

        raw = _retry_call(lambda: ak.index_zh_daily_sina(symbol=symbol))
        frame = raw.rename(columns={"close": "close"})[["date", "close"]]
        frame["date"] = pd.to_datetime(frame["date"])
        frame["close"] = pd.to_numeric(frame["close"], errors="coerce")
        time.sleep(0.3)
        return frame[["date", "close"]].dropna()

    frame = _cached_series(path, _fetch, end_ts, verbose, f"指数 {symbol}")
    frame = frame[
        (frame["date"] >= pd.Timestamp(start))
        & (frame["date"] <= pd.Timestamp(end))
    ]
    return frame[["date", "close"]].reset_index(drop=True)
