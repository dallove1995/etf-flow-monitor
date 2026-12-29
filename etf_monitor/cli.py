from __future__ import annotations

import argparse
import json
import os
from datetime import date
from pathlib import Path

import pandas as pd

from .config import Config
from .backtest import evaluate_windows, load_labels, threshold_grid
from .data import load_panel, validate_against_config
from .pipeline import run_pipeline
from .notify import notify as notify_wecom
from .realdata import build_real_panel
from .synthetic import generate_demo_data

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = PROJECT_ROOT / "config.json"
DEFAULT_DEMO_CONFIG = PROJECT_ROOT / "config.demo.json"
DEFAULT_DATA_DIR = PROJECT_ROOT / "data"
DEFAULT_OUT_DIR = PROJECT_ROOT / "out"


def _print_latest(signals) -> None:
    latest = (
        signals.sort_values(["bucket", "date"])
        .groupby("bucket", sort=False)
        .tail(1)
        .sort_values("confidence", ascending=False, na_position="last")
    )
    cols = [
        "date",
        "bucket",
        "net_subscription_yi",
        "z_score",
        "co_movement",
        "co_movement_count",
        "streak",
        "confidence",
        "label",
    ]
    show = latest[cols].copy()
    show["date"] = show["date"].dt.date
    print(show.to_string(index=False, float_format=lambda v: f"{v:.2f}"))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m etf_monitor",
        description="公开份额 ETF 资金流监测原型",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    run = sub.add_parser("run", help="读取 CSV 面板并计算")
    run.add_argument("--input", default=str(DEFAULT_DATA_DIR / "real_etf_panel.csv"))
    run.add_argument("--config", default=str(DEFAULT_CONFIG))
    run.add_argument("--out", default=str(DEFAULT_OUT_DIR))
    run.add_argument("--label", default=None)

    demo = sub.add_parser("demo", help="生成合成数据并跑完整流程")
    demo.add_argument("--config", default=str(DEFAULT_DEMO_CONFIG))
    demo.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR))
    demo.add_argument("--out", default=str(PROJECT_ROOT / "out_demo"))
    demo.add_argument("--seed", type=int, default=57)
    demo.add_argument("--start", default="2026-01-05")
    demo.add_argument("--end", default="2026-12-23")

    fetch = sub.add_parser(
        "fetch",
        help="从交易所/基金净值/行情源拉取真实数据并组装面板",
    )
    fetch.add_argument("--config", default=str(DEFAULT_CONFIG))
    fetch.add_argument("--start", default="2025-06-03")
    fetch.add_argument("--end", default=date.today().isoformat())
    fetch.add_argument(
        "--out", default=str(DEFAULT_DATA_DIR / "real_etf_panel.csv")
    )
    fetch.add_argument(
        "--meta", default=str(DEFAULT_DATA_DIR / "real_panel_meta.json")
    )
    fetch.add_argument(
        "--cache-dir", default=str(PROJECT_ROOT / "real_data" / "cache")
    )
    fetch.add_argument("--workers", type=int, default=4)

    bt = sub.add_parser(
        "backtest",
        help="用公开事件窗口做命中测试与阈值敏感性（不是完整精确率回测）",
    )
    bt.add_argument(
        "--signals", default=str(DEFAULT_OUT_DIR / "signals.csv")
    )
    bt.add_argument("--labels", default=str(PROJECT_ROOT / "labels.csv"))
    bt.add_argument("--out", default=str(DEFAULT_OUT_DIR))
    bt.add_argument("--config", default=str(DEFAULT_CONFIG))

    notify = sub.add_parser(
        "notify",
        help="把最新信号总结推送到企业微信群机器人",
    )
    notify.add_argument(
        "--signals", default=str(DEFAULT_OUT_DIR / "signals.csv")
    )
    notify.add_argument(
        "--decomposition", default=str(DEFAULT_OUT_DIR / "decomposition.csv")
    )
    notify.add_argument("--webhook-env", default="WECOM_WEBHOOK")
    notify.add_argument(
        "--require-today",
        action="store_true",
        help="最新份额日期不是预期日期（默认今天，Asia/Shanghai）时跳过推送",
    )
    notify.add_argument(
        "--expect-date",
        default=None,
        help="配合 --require-today 使用：要求日报日期等于这个 YYYY-MM-DD",
    )
    notify.add_argument("--dry-run", action="store_true")
    notify.add_argument("--run-url", default=os.environ.get("RUN_URL"))
    notify.add_argument("--config", default=str(DEFAULT_CONFIG))
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cfg = Config.load(args.config)

    if args.cmd == "fetch":
        panel, meta = build_real_panel(
            cfg,
            start=args.start,
            end=args.end,
            cache_dir=args.cache_dir,
            workers=args.workers,
        )
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        panel.to_csv(out_path, index=False, date_format="%Y-%m-%d")
        meta_path = Path(args.meta)
        meta_path.parent.mkdir(parents=True, exist_ok=True)
        meta_path.write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"真实面板：{out_path}（{len(panel)} 行，{meta['trading_days']} 个交易日）")
        print(f"元数据：{meta_path}")
        print("下一步：python3 -m etf_monitor run --input", out_path)
        return 0

    if args.cmd == "notify":
        try:
            notify_wecom(
                args.signals,
                args.decomposition,
                webhook_env=args.webhook_env,
                require_today=args.require_today,
                expect_date=args.expect_date,
                dry_run=args.dry_run,
                run_url=args.run_url,
            )
        except Exception as exc:  # noqa: BLE001
            print(f"[error] 企业微信推送失败：{exc}")
            return 1
        return 0

    if args.cmd == "demo":
        panel = generate_demo_data(
            cfg, start=args.start, end=args.end, seed=args.seed
        )
        data_dir = Path(args.data_dir)
        data_dir.mkdir(parents=True, exist_ok=True)
        panel_path = data_dir / "synthetic_etf_panel.csv"
        panel.to_csv(panel_path, index=False)
        signals, _ = run_pipeline(
            panel,
            cfg,
            args.out,
            source_label="合成演示数据（非真实行情）",
        )
        print(f"已生成合成面板：{panel_path}")
    elif args.cmd == "run":
        input_path = Path(args.input)
        panel = load_panel(input_path)
        for warning in validate_against_config(panel, cfg):
            print(f"[warn] {warning}")
        label = args.label or f"离线CSV：{input_path.name}"
        signals, _ = run_pipeline(panel, cfg, args.out, source_label=label)

    if args.cmd == "backtest":
        signals = pd.read_csv(args.signals)
        labels = load_labels(args.labels)
        window_result = evaluate_windows(signals, labels)
        grid = threshold_grid(
            signals,
            labels,
            suspect_scores=[60, 65, 70, 75, 80],
            suspect_zs=[3, 4, 5],
            suspect_co_movement=cfg.metrics.suspect_co_movement,
            persistence_confirmed_streak=cfg.metrics.persistence_confirmed_streak,
        )
        out_dir = Path(args.out)
        out_dir.mkdir(parents=True, exist_ok=True)
        window_result.to_csv(out_dir / "backtest_windows.csv", index=False)
        grid.to_csv(out_dir / "threshold_grid.csv", index=False)
        print(window_result.to_string(index=False))
        print()
        print(
            grid.to_string(
                index=False,
                columns=[
                    "suspect_score",
                    "suspect_z",
                    "flagged_days",
                    "windows_hit",
                    "windows_total",
                ],
            )
        )
        print(f"\n回测输出目录：{out_dir.resolve()}")
        return 0

    print()
    _print_latest(signals)
    n_suspected = int(signals["suspected"].fillna(False).astype(bool).sum())
    print(f"\n疑似事件行数：{n_suspected}")
    print(f"输出目录：{Path(args.out).resolve()}")
    return 0
