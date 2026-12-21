#!/usr/bin/env python3
"""Generate curves.png and model-card.json from real training logs and weight files."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from common import get_tag, parse_utc_iso, resolve_results_dir, sha256_file


def _read_train_log(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise FileNotFoundError(f"train-log.csv not found: {path}")
    rows: list[dict[str, Any]] = []
    with open(path, "r", newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            rows.append(
                {
                    "tag": row["tag"],
                    "ts_utc": row["ts_utc"],
                    "step": int(row["step"]),
                    "epoch": int(row["epoch"]),
                    "train_loss": float(row["train_loss"]),
                    "lr": float(row["lr"]),
                    "gpu_mem_mb": float(row["gpu_mem_mb"]),
                }
            )
    if not rows:
        raise RuntimeError(f"train-log.csv is empty: {path}")
    return rows


def _read_val_log(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise FileNotFoundError(f"val-log.csv not found: {path}")
    rows: list[dict[str, Any]] = []
    with open(path, "r", newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            rows.append(
                {
                    "tag": row["tag"],
                    "ts_utc": row["ts_utc"],
                    "epoch": int(row["epoch"]),
                    "step": int(row["step"]),
                    "val_loss": float(row["val_loss"]),
                    "val_metric": float(row["val_metric"]),
                }
            )
    if not rows:
        raise RuntimeError(f"val-log.csv is empty: {path}")
    return rows


def _plot_curves(
    out_path: Path,
    train_rows: list[dict[str, Any]],
    val_rows: list[dict[str, Any]],
    tag: str,
) -> None:
    steps = [r["step"] for r in train_rows]
    train_losses = [r["train_loss"] for r in train_rows]
    val_epochs = [r["epoch"] for r in val_rows]
    val_losses = [r["val_loss"] for r in val_rows]
    val_metrics = [r["val_metric"] for r in val_rows]

    fig, axes = plt.subplots(1, 3, figsize=(15, 4.5))
    fig.suptitle(f"SiteGate YOLO11s Training Curves ({tag})")

    axes[0].plot(steps, train_losses, color="#1f77b4", linewidth=1.2)
    axes[0].set_title("Train Loss per Optimizer Step")
    axes[0].set_xlabel("Step")
    axes[0].set_ylabel("Train Loss")
    axes[0].grid(True, alpha=0.3)

    axes[1].plot(val_epochs, val_losses, marker="o", color="#d62728", linewidth=1.5)
    axes[1].set_title("Validation Loss per Epoch")
    axes[1].set_xlabel("Epoch")
    axes[1].set_ylabel("Val Loss")
    axes[1].grid(True, alpha=0.3)

    axes[2].plot(val_epochs, val_metrics, marker="s", color="#2ca02c", linewidth=1.5)
    axes[2].set_title("Validation mAP50 per Epoch")
    axes[2].set_xlabel("Epoch")
    axes[2].set_ylabel("mAP50")
    axes[2].set_ylim(0.0, 1.05)
    axes[2].grid(True, alpha=0.3)

    fig.tight_layout()
    fig.savefig(out_path, dpi=150)
    plt.close(fig)


def _compute_train_seconds(train_rows: list[dict[str, Any]], config: dict[str, Any]) -> float:
    if "train_seconds" in config and config["train_seconds"] is not None:
        return round(float(config["train_seconds"]), 2)
    t_start = parse_utc_iso(train_rows[0]["ts_utc"])
    t_end = parse_utc_iso(train_rows[-1]["ts_utc"])
    return round(max(0.0, (t_end - t_start).total_seconds()), 2)


def _collect_weight_files(weights_dir: Path) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for name in ("best.pt", "baseline.pt"):
        ckpt = weights_dir / name
        if not ckpt.is_file():
            raise FileNotFoundError(f"Required weight file missing: {ckpt}")
        entries.append(
            {
                "name": name,
                "sha256": sha256_file(ckpt),
                "bytes": ckpt.stat().st_size,
            }
        )
    return entries


def main() -> int:
    parser = argparse.ArgumentParser(description="Finalize training outputs: curves.png and model-card.json")
    parser.add_argument("--results-dir", type=Path, default=None, help="Training results directory")
    parser.add_argument("--tag", type=str, default=None, help="Override tag")
    parser.add_argument("--smoke", action="store_true", help="Finalize smoke training results")
    args = parser.parse_args()

    results_dir = resolve_results_dir(args.results_dir, smoke=args.smoke)
    config_path = results_dir / "train-config.json"
    config: dict[str, Any] = {}
    if config_path.is_file():
        config = json.loads(config_path.read_text(encoding="utf-8"))

    tag = get_tag(args.tag or config.get("tag"))
    train_rows = _read_train_log(results_dir / "train-log.csv")
    val_rows = _read_val_log(results_dir / "val-log.csv")

    _plot_curves(results_dir / "curves.png", train_rows, val_rows, tag)

    best_row = max(val_rows, key=lambda r: r["val_metric"])
    best_epoch = int(config.get("best_epoch") or best_row["epoch"])
    train_seconds = _compute_train_seconds(train_rows, config)
    weight_files = _collect_weight_files(results_dir / "weights")

    model_card = {
        "tag": tag,
        "base_model": config.get("base_model", "yolo11s.pt"),
        "train_seconds": train_seconds,
        "best_epoch": best_epoch,
        "files": weight_files,
    }
    (results_dir / "model-card.json").write_text(json.dumps(model_card, indent=2), encoding="utf-8")

    print(f"Generated curves.png and model-card.json in {results_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
