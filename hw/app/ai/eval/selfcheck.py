#!/usr/bin/env python3
"""Read-only self-check verifying K1, K2, K5, K6, K7, K8, K9, K10, K11, K15 from real files."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

EVAL_DIR = Path(__file__).resolve().parent
LOADGEN_DIR = EVAL_DIR.parent / "loadgen"
for _p in (EVAL_DIR, LOADGEN_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from metrics import is_valid_answer, load_jsonl, load_manifest, recompute_answer  # noqa: E402
from summarize import build_summary, parse_utc_iso  # noqa: E402

PASS = "PASS"
FAIL = "FAIL"
MISSING = "ยังไม่มีไฟล์"

OFFICIAL_RECORDER_SHA256 = "954d3c36115e00a9f0d90f5f1024283e3d6addc6126e3ac0ead50517545d4f3a"
GPU0_PORTS = {8101, 8102, 8103, 8104}
GPU1_PORTS = {8201, 8202, 8203, 8204}
TRACK_A_PORTS = GPU0_PORTS | GPU1_PORTS

NGINX_ERR_TS_RE = re.compile(r"^(\d{4}/\d{2}/\d{2} \d{2}:\d{2}:\d{2})\b")
UPSTREAM_ADDR_RE = re.compile(r"^127\.0\.0\.1:(\d+)$")


def _sha256_file(path: Path, chunk_size: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _compute_seed(nonce: str) -> int:
    return int(hashlib.sha256(nonce.strip().encode("utf-8")).hexdigest()[:8], 16)


def _read_heartbeats(hb_path: Path) -> tuple[list[bytes], list[dict[str, Any]]]:
    raw_lines = [line for line in hb_path.read_bytes().splitlines() if line.strip()]
    parsed = [json.loads(line.decode("utf-8")) for line in raw_lines]
    return raw_lines, parsed


def _parse_nginx_access_checked(path: Path) -> tuple[dict[str, dict[str, Any]], list[str]]:
    records: dict[str, dict[str, Any]] = {}
    duplicates: list[str] = []
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for lineno, line in enumerate(fh, start=1):
            text = line.rstrip("\r\n")
            if not text:
                continue
            parts = text.split("|")
            if len(parts) != 9:
                raise ValueError(f"Invalid nginx_access.log format at line {lineno}: expected 9 fields, got {len(parts)}")
            req_id, msec, upstream_addr, up_rt, req_rt, status, method, uri, tag = parts
            req_id = req_id.strip()
            if req_id in records:
                duplicates.append(req_id)
                continue
            records[req_id] = {
                "request_id": req_id,
                "msec": float(msec),
                "upstream_addr": upstream_addr.strip(),
                "upstream_response_time": up_rt.strip(),
                "request_time": req_rt.strip(),
                "status": int(status) if status.isdigit() else 0,
                "method": method,
                "uri": uri,
                "tag": tag.strip(),
            }
    return records, duplicates


def _parse_nginx_access(path: Path) -> dict[str, dict[str, Any]]:
    records, _ = _parse_nginx_access_checked(path)
    return records


def _normalize_upstreams(value: str | None) -> list[str]:
    if not value:
        return []
    return [part.strip() for part in str(value).split(",") if part.strip() and part.strip() != "-"]


def _within_pct(reported: float | None, expected: float | None, pct: float = 0.01) -> bool:
    if reported is None and expected is None:
        return True
    if reported is None or expected is None:
        return False
    if expected == 0:
        return abs(reported - expected) <= 1e-6
    return abs(reported - expected) / abs(expected) <= pct


def check_k1(hb_path: Path, expected_recorder_sha256: str = OFFICIAL_RECORDER_SHA256) -> dict[str, Any]:
    if not hb_path.is_file():
        return {"code": "K1", "status": MISSING, "detail": f"Missing {hb_path}"}
    try:
        raw_lines, hbs = _read_heartbeats(hb_path)
    except Exception as exc:
        return {"code": "K1", "status": FAIL, "detail": f"Cannot parse heartbeat.jsonl: {exc}"}
    if not hbs:
        return {"code": "K1", "status": FAIL, "detail": "heartbeat.jsonl is empty"}

    seen_recorder_sha = False
    for idx, (raw, hb) in enumerate(zip(raw_lines, hbs)):
        expected_prev = "0" * 64 if idx == 0 else hashlib.sha256(raw_lines[idx - 1]).hexdigest()
        if hb.get("prev_hash") != expected_prev:
            return {"code": "K1", "status": FAIL, "detail": f"Broken hash chain at seq={idx}"}
        static = hb.get("static")
        if isinstance(static, dict) and "recorder_sha256" in static:
            seen_recorder_sha = True
            if static["recorder_sha256"] != expected_recorder_sha256:
                return {
                    "code": "K1",
                    "status": FAIL,
                    "detail": f"recorder_sha256 mismatch at seq={idx}: {static['recorder_sha256']}",
                }
    if not seen_recorder_sha:
        return {"code": "K1", "status": FAIL, "detail": "No static.recorder_sha256 entry in heartbeat.jsonl"}
    return {"code": "K1", "status": PASS, "detail": f"Verified {len(hbs)} heartbeat hash-chain entries"}


def check_k2(
    *,
    hb_path: Path,
    results_dir: Path,
    app_dir: Path | None,
    nonce: str | None,
    tag: str | None,
) -> dict[str, Any]:
    train_dir = results_dir / "train"
    quality_dir = results_dir / "quality"
    serving_dir = results_dir / "serving"

    candidate_files = [
        hb_path,
        train_dir / "train-config.json",
        train_dir / "train-log.csv",
        train_dir / "val-log.csv",
        train_dir / "val_predictions.jsonl",
        quality_dir / "baseline_predictions.jsonl",
        quality_dir / "predictions.jsonl",
        serving_dir / "loadgen_raw.jsonl",
        serving_dir / "failover_timeline.json",
        serving_dir / "nginx_access.log",
    ]
    if app_dir is not None and (app_dir / ".env.example").is_file():
        candidate_files.append(app_dir / ".env.example")

    existing = [p for p in candidate_files if p.is_file()]
    if not existing:
        return {"code": "K2", "status": MISSING, "detail": "No logs or config files found yet"}

    hbs: list[dict[str, Any]] = []
    if hb_path.is_file():
        try:
            _, hbs = _read_heartbeats(hb_path)
        except Exception as exc:
            return {"code": "K2", "status": FAIL, "detail": f"Invalid heartbeat.jsonl: {exc}"}

    resolved_nonce = nonce
    if not resolved_nonce and hbs and hbs[0].get("nonce"):
        resolved_nonce = str(hbs[0]["nonce"])

    resolved_tag = tag
    if not resolved_tag and hbs and hbs[0].get("tag"):
        resolved_tag = str(hbs[0]["tag"])
    if not resolved_tag and (train_dir / "train-config.json").is_file():
        cfg = json.loads((train_dir / "train-config.json").read_text(encoding="utf-8"))
        if cfg.get("tag"):
            resolved_tag = str(cfg["tag"])
    if not resolved_tag:
        return {"code": "K2", "status": FAIL, "detail": "Cannot resolve tag from files or --tag"}

    if resolved_nonce:
        nonce6 = resolved_nonce.strip()[:6]
        if not resolved_tag.endswith(f"-{nonce6}") and nonce6 not in resolved_tag:
            return {"code": "K2", "status": FAIL, "detail": f"Tag '{resolved_tag}' does not match nonce6 '{nonce6}'"}

    if hbs:
        for idx, hb in enumerate(hbs):
            if hb.get("tag") != resolved_tag:
                return {"code": "K2", "status": FAIL, "detail": f"heartbeat seq={idx} tag mismatch: {hb.get('tag')}"}
            if resolved_nonce and hb.get("nonce") != resolved_nonce:
                return {"code": "K2", "status": FAIL, "detail": f"heartbeat seq={idx} nonce mismatch"}

    cfg_path = train_dir / "train-config.json"
    if cfg_path.is_file():
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        if cfg.get("tag") != resolved_tag:
            return {"code": "K2", "status": FAIL, "detail": f"train-config.json tag mismatch: {cfg.get('tag')}"}
        if resolved_nonce:
            expected_seed = _compute_seed(resolved_nonce)
            if int(cfg.get("seed", -1)) != expected_seed:
                return {
                    "code": "K2",
                    "status": FAIL,
                    "detail": f"train-config.json seed {cfg.get('seed')} != expected {expected_seed}",
                }

    for csv_path in (train_dir / "train-log.csv", train_dir / "val-log.csv"):
        if csv_path.is_file():
            with open(csv_path, "r", newline="", encoding="utf-8") as fh:
                for row_idx, row in enumerate(csv.DictReader(fh), start=1):
                    if row.get("tag") != resolved_tag:
                        return {"code": "K2", "status": FAIL, "detail": f"{csv_path.name} row {row_idx} tag mismatch"}

    for jsonl_path in (
        train_dir / "val_predictions.jsonl",
        quality_dir / "baseline_predictions.jsonl",
        quality_dir / "predictions.jsonl",
        serving_dir / "loadgen_raw.jsonl",
    ):
        if jsonl_path.is_file():
            for row_idx, rec in enumerate(load_jsonl(jsonl_path), start=1):
                if rec.get("tag") != resolved_tag:
                    return {"code": "K2", "status": FAIL, "detail": f"{jsonl_path.name} line {row_idx} tag mismatch"}

    tl_path = serving_dir / "failover_timeline.json"
    if tl_path.is_file():
        tl = json.loads(tl_path.read_text(encoding="utf-8"))
        if tl.get("tag") != resolved_tag:
            return {"code": "K2", "status": FAIL, "detail": f"failover_timeline.json tag mismatch: {tl.get('tag')}"}

    access_log = serving_dir / "nginx_access.log"
    if access_log.is_file():
        try:
            with open(access_log, "r", encoding="utf-8", errors="replace") as fh:
                for lineno, line in enumerate(fh, start=1):
                    if not line.strip():
                        continue
                    parts = line.rstrip("\r\n").split("|")
                    if len(parts) != 9 or parts[8].strip() != resolved_tag:
                        return {"code": "K2", "status": FAIL, "detail": f"nginx_access.log line {lineno} tag mismatch"}
        except OSError as exc:
            return {"code": "K2", "status": FAIL, "detail": f"Cannot read nginx_access.log: {exc}"}

    if app_dir is not None and (app_dir / ".env.example").is_file():
        for line in (app_dir / ".env.example").read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("STUDENT_TAG="):
                env_tag = line.split("=", 1)[1].strip()
                if env_tag != resolved_tag:
                    return {"code": "K2", "status": FAIL, "detail": f".env.example STUDENT_TAG={env_tag} != {resolved_tag}"}

    return {"code": "K2", "status": PASS, "detail": f"Verified tag={resolved_tag} across {len(existing)} file(s)"}


def check_k5(hb_path: Path, train_dir: Path) -> dict[str, Any]:
    train_log = train_dir / "train-log.csv"
    if not hb_path.is_file() or not train_log.is_file():
        return {"code": "K5", "status": MISSING, "detail": "Missing heartbeat.jsonl or train-log.csv"}

    _, hbs = _read_heartbeats(hb_path)
    train_indices = [i for i, hb in enumerate(hbs) if hb.get("phase") == "train"]
    if not train_indices:
        return {"code": "K5", "status": FAIL, "detail": "No PHASE=train entries in heartbeat.jsonl"}

    first_idx = train_indices[0]
    last_idx = train_indices[-1]
    t_train_start = parse_utc_iso(str(hbs[first_idx]["ts_utc"]))
    t_train_last = parse_utc_iso(str(hbs[last_idx]["ts_utc"]))
    if (t_train_last - t_train_start).total_seconds() > 3600.0:
        return {"code": "K5", "status": FAIL, "detail": "Training phase exceeded 60 minutes"}

    end_idx = last_idx + 1 if last_idx + 1 < len(hbs) else last_idx
    t_train_end = parse_utc_iso(str(hbs[end_idx]["ts_utc"]))

    with open(train_log, "r", newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        return {"code": "K5", "status": FAIL, "detail": "train-log.csv is empty"}
    for idx, row in enumerate(rows, start=1):
        ts = parse_utc_iso(str(row["ts_utc"]))
        if not (t_train_start <= ts <= t_train_end):
            return {"code": "K5", "status": FAIL, "detail": f"train-log.csv row {idx} ts_utc outside train phase"}

    pre_teardown_hashes: set[str] = set()
    for hb in hbs:
        if hb.get("phase") == "teardown":
            break
        files = hb.get("files") or {}
        if isinstance(files, dict):
            for meta in files.values():
                if isinstance(meta, dict) and meta.get("sha256"):
                    pre_teardown_hashes.add(str(meta["sha256"]).lower())

    expected_assets: list[tuple[str, str]] = []
    model_card_path = train_dir / "model-card.json"
    if model_card_path.is_file():
        mc = json.loads(model_card_path.read_text(encoding="utf-8"))
        for item in mc.get("files", []):
            expected_assets.append((str(item.get("name")), str(item.get("sha256", "")).lower()))
    weights_dir = train_dir / "weights"
    if weights_dir.is_dir():
        for name in ("best.pt", "baseline.pt"):
            ckpt = weights_dir / name
            if ckpt.is_file():
                expected_assets.append((name, _sha256_file(ckpt)))

    if not expected_assets:
        return {"code": "K5", "status": FAIL, "detail": "No model-card.json or weights files found to verify"}

    for name, digest in expected_assets:
        if digest not in pre_teardown_hashes:
            return {"code": "K5", "status": FAIL, "detail": f"Asset '{name}' sha256 missing in pre-teardown heartbeat"}

    return {"code": "K5", "status": PASS, "detail": f"Verified {len(rows)} train steps and {len(expected_assets)} asset hashes"}


def check_k6(split_path: Path, manifest_path: Path, dataset_dir: Path | None = None) -> dict[str, Any]:
    if not split_path.is_file() or not manifest_path.is_file():
        return {"code": "K6", "status": MISSING, "detail": "Missing split.json or manifest.csv"}

    split_data = json.loads(split_path.read_text(encoding="utf-8"))
    manifest_rows = load_manifest(manifest_path)
    manifest_hashes = {row["sha256"].lower() for row in manifest_rows if row["sha256"]}

    train_hashes = {str(e["sha256"]).lower() for e in split_data.get("train", []) if e.get("sha256")}
    val_hashes = {str(e["sha256"]).lower() for e in split_data.get("val", []) if e.get("sha256")}

    if not train_hashes or not val_hashes:
        return {"code": "K6", "status": FAIL, "detail": "split.json has empty train or val hashes"}

    if train_hashes & manifest_hashes:
        return {"code": "K6", "status": FAIL, "detail": "Leakage: train split shares sha256 with hidden_eval"}
    if val_hashes & manifest_hashes:
        return {"code": "K6", "status": FAIL, "detail": "Leakage: val split shares sha256 with hidden_eval"}
    if train_hashes & val_hashes:
        return {"code": "K6", "status": FAIL, "detail": "Leakage: train and val splits share sha256"}

    if dataset_dir is not None and (dataset_dir / "test" / "images").is_dir():
        test_hashes = {
            _sha256_file(p).lower()
            for p in (dataset_dir / "test" / "images").iterdir()
            if p.is_file()
        }
        if (train_hashes | val_hashes) & test_hashes:
            return {"code": "K6", "status": FAIL, "detail": "Leakage: forbidden test set image found in split.json"}

    return {"code": "K6", "status": PASS, "detail": f"No leakage across train({len(train_hashes)})/val({len(val_hashes)})/hidden({len(manifest_hashes)})"}


def check_k7(results_dir: Path) -> dict[str, Any]:
    access_log = results_dir / "serving" / "nginx_access.log"
    if not access_log.is_file():
        return {"code": "K7", "status": MISSING, "detail": f"Missing {access_log}"}

    sources: list[tuple[Path, str]] = []
    for path, ts_key in (
        (results_dir / "quality" / "baseline_predictions.jsonl", "t_recv"),
        (results_dir / "quality" / "predictions.jsonl", "t_recv"),
        (results_dir / "serving" / "loadgen_raw.jsonl", "t_end"),
    ):
        if path.is_file():
            sources.append((path, ts_key))
    if not sources:
        return {"code": "K7", "status": MISSING, "detail": "No predictions or loadgen_raw.jsonl files found"}

    access_map, dup_access_ids = _parse_nginx_access_checked(access_log)
    if dup_access_ids:
        return {
            "code": "K7",
            "status": FAIL,
            "detail": f"Duplicate request_id '{dup_access_ids[0]}' in nginx_access.log (not 1:1)",
        }

    seen_req_ids: dict[str, str] = {}
    checked = 0
    for path, ts_key in sources:
        for lineno, rec in enumerate(load_jsonl(path), start=1):
            req_id = rec.get("request_id")
            status = int(rec.get("status") or 0)
            if not req_id:
                if status > 0:
                    return {"code": "K7", "status": FAIL, "detail": f"{path.name}:{lineno} has status={status} but null request_id"}
                continue
            req_id = str(req_id).strip()
            loc = f"{path.name}:{lineno}"
            if req_id in seen_req_ids:
                return {
                    "code": "K7",
                    "status": FAIL,
                    "detail": f"Duplicate request_id '{req_id}' at {loc} (already mapped at {seen_req_ids[req_id]})",
                }
            seen_req_ids[req_id] = loc

            if req_id not in access_map:
                return {"code": "K7", "status": FAIL, "detail": f"{loc} request_id '{req_id}' missing from nginx_access.log"}

            entry = access_map[req_id]
            rec_ups = _normalize_upstreams(rec.get("x_upstream"))
            log_ups = _normalize_upstreams(entry["upstream_addr"])
            if not rec_ups or rec_ups != log_ups:
                return {
                    "code": "K7",
                    "status": FAIL,
                    "detail": f"{loc} x_upstream {rec_ups} != nginx {log_ups}",
                }
            for addr in rec_ups:
                m = UPSTREAM_ADDR_RE.match(addr)
                if not m or int(m.group(1)) not in TRACK_A_PORTS:
                    return {"code": "K7", "status": FAIL, "detail": f"{loc} invalid Track A upstream '{addr}'"}

            if status > 0 and entry["status"] > 0 and status != entry["status"]:
                return {
                    "code": "K7",
                    "status": FAIL,
                    "detail": f"{loc} status {status} != nginx {entry['status']}",
                }

            ts_val = rec.get(ts_key) or rec.get("t_start")
            if ts_val:
                client_epoch = parse_utc_iso(str(ts_val)).timestamp()
                if abs(client_epoch - entry["msec"]) > 2.0:
                    return {
                        "code": "K7",
                        "status": FAIL,
                        "detail": f"{loc} timestamp delta > 2.0s ({abs(client_epoch - entry['msec']):.3f}s)",
                    }
            checked += 1

    val_pred = results_dir / "train" / "val_predictions.jsonl"
    if val_pred.is_file():
        for lineno, rec in enumerate(load_jsonl(val_pred), start=1):
            req_id = rec.get("request_id")
            if not req_id:
                continue
            req_id = str(req_id).strip()
            loc = f"{val_pred.name}:{lineno}"
            if req_id in seen_req_ids:
                return {
                    "code": "K7",
                    "status": FAIL,
                    "detail": f"Duplicate request_id '{req_id}' at {loc} (already mapped at {seen_req_ids[req_id]})",
                }
            seen_req_ids[req_id] = loc

    return {"code": "K7", "status": PASS, "detail": f"Verified {checked} unique request_ids 1:1 against nginx_access.log"}


def check_k8(results_dir: Path) -> dict[str, Any]:
    access_log = results_dir / "serving" / "nginx_access.log"
    if not access_log.is_file():
        return {"code": "K8", "status": MISSING, "detail": f"Missing {access_log}"}

    access_map = _parse_nginx_access(access_log)
    if not access_map:
        return {"code": "K8", "status": FAIL, "detail": "nginx_access.log is empty"}

    for req_id, entry in access_map.items():
        ups = _normalize_upstreams(entry["upstream_addr"])
        if not ups:
            return {"code": "K8", "status": FAIL, "detail": f"Empty upstream_addr for request_id={req_id}"}
        for addr in ups:
            m = UPSTREAM_ADDR_RE.match(addr)
            if not m or int(m.group(1)) not in TRACK_A_PORTS:
                return {"code": "K8", "status": FAIL, "detail": f"Invalid upstream address '{addr}' (not local Track A port)"}

    def _check_group_balance(req_ids: list[str], label: str) -> str | None:
        if not req_ids:
            return None
        g0 = 0
        g1 = 0
        for rid in req_ids:
            entry = access_map.get(rid)
            if not entry:
                continue
            ups = _normalize_upstreams(entry["upstream_addr"])
            if not ups:
                continue
            port = int(ups[-1].split(":")[1])
            if port in GPU0_PORTS:
                g0 += 1
            elif port in GPU1_PORTS:
                g1 += 1
        total = g0 + g1
        if total == 0:
            return f"{label} has no mapped upstream requests"
        if (g0 / total) < 0.20 or (g1 / total) < 0.20:
            return f"{label} GPU imbalance: GPU0={g0}/{total}, GPU1={g1}/{total} (< 20%)"
        return None

    eval_ids: list[str] = []
    for p in (results_dir / "quality" / "baseline_predictions.jsonl", results_dir / "quality" / "predictions.jsonl"):
        if p.is_file():
            eval_ids.extend(str(r["request_id"]) for r in load_jsonl(p) if r.get("request_id"))
    err = _check_group_balance(eval_ids, "eval")
    if err:
        return {"code": "K8", "status": FAIL, "detail": err}

    raw_path = results_dir / "serving" / "loadgen_raw.jsonl"
    if raw_path.is_file():
        c3_ids = [str(r["request_id"]) for r in load_jsonl(raw_path) if r.get("config") == "c3" and r.get("request_id")]
        err = _check_group_balance(c3_ids, "c3")
        if err:
            return {"code": "K8", "status": FAIL, "detail": err}

    return {"code": "K8", "status": PASS, "detail": f"Verified {len(access_map)} access log lines on local Track A ports"}


def check_k9(results_dir: Path, manifest_path: Path) -> dict[str, Any]:
    quality_dir = results_dir / "quality"
    pred_files = [
        p for p in (quality_dir / "baseline_predictions.jsonl", quality_dir / "predictions.jsonl") if p.is_file()
    ]
    if not manifest_path.is_file() or not pred_files:
        return {"code": "K9", "status": MISSING, "detail": "Missing manifest.csv or quality prediction files"}

    manifest_ids = [row["id"] for row in load_manifest(manifest_path)]
    manifest_set = set(manifest_ids)
    required_keys = {"tag", "id", "model", "request_id", "x_upstream", "t_send", "t_recv", "status", "raw", "answer", "error"}

    for path in pred_files:
        rows = load_jsonl(path)
        seen_ids: list[str] = []
        confs: list[float] = []
        for lineno, rec in enumerate(rows, start=1):
            if not required_keys.issubset(rec.keys()):
                return {"code": "K9", "status": FAIL, "detail": f"{path.name}:{lineno} missing schema keys"}
            seen_ids.append(str(rec["id"]))
            if rec.get("error") is not None:
                if rec.get("answer") is not None:
                    return {"code": "K9", "status": FAIL, "detail": f"{path.name}:{lineno} has error but non-null answer"}
                continue
            raw = rec.get("raw")
            answer = rec.get("answer")
            if not isinstance(raw, dict) or not is_valid_answer(answer):
                return {"code": "K9", "status": FAIL, "detail": f"{path.name}:{lineno} invalid raw/answer"}
            for box in raw.get("boxes", []):
                c = float(box["conf"])
                if c < 0.10:
                    return {"code": "K9", "status": FAIL, "detail": f"{path.name}:{lineno} box conf {c} < 0.10"}
                confs.append(c)
            if recompute_answer(raw) != answer:
                return {"code": "K9", "status": FAIL, "detail": f"{path.name}:{lineno} answer != recompute_answer(raw)"}

        if len(seen_ids) != len(set(seen_ids)):
            return {"code": "K9", "status": FAIL, "detail": f"{path.name} contains duplicate ids"}
        if set(seen_ids) != manifest_set:
            return {"code": "K9", "status": FAIL, "detail": f"{path.name} ids do not match manifest.csv"}
        if len(confs) >= 3 and len(set(confs)) == 1:
            return {"code": "K9", "status": FAIL, "detail": f"{path.name} has constant conf={confs[0]}"}

    val_pred = results_dir / "train" / "val_predictions.jsonl"
    if val_pred.is_file():
        for lineno, rec in enumerate(load_jsonl(val_pred), start=1):
            if not is_valid_answer(rec.get("truth")):
                return {"code": "K9", "status": FAIL, "detail": f"val_predictions.jsonl:{lineno} invalid truth"}
            if rec.get("error") is None and recompute_answer(rec["raw"]) != rec.get("answer"):
                return {"code": "K9", "status": FAIL, "detail": f"val_predictions.jsonl:{lineno} answer != recomputed"}

    return {"code": "K9", "status": PASS, "detail": f"Verified {len(pred_files)} prediction file(s) against manifest ({len(manifest_ids)} items)"}


def check_k10(serving_dir: Path) -> dict[str, Any]:
    raw_path = serving_dir / "loadgen_raw.jsonl"
    summary_path = serving_dir / "summary.json"
    if not raw_path.is_file() or not summary_path.is_file():
        return {"code": "K10", "status": MISSING, "detail": "Missing loadgen_raw.jsonl or summary.json"}

    timeline_path = serving_dir / "failover_timeline.json"
    reported = json.loads(summary_path.read_text(encoding="utf-8"))
    expected = build_summary(raw_path, timeline_path=timeline_path if timeline_path.is_file() else None)

    for cfg in ("c1", "c2", "c3"):
        rep_cfg = reported.get(cfg)
        exp_cfg = expected.get(cfg)
        if not isinstance(rep_cfg, dict) or not isinstance(exp_cfg, dict):
            return {"code": "K10", "status": FAIL, "detail": f"Missing section {cfg} in summary.json"}
        if rep_cfg.get("capacity") != exp_cfg.get("capacity"):
            return {"code": "K10", "status": FAIL, "detail": f"{cfg}.capacity {rep_cfg.get('capacity')} != {exp_cfg.get('capacity')}"}
        rep_lvls = rep_cfg.get("levels", [])
        exp_lvls = exp_cfg.get("levels", [])
        if len(rep_lvls) != len(exp_lvls):
            return {"code": "K10", "status": FAIL, "detail": f"{cfg}.levels count {len(rep_lvls)} != {len(exp_lvls)}"}
        for r_lvl, e_lvl in zip(rep_lvls, exp_lvls):
            if r_lvl.get("n") != e_lvl.get("n") or r_lvl.get("run") != e_lvl.get("run") or r_lvl.get("pass") != e_lvl.get("pass"):
                return {"code": "K10", "status": FAIL, "detail": f"{cfg} level N={e_lvl.get('n')} mismatch"}
            if r_lvl.get("requests") != e_lvl.get("requests"):
                return {"code": "K10", "status": FAIL, "detail": f"{cfg} N={e_lvl['n']} requests {r_lvl.get('requests')} != {e_lvl['requests']}"}
            if "errors" in r_lvl and r_lvl.get("errors") != e_lvl.get("errors"):
                return {"code": "K10", "status": FAIL, "detail": f"{cfg} N={e_lvl['n']} errors {r_lvl.get('errors')} != {e_lvl['errors']}"}
            for metric_key in ("error_rate_pct", "p95_ms", "throughput_rps"):
                if not _within_pct(r_lvl.get(metric_key), e_lvl.get(metric_key), pct=0.01):
                    return {
                        "code": "K10",
                        "status": FAIL,
                        "detail": f"{cfg} N={e_lvl['n']} {metric_key} {r_lvl.get(metric_key)} differs > 1% from {e_lvl.get(metric_key)}",
                    }

    if "failover" in expected:
        rep_fo = reported.get("failover")
        exp_fo = expected["failover"]
        if not isinstance(rep_fo, dict):
            return {"code": "K10", "status": FAIL, "detail": "Missing failover section in summary.json"}
        for key in ("n_users", "errors_0_30", "errors_30_40", "errors_40_90", "pass"):
            if rep_fo.get(key) != exp_fo.get(key):
                return {"code": "K10", "status": FAIL, "detail": f"failover.{key} {rep_fo.get(key)} != {exp_fo.get(key)}"}

    return {"code": "K10", "status": PASS, "detail": "summary.json matches recomputed loadgen_raw.jsonl metrics within 1%"}


def check_k11(serving_dir: Path, hb_path: Path) -> dict[str, Any]:
    tl_path = serving_dir / "failover_timeline.json"
    err_log = serving_dir / "nginx_error.log"
    if not tl_path.is_file() or not err_log.is_file() or not hb_path.is_file():
        return {"code": "K11", "status": MISSING, "detail": "Missing failover_timeline.json, nginx_error.log, or heartbeat.jsonl"}

    tl = json.loads(tl_path.read_text(encoding="utf-8"))
    for key in ("t0_utc", "stop_utc", "stopped_upstreams", "n_users"):
        if key not in tl or tl[key] is None:
            return {"code": "K11", "status": FAIL, "detail": f"failover_timeline.json missing '{key}'"}

    if int(tl["n_users"]) < 1:
        return {"code": "K11", "status": FAIL, "detail": f"failover_timeline.json invalid n_users={tl['n_users']}"}

    t0_epoch = parse_utc_iso(str(tl["t0_utc"])).timestamp()
    stop_epoch = parse_utc_iso(str(tl["stop_utc"])).timestamp()
    stop_offset = stop_epoch - t0_epoch
    if not (28.0 <= stop_offset <= 32.0):
        return {
            "code": "K11",
            "status": FAIL,
            "detail": f"failover stop_utc offset {stop_offset:.2f}s outside 30s +/- 2s",
        }

    end_90_epoch = t0_epoch + 90.0
    if tl.get("restart_utc") is not None:
        restart_epoch = parse_utc_iso(str(tl["restart_utc"])).timestamp()
        if restart_epoch < end_90_epoch:
            return {
                "code": "K11",
                "status": FAIL,
                "detail": f"failover restart_utc at +{restart_epoch - t0_epoch:.2f}s is before 90s",
            }

    stopped = [str(u).strip() for u in tl["stopped_upstreams"] if str(u).strip()]
    if not stopped:
        return {"code": "K11", "status": FAIL, "detail": "stopped_upstreams is empty"}
    for addr in stopped:
        m = UPSTREAM_ADDR_RE.match(addr)
        if not m or int(m.group(1)) not in GPU1_PORTS:
            return {
                "code": "K11",
                "status": FAIL,
                "detail": f"Invalid stopped_upstream '{addr}' (expected GPU 1 port 82xx)",
            }

    matched_err = False
    for line in err_log.read_text(encoding="utf-8", errors="replace").splitlines():
        if not any(target in line for target in stopped):
            continue
        if "connect()" not in line and "Connection refused" not in line and "upstream" not in line:
            continue
        m = NGINX_ERR_TS_RE.match(line)
        if not m:
            continue
        err_epoch = datetime.strptime(m.group(1), "%Y/%m/%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
        if (stop_epoch - 1.0) <= err_epoch <= (stop_epoch + 11.0):
            matched_err = True
            break

    if not matched_err:
        return {"code": "K11", "status": FAIL, "detail": "No GPU 1 connection error in nginx_error.log within 10s after stop_utc"}

    _, hbs = _read_heartbeats(hb_path)
    pre_window_mem: list[float] = []
    earlier_mem: list[float] = []
    after_mem: list[tuple[float, float]] = []
    gpu1_samples: list[tuple[float, float, float | None]] = []
    for hb in hbs:
        ts = parse_utc_iso(str(hb["ts_utc"])).timestamp()
        for gpu in hb.get("gpus", []):
            if int(gpu.get("index", -1)) == 1 and gpu.get("mem_used_mb") is not None:
                mem = float(gpu["mem_used_mb"])
                util = float(gpu["util_pct"]) if gpu.get("util_pct") is not None else None
                gpu1_samples.append((ts, mem, util))
                if t0_epoch <= ts <= stop_epoch:
                    pre_window_mem.append(mem)
                elif ts < t0_epoch:
                    earlier_mem.append(mem)
                elif stop_epoch < ts <= stop_epoch + 16.0:
                    after_mem.append((ts, mem))

    before_mem = pre_window_mem or earlier_mem
    if not before_mem or not after_mem:
        return {"code": "K11", "status": FAIL, "detail": "Missing GPU 1 heartbeat memory samples around stop_utc"}
    pre_stop_peak = max(before_mem)
    drop_ts, dropped_mem = min(after_mem, key=lambda pair: pair[1])
    if dropped_mem >= pre_stop_peak:
        return {
            "code": "K11",
            "status": FAIL,
            "detail": f"GPU 1 memory did not drop within 15s after stop_utc (before={pre_stop_peak}, after={dropped_mem})",
        }

    reopen_mem_limit = dropped_mem + max(50.0, 0.1 * (pre_stop_peak - dropped_mem))
    for ts, mem, _ in gpu1_samples:
        if drop_ts < ts < end_90_epoch and mem > reopen_mem_limit:
            return {
                "code": "K11",
                "status": FAIL,
                "detail": (
                    f"GPU 1 memory rose to {mem} MB at +{ts - t0_epoch:.1f}s "
                    f"(restarted before 90s; dropped={dropped_mem} MB)"
                ),
            }

    raw_path = serving_dir / "loadgen_raw.jsonl"
    if raw_path.is_file():
        for lineno, rec in enumerate(load_jsonl(raw_path), start=1):
            if rec.get("config") != "failover":
                continue
            if not rec.get("t_start") or int(rec.get("status") or 0) != 200:
                continue
            t_start_s = parse_utc_iso(str(rec["t_start"])).timestamp()
            if not (stop_epoch + 2.0 <= t_start_s < end_90_epoch):
                continue
            ups = _normalize_upstreams(rec.get("x_upstream"))
            if ups:
                m = UPSTREAM_ADDR_RE.match(ups[-1])
                if m and int(m.group(1)) in GPU1_PORTS:
                    return {
                        "code": "K11",
                        "status": FAIL,
                        "detail": (
                            f"loadgen_raw.jsonl:{lineno} served 200 via GPU 1 ({ups[-1]}) "
                            f"at +{t_start_s - t0_epoch:.1f}s before 90s"
                        ),
                    }

    access_log = serving_dir / "nginx_access.log"
    if access_log.is_file():
        for entry in _parse_nginx_access(access_log).values():
            if entry["status"] != 200:
                continue
            if not (stop_epoch + 2.0 <= entry["msec"] < end_90_epoch):
                continue
            ups = _normalize_upstreams(entry["upstream_addr"])
            if ups:
                m = UPSTREAM_ADDR_RE.match(ups[-1])
                if m and int(m.group(1)) in GPU1_PORTS:
                    return {
                        "code": "K11",
                        "status": FAIL,
                        "detail": (
                            f"nginx_access.log request {entry['request_id']} served 200 via GPU 1 ({ups[-1]}) "
                            f"at +{entry['msec'] - t0_epoch:.1f}s before 90s"
                        ),
                    }

    return {"code": "K11", "status": PASS, "detail": "Verified failover_timeline, stop at 30s+/-2s, no reopen <90s, nginx_error.log, and GPU 1 memory drop"}


FRAME_MAX_BYTES = 150 * 1024
FRAME_INTERVAL_MIN_S = 15.0
FRAME_INTERVAL_MAX_S = 25.0


def _extract_jpeg_com_json(path: Path) -> dict[str, Any] | None:
    """Extract optional JSON metadata embedded in a JPEG COM (0xFFFE) segment."""
    data = path.read_bytes()
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        return None
    pos = 2
    n = len(data)
    while pos + 4 <= n:
        if data[pos] != 0xFF:
            break
        while pos < n and data[pos] == 0xFF:
            pos += 1
        if pos >= n:
            break
        marker = data[pos]
        pos += 1
        if marker in (0xD8, 0xD9, 0x00) or (0xD0 <= marker <= 0xD7):
            continue
        if marker == 0xDA:  # SOS: image scan data follows
            break
        if pos + 2 > n:
            break
        seg_len = int.from_bytes(data[pos : pos + 2], "big")
        if seg_len < 2 or pos + seg_len > n:
            break
        payload = data[pos + 2 : pos + seg_len]
        if marker == 0xFE:
            text = payload.decode("utf-8", errors="ignore").strip()
            if text.startswith("{"):
                try:
                    obj = json.loads(text)
                    if isinstance(obj, dict):
                        return obj
                except ValueError:
                    pass
        pos += seg_len
    return None


def _load_frame_sidecar_meta(frames_dir: Path) -> dict[str, dict[str, Any]]:
    meta_map: dict[str, dict[str, Any]] = {}
    meta_jsonl = frames_dir / "frames_meta.jsonl"
    if meta_jsonl.is_file():
        for rec in load_jsonl(meta_jsonl):
            name = str(rec.get("frame") or rec.get("filename") or "").strip()
            if name:
                meta_map[name] = rec
    return meta_map


def _get_frame_meta(frame: Path, sidecar_map: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    if frame.name in sidecar_map:
        return sidecar_map[frame.name]
    side_json = frame.with_suffix(".json")
    if side_json.is_file():
        obj = json.loads(side_json.read_text(encoding="utf-8"))
        if isinstance(obj, dict):
            return obj
    return _extract_jpeg_com_json(frame)


def _check_k15_intervals(
    prefix: str,
    entries: list[tuple[int, float, dict[str, Any] | None, str]],
) -> str | None:
    """Verify sequence continuity and 20s (+/-5s) cadence for a frame prefix."""
    if not entries:
        return None
    entries.sort(key=lambda item: item[0])
    seq_nos = [item[0] for item in entries]
    if seq_nos != list(range(1, len(seq_nos) + 1)):
        return f"Non-contiguous {prefix} frame sequence numbers: {seq_nos[:10]}"

    for i in range(1, len(entries)):
        if entries[i][1] < entries[i - 1][1]:
            return f"Out-of-order heartbeat timestamps for {prefix} frames"

    # If frame metadata includes capture timestamps, validate exact 20s (+/-5s) and <=60s upload delay.
    meta_times: list[tuple[str, float, float]] = []
    for _, seen_ts, meta, fname in entries:
        if meta and meta.get("ts_utc"):
            frame_ts = parse_utc_iso(str(meta["ts_utc"])).timestamp()
            delay = seen_ts - frame_ts
            if delay < -5.0 or delay > 60.0:
                return f"Frame {fname} upload delay {delay:.1f}s outside [0, 60]s"
            meta_times.append((fname, frame_ts, seen_ts))

    if len(meta_times) == len(entries) and len(meta_times) >= 2:
        for i in range(1, len(meta_times)):
            delta = meta_times[i][1] - meta_times[i - 1][1]
            if not (FRAME_INTERVAL_MIN_S <= delta <= FRAME_INTERVAL_MAX_S):
                return (
                    f"Frame interval {meta_times[i - 1][0]}->{meta_times[i][0]} is "
                    f"{delta:.1f}s (expected 20s +/- 5s)"
                )
        return None

    # Validate intervals from heartbeat arrival timestamps (grouping frames sharing a 60s train beat).
    groups: list[tuple[float, list[str]]] = []
    for _, seen_ts, _, fname in entries:
        if groups and abs(seen_ts - groups[-1][0]) <= 0.001:
            groups[-1][1].append(fname)
        else:
            groups.append((seen_ts, [fname]))

    if prefix == "eval":
        for ts_val, names in groups:
            if len(names) > 1:
                return f"Multiple eval frames ({', '.join(names)}) arrived in same 5s heartbeat"
        for i in range(1, len(groups)):
            delta = groups[i][0] - groups[i - 1][0]
            if not (FRAME_INTERVAL_MIN_S <= delta <= FRAME_INTERVAL_MAX_S):
                return (
                    f"Eval frame interval {groups[i - 1][1][0]}->{groups[i][1][0]} is "
                    f"{delta:.1f}s (expected 20s +/- 5s)"
                )
        return None

    # Train phase: heartbeat can be every 20s (1 frame/beat) or 60s (up to 3-4 frames/beat).
    if len(groups[0][1]) > 4:
        return f"Too many train frames ({len(groups[0][1])}) in initial heartbeat"
    for i in range(1, len(groups)):
        delta = groups[i][0] - groups[i - 1][0]
        cnt = len(groups[i][1])
        if cnt > 4:
            return f"Too many train frames ({cnt}) in single heartbeat interval"
        per_frame = delta / cnt
        if not (FRAME_INTERVAL_MIN_S <= per_frame <= FRAME_INTERVAL_MAX_S):
            return (
                f"Train frame interval {groups[i - 1][1][-1]}->{groups[i][1][-1]} is "
                f"{per_frame:.1f}s/frame ({delta:.1f}s across {cnt} frame(s), expected 20s +/- 5s)"
            )
    return None


def _read_train_csv_rows(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with open(path, "r", newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            rows.append(dict(row))
    return rows


def _nearest_hb(hbs_with_ts: list[tuple[float, dict[str, Any]]], target_ts: float) -> dict[str, Any]:
    return min(hbs_with_ts, key=lambda pair: abs(pair[0] - target_ts))[1]


def _check_k15_log_consistency(
    *,
    by_prefix: dict[str, list[tuple[int, float, dict[str, Any] | None, str]]],
    hbs_with_ts: list[tuple[float, dict[str, Any]]],
    phase_windows: dict[str, tuple[float, float]],
    results_dir: Path | None,
) -> str | None:
    """Verify displayed metadata (if embedded/sidecar) and frame-phase telemetry agree with logs."""
    # Check GPU telemetry in heartbeats during train/eval frames.
    for prefix in ("train", "eval"):
        entries = by_prefix[prefix]
        if not entries:
            continue
        util_samples: list[float] = []
        for _, seen_ts, _, fname in entries:
            hb = _nearest_hb(hbs_with_ts, seen_ts)
            gpus = hb.get("gpus")
            if not isinstance(gpus, list) or not gpus:
                return f"Heartbeat near {fname} has no GPU telemetry"
            for gpu in gpus:
                if gpu.get("mem_used_mb") is not None and float(gpu["mem_used_mb"]) <= 0.0:
                    return f"Heartbeat near {fname} reports non-positive GPU memory {gpu.get('mem_used_mb')}"
                if gpu.get("util_pct") is not None:
                    util_samples.append(float(gpu["util_pct"]))
        if prefix == "train" and util_samples and all(u <= 0.0 for u in util_samples):
            return "All GPU util_pct values in train frame heartbeats are 0%"

    train_rows: list[tuple[float, dict[str, Any]]] = []
    val_rows: list[tuple[float, dict[str, Any]]] = []

    if results_dir is not None:
        train_log_path = results_dir / "train" / "train-log.csv"
        if by_prefix["train"] and train_log_path.is_file():
            raw_rows = _read_train_csv_rows(train_log_path)
            if not raw_rows:
                return "train-log.csv is empty while train timelapse frames exist"
            losses: list[float] = []
            for idx, row in enumerate(raw_rows, start=1):
                ts = parse_utc_iso(str(row["ts_utc"])).timestamp()
                loss = float(row["train_loss"])
                if not math.isfinite(loss) or loss < 0.0:
                    return f"train-log.csv row {idx} has invalid train_loss={row['train_loss']}"
                losses.append(loss)
                train_rows.append((ts, row))
                if "train" in phase_windows:
                    w_start, w_end = phase_windows["train"]
                    if not (w_start <= ts <= w_end):
                        return f"train-log.csv row {idx} ts_utc outside train frame phase"
            if len(losses) >= 3 and len(set(round(x, 6) for x in losses)) == 1:
                return f"train-log.csv train_loss is constant ({losses[0]}) across {len(losses)} steps"

        val_log_path = results_dir / "train" / "val-log.csv"
        if by_prefix["train"] and val_log_path.is_file():
            for idx, row in enumerate(_read_train_csv_rows(val_log_path), start=1):
                ts = parse_utc_iso(str(row["ts_utc"])).timestamp()
                v_loss = float(row["val_loss"])
                v_metric = float(row["val_metric"])
                if not (math.isfinite(v_loss) and math.isfinite(v_metric)):
                    return f"val-log.csv row {idx} has non-finite val_loss/val_metric"
                val_rows.append((ts, row))

        if by_prefix["eval"] and "eval" in phase_windows:
            ew_start, ew_end = phase_windows["eval"]
            for p_name in ("baseline_predictions.jsonl", "predictions.jsonl"):
                p_path = results_dir / "quality" / p_name
                if not p_path.is_file():
                    continue
                pred_times = [
                    parse_utc_iso(str(rec.get("t_recv") or rec.get("t_send"))).timestamp()
                    for rec in load_jsonl(p_path)
                    if rec.get("t_recv") or rec.get("t_send")
                ]
                if pred_times and not any((ew_start - 5.0) <= pt <= (ew_end + 60.0) for pt in pred_times):
                    return f"{p_name} timestamps fall completely outside eval frame phase"

    # Cross-check displayed values from embedded/sidecar frame metadata when available.
    for prefix in ("train", "eval"):
        for _, seen_ts, meta, fname in by_prefix[prefix]:
            if not meta:
                continue
            frame_ts = parse_utc_iso(str(meta["ts_utc"])).timestamp() if meta.get("ts_utc") else seen_ts
            if meta.get("phase") is not None and str(meta["phase"]) != prefix:
                return f"Frame {fname} displays phase='{meta['phase']}' != '{prefix}'"

            if meta.get("train_loss") is not None and train_rows:
                displayed_loss = float(meta["train_loss"])
                prior = [r for r in train_rows if r[0] <= frame_ts + 5.0] or train_rows
                nearest = max(prior, key=lambda pair: pair[0])[1]
                logged_loss = float(nearest["train_loss"])
                tol = max(0.05, 0.05 * abs(logged_loss))
                if abs(displayed_loss - logged_loss) > tol:
                    return (
                        f"Frame {fname} train_loss={displayed_loss} disagrees with "
                        f"train-log.csv ({logged_loss})"
                    )

            if meta.get("val_loss") is not None and val_rows:
                displayed_vloss = float(meta["val_loss"])
                prior_v = [r for r in val_rows if r[0] <= frame_ts + 5.0] or val_rows
                nearest_v = max(prior_v, key=lambda pair: pair[0])[1]
                logged_vloss = float(nearest_v["val_loss"])
                tol = max(0.05, 0.05 * abs(logged_vloss))
                if abs(displayed_vloss - logged_vloss) > tol:
                    return f"Frame {fname} val_loss={displayed_vloss} disagrees with val-log.csv ({logged_vloss})"

            hb = _nearest_hb(hbs_with_ts, frame_ts)
            hb_gpus = {int(g["index"]): g for g in hb.get("gpus", []) if g.get("index") is not None}
            if isinstance(meta.get("gpus"), list):
                for fg in meta["gpus"]:
                    idx = int(fg.get("index", 0))
                    hg = hb_gpus.get(idx)
                    if hg is None:
                        return f"Frame {fname} references missing GPU {idx} in heartbeat.jsonl"
                    if fg.get("util_pct") is not None and hg.get("util_pct") is not None:
                        if abs(float(fg["util_pct"]) - float(hg["util_pct"])) > 15.0:
                            return (
                                f"Frame {fname} GPU {idx} util={fg['util_pct']}% disagrees with "
                                f"heartbeat ({hg['util_pct']}%)"
                            )
            elif meta.get("gpu0_util") is not None and 0 in hb_gpus and hb_gpus[0].get("util_pct") is not None:
                if abs(float(meta["gpu0_util"]) - float(hb_gpus[0]["util_pct"])) > 15.0:
                    return (
                        f"Frame {fname} gpu0_util={meta['gpu0_util']}% disagrees with "
                        f"heartbeat ({hb_gpus[0]['util_pct']}%)"
                    )

    return None


def check_k15(hb_path: Path, frames_dir: Path, results_dir: Path | None = None) -> dict[str, Any]:
    if not hb_path.is_file() or not frames_dir.is_dir():
        return {"code": "K15", "status": MISSING, "detail": "Missing heartbeat.jsonl or timelapse/frames directory"}

    frames = sorted(p for p in frames_dir.iterdir() if p.is_file() and re.match(r"^(train|eval)_\d{4}\.jpg$", p.name))
    if not frames:
        return {"code": "K15", "status": MISSING, "detail": f"No train_XXXX.jpg / eval_XXXX.jpg frames in {frames_dir}"}

    _, hbs = _read_heartbeats(hb_path)
    hbs_with_ts: list[tuple[float, dict[str, Any]]] = []
    first_seen_by_hash: dict[str, tuple[float, str]] = {}
    phase_windows: dict[str, tuple[float, float]] = {}
    for phase in ("train", "eval"):
        idxs = [i for i, hb in enumerate(hbs) if hb.get("phase") == phase]
        if idxs:
            start_s = parse_utc_iso(str(hbs[idxs[0]]["ts_utc"])).timestamp()
            end_i = idxs[-1] + 1 if idxs[-1] + 1 < len(hbs) else idxs[-1]
            end_s = parse_utc_iso(str(hbs[end_i]["ts_utc"])).timestamp()
            phase_windows[phase] = (start_s, end_s + 60.0)

    for hb in hbs:
        ts_s = parse_utc_iso(str(hb["ts_utc"])).timestamp()
        hbs_with_ts.append((ts_s, hb))
        phase = str(hb.get("phase", ""))
        files = hb.get("files") or {}
        if isinstance(files, dict):
            for meta in files.values():
                if isinstance(meta, dict) and meta.get("sha256"):
                    digest = str(meta["sha256"]).lower()
                    if digest not in first_seen_by_hash:
                        first_seen_by_hash[digest] = (ts_s, phase)

    sidecar_map = _load_frame_sidecar_meta(frames_dir)
    by_prefix: dict[str, list[tuple[int, float, dict[str, Any] | None, str]]] = {"train": [], "eval": []}
    for frame in frames:
        if frame.stat().st_size > FRAME_MAX_BYTES:
            return {"code": "K15", "status": FAIL, "detail": f"Frame {frame.name} exceeds 150 KB limit"}
        prefix = frame.name.split("_", 1)[0]
        seq_no = int(frame.stem.split("_", 1)[1])
        digest = _sha256_file(frame).lower()
        if digest not in first_seen_by_hash:
            return {"code": "K15", "status": FAIL, "detail": f"Frame {frame.name} sha256 missing from heartbeat.jsonl"}
        seen_ts, _ = first_seen_by_hash[digest]
        if prefix in phase_windows:
            win_start, win_end = phase_windows[prefix]
            if not (win_start <= seen_ts <= win_end):
                return {"code": "K15", "status": FAIL, "detail": f"Frame {frame.name} appeared outside {prefix} phase"}
        frame_meta = _get_frame_meta(frame, sidecar_map)
        by_prefix[prefix].append((seq_no, seen_ts, frame_meta, frame.name))

    for prefix, entries in by_prefix.items():
        err = _check_k15_intervals(prefix, entries)
        if err:
            return {"code": "K15", "status": FAIL, "detail": err}

    log_err = _check_k15_log_consistency(
        by_prefix=by_prefix,
        hbs_with_ts=hbs_with_ts,
        phase_windows=phase_windows,
        results_dir=results_dir,
    )
    if log_err:
        return {"code": "K15", "status": FAIL, "detail": log_err}

    return {"code": "K15", "status": PASS, "detail": f"Verified {len(frames)} timelapse frames (20s+/-5s & log-consistent)"}


def run_all_checks(
    *,
    results_dir: Path,
    live_dir: Path,
    manifest_path: Path | None = None,
    frames_dir: Path | None = None,
    dataset_dir: Path | None = None,
    app_dir: Path | None = None,
    nonce: str | None = None,
    tag: str | None = None,
    recorder_sha256: str = OFFICIAL_RECORDER_SHA256,
) -> list[dict[str, Any]]:
    """Run all read-only K1, K2, K5, K6, K7, K8, K9, K10, K11, K15 checks without modifying any files."""
    hb_path = live_dir / "heartbeat.jsonl"
    resolved_manifest = manifest_path or (results_dir / "quality" / "manifest.csv")
    resolved_frames = frames_dir or (live_dir / "timelapse" / "frames")

    return [
        check_k1(hb_path, expected_recorder_sha256=recorder_sha256),
        check_k2(hb_path=hb_path, results_dir=results_dir, app_dir=app_dir, nonce=nonce, tag=tag),
        check_k5(hb_path, results_dir / "train"),
        check_k6(results_dir / "train" / "split.json", resolved_manifest, dataset_dir=dataset_dir),
        check_k7(results_dir),
        check_k8(results_dir),
        check_k9(results_dir, resolved_manifest),
        check_k10(results_dir / "serving"),
        check_k11(results_dir / "serving", hb_path),
        check_k15(hb_path, resolved_frames, results_dir=results_dir),
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only selfcheck for K1,K2,K5,K6,K7,K8,K9,K10,K11,K15")
    parser.add_argument("--results-dir", type=Path, default=Path.home() / "hw" / "results")
    parser.add_argument("--live-dir", type=Path, default=Path.home() / "evidence" / "evidence" / "live")
    parser.add_argument("--manifest", type=Path, default=None, help="Path to manifest.csv")
    parser.add_argument("--frames-dir", type=Path, default=None, help="Path to timelapse frames directory")
    parser.add_argument("--dataset-dir", type=Path, default=None, help="Optional dataset dir to check test leakage")
    parser.add_argument("--app-dir", type=Path, default=None, help="Optional app dir to check .env.example tag")
    parser.add_argument("--nonce", type=str, default=None, help="Expected NONCE")
    parser.add_argument("--tag", type=str, default=None, help="Expected STUDENT_TAG")
    parser.add_argument("--recorder-sha256", type=str, default=OFFICIAL_RECORDER_SHA256)
    parser.add_argument("--json", action="store_true", help="Print JSON output")
    args = parser.parse_args(argv)

    results = run_all_checks(
        results_dir=args.results_dir.expanduser().resolve(),
        live_dir=args.live_dir.expanduser().resolve(),
        manifest_path=args.manifest.expanduser().resolve() if args.manifest else None,
        frames_dir=args.frames_dir.expanduser().resolve() if args.frames_dir else None,
        dataset_dir=args.dataset_dir.expanduser().resolve() if args.dataset_dir else None,
        app_dir=args.app_dir.expanduser().resolve() if args.app_dir else None,
        nonce=args.nonce,
        tag=args.tag,
        recorder_sha256=args.recorder_sha256,
    )

    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        for row in results:
            print(f"{row['code']:<4} | {row['status']:<12} | {row['detail']}")

    return 1 if any(r["status"] == FAIL for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
