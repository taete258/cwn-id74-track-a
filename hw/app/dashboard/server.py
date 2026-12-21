#!/usr/bin/env python3
"""Local Live Training Dashboard server (Python stdlib only).

Serves dashboard/index.html, proxies telemetry from dashboard/agent.py
(over an SSH tunnel or local test port), and serves the latest blurred
Vast.ai Instances screenshot captured by vast_shot.mjs.
"""

from __future__ import annotations

import argparse
import json
import os
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

DEFAULT_TAG = "hw-74a-6q9pct"
HERE = Path(__file__).resolve().parent


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch_agent_status(agent_url: str, timeout: float = 2.5) -> tuple[bool, dict[str, Any] | None, str | None]:
    """Fetch JSON telemetry from agent.py without fabricating fallback metrics."""
    target = agent_url.rstrip("/") + "/api/status"
    req = urllib.request.Request(target, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            data = json.loads(raw)
            return True, data, None
    except urllib.error.HTTPError as exc:
        return False, None, f"HTTP {exc.code}"
    except Exception as exc:
        return False, None, str(exc)


def inspect_vast_image(image_path: Path) -> dict[str, Any]:
    """Return metadata for the latest Vast.ai screenshot if present."""
    if not image_path.is_file():
        return {"available": False, "mtime_utc": None, "bytes": 0, "url": None}
    try:
        st = image_path.stat()
    except OSError:
        return {"available": False, "mtime_utc": None, "bytes": 0, "url": None}
    if st.st_size <= 0:
        return {"available": False, "mtime_utc": None, "bytes": 0, "url": None}
    mtime_utc = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "available": True,
        "mtime_utc": mtime_utc,
        "bytes": st.st_size,
        "url": f"/api/vast-image?v={st.st_mtime_ns}",
    }


def make_handler(
    *,
    html_path: Path,
    agent_url: str,
    vast_image_path: Path,
) -> type[BaseHTTPRequestHandler]:
    """Create HTTP request handler for the local dashboard."""

    class DashboardHandler(BaseHTTPRequestHandler):
        def _send_bytes(self, code: int, content_type: str, body: bytes) -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_json(self, code: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send_bytes(code, "application/json; charset=utf-8", body)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)

            if parsed.path == "/api/health":
                self._send_json(200, {"status": "ok", "ts_utc": utc_now_iso()})
                return

            if parsed.path in ("/", "/index.html"):
                if not html_path.is_file():
                    self._send_json(404, {"error": f"missing {html_path.name}"})
                    return
                self._send_bytes(200, "text/html; charset=utf-8", html_path.read_bytes())
                return

            if parsed.path == "/api/data":
                agent_ok, agent_data, agent_error = fetch_agent_status(agent_url)
                env_tag = os.environ.get("STUDENT_TAG", "").strip()
                env_nonce = os.environ.get("NONCE", "").strip()
                tag = env_tag or (agent_data.get("tag") if agent_data else None) or DEFAULT_TAG
                nonce = env_nonce or (agent_data.get("nonce") if agent_data else None)
                payload = {
                    "ts_utc": utc_now_iso(),
                    "tag": tag,
                    "nonce": nonce,
                    "agent_ok": agent_ok,
                    "agent_error": agent_error,
                    "agent": agent_data,
                    "vast_image": inspect_vast_image(vast_image_path),
                }
                self._send_json(200, payload)
                return

            if parsed.path == "/api/vast-image":
                if not vast_image_path.is_file() or vast_image_path.stat().st_size <= 0:
                    self._send_json(404, {"error": "vast image not available"})
                    return
                ext = vast_image_path.suffix.lower()
                ctype = "image/png" if ext == ".png" else "image/jpeg"
                self._send_bytes(200, ctype, vast_image_path.read_bytes())
                return

            self._send_json(404, {"error": "not found"})

        def log_message(self, format: str, *args: Any) -> None:
            return

    return DashboardHandler


def main() -> int:
    parser = argparse.ArgumentParser(description="SiteGate Live Training Dashboard server")
    parser.add_argument("--host", default=os.environ.get("DASHBOARD_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("DASHBOARD_PORT", "8099")))
    parser.add_argument(
        "--agent-url",
        default=os.environ.get("AGENT_URL", "http://127.0.0.1:8095"),
        help="URL of agent.py (usually via SSH tunnel)",
    )
    parser.add_argument(
        "--vast-image",
        type=Path,
        default=Path(os.environ.get("VAST_IMAGE_PATH", str(HERE / "vast_latest.jpg"))),
        help="Path to latest blurred Vast.ai Instances screenshot",
    )
    parser.add_argument(
        "--html",
        type=Path,
        default=HERE / "index.html",
        help="Path to dashboard index.html",
    )
    args = parser.parse_args()

    handler = make_handler(
        html_path=args.html.resolve(),
        agent_url=args.agent_url,
        vast_image_path=args.vast_image.expanduser().resolve(),
    )
    server = ThreadingHTTPServer((args.host, args.port), handler)
    print(f"[dashboard] serving http://{args.host}:{args.port} (agent={args.agent_url})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
