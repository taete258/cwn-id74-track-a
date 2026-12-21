#!/usr/bin/env python3
"""Closed-loop async load generator for SiteGate Track A Serving benchmarks."""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import json
import os
import queue
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

LOADGEN_DIR = Path(__file__).resolve().parent
if str(LOADGEN_DIR) not in sys.path:
    sys.path.insert(0, str(LOADGEN_DIR))

from summarize import (  # noqa: E402
    DEFAULT_MEASURE_S,
    DEFAULT_SLO_ERROR_PCT,
    DEFAULT_SLO_P95_MS,
    DEFAULT_TAG,
    DEFAULT_WARMUP_S,
    TRACK_A_LADDER,
    build_summary,
    summarize_level,
)


def resolve_tag(tag: str | None = None) -> str:
    """Resolve student/machine tag from CLI arg, STUDENT_TAG env, or default."""
    if tag and tag.strip():
        return tag.strip()
    return os.environ.get("STUDENT_TAG", "").strip() or DEFAULT_TAG


def resolve_nonce(nonce: str | None = None) -> str:
    """Resolve NONCE from CLI arg or NONCE env var."""
    raw = nonce if nonce is not None else os.environ.get("NONCE")
    if not raw or not raw.strip():
        raise ValueError("NONCE is required (--nonce or NONCE env var)")
    return raw.strip()


def resolve_api_key(api_key: str | None = None, key_file: Path | None = None) -> str:
    """Resolve Bearer API key from CLI arg, env var, or ai_key.env without hardcoding secrets."""
    if api_key and api_key.strip():
        return api_key.strip()
    for env_name in ("AI_API_KEY", "API_KEY"):
        val = os.environ.get(env_name, "").strip()
        if val:
            return val
    candidate = (key_file or (Path.home() / "hw" / "ai_key.env")).expanduser()
    if candidate.is_file():
        for line in candidate.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if stripped.startswith("export "):
                stripped = stripped[7:].strip()
            if stripped.startswith("API_KEY="):
                val = stripped.split("=", 1)[1].strip().strip('"').strip("'")
                if val:
                    return val
    raise ValueError("API key is required (--api-key, AI_API_KEY/API_KEY env, or ~/hw/ai_key.env)")


def epoch_to_iso(epoch_s: float) -> str:
    """Format Unix epoch seconds as UTC ISO-8601 milliseconds (YYYY-MM-DDTHH:MM:SS.mmmZ)."""
    return datetime.fromtimestamp(epoch_s, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def compute_order(ids: list[str], nonce: str) -> list[str]:
    """Deterministic item ORDER derived from NONCE."""
    clean = nonce.strip()
    return sorted(ids, key=lambda item_id: hashlib.sha256(f"{clean}:{item_id}".encode("utf-8")).hexdigest())


def resolve_item_path(images_dir: Path, item_id: str) -> Path:
    """Find image file for item_id in images_dir."""
    direct = images_dir / item_id
    if direct.is_file():
        return direct
    for ext in (".jpg", ".jpeg", ".png", ".JPG", ".JPEG", ".PNG", ".webp", ".bmp"):
        cand = images_dir / f"{item_id}{ext}"
        if cand.is_file():
            return cand
    raise FileNotFoundError(f"Image for id '{item_id}' not found under {images_dir}")


def load_ordered_images(manifest_path: Path, images_dir: Path | None, nonce: str) -> list[tuple[str, str, bytes, str]]:
    """Pre-load hidden_eval images into memory in ORDER so disk I/O never distorts request timing."""
    if not manifest_path.is_file():
        raise FileNotFoundError(f"manifest.csv not found: {manifest_path}")
    ids: list[str] = []
    with open(manifest_path, "r", newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames or "id" not in reader.fieldnames:
            raise ValueError(f"manifest.csv missing 'id' column: {manifest_path}")
        for row in reader:
            item_id = (row.get("id") or "").strip()
            if item_id:
                ids.append(item_id)
    if not ids:
        raise ValueError(f"manifest.csv has no items: {manifest_path}")

    img_root = (images_dir or manifest_path.parent).expanduser().resolve()
    ordered_ids = compute_order(ids, nonce)
    items: list[tuple[str, str, bytes, str]] = []
    for item_id in ordered_ids:
        path = resolve_item_path(img_root, item_id)
        mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
        items.append((item_id, path.name, path.read_bytes(), mime))
    return items


class AsyncSafeLogWriter:
    """Non-blocking JSONL writer backed by a daemon thread so disk I/O never skews asyncio timing."""

    def __init__(self, path: Path, *, overwrite: bool = False) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._queue: queue.SimpleQueue[str | None] = queue.SimpleQueue()
        self._mode = "w" if overwrite else "a"
        self._error: BaseException | None = None
        self._thread = threading.Thread(target=self._run, name="loadgen-log-writer", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        try:
            with open(self.path, self._mode, encoding="utf-8") as fh:
                while True:
                    item = self._queue.get()
                    if item is None:
                        fh.flush()
                        break
                    batch = [item]
                    while len(batch) < 256:
                        try:
                            nxt = self._queue.get_nowait()
                        except queue.Empty:
                            break
                        if nxt is None:
                            fh.write("".join(batch))
                            fh.flush()
                            return
                        batch.append(nxt)
                    fh.write("".join(batch))
                    fh.flush()
        except BaseException as exc:  # pragma: no cover - defensive
            self._error = exc

    def write_record(self, record: dict[str, Any]) -> None:
        if self._error is not None:
            raise RuntimeError(f"Log writer failed: {self._error}") from self._error
        self._queue.put(json.dumps(record, ensure_ascii=False) + "\n")

    def close(self) -> None:
        self._queue.put(None)
        self._thread.join(timeout=30.0)
        if self._error is not None:
            raise RuntimeError(f"Log writer failed: {self._error}") from self._error


def next_run_number(raw_path: Path, config: str, n: int) -> int:
    """Return 1 + max existing run for (config, n) in raw_path, or 1 if none exists."""
    if not raw_path.is_file():
        return 1
    max_run = 0
    with open(raw_path, "r", encoding="utf-8") as fh:
        for line in fh:
            text = line.strip()
            if not text:
                continue
            try:
                rec = json.loads(text)
            except ValueError:
                continue
            if rec.get("config") == config and int(rec.get("n", -1)) == n:
                max_run = max(max_run, int(rec.get("run", 1)))
    return max_run + 1


async def run_level(
    *,
    config: str,
    n: int,
    run: int,
    items: list[tuple[str, str, bytes, str]],
    url: str,
    api_key: str,
    tag: str,
    writer: AsyncSafeLogWriter,
    warmup_s: float = DEFAULT_WARMUP_S,
    measure_s: float = DEFAULT_MEASURE_S,
    timeout_s: float = 60.0,
    on_start: Any = None,
) -> list[dict[str, Any]]:
    """Run one closed-loop concurrency level of warmup_s + measure_s seconds."""
    if n < 1:
        raise ValueError("Concurrency n must be >= 1")
    detect_url = url.rstrip("/") + "/v1/detect"
    headers = {"Authorization": f"Bearer {api_key}"}

    # Calibrate monotonic clock against wall-clock UTC once per level so timestamps never jump backwards.
    epoch_offset = time.time() - time.monotonic()
    t0_mono = time.monotonic()
    t_stop_mono = t0_mono + warmup_s + measure_s
    level_start_iso = epoch_to_iso(epoch_offset + t0_mono)

    if on_start is not None:
        on_start(t0_mono, epoch_offset, level_start_iso)

    limits = httpx.Limits(
        max_connections=max(64, n + 32),
        max_keepalive_connections=max(64, n + 32),
    )
    records: list[dict[str, Any]] = []
    num_items = len(items)

    async with httpx.AsyncClient(timeout=httpx.Timeout(timeout_s), limits=limits) as client:

        async def virtual_user(user_idx: int) -> None:
            j = 0
            while True:
                now_mono = time.monotonic()
                if now_mono >= t_stop_mono:
                    break
                item_id, filename, img_bytes, mime = items[(user_idx + j) % num_items]
                j += 1

                mono_start = time.monotonic()
                t_start_iso = epoch_to_iso(epoch_offset + mono_start)
                mono_first: float | None = None
                mono_end: float | None = None
                status = 0
                request_id: str | None = None
                x_upstream: str | None = None
                error: str | None = None

                try:
                    async with asyncio.timeout(timeout_s):
                        async with client.stream(
                            "POST",
                            detect_url,
                            headers=headers,
                            files={"file": (filename, img_bytes, mime)},
                        ) as resp:
                            status = int(resp.status_code)
                            request_id = resp.headers.get("X-Request-Id") or None
                            x_upstream = resp.headers.get("X-Upstream") or None
                            async for chunk in resp.aiter_bytes():
                                if chunk and mono_first is None:
                                    mono_first = time.monotonic()
                            mono_end = time.monotonic()
                            if mono_first is None:
                                mono_first = mono_end
                            if status != 200:
                                error = f"http_{status}"
                except (TimeoutError, httpx.TimeoutException):
                    error = "timeout"
                except httpx.HTTPError as exc:
                    error = f"{type(exc).__name__}: {exc}"

                rec = {
                    "tag": tag,
                    "config": config,
                    "n": n,
                    "run": run,
                    "user": user_idx,
                    "item_id": item_id,
                    "level_start": level_start_iso,
                    "t_start": t_start_iso,
                    "t_first": epoch_to_iso(epoch_offset + mono_first) if mono_first is not None else None,
                    "t_end": epoch_to_iso(epoch_offset + mono_end) if mono_end is not None else None,
                    "status": status,
                    "request_id": request_id,
                    "x_upstream": x_upstream,
                    "error": error,
                }
                records.append(rec)
                writer.write_record(rec)

        await asyncio.gather(*(virtual_user(u) for u in range(n)))

    return records


async def run_ladder(
    *,
    config: str,
    levels: list[int],
    items: list[tuple[str, str, bytes, str]],
    output_path: Path,
    url: str,
    api_key: str,
    tag: str,
    warmup_s: float = DEFAULT_WARMUP_S,
    measure_s: float = DEFAULT_MEASURE_S,
    timeout_s: float = 60.0,
    slo_p95_ms: float = DEFAULT_SLO_P95_MS,
    slo_error_pct: float = DEFAULT_SLO_ERROR_PCT,
    explicit_run: int | None = None,
    overwrite: bool = False,
) -> list[dict[str, Any]]:
    """Run concurrency ladder sequentially until 2 consecutive SLO failures or end of ladder."""
    writer = AsyncSafeLogWriter(output_path, overwrite=overwrite)
    level_summaries: list[dict[str, Any]] = []
    consecutive_fails = 0
    try:
        for idx, n in enumerate(levels):
            run_num = explicit_run if explicit_run is not None else next_run_number(output_path, config, n)
            recs = await run_level(
                config=config,
                n=n,
                run=run_num,
                items=items,
                url=url,
                api_key=api_key,
                tag=tag,
                writer=writer,
                warmup_s=warmup_s,
                measure_s=measure_s,
                timeout_s=timeout_s,
            )
            lvl = summarize_level(
                recs,
                n=n,
                run=run_num,
                warmup_s=warmup_s,
                measure_s=measure_s,
                slo_p95_ms=slo_p95_ms,
                slo_error_pct=slo_error_pct,
            )
            level_summaries.append(lvl)
            print(
                f"[{config}] N={n} run={run_num} req={lvl['requests']} err={lvl['errors']} "
                f"({lvl['error_rate_pct']:.2f}%) p95={lvl['p95_ms']}ms rps={lvl['throughput_rps']:.2f} "
                f"pass={lvl['pass']}",
                flush=True,
            )
            if lvl["pass"]:
                consecutive_fails = 0
            else:
                consecutive_fails += 1
            if consecutive_fails >= 2:
                print(f"[{config}] Stopping after 2 consecutive SLO failures at N={n}", flush=True)
                break
            if idx + 1 < len(levels):
                await asyncio.sleep(0.5)
    finally:
        writer.close()
    return level_summaries


def _parse_levels(raw: str | None) -> list[int]:
    if not raw:
        return list(TRACK_A_LADDER)
    vals = [int(part.strip()) for part in raw.split(",") if part.strip()]
    if not vals or any(v < 1 for v in vals):
        raise ValueError(f"Invalid --levels: {raw}")
    return vals


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run closed-loop SiteGate Track A load test")
    parser.add_argument("--config", choices=("c1", "c2", "c3"), required=True, help="Serving config name")
    parser.add_argument(
        "--levels",
        type=str,
        default=None,
        help="Comma-separated N ladder (default: Track A 1,2,4,8,16,32,48,64,96,128,192,256)",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path.home() / "hw" / "hidden_eval" / "manifest.csv",
        help="Path to hidden_eval/manifest.csv",
    )
    parser.add_argument("--images-dir", type=Path, default=None, help="Directory containing hidden_eval images")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path.home() / "hw" / "results" / "serving" / "loadgen_raw.jsonl",
        help="Output loadgen_raw.jsonl path",
    )
    parser.add_argument(
        "--summary",
        type=Path,
        default=None,
        help="Output summary.json path (defaults to <output.parent>/summary.json)",
    )
    parser.add_argument("--no-summary", action="store_true", help="Skip updating summary.json")
    parser.add_argument("--url", type=str, default="http://127.0.0.1:8080", help="NGINX base URL")
    parser.add_argument("--api-key", type=str, default=None, help="Bearer API key")
    parser.add_argument("--key-file", type=Path, default=None, help="Path to ai_key.env")
    parser.add_argument("--nonce", type=str, default=None, help="Homework NONCE")
    parser.add_argument("--tag", type=str, default=None, help="Student/machine tag")
    parser.add_argument("--warmup", type=float, default=DEFAULT_WARMUP_S, help="Warm-up seconds (default: 10)")
    parser.add_argument("--duration", type=float, default=DEFAULT_MEASURE_S, help="Measure seconds (default: 60)")
    parser.add_argument("--timeout", type=float, default=60.0, help="Per-request timeout seconds (default: 60)")
    parser.add_argument("--slo-p95-ms", type=float, default=DEFAULT_SLO_P95_MS, help="SLO p95 ms (default: 500)")
    parser.add_argument("--slo-error-pct", type=float, default=DEFAULT_SLO_ERROR_PCT, help="SLO error %% (default: 1)")
    parser.add_argument("--run", type=int, default=None, help="Explicit run index (auto-incremented if omitted)")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing loadgen_raw.jsonl")
    args = parser.parse_args(argv)

    nonce = resolve_nonce(args.nonce)
    tag = resolve_tag(args.tag)
    api_key = resolve_api_key(args.api_key, args.key_file)
    levels = _parse_levels(args.levels)
    items = load_ordered_images(args.manifest.expanduser().resolve(), args.images_dir, nonce)
    output_path = args.output.expanduser().resolve()

    asyncio.run(
        run_ladder(
            config=args.config,
            levels=levels,
            items=items,
            output_path=output_path,
            url=args.url,
            api_key=api_key,
            tag=tag,
            warmup_s=args.warmup,
            measure_s=args.duration,
            timeout_s=args.timeout,
            slo_p95_ms=args.slo_p95_ms,
            slo_error_pct=args.slo_error_pct,
            explicit_run=args.run,
            overwrite=args.overwrite,
        )
    )

    if not args.no_summary:
        summary_path = (args.summary or (output_path.parent / "summary.json")).expanduser().resolve()
        timeline_path = output_path.parent / "failover_timeline.json"
        summary = build_summary(
            output_path,
            timeline_path=timeline_path if timeline_path.is_file() else None,
            warmup_s=args.warmup,
            measure_s=args.duration,
            slo_p95_ms=args.slo_p95_ms,
            slo_error_pct=args.slo_error_pct,
            tag=tag,
        )
        summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print(f"Updated {summary_path} (c1={summary['c1']['capacity']} c2={summary['c2']['capacity']} c3={summary['c3']['capacity']})")

    return 0


if __name__ == "__main__":
    sys.exit(main())
