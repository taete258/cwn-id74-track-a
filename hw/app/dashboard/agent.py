#!/usr/bin/env python3
"""Telemetry agent running on the rented GPU machine (Python stdlib only).

Exposes live GPU stats (nvidia-smi), tails of train-log.csv / val-log.csv,
prediction progress/errors/upstream counts, current PHASE, and ~/evidence git sha
over HTTP JSON so the local dashboard server can read it through an SSH tunnel.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

DEFAULT_TAG = "hw-74a-6q9pct"


def utc_now_iso() -> str:
    """Return current UTC timestamp formatted as ISO-8601 seconds."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _to_float(val: str | None) -> float | None:
    if val is None:
        return None
    s = val.strip()
    if not s or s.startswith("["):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _to_int(val: str | None) -> int | None:
    f = _to_float(val)
    return int(round(f)) if f is not None else None


def read_nvidia_smi(cmd_override: str | None = None) -> dict[str, Any]:
    """Query GPU metrics via nvidia-smi without fabricating values."""
    cmd = cmd_override or os.environ.get("NVIDIA_SMI_CMD")
    if not cmd:
        cmd = "/usr/bin/nvidia-smi" if Path("/usr/bin/nvidia-smi").is_file() else shutil.which("nvidia-smi")
    if not cmd:
        return {"available": False, "gpus": [], "error": "nvidia-smi not found"}

    query_args = [
        cmd,
        "--query-gpu=index,uuid,name,utilization.gpu,memory.used,memory.total,power.draw,temperature.gpu",
        "--format=csv,noheader,nounits",
    ]
    try:
        proc = subprocess.run(query_args, capture_output=True, text=True, timeout=5, check=False)
    except Exception as exc:
        return {"available": False, "gpus": [], "error": f"nvidia-smi failed: {exc}"}

    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
        return {"available": False, "gpus": [], "error": err}

    gpus: list[dict[str, Any]] = []
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 8:
            continue
        gpus.append(
            {
                "index": _to_int(parts[0]),
                "uuid": parts[1] or None,
                "name": parts[2] or None,
                "util_pct": _to_float(parts[3]),
                "mem_used_mb": _to_float(parts[4]),
                "mem_total_mb": _to_float(parts[5]),
                "power_w": _to_float(parts[6]),
                "temp_c": _to_float(parts[7]),
            }
        )

    return {"available": len(gpus) > 0, "gpus": gpus, "error": None if gpus else "no GPUs reported"}


def read_csv_tail(path: Path, tail: int = 200) -> dict[str, Any]:
    """Read CSV log rows and return total row count plus the last `tail` rows."""
    if not path.is_file():
        return {"exists": False, "total_rows": 0, "rows": []}

    rows: list[dict[str, Any]] = []
    try:
        with path.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            for raw in reader:
                parsed: dict[str, Any] = {}
                for k, v in raw.items():
                    if k is None:
                        continue
                    if k in ("step", "epoch"):
                        parsed[k] = _to_int(v)
                    elif k in ("train_loss", "lr", "gpu_mem_mb", "val_loss", "val_metric"):
                        parsed[k] = _to_float(v)
                    else:
                        parsed[k] = v.strip() if isinstance(v, str) else v
                rows.append(parsed)
    except Exception as exc:
        return {"exists": True, "total_rows": 0, "rows": [], "error": str(exc)}

    total = len(rows)
    if tail > 0 and total > tail:
        rows = rows[-tail:]
    return {"exists": True, "total_rows": total, "rows": rows}


def _count_manifest(manifest_path: Path) -> int | None:
    if not manifest_path.is_file():
        return None
    try:
        with manifest_path.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.reader(fh)
            header = next(reader, None)
            if header is None:
                return 0
            return sum(1 for row in reader if any(cell.strip() for cell in row))
    except Exception:
        return None


def read_predictions_summary(jsonl_path: Path, total: int | None) -> dict[str, Any]:
    """Summarize line count, error count, and upstream distribution for a predictions JSONL."""
    if not jsonl_path.is_file():
        return {
            "exists": False,
            "count": 0,
            "total": total,
            "errors": 0,
            "upstreams": {},
        }

    count = 0
    errors = 0
    upstreams: dict[str, int] = {}
    try:
        with jsonl_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                count += 1
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    errors += 1
                    upstreams["invalid_json"] = upstreams.get("invalid_json", 0) + 1
                    continue

                if obj.get("error") is not None or obj.get("answer") is None:
                    errors += 1

                upstream = obj.get("x_upstream") or "unknown"
                upstreams[str(upstream)] = upstreams.get(str(upstream), 0) + 1
    except Exception as exc:
        return {
            "exists": True,
            "count": count,
            "total": total,
            "errors": errors,
            "upstreams": upstreams,
            "error": str(exc),
        }

    return {
        "exists": True,
        "count": count,
        "total": total,
        "errors": errors,
        "upstreams": upstreams,
    }


def read_phase(phase_file: Path) -> str | None:
    """Read current phase string from ~/hw/PHASE."""
    if not phase_file.is_file():
        return None
    try:
        val = phase_file.read_text(encoding="utf-8").strip()
        return val or None
    except Exception:
        return None


def read_evidence_sha(evidence_dir: Path) -> dict[str, str | None]:
    """Read short and full git HEAD sha from ~/evidence."""
    if not evidence_dir.is_dir():
        return {"short": None, "full": None}
    try:
        short_proc = subprocess.run(
            ["git", "-C", str(evidence_dir), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        full_proc = subprocess.run(
            ["git", "-C", str(evidence_dir), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        short_sha = short_proc.stdout.strip() if short_proc.returncode == 0 else None
        full_sha = full_proc.stdout.strip() if full_proc.returncode == 0 else None
        return {"short": short_sha or None, "full": full_sha or None}
    except Exception:
        return {"short": None, "full": None}


def collect_status(
    *,
    results_dir: Path,
    phase_file: Path,
    evidence_dir: Path,
    tail: int = 200,
    nvidia_smi_cmd: str | None = None,
) -> dict[str, Any]:
    """Collect full telemetry payload from the GPU machine."""
    manifest_total = _count_manifest(results_dir / "quality" / "manifest.csv")
    sha_info = read_evidence_sha(evidence_dir)
    nonce = os.environ.get("NONCE", "").strip() or None
    tag = os.environ.get("STUDENT_TAG", DEFAULT_TAG).strip() or DEFAULT_TAG

    return {
        "ts_utc": utc_now_iso(),
        "tag": tag,
        "nonce": nonce,
        "phase": read_phase(phase_file),
        "evidence_sha": sha_info["short"],
        "evidence_sha_full": sha_info["full"],
        "nvidia_smi": read_nvidia_smi(nvidia_smi_cmd),
        "train_log": read_csv_tail(results_dir / "train" / "train-log.csv", tail=tail),
        "val_log": read_csv_tail(results_dir / "train" / "val-log.csv", tail=tail),
        "predictions": {
            "manifest_total": manifest_total,
            "baseline": read_predictions_summary(
                results_dir / "quality" / "baseline_predictions.jsonl", manifest_total
            ),
            "trained": read_predictions_summary(
                results_dir / "quality" / "predictions.jsonl", manifest_total
            ),
        },
    }


def make_handler(
    *,
    results_dir: Path,
    phase_file: Path,
    evidence_dir: Path,
    nvidia_smi_cmd: str | None = None,
) -> type[BaseHTTPRequestHandler]:
    """Create HTTP request handler bound to configured paths."""

    class AgentHandler(BaseHTTPRequestHandler):
        def _send_json(self, code: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/health":
                self._send_json(200, {"status": "ok", "ts_utc": utc_now_iso()})
                return

            if parsed.path in ("/", "/status", "/api/status"):
                qs = parse_qs(parsed.query)
                try:
                    tail = int(qs.get("tail", ["200"])[0])
                except ValueError:
                    tail = 200
                payload = collect_status(
                    results_dir=results_dir,
                    phase_file=phase_file,
                    evidence_dir=evidence_dir,
                    tail=max(1, min(tail, 5000)),
                    nvidia_smi_cmd=nvidia_smi_cmd,
                )
                self._send_json(200, payload)
                return

            self._send_json(404, {"error": "not found"})

        def log_message(self, format: str, *args: Any) -> None:
            return

    return AgentHandler


def main() -> int:
    parser = argparse.ArgumentParser(description="SiteGate GPU machine telemetry agent")
    parser.add_argument("--host", default=os.environ.get("DASHBOARD_AGENT_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("DASHBOARD_AGENT_PORT", "8095")))
    parser.add_argument(
        "--results-dir",
        type=Path,
        default=Path(os.environ.get("HW_RESULTS_DIR", str(Path.home() / "hw" / "results"))),
    )
    parser.add_argument(
        "--phase-file",
        type=Path,
        default=Path(os.environ.get("PHASE_FILE", str(Path.home() / "hw" / "PHASE"))),
    )
    parser.add_argument(
        "--evidence-dir",
        type=Path,
        default=Path(os.environ.get("EVIDENCE_DIR", str(Path.home() / "evidence"))),
    )
    parser.add_argument("--nvidia-smi-cmd", default=None, help="Optional override for testing")
    args = parser.parse_args()

    handler = make_handler(
        results_dir=args.results_dir.expanduser().resolve(),
        phase_file=args.phase_file.expanduser().resolve(),
        evidence_dir=args.evidence_dir.expanduser().resolve(),
        nvidia_smi_cmd=args.nvidia_smi_cmd,
    )
    server = ThreadingHTTPServer((args.host, args.port), handler)
    print(f"[agent] listening on http://{args.host}:{args.port} (results={args.results_dir})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
