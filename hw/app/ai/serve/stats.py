"""HTTP telemetry endpoint for the shared NGINX access log (127.0.0.1:8090)."""
import json
import os
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LOG_PATH = Path(os.environ.get("NGINX_ACCESS_LOG", "~/hw/results/serving/nginx_access.log")).expanduser()
HOST, PORT = "127.0.0.1", 8090
_lock = threading.Lock()
_snapshot = {}


def iso_from_msec(value):
    try:
        return datetime.fromtimestamp(float(value), timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    except (ValueError, OverflowError, OSError):
        return None


def read_stats(path=LOG_PATH):
    result = {}
    try:
        with path.open("r", encoding="utf-8", errors="replace") as log:
            for line in log:
                fields = line.rstrip("\n").split("|")
                if len(fields) != 9:
                    continue
                _, msec, upstreams, response_times, _, status, _, _, _ = fields
                addresses = [x.strip() for x in upstreams.split(",") if x.strip() and x.strip() != "-"]
                times = [x.strip() for x in response_times.split(",")]
                if not addresses:
                    continue
                overall = int(status) if status.isdigit() else 500
                stamp = iso_from_msec(msec)
                for i, address in enumerate(addresses):
                    entry = result.setdefault(address, {"upstream": address, "count": 0, "last_ok_at": None, "last_fail_at": None})
                    entry["count"] += 1
                    # A retried upstream failed before the final address; a final non-2xx is failure.
                    failed = i < len(addresses) - 1 or overall >= 400
                    # A missing response time also means NGINX could not complete that attempt.
                    if i < len(times) and times[i] == "-":
                        failed = True
                    key = "last_fail_at" if failed else "last_ok_at"
                    if stamp:
                        entry[key] = stamp
    except FileNotFoundError:
        pass
    return {"upstreams": sorted(result.values(), key=lambda row: row["upstream"])}


def _record(fields):
    if len(fields) != 9:
        return
    _, msec, upstreams, response_times, _, status, _, _, _ = fields
    addresses = [x.strip() for x in upstreams.split(",") if x.strip() and x.strip() != "-"]
    times = [x.strip() for x in response_times.split(",")]
    if not addresses:
        return
    overall = int(status) if status.isdigit() else 500
    stamp = iso_from_msec(msec)
    with _lock:
        for i, address in enumerate(addresses):
            entry = _snapshot.setdefault(address, {"upstream": address, "count": 0,
                                                    "last_ok_at": None, "last_fail_at": None})
            entry["count"] += 1
            failed = i < len(addresses) - 1 or overall >= 400
            if i < len(times) and times[i] == "-":
                failed = True
            key = "last_fail_at" if failed else "last_ok_at"
            if stamp:
                entry[key] = stamp


def tail_log():
    """Follow append-only access log bytes and maintain a live counter snapshot."""
    offset = 0
    while True:
        try:
            with LOG_PATH.open("rb") as log:
                log.seek(offset)
                while True:
                    line = log.readline()
                    if not line:
                        offset = log.tell()
                        break
                    _record(line.decode("utf-8", "replace").rstrip("\r\n").split("|"))
        except FileNotFoundError:
            pass
        time.sleep(0.2)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/" and self.path != "/stats":
            self.send_error(404)
            return
        with _lock:
            body = json.dumps({"upstreams": sorted((dict(x) for x in _snapshot.values()),
                                                     key=lambda row: row["upstream"])},
                              separators=(",", ":")).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


def main():
    threading.Thread(target=tail_log, name="nginx-log-tail", daemon=True).start()
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
