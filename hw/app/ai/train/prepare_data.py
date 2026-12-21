#!/usr/bin/env python3
"""Download and validate the SiteGate YOLO11s dataset without touching the test set."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

import yaml

from common import (
    EXPECTED_TRAIN_COUNT,
    EXPECTED_VAL_COUNT,
    ROBOFLOW_PROJECT,
    ROBOFLOW_VERSION,
    ROBOFLOW_WORKSPACE,
    get_tag,
    resolve_results_dir,
    sha256_file,
)

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}

SMOKE_CLASS_NAMES = [
    "Hardhat",
    "Mask",
    "NO-Hardhat",
    "NO-Mask",
    "NO-Safety Vest",
    "Person",
    "Safety Cone",
    "Safety Vest",
    "machinery",
    "vehicle",
]


def _list_images(images_dir: Path) -> list[Path]:
    if not images_dir.is_dir():
        raise FileNotFoundError(f"Images directory not found: {images_dir}")
    files = [p for p in images_dir.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTS]
    return sorted(files, key=lambda p: p.name)


def _find_split_dirs(dataset_dir: Path) -> tuple[Path, Path]:
    train_images = dataset_dir / "train" / "images"
    for val_name in ("valid", "val"):
        candidate = dataset_dir / val_name / "images"
        if candidate.is_dir():
            return train_images, candidate
    raise FileNotFoundError(f"Could not find valid/images or val/images under {dataset_dir}")


def _parse_class_names(data_yaml: dict[str, Any]) -> list[str]:
    names = data_yaml.get("names")
    if isinstance(names, list):
        return [str(n) for n in names]
    if isinstance(names, dict):
        return [str(names[k]) for k in sorted(names.keys(), key=lambda x: int(x))]
    raise ValueError("data.yaml missing valid 'names' field")


def _count_split_stats(images: list[Path], num_classes: int) -> dict[str, Any]:
    labels_dir = images[0].parent.parent / "labels" if images else None
    box_counts = [0] * num_classes
    img_counts = [0] * num_classes
    empty_images = 0
    total_boxes = 0

    for img_path in images:
        label_path = labels_dir / f"{img_path.stem}.txt" if labels_dir else None
        if label_path is None or not label_path.is_file():
            empty_images += 1
            continue
        classes_in_img: set[int] = set()
        lines = label_path.read_text(encoding="utf-8").splitlines()
        img_has_box = False
        for line in lines:
            stripped = line.strip()
            if not stripped:
                continue
            cls_id = int(float(stripped.split()[0]))
            if 0 <= cls_id < num_classes:
                box_counts[cls_id] += 1
                classes_in_img.add(cls_id)
                total_boxes += 1
                img_has_box = True
        if not img_has_box:
            empty_images += 1
        for cls_id in classes_in_img:
            img_counts[cls_id] += 1

    return {
        "total_images": len(images),
        "empty_images": empty_images,
        "total_boxes": total_boxes,
        "box_counts": box_counts,
        "img_counts": img_counts,
    }


def _build_split_entries(images: list[Path]) -> list[dict[str, str]]:
    return [{"id": p.name, "sha256": sha256_file(p)} for p in images]


def _write_data_card(
    out_path: Path,
    *,
    tag: str,
    class_names: list[str],
    train_stats: dict[str, Any],
    val_stats: dict[str, Any],
    smoke: bool,
) -> None:
    lines = [
        "# DATA-CARD",
        "",
        f"- **Tag:** `{tag}`",
        f"- **Dataset:** `{ROBOFLOW_WORKSPACE}/{ROBOFLOW_PROJECT}` v{ROBOFLOW_VERSION}",
        f"- **Mode:** `{'smoke' if smoke else 'full'}`",
        f"- **Train Images:** {train_stats['total_images']} (Total boxes: {train_stats['total_boxes']}, Empty: {train_stats['empty_images']})",
        f"- **Val Images:** {val_stats['total_images']} (Total boxes: {val_stats['total_boxes']}, Empty: {val_stats['empty_images']})",
        "- **Test Set:** Not accessed or read (strictly excluded).",
        "",
        "## Per-Class Distribution (10 Classes)",
        "",
        "| Class ID | Class Name | Train Images | Train Boxes | Val Images | Val Boxes |",
        "|---:|---|---:|---:|---:|---:|",
    ]
    for idx, name in enumerate(class_names):
        lines.append(
            f"| {idx} | `{name}` | "
            f"{train_stats['img_counts'][idx]} | {train_stats['box_counts'][idx]} | "
            f"{val_stats['img_counts'][idx]} | {val_stats['box_counts'][idx]} |"
        )
    lines.append("")
    out_path.write_text("\n".join(lines), encoding="utf-8")


def _create_smoke_dataset(dataset_dir: Path, n_train: int = 8, n_val: int = 4) -> None:
    from PIL import Image

    if dataset_dir.exists():
        shutil.rmtree(dataset_dir)
    for split, count in (("train", n_train), ("valid", n_val)):
        img_dir = dataset_dir / split / "images"
        lbl_dir = dataset_dir / split / "labels"
        img_dir.mkdir(parents=True, exist_ok=True)
        lbl_dir.mkdir(parents=True, exist_ok=True)
        for i in range(count):
            img_path = img_dir / f"smoke_{split}_{i:03d}.jpg"
            img = Image.new("RGB", (128, 128), color=(40 + i * 10, 80, 120))
            img.save(img_path, format="JPEG")
            cls_a = i % len(SMOKE_CLASS_NAMES)
            cls_b = (i + 2) % len(SMOKE_CLASS_NAMES)
            lbl_path = lbl_dir / f"smoke_{split}_{i:03d}.txt"
            lbl_path.write_text(
                f"{cls_a} 0.300000 0.300000 0.250000 0.250000\n"
                f"{cls_b} 0.700000 0.700000 0.250000 0.250000\n",
                encoding="utf-8",
            )

    data_cfg = {
        "path": str(dataset_dir.resolve()),
        "train": "train/images",
        "val": "valid/images",
        "nc": len(SMOKE_CLASS_NAMES),
        "names": SMOKE_CLASS_NAMES,
    }
    (dataset_dir / "data.yaml").write_text(yaml.safe_dump(data_cfg, sort_keys=False), encoding="utf-8")


def _download_roboflow_dataset(dataset_dir: Path) -> None:
    api_key = os.environ.get("ROBOFLOW_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("ROBOFLOW_API_KEY environment variable is required")
    from roboflow import Roboflow  # type: ignore

    dataset_dir.mkdir(parents=True, exist_ok=True)
    rf = Roboflow(api_key=api_key)
    project = rf.workspace(ROBOFLOW_WORKSPACE).project(ROBOFLOW_PROJECT)
    version = project.version(ROBOFLOW_VERSION)
    # roboflow silently skips the download when location already exists (we mkdir it above)
    version.download("yolov11", location=str(dataset_dir), overwrite=True)


def _write_train_only_yaml(dataset_dir: Path, train_images: Path, val_images: Path, class_names: list[str]) -> None:
    """Write a train/val-only YAML for Ultralytics so the test split is never referenced."""
    train_only = {
        "path": str(dataset_dir.resolve()),
        "train": str(train_images.relative_to(dataset_dir)),
        "val": str(val_images.relative_to(dataset_dir)),
        "nc": len(class_names),
        "names": class_names,
    }
    (dataset_dir / "data_train_val.yaml").write_text(yaml.safe_dump(train_only, sort_keys=False), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare SiteGate dataset for YOLO11s training")
    parser.add_argument("--dataset-dir", type=Path, default=None, help="Dataset directory")
    parser.add_argument("--results-dir", type=Path, default=None, help="Output directory for train artifacts")
    parser.add_argument("--tag", type=str, default=None, help="Student/machine tag")
    parser.add_argument("--skip-download", action="store_true", help="Use existing dataset-dir without downloading")
    parser.add_argument("--smoke", action="store_true", help="Generate tiny synthetic dataset for rehearsal")
    args = parser.parse_args()

    tag = get_tag(args.tag)
    results_dir = resolve_results_dir(args.results_dir, smoke=args.smoke)
    results_dir.mkdir(parents=True, exist_ok=True)

    if args.dataset_dir is not None:
        dataset_dir = args.dataset_dir.expanduser().resolve()
    elif args.smoke:
        dataset_dir = (results_dir.parent / "smoke_dataset").resolve()
    else:
        dataset_dir = (Path.home() / "hw" / "datasets" / "construction-site-safety-28").resolve()

    if args.smoke:
        _create_smoke_dataset(dataset_dir)
        expected_train, expected_val = 8, 4
    else:
        if not args.skip_download:
            _download_roboflow_dataset(dataset_dir)
        expected_train, expected_val = EXPECTED_TRAIN_COUNT, EXPECTED_VAL_COUNT

    data_yaml_path = dataset_dir / "data.yaml"
    if not data_yaml_path.is_file():
        raise FileNotFoundError(f"data.yaml not found in {dataset_dir}")

    data_yaml = yaml.safe_load(data_yaml_path.read_text(encoding="utf-8"))
    class_names = _parse_class_names(data_yaml)
    if len(class_names) != 10:
        raise RuntimeError(f"Expected 10 classes in data.yaml, found {len(class_names)}")

    train_images_dir, val_images_dir = _find_split_dirs(dataset_dir)
    train_images = _list_images(train_images_dir)
    val_images = _list_images(val_images_dir)

    if len(train_images) != expected_train:
        raise RuntimeError(f"Train image count mismatch: expected {expected_train}, got {len(train_images)}")
    if len(val_images) != expected_val:
        raise RuntimeError(f"Val image count mismatch: expected {expected_val}, got {len(val_images)}")

    split_payload = {
        "tag": tag,
        "dataset": f"{ROBOFLOW_WORKSPACE}/{ROBOFLOW_PROJECT}-v{ROBOFLOW_VERSION}",
        "train": _build_split_entries(train_images),
        "val": _build_split_entries(val_images),
    }
    (results_dir / "split.json").write_text(json.dumps(split_payload, indent=2), encoding="utf-8")

    train_stats = _count_split_stats(train_images, len(class_names))
    val_stats = _count_split_stats(val_images, len(class_names))
    _write_data_card(
        results_dir / "DATA-CARD.md",
        tag=tag,
        class_names=class_names,
        train_stats=train_stats,
        val_stats=val_stats,
        smoke=args.smoke,
    )

    shutil.copy2(data_yaml_path, results_dir / "data.yaml")
    _write_train_only_yaml(dataset_dir, train_images_dir, val_images_dir, class_names)

    print(
        f"Prepared dataset ({'smoke' if args.smoke else 'full'}): "
        f"train={len(train_images)}, val={len(val_images)}, results={results_dir}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
