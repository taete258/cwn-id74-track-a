"""Unit and integration tests for ai/eval (metrics, run_eval, pick_threshold, selfcheck)."""

from __future__ import annotations

import asyncio
import csv
import hashlib
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

EVAL_DIR = Path(__file__).resolve().parent
LOADGEN_DIR = EVAL_DIR.parent / "loadgen"
for _p in (EVAL_DIR, LOADGEN_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import metrics  # noqa: E402
import pick_threshold  # noqa: E402
import run_eval  # noqa: E402
import selfcheck  # noqa: E402


class _FakeNginxProxy:
    """In-process async HTTP proxy simulating NGINX least_conn + fake-mode server."""

    def __init__(self, *, tag: str, api_key: str, access_log: Path, fail_ids: set[str] | None = None) -> None:
        self.tag = tag
        self.api_key = api_key
        self.access_log = access_log
        self.fail_ids = fail_ids or set()
        self.upstreams = [
            "127.0.0.1:8101",
            "127.0.0.1:8102",
            "127.0.0.1:8201",
            "127.0.0.1:8202",
        ]
        self._rr = 0
        self._counter = 0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._server: asyncio.AbstractServer | None = None
        self._thread: threading.Thread | None = None
        self.port = 0

    def start(self) -> None:
        ready = threading.Event()

        def _runner() -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._loop = loop
            srv = loop.run_until_complete(asyncio.start_server(self._handle, "127.0.0.1", 0))
            self._server = srv
            self.port = srv.sockets[0].getsockname()[1]
            ready.set()
            try:
                loop.run_forever()
            finally:
                srv.close()
                loop.run_until_complete(srv.wait_closed())
                loop.close()

        self._thread = threading.Thread(target=_runner, daemon=True)
        self._thread.start()
        ready.wait(timeout=5.0)

    def stop(self) -> None:
        if self._loop and self._loop.is_running():
            self._loop.call_soon_threadsafe(self._loop.stop)
        if self._thread:
            self._thread.join(timeout=5.0)

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while True:
                head = await reader.readuntil(b"\r\n\r\n")
                header_text = head.decode("latin1")
                lines = header_text.split("\r\n")
                method, uri, _ = lines[0].split(" ", 2)
                hdrs: dict[str, str] = {}
                for ln in lines[1:]:
                    if ":" in ln:
                        k, v = ln.split(":", 1)
                        hdrs[k.strip().lower()] = v.strip()
                clen = int(hdrs.get("content-length", "0"))
                body = await reader.readexactly(clen) if clen > 0 else b""

                if hdrs.get("authorization") != f"Bearer {self.api_key}":
                    resp = b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                    writer.write(resp)
                    await writer.drain()
                    break

                self._counter += 1
                req_id = hashlib.md5(f"req-{self._counter}".encode()).hexdigest()
                upstream = self.upstreams[self._rr % len(self.upstreams)]
                self._rr += 1

                is_fail = any(fid.encode() in body for fid in self.fail_ids)
                if is_fail:
                    status = 500
                    payload = json.dumps({"detail": "injected error"}).encode()
                else:
                    status = 200
                    boxes = [
                        {"cls": "Person", "conf": 0.92, "xyxy": [10.0, 10.0, 50.0, 90.0]},
                        {"cls": "NO-Hardhat", "conf": 0.85, "xyxy": [12.0, 12.0, 30.0, 30.0]},
                    ]
                    raw = {"boxes": boxes, "conf_threshold": 0.25, "imgsz": 640}
                    ans = metrics.recompute_answer(raw)
                    payload = json.dumps({"raw": raw, "answer": ans}).encode()

                msec = f"{time.time():.3f}"
                with open(self.access_log, "a", encoding="utf-8") as logf:
                    logf.write(
                        f"{req_id}|{msec}|{upstream}|0.005|0.006|{status}|{method}|{uri}|{self.tag}\n"
                    )

                resp_head = (
                    f"HTTP/1.1 {status} {'OK' if status == 200 else 'Internal Server Error'}\r\n"
                    f"Content-Type: application/json\r\n"
                    f"Content-Length: {len(payload)}\r\n"
                    f"X-Request-Id: {req_id}\r\n"
                    f"X-Upstream: {upstream}\r\n"
                    f"Connection: keep-alive\r\n\r\n"
                ).encode("latin1")
                writer.write(resp_head + payload)
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()


class TestMetricsAndRules(unittest.TestCase):
    def test_recompute_answer_and_status_boundaries(self) -> None:
        raw = {
            "conf_threshold": 0.25,
            "imgsz": 640,
            "boxes": [
                {"cls": "Person", "conf": 0.90, "xyxy": [0, 0, 1, 1]},
                {"cls": "Person", "conf": 0.25, "xyxy": [0, 0, 1, 1]},
                {"cls": "Person", "conf": 0.2499, "xyxy": [0, 0, 1, 1]},
                {"cls": "NO-Hardhat", "conf": 0.40, "xyxy": [0, 0, 1, 1]},
                {"cls": "Safety Cone", "conf": 0.99, "xyxy": [0, 0, 1, 1]},
            ],
        }
        self.assertEqual(metrics.recompute_answer(raw), {"P": 2, "NH": 1, "NM": 0, "NV": 0})
        self.assertEqual(metrics.recompute_answer(raw, conf_threshold=0.50), {"P": 1, "NH": 0, "NM": 0, "NV": 0})

        # Boundary table from PROBLEM.md sections 5 & 9
        cases = [
            ({"P": 5, "NH": 0, "NM": 0, "NV": 0}, "OK"),
            ({"P": 5, "NH": 1, "NM": 0, "NV": 0}, "ALERT"),
            ({"P": 5, "NH": 2, "NM": 0, "NV": 0}, "ALERT"),
            ({"P": 5, "NH": 0, "NM": 1, "NV": 0}, "WARN"),
            ({"P": 5, "NH": 0, "NM": 2, "NV": 0}, "ALERT"),
            ({"P": 5, "NH": 0, "NM": 3, "NV": 0}, "ALERT"),
            ({"P": 4, "NH": 0, "NM": 0, "NV": 1}, "WARN"),
            ({"P": 4, "NH": 0, "NM": 0, "NV": 2}, "WARN"),
            ({"P": 4, "NH": 0, "NM": 0, "NV": 3}, "ALERT"),
            ({"P": 0, "NH": 0, "NM": 0, "NV": 0}, "INVALID"),
            ({"P": 1, "NH": 0, "NM": 0, "NV": 0}, "OK"),
            ({"P": 15, "NH": 0, "NM": 0, "NV": 0}, "OK"),
            ({"P": 16, "NH": 0, "NM": 0, "NV": 0}, "INVALID"),
            ({"P": 16, "NH": 1, "NM": 0, "NV": 0}, "INVALID"),
        ]
        for counts, expected in cases:
            self.assertEqual(metrics.evaluate_status(counts), expected, msg=f"counts={counts}")

    def test_hand_example_and_null_error_handling(self) -> None:
        # 10 images: 4 pos truth, 5 pos pred, 3 TP -> recall=0.750, precision=0.600, f1=0.667
        records = []
        # 3 TP
        for i in range(3):
            records.append(
                {"id": f"tp{i}", "truth": {"P": 2, "NH": 1, "NM": 0, "NV": 0}, "answer": {"P": 2, "NH": 1, "NM": 0, "NV": 0}, "error": None}
            )
        # 1 FN (via error -> null answer)
        records.append(
            {"id": "fn0", "truth": {"P": 2, "NH": 1, "NM": 0, "NV": 0}, "answer": None, "error": "http_500"}
        )
        # 2 FP
        for i in range(2):
            records.append(
                {"id": f"fp{i}", "truth": {"P": 2, "NH": 0, "NM": 0, "NV": 0}, "answer": {"P": 2, "NH": 1, "NM": 0, "NV": 0}, "error": None}
            )
        # 4 TN
        for i in range(4):
            records.append(
                {"id": f"tn{i}", "truth": {"P": 2, "NH": 0, "NM": 0, "NV": 0}, "answer": {"P": 2, "NH": 0, "NM": 0, "NV": 0}, "error": None}
            )
        res = metrics.compute_metrics(records)
        self.assertEqual(res["tp"], 3)
        self.assertEqual(res["fp"], 2)
        self.assertEqual(res["fn"], 1)
        self.assertEqual(res["errors"], 1)
        self.assertEqual(res["recall_no_hardhat"], 0.75)
        self.assertEqual(res["precision_no_hardhat"], 0.6)
        self.assertEqual(res["f1_no_hardhat"], 0.667)
        self.assertEqual(res["status_agreement"], 70.0)


class TestRunEvalAndPickThreshold(unittest.TestCase):
    def test_run_eval_hidden_and_val_and_no_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tag = "hw-74a-abc123"
            nonce = "abc123xyz999"
            api_key = "test-secret-key"

            # Create hidden_eval images + manifest
            hidden_dir = root / "hidden_eval"
            hidden_dir.mkdir()
            manifest_rows = []
            for idx in range(6):
                item_id = f"item_{idx}"
                img = hidden_dir / f"{item_id}.jpg"
                payload = b"\xff\xd8\xff\xe0" + f"img-{item_id}".encode()
                img.write_bytes(payload)
                manifest_rows.append((item_id, hashlib.sha256(payload).hexdigest()))
            manifest_path = hidden_dir / "manifest.csv"
            with open(manifest_path, "w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(["id", "sha256"])
                w.writerows(manifest_rows)

            access_log = root / "nginx_access.log"
            proxy = _FakeNginxProxy(tag=tag, api_key=api_key, access_log=access_log, fail_ids={"img-item_2"})
            proxy.start()
            try:
                out_pred = root / "predictions.jsonl"
                rc = run_eval.main(
                    [
                        "--split", "hidden",
                        "--model", "trained",
                        "--manifest", str(manifest_path),
                        "--output", str(out_pred),
                        "--url", f"http://127.0.0.1:{proxy.port}",
                        "--api-key", api_key,
                        "--nonce", nonce,
                        "--tag", tag,
                    ]
                )
                self.assertEqual(rc, 0)
                rows = metrics.load_jsonl(out_pred)
                self.assertEqual(len(rows), 6)
                expected_order = set(metrics.compute_order([r[0] for r in manifest_rows], nonce))
                self.assertEqual({r["id"] for r in rows}, expected_order)
                # Ensure truth is omitted for hidden split, error item_2 has answer=None and was not retried
                fail_rows = [r for r in rows if r["id"] == "item_2"]
                self.assertEqual(len(fail_rows), 1)
                self.assertIsNone(fail_rows[0]["answer"])
                self.assertIn("http_500", fail_rows[0]["error"])
                self.assertTrue(all("truth" not in r for r in rows))
                self.assertEqual(proxy._counter, 6)

                # Must refuse to overwrite existing file
                with self.assertRaises(FileExistsError):
                    run_eval.main(
                        [
                            "--split", "hidden",
                            "--model", "trained",
                            "--manifest", str(manifest_path),
                            "--output", str(out_pred),
                            "--url", f"http://127.0.0.1:{proxy.port}",
                            "--api-key", api_key,
                            "--nonce", nonce,
                            "--tag", tag,
                        ]
                    )

                # Test val split with truth + baseline/trained append
                ds_dir = root / "dataset"
                val_imgs = ds_dir / "valid" / "images"
                val_lbls = ds_dir / "valid" / "labels"
                val_imgs.mkdir(parents=True)
                val_lbls.mkdir(parents=True)
                (ds_dir / "data.yaml").write_text(
                    "names: [Hardhat, Mask, NO-Hardhat, NO-Mask, NO-Safety Vest, Person]\n",
                    encoding="utf-8",
                )
                val_entries = []
                for idx in range(2):
                    fname = f"val_{idx}.jpg"
                    payload = b"\xff\xd8\xff\xe0" + f"val-{idx}".encode()
                    (val_imgs / fname).write_bytes(payload)
                    (val_lbls / f"val_{idx}.txt").write_text(
                        "5 0.5 0.5 0.2 0.2\n2 0.5 0.5 0.1 0.1\n",
                        encoding="utf-8",
                    )
                    val_entries.append({"id": fname, "sha256": hashlib.sha256(payload).hexdigest()})
                split_json = root / "split.json"
                split_json.write_text(json.dumps({"train": [], "val": val_entries}), encoding="utf-8")

                val_pred = root / "val_predictions.jsonl"
                self.assertEqual(
                    run_eval.main(
                        [
                            "--split", "val",
                            "--model", "baseline",
                            "--split-json", str(split_json),
                            "--dataset-dir", str(ds_dir),
                            "--output", str(val_pred),
                            "--url", f"http://127.0.0.1:{proxy.port}",
                            "--api-key", api_key,
                            "--nonce", nonce,
                            "--tag", tag,
                        ]
                    ),
                    0,
                )
                self.assertEqual(
                    run_eval.main(
                        [
                            "--split", "val",
                            "--model", "trained",
                            "--split-json", str(split_json),
                            "--dataset-dir", str(ds_dir),
                            "--output", str(val_pred),
                            "--url", f"http://127.0.0.1:{proxy.port}",
                            "--api-key", api_key,
                            "--nonce", nonce,
                            "--tag", tag,
                            "--append",
                        ]
                    ),
                    0,
                )
                val_rows = metrics.load_jsonl(val_pred)
                self.assertEqual(len(val_rows), 4)
                self.assertTrue(all(r["truth"] == {"P": 1, "NH": 1, "NM": 0, "NV": 0} for r in val_rows))
            finally:
                proxy.stop()

    def test_pick_threshold_rejects_hidden_eval_and_sweeps_val(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            hidden_dir = root / "hidden_eval"
            hidden_dir.mkdir()
            (hidden_dir / "manifest.csv").write_text("id,sha256\nx,abc\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                pick_threshold.assert_validation_only_path(hidden_dir / "predictions.jsonl")
            with self.assertRaises(ValueError):
                pick_threshold.assert_validation_only_path(root / "dataset" / "test" / "images")

            val_pred = root / "val_predictions.jsonl"
            rows = [
                {
                    "id": "v1.jpg",
                    "model": "trained",
                    "raw": {
                        "boxes": [
                            {"cls": "Person", "conf": 0.90, "xyxy": [0, 0, 10, 10]},
                            {"cls": "NO-Hardhat", "conf": 0.65, "xyxy": [0, 0, 5, 5]},
                        ],
                        "conf_threshold": 0.25,
                    },
                    "answer": {"P": 1, "NH": 1, "NM": 0, "NV": 0},
                    "truth": {"P": 1, "NH": 1, "NM": 0, "NV": 0},
                    "error": None,
                },
                {
                    "id": "v2.jpg",
                    "model": "trained",
                    "raw": {
                        "boxes": [
                            {"cls": "Person", "conf": 0.90, "xyxy": [0, 0, 10, 10]},
                            {"cls": "NO-Hardhat", "conf": 0.30, "xyxy": [0, 0, 5, 5]},
                        ],
                        "conf_threshold": 0.25,
                    },
                    "answer": {"P": 1, "NH": 1, "NM": 0, "NV": 0},
                    "truth": {"P": 1, "NH": 0, "NM": 0, "NV": 0},
                    "error": None,
                },
            ]
            val_pred.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
            cfg_path = root / "train-config.json"
            cfg_path.write_text(json.dumps({"conf_threshold": 0.25}), encoding="utf-8")

            rc = pick_threshold.main(
                ["--predictions", str(val_pred), "--step", "0.10", "--update-config", str(cfg_path)]
            )
            self.assertEqual(rc, 0)
            updated = json.loads(cfg_path.read_text(encoding="utf-8"))
            self.assertGreaterEqual(updated["conf_threshold"], 0.40)
            self.assertLessEqual(updated["conf_threshold"], 0.60)


class TestSelfCheck(unittest.TestCase):
    def _build_valid_fixture(self, root: Path) -> dict[str, Path]:
        nonce = "k7m2qx9d4tza"
        tag = f"hw-74a-{nonce[:6]}"
        seed = int(hashlib.sha256(nonce.encode()).hexdigest()[:8], 16)

        live_dir = root / "evidence" / "live"
        frames_dir = live_dir / "timelapse" / "frames"
        frames_dir.mkdir(parents=True)
        results_dir = root / "results"
        train_dir = results_dir / "train"
        weights_dir = train_dir / "weights"
        quality_dir = results_dir / "quality"
        serving_dir = results_dir / "serving"
        for d in (weights_dir, quality_dir, serving_dir):
            d.mkdir(parents=True)

        # Create weights, frames, and split/manifest
        best_pt = weights_dir / "best.pt"
        base_pt = weights_dir / "baseline.pt"
        best_pt.write_bytes(b"best-weights-bytes")
        base_pt.write_bytes(b"base-weights-bytes")
        best_sha = hashlib.sha256(b"best-weights-bytes").hexdigest()
        base_sha = hashlib.sha256(b"base-weights-bytes").hexdigest()

        (train_dir / "model-card.json").write_text(
            json.dumps(
                {
                    "tag": tag,
                    "base_model": "yolo11s.pt",
                    "train_seconds": 60.0,
                    "best_epoch": 3,
                    "files": [
                        {"name": "best.pt", "sha256": best_sha, "bytes": 18},
                        {"name": "baseline.pt", "sha256": base_sha, "bytes": 18},
                    ],
                }
            ),
            encoding="utf-8",
        )
        (train_dir / "train-config.json").write_text(
            json.dumps({"tag": tag, "seed": seed, "conf_threshold": 0.25}), encoding="utf-8"
        )

        f1 = frames_dir / "train_0001.jpg"
        f2 = frames_dir / "train_0002.jpg"
        f3 = frames_dir / "eval_0001.jpg"
        f1.write_bytes(b"frame1")
        f2.write_bytes(b"frame2")
        f3.write_bytes(b"frame3")

        (train_dir / "split.json").write_text(
            json.dumps(
                {
                    "tag": tag,
                    "train": [{"id": "tr1.jpg", "sha256": hashlib.sha256(b"tr1").hexdigest()}],
                    "val": [{"id": "va1.jpg", "sha256": hashlib.sha256(b"va1").hexdigest()}],
                }
            ),
            encoding="utf-8",
        )

        manifest_path = quality_dir / "manifest.csv"
        h1_sha = hashlib.sha256(b"h1").hexdigest()
        h2_sha = hashlib.sha256(b"h2").hexdigest()
        with open(manifest_path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["id", "sha256"])
            w.writerow(["h1", h1_sha])
            w.writerow(["h2", h2_sha])

        # Timestamps
        t0 = datetime(2026, 12, 17, 10, 0, 0, tzinfo=timezone.utc)
        iso = lambda dt: dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

        with open(train_dir / "train-log.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["tag", "ts_utc", "step", "epoch", "train_loss", "lr", "gpu_mem_mb"])
            w.writerow([tag, iso(t0 + timedelta(seconds=15)), 1, 1, "1.2", "0.01", "500.00"])

        # Predictions + loadgen + nginx logs
        access_lines = []
        pred_rows = []
        base_rows = []
        for idx, (item_id, ups) in enumerate([("h1", "127.0.0.1:8101"), ("h2", "127.0.0.1:8201")]):
            ts_send = t0 + timedelta(seconds=70 + idx)
            ts_recv = ts_send + timedelta(milliseconds=50)
            req_b = f"b{idx:031d}"
            req_t = f"a{idx:031d}"
            raw = {
                "boxes": [{"cls": "Person", "conf": 0.90 if idx == 0 else 0.80, "xyxy": [1, 1, 10, 10]}],
                "conf_threshold": 0.25,
                "imgsz": 640,
            }
            ans = {"P": 1, "NH": 0, "NM": 0, "NV": 0}
            base_rows.append(
                {
                    "tag": tag, "id": item_id, "model": "baseline", "request_id": req_b, "x_upstream": ups,
                    "t_send": iso(ts_send), "t_recv": iso(ts_recv), "status": 200, "raw": raw, "answer": ans, "error": None,
                }
            )
            pred_rows.append(
                {
                    "tag": tag, "id": item_id, "model": "trained", "request_id": req_t, "x_upstream": ups,
                    "t_send": iso(ts_send), "t_recv": iso(ts_recv), "status": 200, "raw": raw, "answer": ans, "error": None,
                }
            )
            access_lines.append(f"{req_b}|{ts_recv.timestamp():.3f}|{ups}|0.01|0.01|200|POST|/v1/detect|{tag}")
            access_lines.append(f"{req_t}|{ts_recv.timestamp():.3f}|{ups}|0.01|0.01|200|POST|/v1/detect|{tag}")

        (quality_dir / "baseline_predictions.jsonl").write_text("\n".join(json.dumps(r) for r in base_rows) + "\n")
        (quality_dir / "predictions.jsonl").write_text("\n".join(json.dumps(r) for r in pred_rows) + "\n")

        # Loadgen c1, c2, c3, failover
        lvl_t0 = t0 + timedelta(seconds=120)
        load_rows = []
        for cfg, ups_list in [("c1", ["127.0.0.1:8101"]), ("c2", ["127.0.0.1:8101"]), ("c3", ["127.0.0.1:8101", "127.0.0.1:8201"])]:
            for j in range(4):
                ups = ups_list[j % len(ups_list)]
                req_id = f"{cfg}{j:030d}"
                ts_s = lvl_t0 + timedelta(seconds=15 + j)
                ts_e = ts_s + timedelta(milliseconds=40)
                load_rows.append(
                    {
                        "tag": tag, "config": cfg, "n": 1, "run": 1, "user": 0, "item_id": "h1",
                        "level_start": iso(lvl_t0), "t_start": iso(ts_s), "t_first": iso(ts_e), "t_end": iso(ts_e),
                        "status": 200, "request_id": req_id, "x_upstream": ups, "error": None,
                    }
                )
                access_lines.append(f"{req_id}|{ts_e.timestamp():.3f}|{ups}|0.01|0.01|200|POST|/v1/detect|{tag}")

        fo_t0 = t0 + timedelta(seconds=200)
        fo_stop = fo_t0 + timedelta(seconds=30)
        for sec, status, ups, err in [(10, 200, "127.0.0.1:8201", None), (32, 200, "127.0.0.1:8201, 127.0.0.1:8101", None), (50, 200, "127.0.0.1:8101", None)]:
            req_id = f"fo{sec:030d}"
            ts_s = fo_t0 + timedelta(seconds=sec)
            ts_e = ts_s + timedelta(milliseconds=40)
            load_rows.append(
                {
                    "tag": tag, "config": "failover", "n": 1, "run": 1, "user": 0, "item_id": "h1",
                    "level_start": iso(fo_t0), "t_start": iso(ts_s), "t_first": iso(ts_e), "t_end": iso(ts_e),
                    "status": status, "request_id": req_id, "x_upstream": ups, "error": err,
                }
            )
            access_lines.append(f"{req_id}|{ts_e.timestamp():.3f}|{ups}|0.01|0.01|{status}|POST|/v1/detect|{tag}")

        (serving_dir / "loadgen_raw.jsonl").write_text("\n".join(json.dumps(r) for r in load_rows) + "\n")
        (serving_dir / "nginx_access.log").write_text("\n".join(access_lines) + "\n")
        (serving_dir / "failover_timeline.json").write_text(
            json.dumps(
                {
                    "tag": tag,
                    "t0_utc": iso(fo_t0),
                    "stop_utc": iso(fo_stop),
                    "restart_utc": None,
                    "stopped_upstreams": ["127.0.0.1:8201"],
                    "n_users": 1,
                }
            )
        )
        err_ts = (fo_stop + timedelta(seconds=1)).strftime("%Y/%m/%d %H:%M:%S")
        (serving_dir / "nginx_error.log").write_text(
            f"{err_ts} [error] 1#1: *1 connect() failed (111: Connection refused) while connecting to upstream, upstream: \"http://127.0.0.1:8201/v1/detect\"\n"
        )
        from summarize import build_summary

        summary = build_summary(
            serving_dir / "loadgen_raw.jsonl",
            timeline_path=serving_dir / "failover_timeline.json",
            tag=tag,
        )
        (serving_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

        # Build valid heartbeat hash chain
        hb_events = [
            (t0, "train", {"results/train/weights/best.pt": {"sha256": best_sha}, "results/train/weights/baseline.pt": {"sha256": base_sha}, "live/timelapse/frames/train_0001.jpg": {"sha256": hashlib.sha256(b"frame1").hexdigest()}}, [2000.0, 2000.0], True),
            (t0 + timedelta(seconds=20), "train", {"live/timelapse/frames/train_0002.jpg": {"sha256": hashlib.sha256(b"frame2").hexdigest()}}, [2000.0, 2000.0], False),
            (t0 + timedelta(seconds=65), "eval", {"live/timelapse/frames/eval_0001.jpg": {"sha256": hashlib.sha256(b"frame3").hexdigest()}}, [2000.0, 2000.0], False),
            (fo_t0 + timedelta(seconds=5), "failover", {}, [2000.0, 2000.0], False),
            (fo_stop + timedelta(seconds=5), "failover", {}, [2000.0, 20.0], False),
            (fo_stop + timedelta(seconds=100), "teardown", {}, [20.0, 20.0], False),
        ]
        prev_hash = "0" * 64
        hb_lines = []
        for seq, (ts, phase, files, mems, with_static) in enumerate(hb_events):
            rec = {
                "seq": seq,
                "ts_utc": iso(ts),
                "nonce": nonce,
                "tag": tag,
                "instance_id": "12345",
                "phase": phase,
                "reason": "interval",
                "gpus": [
                    {"index": 0, "uuid": "GPU-0", "mem_used_mb": mems[0]},
                    {"index": 1, "uuid": "GPU-1", "mem_used_mb": mems[1]},
                ],
                "files": files,
                "prev_hash": prev_hash,
            }
            if with_static:
                rec["static"] = {"recorder_sha256": selfcheck.OFFICIAL_RECORDER_SHA256}
            line = json.dumps(rec, ensure_ascii=False, separators=(",", ":"))
            prev_hash = hashlib.sha256(line.encode("utf-8")).hexdigest()
            hb_lines.append(line)
        (live_dir / "heartbeat.jsonl").write_text("\n".join(hb_lines) + "\n", encoding="utf-8")

        return {"results_dir": results_dir, "live_dir": live_dir, "frames_dir": frames_dir, "manifest_path": manifest_path}

    def test_missing_pass_and_fail_detection_without_mutation(self) -> None:
        # 1) Empty dir -> all report MISSING ("ยังไม่มีไฟล์") and nothing is created
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            res_missing = selfcheck.run_all_checks(results_dir=root / "results", live_dir=root / "live")
            self.assertEqual(len(res_missing), 10)
            for row in res_missing:
                self.assertEqual(row["status"], selfcheck.MISSING, msg=row)
            self.assertEqual(list(root.iterdir()), [])

        # 2) Valid fixture -> all 10 K checks PASS and file mtimes/hashes stay untouched
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = self._build_valid_fixture(root)
            before_files = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()}
            res_pass = selfcheck.run_all_checks(
                results_dir=paths["results_dir"],
                live_dir=paths["live_dir"],
                frames_dir=paths["frames_dir"],
                manifest_path=paths["manifest_path"],
            )
            for row in res_pass:
                self.assertEqual(row["status"], selfcheck.PASS, msg=row)
            after_files = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()}
            self.assertEqual(before_files, after_files)

            # 3) Corrupt files to ensure selfcheck catches each failure
            # K6 leakage
            split_p = paths["results_dir"] / "train" / "split.json"
            split_obj = json.loads(split_p.read_text())
            split_obj["train"].append({"id": "leak.jpg", "sha256": hashlib.sha256(b"h1").hexdigest()})
            split_p.write_text(json.dumps(split_obj))
            self.assertEqual(selfcheck.check_k6(split_p, paths["manifest_path"])["status"], selfcheck.FAIL)

            # K9 answer mismatch
            pred_p = paths["results_dir"] / "quality" / "predictions.jsonl"
            pred_lines = pred_p.read_text().splitlines()
            bad_pred = json.loads(pred_lines[0])
            bad_pred["answer"]["NH"] = 9
            pred_p.write_text(json.dumps(bad_pred) + "\n" + "\n".join(pred_lines[1:]) + "\n")
            self.assertEqual(selfcheck.check_k9(paths["results_dir"], paths["manifest_path"])["status"], selfcheck.FAIL)

            # K10 summary tampering (> 1% off)
            sum_p = paths["results_dir"] / "serving" / "summary.json"
            sum_obj = json.loads(sum_p.read_text())
            sum_obj["c1"]["capacity"] = 99
            sum_p.write_text(json.dumps(sum_obj))
            self.assertEqual(selfcheck.check_k10(paths["results_dir"] / "serving")["status"], selfcheck.FAIL)

            # K1 broken hash chain
            hb_p = paths["live_dir"] / "heartbeat.jsonl"
            hb_lines = hb_p.read_text().splitlines()
            bad_hb = json.loads(hb_lines[1])
            bad_hb["prev_hash"] = "f" * 64
            hb_p.write_text(hb_lines[0] + "\n" + json.dumps(bad_hb) + "\n" + "\n".join(hb_lines[2:]) + "\n")
            self.assertEqual(selfcheck.check_k1(hb_p)["status"], selfcheck.FAIL)

    def test_k7_duplicate_and_1to1_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = self._build_valid_fixture(root)
            pred_p = paths["results_dir"] / "quality" / "predictions.jsonl"
            rows = [json.loads(ln) for ln in pred_p.read_text(encoding="utf-8").splitlines() if ln.strip()]
            # Duplicate request_id within predictions.jsonl -> FAIL
            dup_rows = [rows[0], {**rows[1], "request_id": rows[0]["request_id"]}]
            pred_p.write_text("\n".join(json.dumps(r) for r in dup_rows) + "\n", encoding="utf-8")
            res_dup = selfcheck.check_k7(paths["results_dir"])
            self.assertEqual(res_dup["status"], selfcheck.FAIL, msg=res_dup)

            # Restore predictions.jsonl, duplicate line in nginx_access.log -> FAIL
            pred_p.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
            acc_p = paths["results_dir"] / "serving" / "nginx_access.log"
            acc_lines = acc_p.read_text(encoding="utf-8").splitlines()
            acc_p.write_text("\n".join(acc_lines + [acc_lines[0]]) + "\n", encoding="utf-8")
            res_acc_dup = selfcheck.check_k7(paths["results_dir"])
            self.assertEqual(res_acc_dup["status"], selfcheck.FAIL, msg=res_acc_dup)

    def test_k15_interval_and_log_consistency(self) -> None:
        def _jpeg_with_com(meta: dict[str, object]) -> bytes:
            payload = json.dumps(meta).encode("utf-8")
            seg_len = (len(payload) + 2).to_bytes(2, "big")
            return b"\xff\xd8\xff\xfe" + seg_len + payload + b"\xff\xd9"

        def _write_hb(hb_path: Path, events: list[tuple[datetime, str, dict[str, object], list[float], list[float]]]) -> None:
            iso = lambda dt: dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
            prev_hash = "0" * 64
            lines = []
            for seq, (ts, phase, files, mems, utils) in enumerate(events):
                rec = {
                    "seq": seq,
                    "ts_utc": iso(ts),
                    "nonce": "k7m2qx9d4tza",
                    "tag": "hw-74a-k7m2qx",
                    "instance_id": "12345",
                    "phase": phase,
                    "reason": "interval",
                    "gpus": [
                        {"index": 0, "uuid": "GPU-0", "mem_used_mb": mems[0], "util_pct": utils[0]},
                        {"index": 1, "uuid": "GPU-1", "mem_used_mb": mems[1], "util_pct": utils[1]},
                    ],
                    "files": files,
                    "prev_hash": prev_hash,
                    "static": {"recorder_sha256": selfcheck.OFFICIAL_RECORDER_SHA256},
                }
                line = json.dumps(rec, ensure_ascii=False, separators=(",", ":"))
                prev_hash = hashlib.sha256(line.encode("utf-8")).hexdigest()
                lines.append(line)
            hb_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

        t0 = datetime(2026, 12, 17, 10, 0, 0, tzinfo=timezone.utc)
        iso = lambda dt: dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

        # 1) Bad interval (40s between train_0001 and train_0002 -> outside 20s +/- 5s)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = self._build_valid_fixture(root)
            f1 = paths["frames_dir"] / "train_0001.jpg"
            f2 = paths["frames_dir"] / "train_0002.jpg"
            f3 = paths["frames_dir"] / "eval_0001.jpg"
            _write_hb(
                paths["live_dir"] / "heartbeat.jsonl",
                [
                    (t0, "train", {"f1": {"sha256": hashlib.sha256(f1.read_bytes()).hexdigest()}}, [2000.0, 2000.0], [80.0, 0.0]),
                    (t0 + timedelta(seconds=40), "train", {"f2": {"sha256": hashlib.sha256(f2.read_bytes()).hexdigest()}}, [2000.0, 2000.0], [85.0, 0.0]),
                    (t0 + timedelta(seconds=65), "eval", {"f3": {"sha256": hashlib.sha256(f3.read_bytes()).hexdigest()}}, [2000.0, 2000.0], [40.0, 40.0]),
                ],
            )
            res = selfcheck.check_k15(paths["live_dir"] / "heartbeat.jsonl", paths["frames_dir"], results_dir=paths["results_dir"])
            self.assertEqual(res["status"], selfcheck.FAIL, msg=res)

        # 2) Valid 20s interval with JPEG COM metadata matching logs -> PASS; mismatched train_loss -> FAIL
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = self._build_valid_fixture(root)
            f1 = paths["frames_dir"] / "train_0001.jpg"
            f2 = paths["frames_dir"] / "train_0002.jpg"
            f3 = paths["frames_dir"] / "eval_0001.jpg"
            f1.write_bytes(_jpeg_with_com({"ts_utc": iso(t0), "phase": "train", "train_loss": 1.2, "gpu0_util": 80.0}))
            f2.write_bytes(_jpeg_with_com({"ts_utc": iso(t0 + timedelta(seconds=20)), "phase": "train", "train_loss": 1.2, "gpu0_util": 82.0}))
            _write_hb(
                paths["live_dir"] / "heartbeat.jsonl",
                [
                    (t0, "train", {"f1": {"sha256": hashlib.sha256(f1.read_bytes()).hexdigest()}}, [2000.0, 2000.0], [80.0, 0.0]),
                    (t0 + timedelta(seconds=20), "train", {"f2": {"sha256": hashlib.sha256(f2.read_bytes()).hexdigest()}}, [2000.0, 2000.0], [82.0, 0.0]),
                    (t0 + timedelta(seconds=65), "eval", {"f3": {"sha256": hashlib.sha256(f3.read_bytes()).hexdigest()}}, [2000.0, 2000.0], [40.0, 40.0]),
                ],
            )
            res_ok = selfcheck.check_k15(paths["live_dir"] / "heartbeat.jsonl", paths["frames_dir"], results_dir=paths["results_dir"])
            self.assertEqual(res_ok["status"], selfcheck.PASS, msg=res_ok)

            # Corrupt displayed train_loss in frame metadata -> FAIL
            f2.write_bytes(_jpeg_with_com({"ts_utc": iso(t0 + timedelta(seconds=20)), "phase": "train", "train_loss": 9.9, "gpu0_util": 82.0}))
            _write_hb(
                paths["live_dir"] / "heartbeat.jsonl",
                [
                    (t0, "train", {"f1": {"sha256": hashlib.sha256(f1.read_bytes()).hexdigest()}}, [2000.0, 2000.0], [80.0, 0.0]),
                    (t0 + timedelta(seconds=20), "train", {"f2": {"sha256": hashlib.sha256(f2.read_bytes()).hexdigest()}}, [2000.0, 2000.0], [82.0, 0.0]),
                    (t0 + timedelta(seconds=65), "eval", {"f3": {"sha256": hashlib.sha256(f3.read_bytes()).hexdigest()}}, [2000.0, 2000.0], [40.0, 40.0]),
                ],
            )
            res_bad = selfcheck.check_k15(paths["live_dir"] / "heartbeat.jsonl", paths["frames_dir"], results_dir=paths["results_dir"])
            self.assertEqual(res_bad["status"], selfcheck.FAIL, msg=res_bad)

    def test_k11_stop_window_and_early_restart_detection(self) -> None:
        iso = lambda dt: dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

        # 1) stop_utc outside 30s +/- 2s -> FAIL
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = self._build_valid_fixture(root)
            serving_dir = paths["results_dir"] / "serving"
            tl_p = serving_dir / "failover_timeline.json"
            tl = json.loads(tl_p.read_text(encoding="utf-8"))
            t0_fo = selfcheck.parse_utc_iso(tl["t0_utc"])
            bad_stop = t0_fo + timedelta(seconds=25)
            tl["stop_utc"] = iso(bad_stop)
            tl_p.write_text(json.dumps(tl), encoding="utf-8")
            res = selfcheck.check_k11(serving_dir, paths["live_dir"] / "heartbeat.jsonl")
            self.assertEqual(res["status"], selfcheck.FAIL, msg=res)

        # 2) restart_utc before 90s -> FAIL
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = self._build_valid_fixture(root)
            serving_dir = paths["results_dir"] / "serving"
            tl_p = serving_dir / "failover_timeline.json"
            tl = json.loads(tl_p.read_text(encoding="utf-8"))
            t0_fo = selfcheck.parse_utc_iso(tl["t0_utc"])
            tl["restart_utc"] = iso(t0_fo + timedelta(seconds=75))
            tl_p.write_text(json.dumps(tl), encoding="utf-8")
            res = selfcheck.check_k11(serving_dir, paths["live_dir"] / "heartbeat.jsonl")
            self.assertEqual(res["status"], selfcheck.FAIL, msg=res)

        # 3) GPU 1 memory rises back in heartbeat.jsonl before 90s -> FAIL
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = self._build_valid_fixture(root)
            serving_dir = paths["results_dir"] / "serving"
            tl = json.loads((serving_dir / "failover_timeline.json").read_text(encoding="utf-8"))
            t0_fo = selfcheck.parse_utc_iso(tl["t0_utc"])
            hb_p = paths["live_dir"] / "heartbeat.jsonl"
            hb_rows = [json.loads(ln) for ln in hb_p.read_text(encoding="utf-8").splitlines() if ln.strip()]
            reopen_rec = dict(hb_rows[-2])
            reopen_rec["ts_utc"] = iso(t0_fo + timedelta(seconds=60))
            reopen_rec["gpus"] = [
                {"index": 0, "uuid": "GPU-0", "mem_used_mb": 2000.0},
                {"index": 1, "uuid": "GPU-1", "mem_used_mb": 2000.0},
            ]
            new_rows = hb_rows[:-1] + [reopen_rec, hb_rows[-1]]
            prev_hash = "0" * 64
            rebuilt = []
            for seq, rec in enumerate(new_rows):
                rec["seq"] = seq
                rec["prev_hash"] = prev_hash
                line = json.dumps(rec, ensure_ascii=False, separators=(",", ":"))
                prev_hash = hashlib.sha256(line.encode("utf-8")).hexdigest()
                rebuilt.append(line)
            hb_p.write_text("\n".join(rebuilt) + "\n", encoding="utf-8")
            res = selfcheck.check_k11(serving_dir, hb_p)
            self.assertEqual(res["status"], selfcheck.FAIL, msg=res)

        # 4) GPU 1 serves 200 OK in loadgen_raw.jsonl / nginx_access.log before 90s -> FAIL
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = self._build_valid_fixture(root)
            serving_dir = paths["results_dir"] / "serving"
            tl = json.loads((serving_dir / "failover_timeline.json").read_text(encoding="utf-8"))
            t0_fo = selfcheck.parse_utc_iso(tl["t0_utc"])
            raw_p = serving_dir / "loadgen_raw.jsonl"
            raw_rows = [json.loads(ln) for ln in raw_p.read_text(encoding="utf-8").splitlines() if ln.strip()]
            bad_ts = t0_fo + timedelta(seconds=60)
            raw_rows.append(
                {
                    "tag": tl["tag"],
                    "config": "failover",
                    "n": 1,
                    "run": 1,
                    "user": 0,
                    "item_id": "h1",
                    "level_start": tl["t0_utc"],
                    "t_start": iso(bad_ts),
                    "t_first": iso(bad_ts + timedelta(milliseconds=20)),
                    "t_end": iso(bad_ts + timedelta(milliseconds=20)),
                    "status": 200,
                    "request_id": "fo" + "9" * 30,
                    "x_upstream": "127.0.0.1:8201",
                    "error": None,
                }
            )
            raw_p.write_text("\n".join(json.dumps(r) for r in raw_rows) + "\n", encoding="utf-8")
            res = selfcheck.check_k11(serving_dir, paths["live_dir"] / "heartbeat.jsonl")
            self.assertEqual(res["status"], selfcheck.FAIL, msg=res)


if __name__ == "__main__":
    unittest.main()
