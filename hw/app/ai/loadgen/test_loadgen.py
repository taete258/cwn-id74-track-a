"""Unit and integration tests for ai/loadgen (loadgen, failover, summarize)."""

from __future__ import annotations

import asyncio
import csv
import hashlib
import json
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

LOADGEN_DIR = Path(__file__).resolve().parent
if str(LOADGEN_DIR) not in sys.path:
    sys.path.insert(0, str(LOADGEN_DIR))

import failover  # noqa: E402
import loadgen  # noqa: E402
import summarize  # noqa: E402


class _FakeServingCluster:
    """In-process NGINX + 2-GPU fake server simulator supporting GPU 1 shutdown during failover."""

    def __init__(
        self,
        *,
        tag: str,
        api_key: str,
        access_log: Path,
        error_log: Path,
        delay_s: float = 0.01,
    ) -> None:
        self.tag = tag
        self.api_key = api_key
        self.access_log = access_log
        self.error_log = error_log
        self.delay_s = delay_s
        self.gpu0_ports = ["127.0.0.1:8101", "127.0.0.1:8102"]
        self.gpu1_ports = ["127.0.0.1:8201", "127.0.0.1:8202"]
        self.gpu1_alive = True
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

    def kill_gpu1(self) -> None:
        self.gpu1_alive = False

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
                if clen > 0:
                    await reader.readexactly(clen)

                if hdrs.get("authorization") != f"Bearer {self.api_key}":
                    writer.write(b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                    await writer.drain()
                    break

                self._counter += 1
                req_id = hashlib.md5(f"load-{self._counter}".encode()).hexdigest()

                all_ups = self.gpu0_ports + self.gpu1_ports
                picked = all_ups[self._rr % len(all_ups)]
                self._rr += 1

                if picked in self.gpu1_ports and not self.gpu1_alive:
                    err_ts = datetime.now(timezone.utc).strftime("%Y/%m/%d %H:%M:%S")
                    with open(self.error_log, "a", encoding="utf-8") as ef:
                        ef.write(
                            f'{err_ts} [error] 1#1: *{self._counter} connect() failed (111: Connection refused) '
                            f'while connecting to upstream, upstream: "http://{picked}/v1/detect"\n'
                        )
                    fallback = self.gpu0_ports[self._rr % len(self.gpu0_ports)]
                    upstream_hdr = f"{picked}, {fallback}"
                else:
                    upstream_hdr = picked

                if self.delay_s > 0:
                    await asyncio.sleep(self.delay_s)

                payload = json.dumps(
                    {"raw": {"boxes": [], "conf_threshold": 0.25, "imgsz": 640}, "answer": {"P": 0, "NH": 0, "NM": 0, "NV": 0}}
                ).encode()
                msec = f"{time.time():.3f}"
                with open(self.access_log, "a", encoding="utf-8") as af:
                    af.write(f"{req_id}|{msec}|{upstream_hdr}|0.010|0.011|200|{method}|{uri}|{self.tag}\n")

                resp_head = (
                    f"HTTP/1.1 200 OK\r\n"
                    f"Content-Type: application/json\r\n"
                    f"Content-Length: {len(payload)}\r\n"
                    f"X-Request-Id: {req_id}\r\n"
                    f"X-Upstream: {upstream_hdr}\r\n"
                    f"Connection: keep-alive\r\n\r\n"
                ).encode("latin1")
                writer.write(resp_head + payload)
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()


class TestSummarizeFormulas(unittest.TestCase):
    def test_nearest_rank_matches_hw_readme_example(self) -> None:
        xs = [float(i) for i in range(1, 21)]
        # HW-README example: 20 items -> p95 is 19th item (19.0), p5 is 1st item (1.0)
        self.assertEqual(summarize.nearest_rank(xs, 0.95), 19.0)
        self.assertEqual(summarize.nearest_rank(xs, 0.05), 1.0)
        self.assertIsNone(summarize.nearest_rank([], 0.95))

    def test_first_run_and_measured_window_and_failover_bucketing(self) -> None:
        t0 = datetime(2026, 12, 17, 12, 0, 0, tzinfo=timezone.utc)
        iso = lambda dt: dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw_path = root / "loadgen_raw.jsonl"
            tl_path = root / "failover_timeline.json"

            rows = []
            # Warm-up error at +5s (must NOT be counted)
            rows.append(
                {
                    "tag": "hw-74a-6q9pct", "config": "c1", "n": 1, "run": 1, "user": 0, "item_id": "a",
                    "level_start": iso(t0), "t_start": iso(t0 + timedelta(seconds=5)),
                    "t_first": None, "t_end": None, "status": 500, "request_id": "r0", "x_upstream": "127.0.0.1:8101", "error": "http_500",
                }
            )
            # 20 measured requests starting inside [10s, 70s) (last one finishes at 72s -> STILL counted!)
            for i in range(1, 21):
                ts_s = t0 + timedelta(seconds=10 + i * 2.9)
                ts_e = ts_s + timedelta(milliseconds=i * 10)
                rows.append(
                    {
                        "tag": "hw-74a-6q9pct", "config": "c1", "n": 1, "run": 1, "user": 0, "item_id": "a",
                        "level_start": iso(t0), "t_start": iso(ts_s), "t_first": iso(ts_e), "t_end": iso(ts_e),
                        "status": 200, "request_id": f"r{i}", "x_upstream": "127.0.0.1:8101", "error": None,
                    }
                )
            # Second run (run=2) that fails SLO -> summarize MUST use run=1!
            rows.append(
                {
                    "tag": "hw-74a-6q9pct", "config": "c1", "n": 1, "run": 2, "user": 0, "item_id": "a",
                    "level_start": iso(t0 + timedelta(seconds=100)),
                    "t_start": iso(t0 + timedelta(seconds=115)), "t_first": None, "t_end": None,
                    "status": 500, "request_id": "r_bad", "x_upstream": "127.0.0.1:8101", "error": "http_500",
                }
            )

            # Failover edge case: started at +29.5s, ended at +30.5s (after stop at +30.0s) -> belongs to [30, 40)
            fo_t0 = t0 + timedelta(seconds=200)
            fo_stop = fo_t0 + timedelta(seconds=30)
            rows.extend(
                [
                    {
                        "tag": "hw-74a-6q9pct", "config": "failover", "n": 4, "run": 1, "user": 0, "item_id": "a",
                        "level_start": iso(fo_t0), "t_start": iso(fo_t0 + timedelta(seconds=29, milliseconds=500)),
                        "t_first": None, "t_end": iso(fo_t0 + timedelta(seconds=30, milliseconds=500)),
                        "status": 500, "request_id": "f1", "x_upstream": "127.0.0.1:8201", "error": "http_500",
                    },
                    {
                        "tag": "hw-74a-6q9pct", "config": "failover", "n": 4, "run": 1, "user": 0, "item_id": "a",
                        "level_start": iso(fo_t0), "t_start": iso(fo_t0 + timedelta(seconds=45)),
                        "t_first": iso(fo_t0 + timedelta(seconds=45, milliseconds=20)),
                        "t_end": iso(fo_t0 + timedelta(seconds=45, milliseconds=20)),
                        "status": 200, "request_id": "f2", "x_upstream": "127.0.0.1:8101", "error": None,
                    },
                ]
            )
            raw_path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
            tl_path.write_text(
                json.dumps(
                    {
                        "tag": "hw-74a-6q9pct",
                        "t0_utc": iso(fo_t0),
                        "stop_utc": iso(fo_stop),
                        "restart_utc": None,
                        "stopped_upstreams": ["127.0.0.1:8201"],
                        "n_users": 4,
                    }
                ),
                encoding="utf-8",
            )

            summary = summarize.build_summary(raw_path, timeline_path=tl_path)
            self.assertEqual(summary["c1"]["capacity"], 1)
            lvl = summary["c1"]["levels"][0]
            self.assertEqual(lvl["run"], 1)
            self.assertEqual(lvl["requests"], 20)
            self.assertEqual(lvl["errors"], 0)
            self.assertEqual(lvl["p95_ms"], 190.0)
            self.assertAlmostEqual(lvl["throughput_rps"], 20.0 / 60.0, places=4)
            self.assertTrue(lvl["pass"])

            fo = summary["failover"]
            self.assertEqual(fo["errors_0_30"], 0)
            self.assertEqual(fo["errors_30_40"], 1)
            self.assertEqual(fo["errors_40_90"], 0)
            self.assertTrue(fo["pass"])


class TestLoadgenAndFailoverEndToEnd(unittest.TestCase):
    def _create_manifest(self, root: Path) -> Path:
        hidden_dir = root / "hidden_eval"
        hidden_dir.mkdir()
        rows = []
        for i in range(4):
            item_id = f"img{i}"
            p = hidden_dir / f"{item_id}.jpg"
            data = b"\xff\xd8\xff\xe0" + f"fake-{i}".encode()
            p.write_bytes(data)
            rows.append((item_id, hashlib.sha256(data).hexdigest()))
        manifest = hidden_dir / "manifest.csv"
        with open(manifest, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["id", "sha256"])
            w.writerows(rows)
        return manifest

    def test_loadgen_ladder_stop_rule_and_headers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tag = "hw-74a-6q9pct"
            nonce = "k7m2qx9d4tza"
            api_key = "fake-loadgen-key"
            manifest = self._create_manifest(root)
            access_log = root / "nginx_access.log"
            error_log = root / "nginx_error.log"

            # Delay 40ms with strict SLO 15ms -> levels 1 and 2 both fail SLO -> stops after 2 consecutive fails!
            cluster = _FakeServingCluster(tag=tag, api_key=api_key, access_log=access_log, error_log=error_log, delay_s=0.04)
            cluster.start()
            try:
                raw_out = root / "loadgen_raw.jsonl"
                summary_out = root / "summary.json"
                rc = loadgen.main(
                    [
                        "--config", "c3",
                        "--levels", "1,2",
                        "--manifest", str(manifest),
                        "--output", str(raw_out),
                        "--summary", str(summary_out),
                        "--url", f"http://127.0.0.1:{cluster.port}",
                        "--api-key", api_key,
                        "--nonce", nonce,
                        "--tag", tag,
                        "--warmup", "0.2",
                        "--duration", "0.6",
                        "--slo-p95-ms", "500.0",
                    ]
                )
                self.assertEqual(rc, 0)
                summary = json.loads(summary_out.read_text(encoding="utf-8"))
                self.assertEqual(summary["c3"]["capacity"], 2)
                self.assertTrue(all(lvl["pass"] for lvl in summary["c3"]["levels"]))

                # Also test 2 consecutive SLO failures stopping rule
                rc2 = loadgen.main(
                    [
                        "--config", "c1",
                        "--levels", "1,2,4,8",
                        "--manifest", str(manifest),
                        "--output", str(raw_out),
                        "--summary", str(summary_out),
                        "--url", f"http://127.0.0.1:{cluster.port}",
                        "--api-key", api_key,
                        "--nonce", nonce,
                        "--tag", tag,
                        "--warmup", "0.2",
                        "--duration", "0.6",
                        "--slo-p95-ms", "15.0",
                    ]
                )
                self.assertEqual(rc2, 0)
                summary2 = json.loads(summary_out.read_text(encoding="utf-8"))
                self.assertEqual([lvl["n"] for lvl in summary2["c1"]["levels"]], [1, 2])
                self.assertEqual(summary2["c1"]["capacity"], 0)

                raw_lines = summarize.load_loadgen_raw(raw_out)
                self.assertTrue(len(raw_lines) > 0)
                for rec in raw_lines:
                    self.assertEqual(rec["tag"], tag)
                    self.assertIsNotNone(rec["request_id"])
                    self.assertIsNotNone(rec["x_upstream"])
                    self.assertLessEqual(rec["t_start"], rec["t_first"])
                    self.assertLessEqual(rec["t_first"], rec["t_end"])
            finally:
                cluster.stop()

    def test_failover_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tag = "hw-74a-6q9pct"
            nonce = "k7m2qx9d4tza"
            api_key = "fake-failover-key"
            manifest = self._create_manifest(root)
            access_log = root / "nginx_access.log"
            error_log = root / "nginx_error.log"
            raw_out = root / "loadgen_raw.jsonl"
            timeline_out = root / "failover_timeline.json"
            summary_out = root / "summary.json"
            summary_out.write_text(json.dumps({"c3": {"capacity": 8, "levels": []}}), encoding="utf-8")

            cluster = _FakeServingCluster(tag=tag, api_key=api_key, access_log=access_log, error_log=error_log, delay_s=0.01)
            cluster.start()
            try:
                # Helper flag file so shell stop-cmd triggers in-process GPU1 stop via background watcher
                stop_flag = root / "stop_gpu1.flag"

                def _watch_flag() -> None:
                    deadline = time.monotonic() + 10.0
                    while time.monotonic() < deadline:
                        if stop_flag.exists():
                            cluster.kill_gpu1()
                            return
                        time.sleep(0.02)

                watcher = threading.Thread(target=_watch_flag, daemon=True)
                watcher.start()

                rc = failover.main(
                    [
                        "--summary", str(summary_out),
                        "--manifest", str(manifest),
                        "--output", str(raw_out),
                        "--timeline", str(timeline_out),
                        "--url", f"http://127.0.0.1:{cluster.port}",
                        "--api-key", api_key,
                        "--nonce", nonce,
                        "--tag", tag,
                        "--duration", "1.6",
                        "--stop-at", "0.6",
                        "--stop-cmd", f"touch {stop_flag}",
                    ]
                )
                self.assertEqual(rc, 0)
                tl = json.loads(timeline_out.read_text(encoding="utf-8"))
                self.assertEqual(tl["n_users"], 4)  # floor(8 * 0.5)
                self.assertEqual(tl["tag"], tag)
                self.assertIsNone(tl["restart_utc"])
                self.assertTrue(error_log.is_file())
                self.assertIn("Connection refused", error_log.read_text(encoding="utf-8"))

                summary = json.loads(summary_out.read_text(encoding="utf-8"))
                self.assertEqual(summary["failover"]["errors_40_90"], 0)
                self.assertTrue(summary["failover"]["pass"])
            finally:
                cluster.stop()

    def test_total_request_timeout_on_trickling_response(self) -> None:
        """Per-request timeout must cap total request wall time even when chunks trickle slowly."""

        async def _trickle_handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            try:
                head = await reader.readuntil(b"\r\n\r\n")
                lines = head.decode("latin1").split("\r\n")
                clen = 0
                for ln in lines[1:]:
                    if ln.lower().startswith("content-length:"):
                        clen = int(ln.split(":", 1)[1].strip())
                if clen > 0:
                    await reader.readexactly(clen)

                body = b'{"raw":{"boxes":[],"conf_threshold":0.25,"imgsz":640},"answer":{"P":0,"NH":0,"NM":0,"NV":0}}'
                writer.write(
                    (
                        f"HTTP/1.1 200 OK\r\n"
                        f"Content-Type: application/json\r\n"
                        f"Content-Length: {len(body)}\r\n"
                        f"X-Request-Id: trickle0000000000000000000000001\r\n"
                        f"X-Upstream: 127.0.0.1:8101\r\n"
                        f"Connection: close\r\n\r\n"
                    ).encode("latin1")
                )
                await writer.drain()
                # Send chunks every 0.08s (> 0.15s total across 4 chunks, though each gap < 0.15s).
                chunk_size = len(body) // 4 + 1
                for i in range(0, len(body), chunk_size):
                    await asyncio.sleep(0.08)
                    writer.write(body[i : i + chunk_size])
                    await writer.drain()
            except (asyncio.IncompleteReadError, ConnectionError):
                pass
            finally:
                writer.close()

        async def _run() -> list[dict[str, object]]:
            srv = await asyncio.start_server(_trickle_handler, "127.0.0.1", 0)
            port = srv.sockets[0].getsockname()[1]
            with tempfile.TemporaryDirectory() as tmp:
                raw_out = Path(tmp) / "raw.jsonl"
                writer = loadgen.AsyncSafeLogWriter(raw_out, overwrite=True)
                try:
                    items = [("img0", "img0.jpg", b"\xff\xd8\xff\xe0abc", "image/jpeg")]
                    return await loadgen.run_level(
                        config="c1",
                        n=1,
                        run=1,
                        items=items,
                        url=f"http://127.0.0.1:{port}",
                        api_key="k",
                        tag="hw-74a-6q9pct",
                        writer=writer,
                        warmup_s=0.0,
                        measure_s=0.25,
                        timeout_s=0.15,
                    )
                finally:
                    writer.close()
                    srv.close()
                    await srv.wait_closed()

        recs = asyncio.run(_run())
        self.assertTrue(len(recs) >= 1)
        self.assertEqual(recs[0]["error"], "timeout")
        self.assertIsNone(recs[0]["t_end"])

    def test_zero_think_time_on_fast_errors(self) -> None:
        """Closed-loop users must issue the next request immediately (think time = 0) even after fast errors."""

        async def _fast_500_handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            try:
                while True:
                    head = await reader.readuntil(b"\r\n\r\n")
                    lines = head.decode("latin1").split("\r\n")
                    clen = 0
                    for ln in lines[1:]:
                        if ln.lower().startswith("content-length:"):
                            clen = int(ln.split(":", 1)[1].strip())
                    if clen > 0:
                        await reader.readexactly(clen)
                    writer.write(
                        b"HTTP/1.1 500 Internal Server Error\r\n"
                        b"Content-Length: 0\r\n"
                        b"X-Request-Id: fast5000000000000000000000000001\r\n"
                        b"X-Upstream: 127.0.0.1:8101\r\n"
                        b"Connection: keep-alive\r\n\r\n"
                    )
                    await writer.drain()
            except (asyncio.IncompleteReadError, ConnectionError):
                pass
            finally:
                writer.close()

        async def _run() -> list[dict[str, object]]:
            srv = await asyncio.start_server(_fast_500_handler, "127.0.0.1", 0)
            port = srv.sockets[0].getsockname()[1]
            with tempfile.TemporaryDirectory() as tmp:
                raw_out = Path(tmp) / "raw.jsonl"
                writer = loadgen.AsyncSafeLogWriter(raw_out, overwrite=True)
                try:
                    items = [("img0", "img0.jpg", b"\xff\xd8\xff\xe0abc", "image/jpeg")]
                    return await loadgen.run_level(
                        config="c1",
                        n=1,
                        run=1,
                        items=items,
                        url=f"http://127.0.0.1:{port}",
                        api_key="k",
                        tag="hw-74a-6q9pct",
                        writer=writer,
                        warmup_s=0.0,
                        measure_s=0.2,
                        timeout_s=5.0,
                    )
                finally:
                    writer.close()
                    srv.close()
                    await srv.wait_closed()

        recs = asyncio.run(_run())
        self.assertGreaterEqual(len(recs), 15)
        gaps_ms = [
            (summarize.utc_to_epoch(str(recs[i]["t_start"])) - summarize.utc_to_epoch(str(recs[i - 1]["t_end"]))) * 1000.0
            for i in range(1, len(recs))
        ]
        self.assertLess(min(gaps_ms), 15.0)
        self.assertLess(sum(gaps_ms) / len(gaps_ms), 15.0)


if __name__ == "__main__":
    unittest.main()
