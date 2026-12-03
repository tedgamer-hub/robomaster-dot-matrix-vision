# SPDX-License-Identifier: AGPL-3.0-only
"""按固定上游版本和 SHA-256 下载旧装甲模型或示例录像。"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--demo", action="store_true", help="仅下载上游示例录像与对应数据")
    group.add_argument("--legacy", action="store_true", help="下载原 C++ 项目的上游模型、图片、录像和相机库")
    parser.add_argument("--list", action="store_true", help="仅列出需要的文件，不下载")
    args = parser.parse_args()
    manifest = json.loads((ROOT / "assets/upstream_assets.json").read_text(encoding="utf-8"))
    for item in manifest["files"]:
        if args.demo and not item["path"].startswith("assets/demo/"):
            continue
        path = ROOT / item["path"]
        if args.list:
            print(f"{item['path']} ({item['size']} bytes)")
            continue
        if path.exists():
            if digest(path) != item["sha256"]:
                raise ValueError(f"已有文件与固定上游版本不一致，请先另行保存该文件：{path}")
            print(f"已校验：{item['path']}", flush=True)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".download-", delete=False) as stream:
            temporary = Path(stream.name)
        try:
            with urlopen(item["url"], timeout=120) as response, temporary.open("wb") as stream:
                shutil.copyfileobj(response, stream, length=1024 * 1024)
            if temporary.stat().st_size != item["size"] or digest(temporary) != item["sha256"]:
                raise ValueError(f"下载文件校验失败：{item['path']}")
            os.replace(temporary, path)
            print(f"已下载并校验：{item['path']}", flush=True)
        finally:
            if temporary.exists():
                temporary.unlink()


if __name__ == "__main__":
    main()
