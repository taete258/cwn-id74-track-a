"""Evaluation metrics, ground-truth loading, and SiteGate status rules (R1-R4, G7)."""

from __future__ import annotations

import csv
import hashlib
import json
import os
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Iterable

import yaml

DEFAULT_TAG = "hw-74a-6q9pct"

COUNTED_CLASSES: dict[str, str] = {
    "Person": "P",
    "NO-Hardhat": "NH",
    "NO-Mask": "NM",
    "NO-Safety Vest": "NV",
}
ANSWER_KEYS = ("P", "NH", "NM", "NV")
VALID_STATUSES = ("OK", "WARN", "ALERT", "INVALID")


def resolve_tag(tag: str | None = None) -> str:
    """Resolve student/machine tag from argument, STUDENT_TAG env, or default."""
    if tag and tag.strip():
        return tag.strip()
    env_tag = os.environ.get("STUDENT_TAG", "").strip()
    return env_tag or DEFAULT_TAG


def resolve_nonce(nonce: str | None = None) -> str:
    """Resolve NONCE from argument or NONCE environment variable."""
    raw = nonce if nonce is not None else os.environ.get("NONCE")
    if not raw or not raw.strip():
        raise ValueError("NONCE is required (pass --nonce or set NONCE env var)")
    return raw.strip()


def compute_order(ids: Iterable[str], nonce: str) -> list[str]:
    """Sort item IDs deterministically using the homework NONCE formula."""
    if not isinstance(nonce, str) or not nonce.strip():
        raise ValueError("NONCE must be a non-empty string")
    clean_nonce = nonce.strip()
    return sorted(
        list(ids),
        key=lambda item_id: hashlib.sha256(f"{clean_nonce}:{item_id}".encode("utf-8")).hexdigest(),
    )


def _round_half_up(numerator: int, denominator: int, places: int) -> float:
    if denominator <= 0:
        return 0.0
    quant = Decimal("1" if places == 0 else f"0.{'0' * (places - 1)}1")
    value = (Decimal(numerator) / Decimal(denominator)).quantize(quant, rounding=ROUND_HALF_UP)
    return float(value)


def recompute_answer(raw: dict[str, Any], conf_threshold: float | None = None) -> dict[str, int]:
    """Recompute P/NH/NM/NV counts from raw detection boxes at conf_threshold."""
    if not isinstance(raw, dict):
        raise ValueError("raw must be a JSON object")
    thresh_raw = conf_threshold if conf_threshold is not None else raw.get("conf_threshold")
    if thresh_raw is None:
        raise ValueError("raw missing conf_threshold")
    thresh = float(thresh_raw)

    boxes = raw.get("boxes")
    if not isinstance(boxes, list):
        raise ValueError("raw.boxes must be a list")

    counts = {key: 0 for key in ANSWER_KEYS}
    for box in boxes:
        if not isinstance(box, dict):
            raise ValueError("each box in raw.boxes must be an object")
        conf = float(box["conf"])
        cls_name = str(box["cls"])
        if conf >= thresh:
            short_key = COUNTED_CLASSES.get(cls_name)
            if short_key is not None:
                counts[short_key] += 1
    return counts


def is_valid_answer(answer: Any) -> bool:
    """Return True if answer matches the SiteGate {P, NH, NM, NV} integer schema."""
    if not isinstance(answer, dict):
        return False
    if set(answer.keys()) != set(ANSWER_KEYS):
        return False
    for key in ANSWER_KEYS:
        val = answer.get(key)
        if isinstance(val, bool) or not isinstance(val, int) or val < 0 or val > 999:
            return False
    return True


def evaluate_status(answer: dict[str, int]) -> str:
    """Evaluate SiteGate status (INVALID > ALERT > WARN > OK) using integer arithmetic."""
    p = int(answer["P"])
    nh = int(answer["NH"])
    nm = int(answer["NM"])
    nv = int(answer["NV"])
    if p == 0 or p >= 16:
        return "INVALID"
    if nh >= 1 or nm >= 2 or (nv >= 1 and nv * 100 > 50 * p):
        return "ALERT"
    if nm == 1 or nv >= 1:
        return "WARN"
    return "OK"


def load_class_names(data_yaml_path: Path) -> list[str]:
    """Load ordered class names from a YOLO data.yaml file."""
    data = yaml.safe_load(data_yaml_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "names" not in data:
        raise ValueError(f"Invalid data.yaml (missing names): {data_yaml_path}")
    names = data["names"]
    if isinstance(names, list):
        return [str(n) for n in names]
    if isinstance(names, dict):
        return [str(names[k]) for k in sorted(names.keys(), key=lambda x: int(x))]
    raise ValueError(f"Unsupported names format in {data_yaml_path}")


def parse_yolo_label(label_path: Path | None, class_names: list[str]) -> dict[str, int]:
    """Parse a YOLO .txt label file into SiteGate {P, NH, NM, NV} ground-truth counts."""
    counts = {key: 0 for key in ANSWER_KEYS}
    if label_path is None or not label_path.is_file():
        return counts
    for line in label_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        cls_id = int(float(stripped.split()[0]))
        if 0 <= cls_id < len(class_names):
            short_key = COUNTED_CLASSES.get(class_names[cls_id])
            if short_key is not None:
                counts[short_key] += 1
    return counts


def find_val_split_dirs(dataset_dir: Path) -> tuple[Path, Path]:
    """Return (val_images_dir, val_labels_dir) inside a YOLO dataset directory."""
    for name in ("valid", "val"):
        img_dir = dataset_dir / name / "images"
        lbl_dir = dataset_dir / name / "labels"
        if img_dir.is_dir():
            return img_dir, lbl_dir
    raise FileNotFoundError(f"Neither valid/images nor val/images found in {dataset_dir}")


def load_val_truth_map(
    dataset_dir: Path,
    split_json_path: Path,
    data_yaml_path: Path | None = None,
) -> dict[str, dict[str, int]]:
    """Load {item_id: {P, NH, NM, NV}} ground truth for validation items from split.json."""
    split_data = json.loads(split_json_path.read_text(encoding="utf-8"))
    val_entries = split_data.get("val", [])
    if not isinstance(val_entries, list) or not val_entries:
        raise ValueError(f"split.json has empty or invalid 'val' list: {split_json_path}")

    yaml_path = data_yaml_path or (dataset_dir / "data.yaml")
    if not yaml_path.is_file():
        raise FileNotFoundError(f"data.yaml not found: {yaml_path}")
    class_names = load_class_names(yaml_path)

    _, val_labels_dir = find_val_split_dirs(dataset_dir)
    truth_map: dict[str, dict[str, int]] = {}
    for entry in val_entries:
        item_id = str(entry["id"])
        stem = Path(item_id).stem
        label_path = val_labels_dir / f"{stem}.txt"
        truth_map[item_id] = parse_yolo_label(label_path, class_names)
    return truth_map


def load_manifest(manifest_path: Path) -> list[dict[str, str]]:
    """Load hidden_eval manifest.csv rows with id and sha256."""
    if not manifest_path.is_file():
        raise FileNotFoundError(f"manifest.csv not found: {manifest_path}")
    rows: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    with open(manifest_path, "r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames or "id" not in reader.fieldnames or "sha256" not in reader.fieldnames:
            raise ValueError(f"manifest.csv must have 'id' and 'sha256' columns: {manifest_path}")
        for row in reader:
            item_id = (row.get("id") or "").strip()
            digest = (row.get("sha256") or "").strip().lower()
            if not item_id:
                raise ValueError(f"Empty id in manifest.csv: {manifest_path}")
            if item_id in seen_ids:
                raise ValueError(f"Duplicate id '{item_id}' in manifest.csv: {manifest_path}")
            seen_ids.add(item_id)
            rows.append({"id": item_id, "sha256": digest})
    if not rows:
        raise ValueError(f"manifest.csv is empty: {manifest_path}")
    return rows


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    """Read a JSONL file into a list of dicts."""
    if not path.is_file():
        raise FileNotFoundError(f"JSONL file not found: {path}")
    rows: list[dict[str, Any]] = []
    with open(path, "r", encoding="utf-8") as f:
        for lineno, line in enumerate(f, start=1):
            text = line.strip()
            if not text:
                continue
            try:
                obj = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON at {path}:{lineno}: {exc}") from exc
            if not isinstance(obj, dict):
                raise ValueError(f"Expected JSON object at {path}:{lineno}")
            rows.append(obj)
    return rows


def compute_metrics(
    records: Iterable[dict[str, Any]],
    *,
    truth_map: dict[str, dict[str, int]] | None = None,
    conf_threshold: float | None = None,
) -> dict[str, Any]:
    """Compute image-level NO-Hardhat precision/recall/F1 and status_agreement.

    Per PROBLEM.md section 6:
    - Positive truth image: truth["NH"] >= 1
    - Positive pred image: answer is not None and answer["NH"] >= 1
    - Rows with answer=None count as negative prediction and status mismatch.
    """
    n = 0
    pos_truth = 0
    pos_pred = 0
    tp = 0
    fp = 0
    fn = 0
    tn = 0
    status_matches = 0
    errors = 0

    for rec in records:
        n += 1
        item_id = rec.get("id")
        truth = rec.get("truth")
        if truth is None and truth_map is not None and item_id is not None:
            truth = truth_map.get(str(item_id))
        if not is_valid_answer(truth):
            raise ValueError(f"Missing or invalid truth for item '{item_id}'")

        truth_pos = int(truth["NH"]) >= 1
        if truth_pos:
            pos_truth += 1

        answer = rec.get("answer")
        has_error = rec.get("error") is not None
        if conf_threshold is not None and not has_error and isinstance(rec.get("raw"), dict) and "boxes" in rec["raw"]:
            answer = recompute_answer(rec["raw"], conf_threshold=conf_threshold)

        if has_error or not is_valid_answer(answer):
            errors += 1
            pred_pos = False
            status_match = False
        else:
            pred_pos = int(answer["NH"]) >= 1
            if pred_pos:
                pos_pred += 1
            status_match = evaluate_status(answer) == evaluate_status(truth)

        if status_match:
            status_matches += 1

        if truth_pos and pred_pos:
            tp += 1
        elif not truth_pos and pred_pos:
            fp += 1
        elif truth_pos and not pred_pos:
            fn += 1
        else:
            tn += 1

    recall = _round_half_up(tp, tp + fn, 3)
    precision = _round_half_up(tp, tp + fp, 3)
    f1 = _round_half_up(2 * tp, 2 * tp + fp + fn, 3)
    agreement = _round_half_up(status_matches * 100, n, 1)

    return {
        "n": n,
        "pos_truth": pos_truth,
        "pos_pred": pos_pred,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "errors": errors,
        "status_matches": status_matches,
        "recall_no_hardhat": recall,
        "precision_no_hardhat": precision,
        "f1_no_hardhat": f1,
        "status_agreement": agreement,
    }
