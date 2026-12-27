from __future__ import annotations

from pathlib import Path

import pandas as pd

REQUIRED_COLUMNS = ("date", "code", "name", "bucket", "shares", "nav")
OPTIONAL_COLUMNS = ("amount", "index_close")


def load_panel(path: str | Path) -> pd.DataFrame:
    """Load a long-format ETF panel CSV and validate the basics."""
    df = pd.read_csv(path, dtype={"code": str, "name": str, "bucket": str})
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"输入缺列：{', '.join(missing)}")

    df = df.copy()
    df["code"] = df["code"].astype(str).str.strip()
    df["name"] = df["name"].astype(str).str.strip()
    df["bucket"] = df["bucket"].astype(str).str.strip()
    df["date"] = pd.to_datetime(df["date"])
    if df["date"].isna().any():
        raise ValueError("date 存在无法解析的值")

    for col in ("shares", "nav") + OPTIONAL_COLUMNS:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    if df[["shares", "nav"]].isna().any().any():
        raise ValueError("shares/nav 存在空值或非数字")
    if (df["shares"] <= 0).any() or (df["nav"] <= 0).any():
        raise ValueError("shares/nav 必须为正数")
    if df.duplicated(["date", "code"]).any():
        raise ValueError("存在重复的 (date, code) 行")
    if "amount" in df.columns and (df["amount"].dropna() < 0).any():
        raise ValueError("amount 不能为负")
    if "index_close" in df.columns and (df["index_close"].dropna() <= 0).any():
        raise ValueError("index_close 必须为正数")

    return df.sort_values(["date", "code"]).reset_index(drop=True)


def validate_against_config(df: pd.DataFrame, config) -> list[str]:
    """Return warnings (not errors) about configured core codes."""
    warnings: list[str] = []
    for bucket, spec in config.buckets.items():
        for code in spec.core_codes:
            sub = df[df["code"] == code]
            if sub.empty:
                warnings.append(f"缺少配置的核心ETF：{code}（{bucket}）")
            elif set(sub["bucket"]) != {bucket}:
                warnings.append(f"{code} 的 bucket 与配置不一致：{sorted(set(sub['bucket']))}")
    return warnings
