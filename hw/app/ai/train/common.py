"""Shared utilities for SiteGate YOLO11s data preparation, training, and reporting."""

from __future__ import annotations

import csv
import hashlib
import os
import random
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_TAG = "hw-74a-6q9pct"
EXPECTED_TRAIN_COUNT = 2605
EXPECTED_VAL_COUNT = 114

ROBOFLOW_WORKSPACE = "roboflow-universe-projects"
ROBOFLOW_PROJECT = "construction-site-safety"
ROBOFLOW_VERSION = 28

TRAIN_LOG_HEADER = ["tag", "ts_utc", "step", "epoch", "train_loss", "lr", "gpu_mem_mb"]
VAL_LOG_HEADER = ["tag", "ts_utc", "epoch", "step", "val_loss", "val_metric"]


def get_tag(tag: str | None = None) -> str:
    """Return the student/machine tag from argument, env STUDENT_TAG, or default."""
    if tag:
        return tag.strip()
    return os.environ.get("STUDENT_TAG", DEFAULT_TAG).strip() or DEFAULT_TAG


def compute_seed(nonce: str) -> int:
    """Compute deterministic SEED from NONCE using the homework formula."""
    if not isinstance(nonce, str) or not nonce.strip():
        raise ValueError("NONCE must be a non-empty string")
    digest = hashlib.sha256(nonce.strip().encode("utf-8")).hexdigest()
    return int(digest[:8], 16)


def get_seed(nonce: str | None = None, *, default_nonce: str | None = None) -> int:
    """Resolve NONCE from argument, env NONCE, or optional default and compute SEED."""
    raw = nonce if nonce is not None else os.environ.get("NONCE")
    if (not raw or not raw.strip()) and default_nonce:
        raw = default_nonce
    if not raw or not raw.strip():
        raise ValueError("NONCE environment variable is required to compute training seed")
    return compute_seed(raw)


def utc_now_iso() -> str:
    """Return current UTC timestamp formatted as YYYY-MM-DDTHH:MM:SS.mmmZ."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def parse_utc_iso(ts: str) -> datetime:
    """Parse UTC ISO timestamp produced by utc_now_iso()."""
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    return datetime.fromisoformat(ts)


def sha256_file(path: Path | str, chunk_size: int = 1 << 20) -> str:
    """Compute SHA-256 hex digest of a file by streaming in chunks."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def set_all_seeds(seed: int) -> None:
    """Seed Python, NumPy (if installed), and PyTorch (if installed)."""
    os.environ["PYTHONHASHSEED"] = str(seed)
    random.seed(seed)
    try:
        import numpy as np  # type: ignore

        np.random.seed(seed)
    except ImportError:
        pass
    try:
        import torch  # type: ignore

        torch.manual_seed(seed)
        if torch.cuda.is_available():
            torch.cuda.manual_seed_all(seed)
    except ImportError:
        pass


def get_gpu_mem_mb() -> float:
    """Return allocated GPU memory in MB, or 0.0 when CUDA is unavailable."""
    try:
        import torch  # type: ignore

        if torch.cuda.is_available():
            return round(torch.cuda.memory_allocated() / (1024.0 * 1024.0), 2)
    except ImportError:
        pass
    return 0.0


def resolve_results_dir(results_dir: str | Path | None, smoke: bool = False) -> Path:
    """Resolve output directory and prevent smoke runs from writing to ~/hw/results."""
    hw_results_root = (Path.home() / "hw" / "results").resolve()
    if results_dir is not None:
        resolved = Path(results_dir).expanduser().resolve()
    elif smoke:
        resolved = (Path.cwd() / "smoke_results" / "train").resolve()
    else:
        resolved = (hw_results_root / "train").resolve()

    if smoke and (resolved == hw_results_root or hw_results_root in resolved.parents):
        raise ValueError(f"Smoke mode must not write inside {hw_results_root}: got {resolved}")
    return resolved


class _FlushCsvWriter:
    """Append-safe CSV writer that flushes after every row."""

    def __init__(self, path: Path | str, header: list[str], append: bool = False) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.header = header
        mode = "a" if append else "w"
        self._file = open(self.path, mode, newline="", encoding="utf-8")
        self._writer = csv.writer(self._file)
        if not append or self.path.stat().st_size == 0:
            self._writer.writerow(self.header)
            self._file.flush()

    def write_row(self, row: list[Any]) -> None:
        self._writer.writerow(row)
        self._file.flush()

    def close(self) -> None:
        if not self._file.closed:
            self._file.flush()
            self._file.close()

    def __enter__(self) -> "_FlushCsvWriter":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()


class TrainLogWriter(_FlushCsvWriter):
    """CSV writer for train-log.csv (1 row per optimizer step, flushed immediately)."""

    def __init__(self, path: Path | str, append: bool = False) -> None:
        super().__init__(path, TRAIN_LOG_HEADER, append=append)

    def log_step(
        self,
        *,
        tag: str,
        step: int,
        epoch: int,
        train_loss: float,
        lr: float,
        gpu_mem_mb: float,
        ts_utc: str | None = None,
    ) -> None:
        self.write_row(
            [
                tag,
                ts_utc or utc_now_iso(),
                int(step),
                int(epoch),
                f"{float(train_loss):.6f}",
                f"{float(lr):.8g}",
                f"{float(gpu_mem_mb):.2f}",
            ]
        )


class ValLogWriter(_FlushCsvWriter):
    """CSV writer for val-log.csv (1 row per epoch, flushed immediately)."""

    def __init__(self, path: Path | str, append: bool = False) -> None:
        super().__init__(path, VAL_LOG_HEADER, append=append)

    def log_epoch(
        self,
        *,
        tag: str,
        epoch: int,
        step: int,
        val_loss: float,
        val_metric: float,
        ts_utc: str | None = None,
    ) -> None:
        self.write_row(
            [
                tag,
                ts_utc or utc_now_iso(),
                int(epoch),
                int(step),
                f"{float(val_loss):.6f}",
                f"{float(val_metric):.6f}",
            ]
        )
