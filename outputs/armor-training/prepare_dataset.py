# SPDX-License-Identifier: AGPL-3.0-only
"""检查合成数据，统一关键点顺序，并按原始视频名称划分训练与验证数据。"""

import ast
from collections import Counter
from itertools import combinations
import json
from pathlib import Path
import random
import re
import shutil

import cv2
import numpy as np
import yaml


OUTPUT = Path(__file__).resolve().parent
WORKSPACE = OUTPUT.parents[1]
CONVERTER = WORKSPACE / "external" / "ArmorDatasetConverter"
DATASET = OUTPUT / "dataset"
CANONICAL_POINTS = [[0, 0], [1, 0], [1, 1], [0, 1], [0.5, 0.5]]
CLASS_NAMES = ["pattern_0", "pattern_1", "pattern_2"]


def converter_constants():
    tree = ast.parse((CONVERTER / "main.py").read_text(encoding="utf-8"))
    constants = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in {"SEED", "VAL_RATIO"}:
                    constants[target.id] = ast.literal_eval(node.value)
    return constants


def load_records():
    config = yaml.safe_load((CONVERTER / "armor/config.yaml").read_text(encoding="utf-8"))
    point_orders = {}
    for candidate in config["paste_candidates"]:
        points = np.asarray(candidate["keypoints"], dtype=float)
        order = [int(np.flatnonzero(np.all(np.isclose(points, point), axis=1))[0])
                 for point in CANONICAL_POINTS]
        point_orders[candidate["type"]] = order

    constants = converter_constants()
    inputs = sorted(path for path in (CONVERTER / "input").iterdir()
                    if path.suffix.lower() in {".jpg", ".jpeg", ".png", ".bmp"})
    validation_count = round(len(inputs) * constants["VAL_RATIO"])
    training_indices = set(random.Random(constants["SEED"]).sample(
        range(len(inputs)), len(inputs) - validation_count))
    split_counts = Counter()
    records = []
    for index, original in enumerate(inputs):
        old_split = "train" if index in training_indices else "val"
        image_path = CONVERTER / "output/images" / old_split / f"{split_counts[old_split]:06d}.jpg"
        label_path = CONVERTER / "output/labels" / old_split / f"{split_counts[old_split]:06d}.txt"
        split_counts[old_split] += 1
        image = cv2.imread(str(image_path))
        original_image = cv2.imread(str(original))
        if image is None or original_image is None or image.shape != original_image.shape:
            raise ValueError(f"图片无法读取或尺寸不一致：{image_path}")
        objects = []
        for line in label_path.read_text(encoding="utf-8").splitlines():
            values = np.asarray([float(part) for part in line.split()])
            if len(values) != 20 or not np.isfinite(values).all():
                raise ValueError(f"标签字段错误：{label_path}")
            class_id = int(values[0])
            if values[0] != class_id or class_id not in point_orders:
                raise ValueError(f"标签类别错误：{label_path}")
            points = values[5:].reshape(5, 3)[point_orders[class_id]]
            coordinates = np.concatenate([values[1:5], points[:, :2].reshape(-1)])
            if np.min(coordinates) < 0 or np.max(coordinates) > 1:
                raise ValueError(f"标签坐标超出范围：{label_path}")
            objects.append({"class_id": class_id, "bbox": values[1:5].tolist(),
                            "points": points.tolist()})
        records.append({"source": original.name, "group": re.sub(r"_f\d+$", "", original.stem),
                        "image": image_path, "label": label_path, "objects": objects})
    return records


def validation_groups(records):
    groups = sorted({record["group"] for record in records})
    totals = Counter(obj["class_id"] for record in records for obj in record["objects"])
    target_count = max(3, round(len(records) * 0.2))
    choices = []
    for size in range(1, len(groups)):
        for selected in combinations(groups, size):
            selected_set = set(selected)
            selected_records = [record for record in records if record["group"] in selected_set]
            if not 3 <= len(selected_records) <= 7:
                continue
            counts = Counter(obj["class_id"] for record in selected_records for obj in record["objects"])
            if any(counts[class_id] < 1 or totals[class_id] - counts[class_id] < 2
                   for class_id in range(len(CLASS_NAMES))):
                continue
            imbalance = sum(abs(counts[class_id] / totals[class_id] - 0.2)
                            for class_id in range(len(CLASS_NAMES)))
            score = (abs(len(selected_records) - target_count), imbalance, len(selected), selected)
            choices.append((score, selected_set))
    if not choices:
        raise ValueError("现有图片无法组成覆盖全部类别的视频分组验证集")
    return min(choices, key=lambda choice: choice[0])[1]


def main():
    if DATASET.exists():
        raise FileExistsError(f"数据集已经存在：{DATASET}")
    records = load_records()
    held_out = validation_groups(records)
    for split in ("train", "val"):
        (DATASET / "images" / split).mkdir(parents=True)
        (DATASET / "labels" / split).mkdir(parents=True)
    image_counts = Counter()
    object_counts = {"train": Counter(), "val": Counter()}
    manifest = []
    for record in records:
        split = "val" if record["group"] in held_out else "train"
        stem = Path(record["source"]).stem
        shutil.copy2(record["image"], DATASET / "images" / split / f"{stem}.jpg")
        lines = []
        for obj in record["objects"]:
            numbers = obj["bbox"] + [value for point in obj["points"] for value in point]
            lines.append(str(obj["class_id"]) + " " + " ".join(f"{value:.6f}" for value in numbers))
            object_counts[split][obj["class_id"]] += 1
        (DATASET / "labels" / split / f"{stem}.txt").write_text(
            "\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        image_counts[split] += 1
        manifest.append({"source": record["source"], "source_group": record["group"],
                         "split": split, "converter_image": str(record["image"]),
                         "object_count": len(record["objects"])})
    config = {"path": str(DATASET), "train": "images/train", "val": "images/val",
              "names": CLASS_NAMES, "kpt_shape": [5, 3], "flip_idx": [1, 0, 3, 2, 4]}
    (DATASET / "data.yaml").write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    summary = {"images": dict(image_counts), "objects": {key: dict(value) for key, value in object_counts.items()},
               "validation_groups": sorted(held_out), "keypoint_order": ["top_left", "top_right", "bottom_right", "bottom_left", "center"],
               "records": manifest,
               "limitations": "全部素材为占位图案合成图；视频来源按文件名前缀推断，不代表真实新装甲测试。"}
    (OUTPUT / "dataset_manifest.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in summary.items() if key != "records"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
