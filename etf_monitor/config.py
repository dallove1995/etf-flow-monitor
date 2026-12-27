from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Mapping


@dataclass(frozen=True)
class BucketConfig:
    name: str
    core_codes: tuple[str, ...]
    index_symbol: str | None = None


@dataclass(frozen=True)
class MetricConfig:
    baseline_window: int = 120
    min_history: int = 60
    baseline_mode: str = "trailing"
    baseline_start: str | None = None
    baseline_end: str | None = None
    use_robust_z: bool = True
    anomaly_z_floor: float = 0.5
    anomaly_z_cap: float = 6.0
    co_movement_floor: float = 0.5
    persistence_min_z: float = 2.0
    persistence_confirmed_streak: int = 2
    suspect_z: float = 4.0
    co_movement_mode: str = "value"
    weight_anomaly: float = 0.4
    weight_co_movement: float = 0.3
    weight_persistence: float = 0.3
    suspect_score: float = 70.0
    suspect_co_movement: float = 0.75
    estimate_window: int = 2

    def validate(self) -> None:
        if self.baseline_window < 2:
            raise ValueError("baseline_window 必须 >= 2")
        if not 2 <= self.min_history <= self.baseline_window:
            raise ValueError("min_history 必须在 [2, baseline_window] 内")
        if self.baseline_mode not in {"trailing", "fixed"}:
            raise ValueError("baseline_mode 必须是 trailing 或 fixed")
        if self.baseline_mode == "fixed" and not (
            self.baseline_start and self.baseline_end
        ):
            raise ValueError("fixed 基线需要 baseline_start 和 baseline_end")
        for label, value in (
            ("baseline_start", self.baseline_start),
            ("baseline_end", self.baseline_end),
        ):
            if value:
                try:
                    date.fromisoformat(str(value))
                except ValueError as exc:
                    raise ValueError(f"{label} 需要 YYYY-MM-DD 格式") from exc
        if self.anomaly_z_cap <= self.anomaly_z_floor:
            raise ValueError("anomaly_z_cap 必须大于 anomaly_z_floor")
        if not 0 <= self.co_movement_floor < 1:
            raise ValueError("co_movement_floor 必须在 [0, 1) 内")
        if not 0 <= self.suspect_co_movement <= 1:
            raise ValueError("suspect_co_movement 必须在 [0, 1] 内")
        if self.persistence_confirmed_streak < 1:
            raise ValueError("persistence_confirmed_streak 必须 >= 1")
        if self.suspect_z < 0:
            raise ValueError("suspect_z 不能为负")
        if self.co_movement_mode not in {"value", "count"}:
            raise ValueError("co_movement_mode 必须是 value 或 count")
        if self.estimate_window < 1:
            raise ValueError("estimate_window 必须 >= 1")
        weights = (self.weight_anomaly, self.weight_co_movement, self.weight_persistence)
        if any(w < 0 for w in weights) or abs(sum(weights) - 1.0) > 1e-6:
            raise ValueError("三个权重必须非负且和为 1")
        if not 0 <= self.suspect_score <= 100:
            raise ValueError("suspect_score 必须在 [0, 100] 内")


@dataclass(frozen=True)
class AnalysisConfig:
    signal_start: str | None = None
    decomposition_start: str | None = None


@dataclass(frozen=True)
class Config:
    buckets: Mapping[str, BucketConfig]
    metrics: MetricConfig
    analysis: AnalysisConfig = field(default_factory=AnalysisConfig)

    @classmethod
    def load(cls, path: str | Path) -> "Config":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        bucket_specs = raw.get("buckets")
        if not bucket_specs:
            raise ValueError("config 至少需要一个 buckets 条目")

        buckets: dict[str, BucketConfig] = {}
        for name, spec in bucket_specs.items():
            codes = spec.get("core_codes", [])
            if not codes:
                raise ValueError(f"bucket {name!r} 缺少 core_codes")
            buckets[name] = BucketConfig(
                name=name,
                core_codes=tuple(str(code).strip() for code in codes),
                index_symbol=spec.get("index_symbol"),
            )

        m = raw.get("metrics", {})
        weights = m.get("weights", {})
        metrics = MetricConfig(
            baseline_window=int(m.get("baseline_window", 120)),
            min_history=int(m.get("min_history", 60)),
            baseline_mode=str(m.get("baseline_mode", "trailing")),
            baseline_start=m.get("baseline_start"),
            baseline_end=m.get("baseline_end"),
            use_robust_z=bool(m.get("use_robust_z", True)),
            anomaly_z_floor=float(m.get("anomaly_z_floor", 0.5)),
            anomaly_z_cap=float(m.get("anomaly_z_cap", 6.0)),
            co_movement_floor=float(m.get("co_movement_floor", 0.5)),
            persistence_min_z=float(m.get("persistence_min_z", 2.0)),
            persistence_confirmed_streak=int(
                m.get("persistence_confirmed_streak", 2)
            ),
            suspect_z=float(m.get("suspect_z", 4.0)),
            co_movement_mode=str(m.get("co_movement_mode", "value")),
            weight_anomaly=float(weights.get("anomaly", 0.4)),
            weight_co_movement=float(weights.get("co_movement", 0.3)),
            weight_persistence=float(weights.get("persistence", 0.3)),
            suspect_score=float(m.get("suspect_score", 70.0)),
            suspect_co_movement=float(m.get("suspect_co_movement", 0.75)),
            estimate_window=int(m.get("estimate_window", 2)),
        )
        metrics.validate()

        analysis_raw = raw.get("analysis", {})
        analysis = AnalysisConfig(
            signal_start=analysis_raw.get("signal_start"),
            decomposition_start=analysis_raw.get("decomposition_start"),
        )
        for label, value in (
            ("signal_start", analysis.signal_start),
            ("decomposition_start", analysis.decomposition_start),
        ):
            if value:
                try:
                    date.fromisoformat(str(value))
                except ValueError as exc:
                    raise ValueError(f"analysis.{label} 需要 YYYY-MM-DD 格式") from exc
        return cls(buckets=buckets, metrics=metrics, analysis=analysis)
