from __future__ import annotations

from datetime import datetime

import pandas as pd

import etf_monitor.notify as notify_module
from etf_monitor.notify import (
    MAX_BYTES,
    build_daily_markdown,
    notify,
    send_wecom_markdown,
    truncate_markdown,
)


def _signals() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": pd.to_datetime(
                [
                    "2026-12-22",
                    "2026-12-22",
                    "2026-12-23",
                    "2026-12-23",
                    "2026-12-25",
                    "2026-12-25",
                ]
            ),
            "bucket": ["沪深300", "中证500", "沪深300", "中证500", "沪深300", "中证500"],
            "net_subscription_yi": [120.0, 10.0, 133.5, 28.9, 88.2, -4.9],
            "z_score": [8.5, 1.0, 9.4, 5.3, 6.3, -0.7],
            "co_movement_value": [0.98, 0.4, 0.92, 0.85, 0.98, 0.0],
            "co_movement_count": [0.25, 0.33, 0.25, 0.67, 0.75, 0.0],
            "streak": [4, 1, 5, 1, 7, 0],
            "confidence": [92.8, 10.0, 89.3, 55.9, 93.1, 0.0],
            "suspected": [True, False, True, False, True, False],
            "breadth_warning": [True, False, True, False, False, False],
            "n_funds": [4, 3, 4, 3, 4, 3],
        }
    )


def _decomposition() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "bucket": ["沪深300", "中证500", "中证1000", "创业板指"],
            "index_return_pct": [-0.157, -0.154, -0.219, -0.317],
            "shares_change_pct": [-0.374, -0.108, -0.130, 1.078],
            "cumulative_net_subscription_yi": [-5155.7, -611.6, -441.2, 905.1],
        }
    )


def test_daily_markdown_contains_latest_and_warning():
    text = build_daily_markdown(
        _signals(), _decomposition(), run_url="https://github.com/example/runs/1"
    )
    assert "ETF 资金流日报 · 2026-12-25" in text
    assert "沪深300" in text
    assert "单只主导" in text
    assert "近 5 个交易日触发" in text
    assert "创业板指" in text
    assert "https://github.com/example/runs/1" in text
    assert "不代表成交确认" in text
    assert len(text.encode("utf-8")) <= MAX_BYTES


def test_markdown_truncation_respects_byte_limit():
    text = truncate_markdown("中" * 5000)
    assert len(text.encode("utf-8")) <= MAX_BYTES
    assert "截断" in text


def test_notify_skips_stale_data():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        signals_path = Path(tmp) / "signals.csv"
        decomposition_path = Path(tmp) / "decomposition.csv"
        _signals().to_csv(signals_path, index=False)
        _decomposition().to_csv(decomposition_path, index=False)
        status = notify(
            signals_path,
            decomposition_path,
            require_today=True,
            dry_run=True,
            now=datetime(2026, 12, 27, 10, 0),
        )
        assert status == "skipped"


def test_notify_can_match_expected_date_after_midnight():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        signals_path = Path(tmp) / "signals.csv"
        decomposition_path = Path(tmp) / "decomposition.csv"
        _signals().to_csv(signals_path, index=False)
        _decomposition().to_csv(decomposition_path, index=False)
        status = notify(
            signals_path,
            decomposition_path,
            require_today=True,
            expect_date="2026-12-25",
            dry_run=True,
            now=datetime(2026, 12, 26, 0, 10),
        )
        assert status == "dry_run"


def test_wecom_payload_format(monkeypatch):
    captured = {}

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"errcode": 0, "errmsg": "ok"}

    def fake_post(url, json, timeout):
        captured["url"] = url
        captured["json"] = json
        captured["timeout"] = timeout
        return Response()

    monkeypatch.setattr(notify_module.requests, "post", fake_post)
    send_wecom_markdown("https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=x", "hello")
    assert captured["url"].startswith("https://qyapi.weixin.qq.com/")
    assert captured["json"]["msgtype"] == "markdown"
    assert captured["json"]["markdown"]["content"] == "hello"
