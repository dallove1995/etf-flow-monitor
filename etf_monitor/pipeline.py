from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd

from .config import Config
from .report import write_outputs
from .signals import build_decomposition, build_signals, compute_fund_flows


def run_pipeline(
    panel: pd.DataFrame,
    cfg: Config,
    out_dir: str | Path,
    source_label: str = "",
    generated_at: datetime | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """份额拆解 → 三把尺子 → 打分 → 报告文件。"""
    flows = compute_fund_flows(panel)
    signals = build_signals(flows, cfg)
    if cfg.analysis.signal_start:
        signals = signals[
            signals["date"] >= pd.Timestamp(cfg.analysis.signal_start)
        ].reset_index(drop=True)
        if signals.empty:
            raise ValueError(
                f"signal_start={cfg.analysis.signal_start} 之后没有可用信号，"
                "请检查数据区间或基线长度"
            )
    decomposition = build_decomposition(panel, cfg)
    write_outputs(
        signals,
        decomposition,
        cfg,
        out_dir,
        source_label=source_label,
        generated_at=generated_at,
    )
    return signals, decomposition
