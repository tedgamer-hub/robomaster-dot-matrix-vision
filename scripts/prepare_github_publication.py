# SPDX-License-Identifier: AGPL-3.0-only
"""整理可公开的仓库快照，保留来源并排除队内素材与开发环境。"""

import argparse
import hashlib
from importlib.metadata import distribution
import json
import os
from pathlib import Path
import shutil
from urllib.parse import unquote
from urllib.request import Request, urlopen

import cv2
from markdown_it import MarkdownIt

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "outputs/github-publication"
DESTINATION = OUTPUT / "repository"
UPSTREAM_COMMIT = "bd9f5e798fa3c6dd3b483ae6627796afb41c608d"
CONVERTER_COMMIT = "26fe1e9dfbafd5f916a9b6687c0488e80edc69a9"
PUBLIC_WEIGHTS = {
    "best.pt": "fb0aa0ee524480ac1b984c65c1770af3e9c7879b26be04dd0fa4321740aac795",
    "dot-matrix-20261203.pt": "058bace3d3f1f0215ceedce8b86e4fa8e0485eb3ffbb14a978bfe8dde56cddf9",
    "dot-matrix-20261214.pt": "acdb3c6993ded68d068a2bddd1e0f275366b730ce584b108812ce80ee44d0c54",
}


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def copy_file(relative):
    target = DESTINATION / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / relative, target)


def normalize_document(path):
    content = path.read_text(encoding="utf-8")
    markdown = MarkdownIt()
    omitted_images = set()
    replacements = {}
    for block in markdown.parse(content):
        for token in block.children or []:
            attribute = "src" if token.type == "image" else "href" if token.type == "link_open" else None
            if attribute is None:
                continue
            url = token.attrGet(attribute)
            if not url or not url.startswith(str(ROOT) + "/"):
                continue
            url = unquote(url)
            relative = url[len(str(ROOT)) + 1:]
            target = DESTINATION / relative
            if token.type == "image" and not target.is_file() and block.map:
                omitted_images.update(range(*block.map))
            replacement = target if target.exists() else DESTINATION / "docs/LOCAL_ARTIFACTS.md"
            replacements[url] = Path(os.path.relpath(replacement, path.parent)).as_posix()
    # 先处理子文件，避免目录链接的替换截断同一目录下的文件链接。
    for url in sorted(replacements, key=len, reverse=True):
        content = content.replace(url, replacements[url])
    if omitted_images:
        content = "\n".join(line if index not in omitted_images else ""
                            for index, line in enumerate(content.splitlines())) + "\n"
    content = content.replace(str(ROOT) + "/", "")
    path.write_text(content, encoding="utf-8")


def main():
    global OUTPUT, DESTINATION
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT, help="发布工作目录，目录内会创建 repository 快照")
    args = parser.parse_args()
    OUTPUT = args.output.expanduser().resolve()
    DESTINATION = OUTPUT / "repository"
    if DESTINATION.exists():
        raise FileExistsError(f"发布目录已存在，请保留已有结果并使用新目录：{DESTINATION}")
    for name, expected in PUBLIC_WEIGHTS.items():
        if sha256(ROOT / "outputs/armor-training" / name) != expected:
            raise ValueError(f"权重与已核验的公开版文件不一致：{name}")
    assets = []
    asset_manifest = ROOT / "assets/upstream_assets.json"
    if asset_manifest.is_file():
        saved = json.loads(asset_manifest.read_text(encoding="utf-8"))
        if saved["commit"] != UPSTREAM_COMMIT:
            raise ValueError("已有资产清单与固定上游提交不一致")
        assets = saved["files"]
        for item in assets:
            path = ROOT / item["path"]
            if path.stat().st_size != item["size"] or sha256(path) != item["sha256"]:
                raise ValueError(f"本地资产与已核验清单不一致：{item['path']}")
    else:
        request = Request(f"https://api.github.com/repos/TongjiSuperPower/sp_vision_25/git/trees/{UPSTREAM_COMMIT}?recursive=1",
                          headers={"User-Agent": "robomaster-dot-matrix-publication"})
        with urlopen(request, timeout=60) as response:
            upstream = json.load(response)
        remote_blobs = {item["path"]: item["sha"] for item in upstream["tree"] if item["type"] == "blob"}
        upstream_files = list((ROOT / "assets").rglob("*")) + list((ROOT / "io").rglob("*.so"))
        for path in sorted(upstream_files):
            if not path.is_file() or path.parent.name == "dot_matrix_examples" or path.name == "upstream_assets.json":
                continue
            relative = path.relative_to(ROOT).as_posix()
            if relative not in remote_blobs:
                continue
            digest = hashlib.sha1(f"blob {path.stat().st_size}\0".encode())
            with path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
            if digest.hexdigest() != remote_blobs[relative]:
                raise ValueError(f"本地上游文件与固定提交不一致：{relative}")
            assets.append({"path": relative, "size": path.stat().st_size, "sha256": sha256(path),
                           "url": f"https://raw.githubusercontent.com/TongjiSuperPower/sp_vision_25/{UPSTREAM_COMMIT}/{relative}"})
    (ROOT / "assets/upstream_assets.json").write_text(
        json.dumps({"repository": "TongjiSuperPower/sp_vision_25", "commit": UPSTREAM_COMMIT, "files": assets},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    examples = ROOT / "assets/dot_matrix_examples"
    capture = cv2.VideoCapture(str(ROOT / "assets/demo/demo.avi"))
    try:
        for index in range(520):
            readable, image = capture.read()
            if not readable:
                raise ValueError("上游录像不足以提取公开检查帧")
            if index in {0, 519} and not cv2.imwrite(str(examples / f"frame_{index:06d}.png"), image):
                raise OSError("公开检查帧保存失败")
    finally:
        capture.release()
    package = distribution("ultralytics")
    license_files = [path for path in package.files if str(path).endswith(".dist-info/licenses/LICENSE")]
    if len(license_files) != 1:
        raise ValueError("无法唯一定位 Ultralytics 随包提供的许可文本")
    license_source = package.locate_file(license_files[0])
    shutil.copy2(license_source, ROOT / "LICENSE-AGPL-3.0")
    for folder in ("src", "tasks", "io", "tools", "tests", "configs", "calibration", "scripts"):
        for path in sorted((ROOT / folder).rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts and path.suffix not in {".pyc", ".so"} and path.name != ".DS_Store":
                copy_file(path.relative_to(ROOT))
    for name in (".clang-format", ".gitignore", ".gitmodules", "CMakeLists.txt", "LICENSE", "LICENSE-AGPL-3.0",
                 "NOTICE.md", "readme.md", "requirements-dot-matrix.txt", "autostart.sh", "buff_layout.xml",
                 "mpc_layout.xml", "更新日志.md"):
        copy_file(name)
    for path in (ROOT / "docs").glob("*.md"):
        copy_file(path.relative_to(ROOT))
    for path in examples.iterdir():
        if path.is_file():
            copy_file(path.relative_to(ROOT))
    copy_file("assets/upstream_assets.json")
    for name in ("prepare_dataset.py", "train_model.py", "requirements-lock.txt", "training_summary.json", "MODEL_CARD.md", *PUBLIC_WEIGHTS):
        copy_file(Path("outputs/armor-training") / name)
    summary_path = DESTINATION / "outputs/armor-training/training_summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    summary["weights"] = "outputs/armor-training/best.pt"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for path in DESTINATION.rglob("*.md"):
        normalize_document(path)
    segments, binary = [], []
    for path in sorted(DESTINATION.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(DESTINATION).as_posix()
        if path.suffix in {".png", ".pt"}:
            binary.append({"path": relative, "source": str(path), "size": path.stat().st_size, "sha256": sha256(path)})
            continue
        content = path.read_text(encoding="utf-8")
        pieces = [content[offset:offset + 1200] for offset in range(0, len(content), 1200)] or [""]
        for index, piece in enumerate(pieces):
            segments.append({"path": relative, "mode": "100755" if os.access(path, os.X_OK) else "100644",
                             "part": index, "content": piece})
    parts_dir = OUTPUT / "transfer_parts"
    parts_dir.mkdir()
    part_paths = []
    for index in range(0, len(segments), 3):
        path = parts_dir / f"part_{index // 3:04d}.json"
        path.write_text(json.dumps(segments[index:index + 3], ensure_ascii=False), encoding="utf-8")
        part_paths.append(str(path))
    manifest = {"repository": "tedgamer-hub/robomaster-dot-matrix-vision", "destination": str(DESTINATION),
                "text_file_count": len({item["path"] for item in segments}), "transfer_parts": part_paths,
                "binary_files": binary, "submodule": {"path": "external/ArmorDatasetConverter", "mode": "160000",
                                                         "type": "commit", "sha": CONVERTER_COMMIT}}
    (OUTPUT / "publication_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"destination": str(DESTINATION), "text_files": manifest["text_file_count"],
                      "binary_files": len(binary), "transfer_parts": len(part_paths)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
