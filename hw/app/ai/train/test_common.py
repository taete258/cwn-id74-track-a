"""Unit tests for ai/train/common.py (runs without GPU or external ML packages)."""

from __future__ import annotations

import csv
import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (  # noqa: E402
    DEFAULT_TAG,
    TRAIN_LOG_HEADER,
    VAL_LOG_HEADER,
    TrainLogWriter,
    ValLogWriter,
    compute_seed,
    get_seed,
    get_tag,
    parse_utc_iso,
    resolve_results_dir,
    sha256_file,
)


class TestSeedFormula(unittest.TestCase):
    def test_compute_seed_matches_homework_spec(self) -> None:
        nonce = "k7m2qx9d4tza"
        expected = int(hashlib.sha256(nonce.encode("utf-8")).hexdigest()[:8], 16)
        self.assertEqual(compute_seed(nonce), expected)

    def test_compute_seed_rejects_empty(self) -> None:
        with self.assertRaises(ValueError):
            compute_seed("")
        with self.assertRaises(ValueError):
            compute_seed("   ")

    def test_get_seed_from_env(self) -> None:
        with mock.patch.dict(os.environ, {"NONCE": "test-nonce-74a"}, clear=False):
            expected = compute_seed("test-nonce-74a")
            self.assertEqual(get_seed(), expected)

    def test_get_seed_requires_nonce(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                get_seed()


class TestLogWriters(unittest.TestCase):
    def test_train_log_writer_flushes_every_row(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            log_path = Path(tmpdir) / "train-log.csv"
            with TrainLogWriter(log_path) as writer:
                writer.log_step(
                    tag=DEFAULT_TAG,
                    step=1,
                    epoch=1,
                    train_loss=1.234567,
                    lr=0.01,
                    gpu_mem_mb=512.5,
                )
                # Must be readable on disk immediately before closing
                with open(log_path, "r", newline="", encoding="utf-8") as f:
                    rows = list(csv.reader(f))
                self.assertEqual(len(rows), 2)
                self.assertEqual(rows[0], TRAIN_LOG_HEADER)
                self.assertEqual(rows[1][0], DEFAULT_TAG)
                self.assertTrue(rows[1][1].endswith("Z"))
                parse_utc_iso(rows[1][1])
                self.assertEqual(rows[1][2], "1")
                self.assertEqual(rows[1][3], "1")
                self.assertEqual(rows[1][4], "1.234567")
                self.assertEqual(rows[1][5], "0.01")
                self.assertEqual(rows[1][6], "512.50")

    def test_val_log_writer_flushes_every_row(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            log_path = Path(tmpdir) / "val-log.csv"
            with ValLogWriter(log_path) as writer:
                writer.log_epoch(
                    tag=DEFAULT_TAG,
                    epoch=3,
                    step=150,
                    val_loss=0.876543,
                    val_metric=0.742,
                )
                with open(log_path, "r", newline="", encoding="utf-8") as f:
                    rows = list(csv.reader(f))
                self.assertEqual(len(rows), 2)
                self.assertEqual(rows[0], VAL_LOG_HEADER)
                self.assertEqual(rows[1][0], DEFAULT_TAG)
                self.assertTrue(rows[1][1].endswith("Z"))
                self.assertEqual(rows[1][2], "3")
                self.assertEqual(rows[1][3], "150")
                self.assertEqual(rows[1][4], "0.876543")
                self.assertEqual(rows[1][5], "0.742000")


class TestHelpers(unittest.TestCase):
    def test_get_tag_default_and_env(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(get_tag(), "hw-74a-6q9pct")
        with mock.patch.dict(os.environ, {"STUDENT_TAG": "hw-74a-abc"}, clear=False):
            self.assertEqual(get_tag(), "hw-74a-abc")

    def test_sha256_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            p = Path(tmpdir) / "sample.bin"
            p.write_bytes(b"sitegate-yolo11s")
            self.assertEqual(sha256_file(p), hashlib.sha256(b"sitegate-yolo11s").hexdigest())

    def test_resolve_results_dir_smoke_guard(self) -> None:
        forbidden = Path.home() / "hw" / "results" / "train"
        with self.assertRaises(ValueError):
            resolve_results_dir(forbidden, smoke=True)
        smoke_dir = resolve_results_dir(None, smoke=True)
        self.assertNotEqual(smoke_dir, forbidden)


if __name__ == "__main__":
    unittest.main()
