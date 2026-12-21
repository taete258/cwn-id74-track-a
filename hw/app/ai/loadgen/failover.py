#!/usr/bin/env python3
"""Run 90-second SiteGate failover benchmark (stop GPU 1 via cluster.sh at 30s)."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

LOADGEN_DIR = Path(__file__).resolve().parent
if str(LOADGEN_DIR) not in sys.path:
    sys.path.insert(0, str(LOADGEN_DIR))

from loadgen import (  # noqa: E402
    AsyncSafeLogWriter,
    epoch_to_iso,
    load_ordered_images,
    next_run_number,
    resolve_api_key,
    resolve_nonce,
    resolve_tag,
    run_level,
)
from summarize import build_summary  # noqa: E402

DEFAULT_STOPPED_UPSTREAMS = [
    "127.0.0.1:8201",
    "127.0.0.1:8202",
    "127.0.0.1:8203",
    "127.0.0.1:8204",
]


def resolve_failover_users(users: int | None, summary_path: Path | None) -> int:
    """Resolve N_f = max(1, floor(c3_capacity * 0.5))."""
    if users is not None:
        if users < 1:
            raise ValueError("--users must be >= 1")
        return int(users)
    if summary_path is not None and summary_path.is_file():
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        c3 = summary.get("c3") or {}
        if "capacity" in c3:
            cap = int(c3["capacity"])
            return max(1, cap // 2)
    raise ValueError("Cannot determine N_f: pass --users or provide summary.json with c3.capacity")


async def run_failover(
    *,
    n_users: int,
    items: list[tuple[str, str, bytes, str]],
    output_path: Path,
    timeline_path: Path,
    url: str,
    api_key: str,
    tag: str,
    stop_cmd: str,
    stopped_upstreams: list[str],
    duration_s: float = 90.0,
    stop_at_s: float = 30.0,
    timeout_s: float = 60.0,
    restart_cmd: str | None = None,
    explicit_run: int | None = None,
) -> dict[str, Any]:
    """Execute 90s failover load test and write failover_timeline.json."""
    if not 0.0 < stop_at_s < duration_s:
        raise ValueError("stop_at_s must be strictly between 0 and duration_s")

    run_num = explicit_run if explicit_run is not None else next_run_number(output_path, "failover", n_users)
    writer = AsyncSafeLogWriter(output_path, overwrite=False)
    timing_state: dict[str, Any] = {}
    started_event = asyncio.Event()

    def _on_start(t0_mono: float, epoch_offset: float, level_start_iso: str) -> None:
        timing_state["t0_mono"] = t0_mono
        timing_state["epoch_offset"] = epoch_offset
        timing_state["t0_utc"] = level_start_iso
        started_event.set()

    async def _stop_controller() -> None:
        await started_event.wait()
        delay = (timing_state["t0_mono"] + stop_at_s) - time.monotonic()
        if delay > 0:
            await asyncio.sleep(delay)
        timing_state["stop_utc"] = epoch_to_iso(timing_state["epoch_offset"] + time.monotonic())
        proc = await asyncio.create_subprocess_shell(
            stop_cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout_b, stderr_b = await proc.communicate()
        timing_state["stop_returncode"] = proc.returncode
        if proc.returncode != 0:
            print(
                f"[WARN] stop-cmd exited {proc.returncode}: {stderr_b.decode('utf-8', 'replace').strip()} "
                f"{stdout_b.decode('utf-8', 'replace').strip()}",
                file=sys.stderr,
            )

    try:
        load_task = asyncio.create_task(
            run_level(
                config="failover",
                n=n_users,
                run=run_num,
                items=items,
                url=url,
                api_key=api_key,
                tag=tag,
                writer=writer,
                warmup_s=0.0,
                measure_s=duration_s,
                timeout_s=timeout_s,
                on_start=_on_start,
            )
        )
        stop_task = asyncio.create_task(_stop_controller())
        await asyncio.gather(load_task, stop_task)
    finally:
        writer.close()

    restart_utc: str | None = None
    if restart_cmd:
        proc = await asyncio.create_subprocess_shell(
            restart_cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await proc.communicate()
        restart_utc = epoch_to_iso(timing_state["epoch_offset"] + time.monotonic())

    timeline = {
        "tag": tag,
        "t0_utc": timing_state["t0_utc"],
        "stop_utc": timing_state["stop_utc"],
        "restart_utc": restart_utc,
        "stopped_upstreams": stopped_upstreams,
        "n_users": n_users,
    }
    timeline_path.parent.mkdir(parents=True, exist_ok=True)
    timeline_path.write_text(json.dumps(timeline, indent=2), encoding="utf-8")
    return timeline


def main(argv: list[str] | None = None) -> int:
    default_cluster = (LOADGEN_DIR.parent / "serve" / "cluster.sh").resolve()
    parser = argparse.ArgumentParser(description="Run 90-second SiteGate failover benchmark")
    parser.add_argument("--users", type=int, default=None, help="N_f users (default: max(1, floor(c3.capacity * 0.5)))")
    parser.add_argument(
        "--summary",
        type=Path,
        default=Path.home() / "hw" / "results" / "serving" / "summary.json",
        help="Path to summary.json (to read c3.capacity and update failover section)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path.home() / "hw" / "results" / "serving" / "loadgen_raw.jsonl",
        help="Path to loadgen_raw.jsonl",
    )
    parser.add_argument(
        "--timeline",
        type=Path,
        default=Path.home() / "hw" / "results" / "serving" / "failover_timeline.json",
        help="Path to failover_timeline.json",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path.home() / "hw" / "hidden_eval" / "manifest.csv",
        help="Path to hidden_eval/manifest.csv",
    )
    parser.add_argument("--images-dir", type=Path, default=None, help="Directory with hidden_eval images")
    parser.add_argument("--url", type=str, default="http://127.0.0.1:8080", help="NGINX base URL")
    parser.add_argument("--api-key", type=str, default=None, help="Bearer API key")
    parser.add_argument("--key-file", type=Path, default=None, help="Path to ai_key.env")
    parser.add_argument("--nonce", type=str, default=None, help="Homework NONCE")
    parser.add_argument("--tag", type=str, default=None, help="Student/machine tag")
    parser.add_argument("--duration", type=float, default=90.0, help="Total duration in seconds (default: 90)")
    parser.add_argument("--stop-at", type=float, default=30.0, help="Stop GPU 1 at seconds (default: 30)")
    parser.add_argument(
        "--stop-cmd",
        type=str,
        default=f"bash {default_cluster} stop-gpu 1",
        help="Command executed at --stop-at to stop GPU 1",
    )
    parser.add_argument("--restart-cmd", type=str, default=None, help="Optional command executed after 90s finishes")
    parser.add_argument(
        "--stopped-upstreams",
        type=str,
        default=",".join(DEFAULT_STOPPED_UPSTREAMS),
        help="Comma-separated upstream addresses stopped",
    )
    parser.add_argument("--timeout", type=float, default=60.0, help="Per-request timeout seconds (default: 60)")
    parser.add_argument("--run", type=int, default=None, help="Explicit run index")
    parser.add_argument("--no-summary", action="store_true", help="Skip updating summary.json")
    args = parser.parse_args(argv)

    nonce = resolve_nonce(args.nonce)
    tag = resolve_tag(args.tag)
    api_key = resolve_api_key(args.api_key, args.key_file)
    summary_path = args.summary.expanduser().resolve() if args.summary else None
    n_users = resolve_failover_users(args.users, summary_path)
    items = load_ordered_images(args.manifest.expanduser().resolve(), args.images_dir, nonce)
    stopped_upstreams = [s.strip() for s in args.stopped_upstreams.split(",") if s.strip()]

    output_path = args.output.expanduser().resolve()
    timeline_path = args.timeline.expanduser().resolve()

    timeline = asyncio.run(
        run_failover(
            n_users=n_users,
            items=items,
            output_path=output_path,
            timeline_path=timeline_path,
            url=args.url,
            api_key=api_key,
            tag=tag,
            stop_cmd=args.stop_cmd,
            stopped_upstreams=stopped_upstreams,
            duration_s=args.duration,
            stop_at_s=args.stop_at,
            timeout_s=args.timeout,
            restart_cmd=args.restart_cmd,
            explicit_run=args.run,
        )
    )

    print(f"Failover finished (N_f={n_users}) -> {timeline_path}")
    if not args.no_summary and summary_path is not None:
        summary = build_summary(output_path, timeline_path=timeline_path, tag=tag)
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        fo = summary.get("failover", {})
        print(
            f"Updated {summary_path} | errors_0_30={fo.get('errors_0_30')} "
            f"errors_30_40={fo.get('errors_30_40')} errors_40_90={fo.get('errors_40_90')} pass={fo.get('pass')}"
        )

    return 0


if __name__ == "__main__":
    sys.exit(main())
