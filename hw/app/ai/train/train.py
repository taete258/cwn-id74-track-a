#!/usr/bin/env python3
"""Train YOLO11s on 1 GPU with step-level logging, epoch-3 baseline capture, and time guard."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Any

from common import (
    TrainLogWriter,
    ValLogWriter,
    get_gpu_mem_mb,
    get_seed,
    get_tag,
    resolve_results_dir,
    set_all_seeds,
)


def _check_phase_train(smoke: bool, skip_phase_check: bool) -> None:
    if smoke or skip_phase_check:
        return
    phase_file = Path(os.environ.get("PHASE_FILE", str(Path.home() / "hw" / "PHASE"))).expanduser()
    if phase_file.is_file():
        current = phase_file.read_text(encoding="utf-8").strip()
        if current != "train":
            raise RuntimeError(
                f"PHASE in {phase_file} is '{current}', expected 'train'. "
                "Set PHASE=train before running training so ts_utc stays inside PHASE=train."
            )
    else:
        print(
            f"[WARN] Phase file {phase_file} not found; ensure recorder.py PHASE=train is active.",
            file=sys.stderr,
        )


def _extract_train_loss(trainer: Any) -> float:
    tloss = getattr(trainer, "tloss", None)
    if tloss is not None:
        try:
            return float(tloss.sum().item()) if hasattr(tloss, "sum") else float(tloss)
        except Exception:
            pass
    loss = getattr(trainer, "loss", None)
    if loss is not None:
        try:
            return float(loss.sum().item()) if hasattr(loss, "sum") else float(loss)
        except Exception:
            pass
    return 0.0


def _extract_lr(trainer: Any) -> float:
    opt = getattr(trainer, "optimizer", None)
    if opt is not None and getattr(opt, "param_groups", None):
        return float(opt.param_groups[0].get("lr", 0.0))
    return 0.0


def _extract_val_metrics(trainer: Any) -> tuple[float, float]:
    metrics = getattr(trainer, "metrics", None) or {}
    val_loss = 0.0
    for key in ("val/box_loss", "val/cls_loss", "val/dfl_loss"):
        if key in metrics:
            val_loss += float(metrics[key])
    val_metric = float(metrics.get("metrics/mAP50(B)", 0.0))
    return val_loss, val_metric


def _resolve_data_yaml(dataset_dir: Path) -> Path:
    train_val_yaml = dataset_dir / "data_train_val.yaml"
    if train_val_yaml.is_file():
        return train_val_yaml
    raw_yaml = dataset_dir / "data.yaml"
    if raw_yaml.is_file():
        return raw_yaml
    raise FileNotFoundError(f"Neither data_train_val.yaml nor data.yaml found in {dataset_dir}")


def _write_train_config(
    path: Path,
    *,
    tag: str,
    base_model: str,
    seed: int,
    epochs: int,
    batch_size: int,
    learning_rate: float,
    image_size: int,
    conf_threshold: float,
    selected_checkpoint: str,
    best_epoch: int | None = None,
    train_seconds: float | None = None,
) -> None:
    payload: dict[str, Any] = {
        "tag": tag,
        "base_model": base_model,
        "method": "finetune",
        "seed": seed,
        "epochs": epochs,
        "batch_size": batch_size,
        "learning_rate": learning_rate,
        "image_size": image_size,
        "gpus": 1,
        "conf_threshold": conf_threshold,
        "selected_checkpoint": selected_checkpoint,
    }
    if best_epoch is not None:
        payload["best_epoch"] = best_epoch
    if train_seconds is not None:
        payload["train_seconds"] = round(train_seconds, 2)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Train YOLO11s for SiteGate on 1 GPU")
    parser.add_argument("--model", type=str, default="yolo11s.pt", help="Base model checkpoint")
    parser.add_argument("--dataset-dir", type=Path, default=None, help="Prepared dataset directory")
    parser.add_argument("--results-dir", type=Path, default=None, help="Output directory for train artifacts")
    parser.add_argument("--tag", type=str, default=None, help="Student/machine tag")
    parser.add_argument("--nonce", type=str, default=None, help="Nonce for seed calculation (defaults to env NONCE)")
    parser.add_argument("--epochs", type=int, default=int(os.environ.get("TRAIN_EPOCHS", "50")))
    parser.add_argument("--batch-size", type=int, default=int(os.environ.get("TRAIN_BATCH_SIZE", "16")))
    parser.add_argument("--imgsz", type=int, default=int(os.environ.get("TRAIN_IMGSZ", "640")))
    parser.add_argument("--lr0", type=float, default=float(os.environ.get("TRAIN_LR0", "0.01")))
    parser.add_argument("--conf-threshold", type=float, default=float(os.environ.get("CONF_THRESHOLD", "0.25")))
    parser.add_argument("--max-minutes", type=float, default=float(os.environ.get("MAX_TRAIN_MINUTES", "45")))
    parser.add_argument("--skip-phase-check", action="store_true", help="Skip PHASE=train check")
    parser.add_argument("--smoke", action="store_true", help="Run fast rehearsal on smoke dataset")
    args = parser.parse_args()

    if not args.smoke and args.epochs < 10:
        raise ValueError(f"Full training requires at least 10 epochs, got {args.epochs}")
    if args.smoke and args.epochs == 50:
        args.epochs = 4
    if args.smoke and args.imgsz == 640:
        args.imgsz = 128
    if args.smoke and args.batch_size == 16:
        args.batch_size = 4

    _check_phase_train(args.smoke, args.skip_phase_check)

    tag = get_tag(args.tag)
    seed = get_seed(args.nonce, default_nonce="smoke-nonce" if args.smoke else None)
    set_all_seeds(seed)

    results_dir = resolve_results_dir(args.results_dir, smoke=args.smoke)
    results_dir.mkdir(parents=True, exist_ok=True)
    weights_dir = results_dir / "weights"
    weights_dir.mkdir(parents=True, exist_ok=True)
    (weights_dir / "baseline.pt").unlink(missing_ok=True)

    if args.dataset_dir is not None:
        dataset_dir = args.dataset_dir.expanduser().resolve()
    elif args.smoke:
        dataset_dir = (results_dir.parent / "smoke_dataset").resolve()
    else:
        dataset_dir = (Path.home() / "hw" / "datasets" / "construction-site-safety-28").resolve()

    data_yaml = _resolve_data_yaml(dataset_dir)

    import torch  # type: ignore
    from ultralytics import YOLO  # type: ignore

    device: int | str = 0 if torch.cuda.is_available() else "cpu"
    if not args.smoke and device == "cpu":
        raise RuntimeError("CUDA GPU is required for full training (single GPU device=0)")

    max_train_seconds = float(args.max_minutes) * 60.0
    train_log_path = results_dir / "train-log.csv"
    val_log_path = results_dir / "val-log.csv"
    config_path = results_dir / "train-config.json"

    _write_train_config(
        config_path,
        tag=tag,
        base_model=args.model,
        seed=seed,
        epochs=args.epochs,
        batch_size=args.batch_size,
        learning_rate=args.lr0,
        image_size=args.imgsz,
        conf_threshold=args.conf_threshold,
        selected_checkpoint="weights/best.pt",
    )

    state: dict[str, Any] = {
        "step": 0,
        "start_mono": time.monotonic(),
        "baseline_saved": False,
        "best_epoch": 1,
        "best_metric": -1.0,
    }

    train_writer = TrainLogWriter(train_log_path, append=False)
    val_writer = ValLogWriter(val_log_path, append=False)

    def on_train_start(trainer: Any) -> None:
        orig_optimizer_step = trainer.optimizer_step

        def wrapped_optimizer_step(*step_args: Any, **step_kwargs: Any) -> Any:
            result = orig_optimizer_step(*step_args, **step_kwargs)
            state["step"] += 1
            train_writer.log_step(
                tag=tag,
                step=state["step"],
                epoch=int(getattr(trainer, "epoch", 0)) + 1,
                train_loss=_extract_train_loss(trainer),
                lr=_extract_lr(trainer),
                gpu_mem_mb=get_gpu_mem_mb(),
            )
            return result

        trainer.optimizer_step = wrapped_optimizer_step

    def _maybe_copy_baseline(trainer: Any) -> None:
        epoch_num = int(getattr(trainer, "epoch", 0)) + 1
        if epoch_num == 3 and not state["baseline_saved"]:
            last_ckpt = Path(getattr(trainer, "last", Path(trainer.wdir) / "last.pt"))
            if last_ckpt.is_file():
                shutil.copy2(last_ckpt, weights_dir / "baseline.pt")
                state["baseline_saved"] = True

    def on_model_save(trainer: Any) -> None:
        _maybe_copy_baseline(trainer)

    logged_epochs: set[int] = set()

    def on_fit_epoch_end(trainer: Any) -> None:
        epoch_num = int(getattr(trainer, "epoch", 0)) + 1
        # Ultralytics' final_eval fires this callback again after the last epoch; skip it
        if epoch_num > args.epochs or epoch_num in logged_epochs:
            return
        logged_epochs.add(epoch_num)
        val_loss, val_metric = _extract_val_metrics(trainer)
        val_writer.log_epoch(
            tag=tag,
            epoch=epoch_num,
            step=state["step"],
            val_loss=val_loss,
            val_metric=val_metric,
        )
        if val_metric >= state["best_metric"]:
            state["best_metric"] = val_metric
            state["best_epoch"] = epoch_num
        _maybe_copy_baseline(trainer)
        if (time.monotonic() - state["start_mono"]) >= max_train_seconds:
            trainer.stop = True

    def on_train_batch_end(trainer: Any) -> None:
        if (time.monotonic() - state["start_mono"]) >= max_train_seconds:
            trainer.stop = True

    model = YOLO(args.model)
    model.add_callback("on_train_start", on_train_start)
    model.add_callback("on_model_save", on_model_save)
    model.add_callback("on_fit_epoch_end", on_fit_epoch_end)
    model.add_callback("on_train_batch_end", on_train_batch_end)

    try:
        model.train(
            data=str(data_yaml),
            epochs=args.epochs,
            imgsz=args.imgsz,
            batch=args.batch_size,
            lr0=args.lr0,
            seed=seed,
            deterministic=True,
            device=device,
            project=str(results_dir),
            name="yolo_run",
            exist_ok=True,
            save=True,
            val=True,
            plots=False,
            workers=0 if args.smoke else 4,
        )
    finally:
        train_writer.close()
        val_writer.close()

    yolo_weights_dir = results_dir / "yolo_run" / "weights"
    best_src = yolo_weights_dir / "best.pt"
    last_src = yolo_weights_dir / "last.pt"
    if best_src.is_file():
        shutil.copy2(best_src, weights_dir / "best.pt")
    elif last_src.is_file():
        shutil.copy2(last_src, weights_dir / "best.pt")

    if not state["baseline_saved"]:
        raise RuntimeError("baseline.pt was not captured at the end of epoch 3; do not substitute another epoch")

    train_seconds = time.monotonic() - state["start_mono"]
    _write_train_config(
        config_path,
        tag=tag,
        base_model=args.model,
        seed=seed,
        epochs=args.epochs,
        batch_size=args.batch_size,
        learning_rate=args.lr0,
        image_size=args.imgsz,
        conf_threshold=args.conf_threshold,
        selected_checkpoint="weights/best.pt",
        best_epoch=state["best_epoch"],
        train_seconds=train_seconds,
    )

    print(
        f"Training finished in {train_seconds:.1f}s | steps={state['step']} | "
        f"best_epoch={state['best_epoch']} | weights={weights_dir}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
