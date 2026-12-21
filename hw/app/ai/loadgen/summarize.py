#!/usr/bin/env python3
"""Summarize SiteGate loadgen_raw.jsonl and failover_timeline.json into summary.json."""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_TAG = "hw-74a-6q9pct"
TRACK_A_LADDER = [1, 2, 4, 8, 16, 32, 48, 64, 96, 128, 192, 256]
DEFAULT_SLO_P95_MS = 500.0
DEFAULT_SLO_ERROR_PCT = 1.0
DEFAULT_WARMUP_S = 10.0
DEFAULT_MEASURE_S = 60.0


def parse_utc_iso(ts: str) -> datetime:
    """Parse UTC ISO-8601 timestamp ending in Z or offset."""
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    dt = datetime.fromisoformat(ts)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def utc_to_epoch(ts: str) -> float:
    """Convert UTC ISO-8601 string to Unix epoch seconds."""
    return parse_utc_iso(ts).timestamp()


def nearest_rank(values: list[float], q: float) -> float | None:
    """Compute nearest-rank percentile: xs[ceil(q * len(xs)) - 1]."""
    if not values:
        return None
    if not 0.0 < q <= 1.0:
        raise ValueError(f"Percentile q must be in (0, 1], got {q}")
    xs = sorted(values)
    idx = max(0, min(len(xs) - 1, math.ceil(q * len(xs)) - 1))
    return float(xs[idx])


def is_error_record(rec: dict[str, Any]) -> bool:
    """Return True if the request record represents an error."""
    if rec.get("error") is not None:
        return True
    if int(rec.get("status") or 0) != 200:
        return True
    if rec.get("t_end") is None or rec.get("t_start") is None:
        return True
    return False


def summarize_level(
    records: list[dict[str, Any]],
    *,
    n: int,
    run: int,
    warmup_s: float = DEFAULT_WARMUP_S,
    measure_s: float = DEFAULT_MEASURE_S,
    slo_p95_ms: float = DEFAULT_SLO_P95_MS,
    slo_error_pct: float = DEFAULT_SLO_ERROR_PCT,
) -> dict[str, Any]:
    """Compute summary metrics for a single (config, n, run) level."""
    if not records:
        return {
            "n": n,
            "run": run,
            "requests": 0,
            "errors": 0,
            "error_rate_pct": 0.0,
            "p95_ms": None,
            "throughput_rps": 0.0,
            "pass": False,
        }

    level_start_epoch = utc_to_epoch(str(records[0]["level_start"]))
    win_start = level_start_epoch + warmup_s
    win_end = win_start + measure_s

    counted: list[dict[str, Any]] = []
    for rec in records:
        t_start_s = utc_to_epoch(str(rec["t_start"]))
        if win_start <= t_start_s < win_end:
            counted.append(rec)

    total = len(counted)
    errs = sum(1 for rec in counted if is_error_record(rec))
    ok_latencies: list[float] = []
    for rec in counted:
        if not is_error_record(rec):
            lat_ms = (utc_to_epoch(str(rec["t_end"])) - utc_to_epoch(str(rec["t_start"]))) * 1000.0
            ok_latencies.append(max(0.0, lat_ms))

    error_rate_pct = round((errs / total) * 100.0, 4) if total > 0 else 0.0
    p95_raw = nearest_rank(ok_latencies, 0.95)
    p95_ms = round(p95_raw, 3) if p95_raw is not None else None
    throughput_rps = round(len(ok_latencies) / measure_s, 4) if measure_s > 0 else 0.0
    passed = (
        len(ok_latencies) > 0
        and p95_ms is not None
        and p95_ms <= slo_p95_ms
        and error_rate_pct < slo_error_pct
    )

    return {
        "n": int(n),
        "run": int(run),
        "requests": total,
        "errors": errs,
        "error_rate_pct": error_rate_pct,
        "p95_ms": p95_ms,
        "throughput_rps": throughput_rps,
        "pass": passed,
    }


def summarize_config(
    records: list[dict[str, Any]],
    *,
    warmup_s: float = DEFAULT_WARMUP_S,
    measure_s: float = DEFAULT_MEASURE_S,
    slo_p95_ms: float = DEFAULT_SLO_P95_MS,
    slo_error_pct: float = DEFAULT_SLO_ERROR_PCT,
) -> dict[str, Any]:
    """Summarize all concurrency levels of one config (c1/c2/c3) using the first run per level."""
    by_n: dict[int, dict[int, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for rec in records:
        n_val = int(rec["n"])
        run_val = int(rec.get("run", 1))
        by_n[n_val][run_val].append(rec)

    levels: list[dict[str, Any]] = []
    for n_val in sorted(by_n.keys()):
        first_run = min(by_n[n_val].keys())
        level_recs = by_n[n_val][first_run]
        levels.append(
            summarize_level(
                level_recs,
                n=n_val,
                run=first_run,
                warmup_s=warmup_s,
                measure_s=measure_s,
                slo_p95_ms=slo_p95_ms,
                slo_error_pct=slo_error_pct,
            )
        )

    passing_ns = [lvl["n"] for lvl in levels if lvl["pass"]]
    capacity = max(passing_ns) if passing_ns else 0
    return {"capacity": capacity, "levels": levels}


def summarize_failover(
    records: list[dict[str, Any]],
    timeline: dict[str, Any] | None = None,
    *,
    default_stop_at_s: float = 30.0,
    duration_s: float = 90.0,
) -> dict[str, Any]:
    """Summarize failover errors across [0, 30), [30, 40), and [40, 90) using the first run."""
    by_run: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for rec in records:
        by_run[int(rec.get("run", 1))].append(rec)
    first_run = min(by_run.keys())
    run_recs = by_run[first_run]

    if timeline and timeline.get("t0_utc"):
        t0_epoch = utc_to_epoch(str(timeline["t0_utc"]))
    else:
        t0_epoch = utc_to_epoch(str(run_recs[0]["level_start"]))

    if timeline and timeline.get("stop_utc"):
        stop_epoch = utc_to_epoch(str(timeline["stop_utc"]))
    else:
        stop_epoch = t0_epoch + default_stop_at_s

    n_users = (
        int(timeline["n_users"])
        if timeline and timeline.get("n_users") is not None
        else int(run_recs[0]["n"])
    )

    e_0_30 = 0
    e_30_40 = 0
    e_40_90 = 0

    for rec in run_recs:
        t_start_s = utc_to_epoch(str(rec["t_start"]))
        rel_start = t_start_s - t0_epoch
        t_end_s = utc_to_epoch(str(rec["t_end"])) if rec.get("t_end") is not None else None

        if 0.0 <= rel_start < 30.0:
            # Requests started before stop_utc that had not finished when upstream stopped belong to [30, 40).
            if t_start_s < stop_epoch and (t_end_s is None or t_end_s >= stop_epoch):
                bucket = "30_40"
            else:
                bucket = "0_30"
        elif 30.0 <= rel_start < 40.0:
            bucket = "30_40"
        elif 40.0 <= rel_start < duration_s:
            bucket = "40_90"
        else:
            continue

        if is_error_record(rec):
            if bucket == "0_30":
                e_0_30 += 1
            elif bucket == "30_40":
                e_30_40 += 1
            else:
                e_40_90 += 1

    return {
        "n_users": n_users,
        "run": first_run,
        "errors_0_30": e_0_30,
        "errors_30_40": e_30_40,
        "errors_40_90": e_40_90,
        "pass": e_40_90 == 0,
    }


def load_loadgen_raw(path: Path) -> list[dict[str, Any]]:
    """Load loadgen_raw.jsonl lines."""
    if not path.is_file():
        raise FileNotFoundError(f"loadgen_raw.jsonl not found: {path}")
    rows: list[dict[str, Any]] = []
    with open(path, "r", encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, start=1):
            text = line.strip()
            if not text:
                continue
            try:
                obj = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON at {path}:{lineno}: {exc}") from exc
            if not isinstance(obj, dict):
                raise ValueError(f"Expected JSON object at {path}:{lineno}")
            rows.append(obj)
    return rows


def build_summary(
    raw_path: Path,
    *,
    timeline_path: Path | None = None,
    warmup_s: float = DEFAULT_WARMUP_S,
    measure_s: float = DEFAULT_MEASURE_S,
    slo_p95_ms: float = DEFAULT_SLO_P95_MS,
    slo_error_pct: float = DEFAULT_SLO_ERROR_PCT,
    tag: str | None = None,
) -> dict[str, Any]:
    """Build complete summary.json dict from loadgen_raw.jsonl and optional failover_timeline.json."""
    rows = load_loadgen_raw(raw_path)
    by_cfg: dict[str, list[dict[str, Any]]] = defaultdict(list)
    resolved_tag = tag
    for row in rows:
        cfg = str(row.get("config", ""))
        by_cfg[cfg].append(row)
        if not resolved_tag and row.get("tag"):
            resolved_tag = str(row["tag"])

    timeline: dict[str, Any] | None = None
    if timeline_path is not None and timeline_path.is_file():
        timeline = json.loads(timeline_path.read_text(encoding="utf-8"))
        if not resolved_tag and timeline.get("tag"):
            resolved_tag = str(timeline["tag"])

    summary: dict[str, Any] = {
        "tag": resolved_tag or DEFAULT_TAG,
        "slo": {
            "p95_ms": slo_p95_ms,
            "error_rate_pct": slo_error_pct,
        },
    }
    for cfg in ("c1", "c2", "c3"):
        if cfg in by_cfg:
            summary[cfg] = summarize_config(
                by_cfg[cfg],
                warmup_s=warmup_s,
                measure_s=measure_s,
                slo_p95_ms=slo_p95_ms,
                slo_error_pct=slo_error_pct,
            )
        else:
            summary[cfg] = {"capacity": 0, "levels": []}

    if "failover" in by_cfg:
        summary["failover"] = summarize_failover(by_cfg["failover"], timeline=timeline)

    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compute summary.json from loadgen_raw.jsonl")
    parser.add_argument(
        "--raw",
        type=Path,
        default=Path.home() / "hw" / "results" / "serving" / "loadgen_raw.jsonl",
        help="Path to loadgen_raw.jsonl",
    )
    parser.add_argument(
        "--timeline",
        type=Path,
        default=Path.home() / "hw" / "results" / "serving" / "failover_timeline.json",
        help="Optional path to failover_timeline.json",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path.home() / "hw" / "results" / "serving" / "summary.json",
        help="Output summary.json path",
    )
    parser.add_argument("--warmup", type=float, default=DEFAULT_WARMUP_S, help="Warm-up seconds (default: 10)")
    parser.add_argument("--duration", type=float, default=DEFAULT_MEASURE_S, help="Measure seconds (default: 60)")
    parser.add_argument("--slo-p95-ms", type=float, default=DEFAULT_SLO_P95_MS, help="SLO p95 ms (default: 500)")
    parser.add_argument("--slo-error-pct", type=float, default=DEFAULT_SLO_ERROR_PCT, help="SLO error %% (default: 1)")
    parser.add_argument("--tag", type=str, default=None, help="Override tag")
    args = parser.parse_args(argv)

    summary = build_summary(
        args.raw.expanduser().resolve(),
        timeline_path=args.timeline.expanduser().resolve() if args.timeline else None,
        warmup_s=args.warmup,
        measure_s=args.duration,
        slo_p95_ms=args.slo_p95_ms,
        slo_error_pct=args.slo_error_pct,
        tag=args.tag,
    )
    out_path = args.output.expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(
        f"Wrote {out_path} | c1={summary['c1']['capacity']} c2={summary['c2']['capacity']} "
        f"c3={summary['c3']['capacity']}"
        + (f" failover_40_90={summary['failover']['errors_40_90']}" if "failover" in summary else "")
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
