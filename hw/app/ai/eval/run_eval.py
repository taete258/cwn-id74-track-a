#!/usr/bin/env python3
"""Run async evaluation against NGINX (/v1/detect) for validation or hidden_eval splits."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

EVAL_DIR = Path(__file__).resolve().parent
if str(EVAL_DIR) not in sys.path:
    sys.path.insert(0, str(EVAL_DIR))

from metrics import (  # noqa: E402
    compute_metrics,
    compute_order,
    find_val_split_dirs,
    is_valid_answer,
    load_jsonl,
    load_manifest,
    load_val_truth_map,
    resolve_nonce,
    resolve_tag,
)


def utc_now_iso() -> str:
    """Return current UTC timestamp formatted to milliseconds (YYYY-MM-DDTHH:MM:SS.mmmZ)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def sha256_file(path: Path, chunk_size: int = 1 << 20) -> str:
    """Compute SHA-256 hex digest of a file."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def resolve_api_key(api_key: str | None = None, key_file: Path | None = None) -> str:
    """Resolve API key from CLI arg, env vars, or key file without hardcoding secrets."""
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


def resolve_item_path(images_dir: Path, item_id: str) -> Path:
    """Locate an image file in images_dir by exact id or id + image extension."""
    direct = images_dir / item_id
    if direct.is_file():
        return direct
    for ext in (".jpg", ".jpeg", ".png", ".JPG", ".JPEG", ".PNG", ".webp", ".bmp"):
        candidate = images_dir / f"{item_id}{ext}"
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(f"Image file for id '{item_id}' not found under {images_dir}")


def _guess_mime(path: Path) -> str:
    return "image/png" if path.suffix.lower() == ".png" else "image/jpeg"


def _prepare_items(
    *,
    split: str,
    nonce: str,
    manifest_path: Path | None,
    images_dir: Path | None,
    split_json_path: Path | None,
    dataset_dir: Path | None,
    data_yaml_path: Path | None,
    verify_sha256: bool,
) -> list[tuple[str, Path, dict[str, int] | None]]:
    if split == "hidden":
        if manifest_path is None:
            manifest_path = Path.home() / "hw" / "hidden_eval" / "manifest.csv"
        manifest_path = manifest_path.expanduser().resolve()
        manifest_rows = load_manifest(manifest_path)
        resolved_images = (images_dir or manifest_path.parent).expanduser().resolve()

        by_id: dict[str, tuple[Path, str]] = {}
        for row in manifest_rows:
            item_id = row["id"]
            img_path = resolve_item_path(resolved_images, item_id)
            if verify_sha256 and row["sha256"]:
                actual = sha256_file(img_path)
                if actual != row["sha256"]:
                    raise ValueError(
                        f"SHA-256 mismatch for '{item_id}' ({img_path}): expected {row['sha256']}, got {actual}"
                    )
            by_id[item_id] = (img_path, row["sha256"])

        ordered_ids = compute_order(by_id.keys(), nonce)
        return [(item_id, by_id[item_id][0], None) for item_id in ordered_ids]

    if split == "val":
        if split_json_path is None:
            split_json_path = Path.home() / "hw" / "results" / "train" / "split.json"
        split_json_path = split_json_path.expanduser().resolve()
        if dataset_dir is None:
            dataset_dir = Path.home() / "hw" / "datasets" / "construction-site-safety-28"
        dataset_dir = dataset_dir.expanduser().resolve()

        val_images_dir, _ = find_val_split_dirs(dataset_dir)
        truth_map = load_val_truth_map(dataset_dir, split_json_path, data_yaml_path=data_yaml_path)
        split_data = json.loads(split_json_path.read_text(encoding="utf-8"))
        val_entries = split_data.get("val", [])
        by_id_val: dict[str, Path] = {}
        for entry in val_entries:
            item_id = str(entry["id"])
            img_path = resolve_item_path(val_images_dir, item_id)
            if verify_sha256 and entry.get("sha256"):
                actual = sha256_file(img_path)
                if actual != str(entry["sha256"]).lower():
                    raise ValueError(f"SHA-256 mismatch for val '{item_id}': {actual}")
            by_id_val[item_id] = img_path

        ordered_ids = compute_order(by_id_val.keys(), nonce)
        return [(item_id, by_id_val[item_id], truth_map[item_id]) for item_id in ordered_ids]

    raise ValueError(f"Unsupported split '{split}'; expected 'hidden' or 'val'")


def _validate_output_target(output_path: Path, *, append: bool, model: str, item_ids: list[str]) -> None:
    if not output_path.exists():
        return
    if not append:
        raise FileExistsError(
            f"Refusing to overwrite existing output file: {output_path} (pass --append only to add another model)"
        )
    existing = load_jsonl(output_path)
    existing_keys = {(str(r.get("id")), str(r.get("model"))) for r in existing}
    overlap = [item_id for item_id in item_ids if (item_id, model) in existing_keys]
    if overlap:
        raise FileExistsError(
            f"Refusing to append duplicate (id, model={model}) entries to {output_path}: {overlap[:3]}"
        )


def _parse_response(resp: httpx.Response) -> tuple[dict[str, Any], dict[str, int] | None, str | None]:
    if resp.status_code != 200:
        detail = resp.text.strip()[:200]
        return {}, None, f"http_{resp.status_code}: {detail}" if detail else f"http_{resp.status_code}"
    try:
        payload = resp.json()
    except ValueError as exc:
        return {}, None, f"invalid_json: {exc}"
    if not isinstance(payload, dict):
        return {}, None, "invalid_response_type"
    raw = payload.get("raw")
    answer = payload.get("answer")
    if not isinstance(raw, dict) or not isinstance(raw.get("boxes"), list):
        return raw if isinstance(raw, dict) else {}, None, "invalid_raw_schema"
    if not is_valid_answer(answer):
        return raw, None, "invalid_answer_schema"
    return raw, answer, None


async def evaluate_items(
    *,
    items: list[tuple[str, Path, dict[str, int] | None]],
    output_path: Path,
    url: str,
    api_key: str,
    tag: str,
    model: str,
    split: str,
    concurrency: int = 4,
    timeout_s: float = 60.0,
    append: bool = False,
) -> list[dict[str, Any]]:
    """Send 1 request per item concurrently (no retries) and append each JSONL line immediately."""
    if concurrency < 1:
        raise ValueError("concurrency must be >= 1")
    _validate_output_target(output_path, append=append, model=model, item_ids=[item[0] for item in items])

    output_path.parent.mkdir(parents=True, exist_ok=True)
    detect_url = url.rstrip("/") + "/v1/detect"

    queue: asyncio.Queue[tuple[str, Path, dict[str, int] | None] | None] = asyncio.Queue()
    for item in items:
        queue.put_nowait(item)
    for _ in range(concurrency):
        queue.put_nowait(None)

    write_lock = asyncio.Lock()
    results: list[dict[str, Any]] = []
    limits = httpx.Limits(max_connections=max(8, concurrency + 4), max_keepalive_connections=max(8, concurrency + 4))
    headers = {"Authorization": f"Bearer {api_key}"}

    with open(output_path, "a" if append else "w", encoding="utf-8") as fh:
        async with httpx.AsyncClient(timeout=httpx.Timeout(timeout_s), limits=limits) as client:

            async def worker() -> None:
                while True:
                    entry = await queue.get()
                    if entry is None:
                        return
                    item_id, img_path, truth = entry
                    img_bytes = img_path.read_bytes()
                    mime = _guess_mime(img_path)

                    t_send = utc_now_iso()
                    status = 0
                    request_id: str | None = None
                    x_upstream: str | None = None
                    raw: dict[str, Any] = {}
                    answer: dict[str, int] | None = None
                    error: str | None = None

                    try:
                        async with asyncio.timeout(timeout_s):
                            resp = await client.post(
                                detect_url,
                                headers=headers,
                                files={"file": (img_path.name, img_bytes, mime)},
                            )
                        t_recv = utc_now_iso()
                        status = int(resp.status_code)
                        request_id = resp.headers.get("X-Request-Id") or None
                        x_upstream = resp.headers.get("X-Upstream") or None
                        raw, answer, error = _parse_response(resp)
                    except (TimeoutError, httpx.TimeoutException):
                        t_recv = utc_now_iso()
                        error = "timeout"
                    except httpx.HTTPError as exc:
                        t_recv = utc_now_iso()
                        error = f"{type(exc).__name__}: {exc}"

                    record: dict[str, Any] = {
                        "tag": tag,
                        "id": item_id,
                        "model": model,
                        "request_id": request_id,
                        "x_upstream": x_upstream,
                        "t_send": t_send,
                        "t_recv": t_recv,
                        "status": status,
                        "raw": raw,
                        "answer": answer if error is None else None,
                    }
                    if split == "val":
                        record["truth"] = truth
                    record["error"] = error

                    line = json.dumps(record, ensure_ascii=False)
                    async with write_lock:
                        fh.write(line + "\n")
                        fh.flush()
                        results.append(record)

            await asyncio.gather(*(worker() for _ in range(concurrency)))

    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate SiteGate predictions via NGINX /v1/detect")
    parser.add_argument("--split", choices=("hidden", "val"), required=True, help="Evaluation split")
    parser.add_argument("--model", choices=("baseline", "trained"), required=True, help="Model variant label")
    parser.add_argument("--output", type=Path, default=None, help="Output JSONL path")
    parser.add_argument("--manifest", type=Path, default=None, help="Path to hidden_eval/manifest.csv")
    parser.add_argument("--images-dir", type=Path, default=None, help="Directory with hidden_eval images")
    parser.add_argument("--split-json", type=Path, default=None, help="Path to split.json (val split)")
    parser.add_argument("--dataset-dir", type=Path, default=None, help="Dataset directory (val split)")
    parser.add_argument("--data-yaml", type=Path, default=None, help="Optional data.yaml override (val split)")
    parser.add_argument("--url", type=str, default="http://127.0.0.1:8080", help="NGINX base URL")
    parser.add_argument("--api-key", type=str, default=None, help="Bearer API key")
    parser.add_argument("--key-file", type=Path, default=None, help="Path to ai_key.env")
    parser.add_argument("--nonce", type=str, default=None, help="Homework NONCE")
    parser.add_argument("--tag", type=str, default=None, help="Student/machine tag")
    parser.add_argument("--concurrency", type=int, default=4, help="Concurrent requests (default: 4)")
    parser.add_argument("--timeout", type=float, default=60.0, help="Per-request timeout in seconds")
    parser.add_argument("--append", action="store_true", help="Append another model to existing JSONL")
    parser.add_argument("--no-verify-sha256", action="store_true", help="Skip SHA-256 verification before sending")
    args = parser.parse_args(argv)

    if args.output is not None:
        output_path = args.output.expanduser().resolve()
    elif args.split == "val":
        output_path = (Path.home() / "hw" / "results" / "train" / "val_predictions.jsonl").resolve()
    elif args.model == "baseline":
        output_path = (Path.home() / "hw" / "results" / "quality" / "baseline_predictions.jsonl").resolve()
    else:
        output_path = (Path.home() / "hw" / "results" / "quality" / "predictions.jsonl").resolve()

    nonce = resolve_nonce(args.nonce)
    tag = resolve_tag(args.tag)
    api_key = resolve_api_key(args.api_key, args.key_file)

    items = _prepare_items(
        split=args.split,
        nonce=nonce,
        manifest_path=args.manifest,
        images_dir=args.images_dir,
        split_json_path=args.split_json,
        dataset_dir=args.dataset_dir,
        data_yaml_path=args.data_yaml,
        verify_sha256=not args.no_verify_sha256,
    )

    records = asyncio.run(
        evaluate_items(
            items=items,
            output_path=output_path,
            url=args.url,
            api_key=api_key,
            tag=tag,
            model=args.model,
            split=args.split,
            concurrency=args.concurrency,
            timeout_s=args.timeout,
            append=args.append,
        )
    )

    err_count = sum(1 for r in records if r["error"] is not None)
    summary = f"Evaluated {len(records)} items ({args.split}/{args.model}) -> {output_path} | errors={err_count}"
    if args.split == "val" and records:
        metrics = compute_metrics(records)
        summary += (
            f" | f1_no_hardhat={metrics['f1_no_hardhat']:.3f}"
            f" recall={metrics['recall_no_hardhat']:.3f}"
            f" precision={metrics['precision_no_hardhat']:.3f}"
            f" status_agreement={metrics['status_agreement']:.1f}%"
        )
    print(summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
