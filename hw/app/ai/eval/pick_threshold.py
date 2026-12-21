#!/usr/bin/env python3
"""Select conf_threshold strictly from validation predictions (refuses hidden_eval or test paths)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

EVAL_DIR = Path(__file__).resolve().parent
if str(EVAL_DIR) not in sys.path:
    sys.path.insert(0, str(EVAL_DIR))

from metrics import compute_metrics, load_jsonl  # noqa: E402


def assert_validation_only_path(path: Path | str, label: str = "path") -> Path:
    """Reject any path referencing hidden_eval or the forbidden dataset test split."""
    raw_str = str(path)
    resolved = Path(path).expanduser().resolve()
    parts_lower = [part.lower() for part in resolved.parts]

    if "hidden_eval" in raw_str.lower() or "hidden_eval" in parts_lower:
        raise ValueError(f"Forbidden {label}: hidden_eval paths must never be used in pick_threshold ({path})")

    if (resolved / "manifest.csv").is_file() or (resolved.parent / "manifest.csv").is_file():
        raise ValueError(f"Forbidden {label}: manifest.csv detected near {path} (looks like hidden_eval)")

    for i, part in enumerate(parts_lower):
        if part == "test" and i + 1 < len(parts_lower) and parts_lower[i + 1] in {"images", "labels"}:
            raise ValueError(f"Forbidden {label}: dataset test split must never be used ({path})")
    if resolved.name.lower() in {"test", "test_predictions.jsonl", "predictions.jsonl", "baseline_predictions.jsonl"}:
        raise ValueError(f"Forbidden {label}: {resolved.name} is not a validation predictions file")

    return resolved


def sweep_thresholds(
    records: list[dict[str, Any]],
    *,
    model: str | None = "trained",
    min_conf: float = 0.10,
    max_conf: float = 0.90,
    step: float = 0.05,
) -> dict[str, Any]:
    """Sweep conf_threshold values on validation records and pick the optimal threshold."""
    if not 0.10 <= min_conf <= max_conf <= 0.90:
        raise ValueError("Threshold range must lie within [0.10, 0.90]")
    if step <= 0:
        raise ValueError("step must be positive")

    filtered = records
    if model is not None and any("model" in r for r in records):
        model_rows = [r for r in records if r.get("model") == model]
        if model_rows:
            filtered = model_rows

    if not filtered:
        raise ValueError("No validation prediction rows found to evaluate")

    for rec in filtered:
        if rec.get("truth") is None:
            raise ValueError(
                f"Record '{rec.get('id')}' is missing 'truth'; pick_threshold requires validation records with truth"
            )

    candidates: list[float] = []
    cur = min_conf
    while cur <= max_conf + 1e-9:
        candidates.append(round(cur, 4))
        cur += step

    results: list[dict[str, Any]] = []
    for thresh in candidates:
        metrics = compute_metrics(filtered, conf_threshold=thresh)
        results.append({"conf_threshold": thresh, **metrics})

    best = max(
        results,
        key=lambda row: (
            row["f1_no_hardhat"],
            row["status_agreement"],
            row["precision_no_hardhat"],
            -abs(row["conf_threshold"] - 0.25),
        ),
    )
    return {"best": best, "candidates": results, "evaluated_rows": len(filtered)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pick conf_threshold on SiteGate validation predictions only")
    parser.add_argument(
        "--predictions",
        type=Path,
        default=Path.home() / "hw" / "results" / "train" / "val_predictions.jsonl",
        help="Path to validation predictions JSONL (must include truth)",
    )
    parser.add_argument("--model", type=str, default="trained", help="Model filter inside val_predictions.jsonl")
    parser.add_argument("--min-conf", type=float, default=0.10, help="Minimum threshold (default: 0.10)")
    parser.add_argument("--max-conf", type=float, default=0.90, help="Maximum threshold (default: 0.90)")
    parser.add_argument("--step", type=float, default=0.05, help="Sweep step (default: 0.05)")
    parser.add_argument("--update-config", type=Path, default=None, help="Optional train-config.json to update")
    parser.add_argument("--out-json", type=Path, default=None, help="Optional JSON path for sweep report")
    args = parser.parse_args(argv)

    pred_path = assert_validation_only_path(args.predictions, "predictions")
    records = load_jsonl(pred_path)
    report = sweep_thresholds(
        records,
        model=args.model,
        min_conf=args.min_conf,
        max_conf=args.max_conf,
        step=args.step,
    )

    best = report["best"]
    print(f"Validation rows: {report['evaluated_rows']} (model={args.model})")
    print("conf | f1_no_hardhat | precision | recall | status_agreement")
    for row in report["candidates"]:
        mark = " <-- BEST" if row["conf_threshold"] == best["conf_threshold"] else ""
        print(
            f"{row['conf_threshold']:4.2f} | "
            f"{row['f1_no_hardhat']:13.3f} | "
            f"{row['precision_no_hardhat']:9.3f} | "
            f"{row['recall_no_hardhat']:6.3f} | "
            f"{row['status_agreement']:15.1f}%{mark}"
        )

    if args.update_config is not None:
        cfg_path = assert_validation_only_path(args.update_config, "update-config")
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        cfg["conf_threshold"] = best["conf_threshold"]
        cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        print(f"Updated conf_threshold={best['conf_threshold']} in {cfg_path}")

    if args.out_json is not None:
        out_path = assert_validation_only_path(args.out_json, "out-json")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    return 0


if __name__ == "__main__":
    sys.exit(main())
