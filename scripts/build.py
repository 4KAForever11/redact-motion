"""Run with the pinned Python 3.11 Windows x64 environment."""

import sys, shutil, subprocess, hashlib, json, os
from pathlib import Path
from importlib import metadata
from PySide6.QtGui import QGuiApplication, QImage, QPainter, QColor
from PySide6.QtSvg import QSvgRenderer
import av

root = Path(__file__).resolve().parents[1]
os.chdir(root)
app = QGuiApplication([])
Path("build").mkdir(exist_ok=True)
logo = QImage(256, 256, QImage.Format_ARGB32)
logo.fill(QColor("#172327"))
p = QPainter(logo)
p.setViewport(26, 26, 204, 204)
svg = QSvgRenderer(
    Path("src/redactor/icons/shield-check.svg").read_bytes().replace(b"currentColor", b"#57dfc1")
)
svg.render(p)
p.end()
logo.save("build/app.png")
subprocess.run(
    [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--windowed",
        "--onedir",
        "--paths",
        "src",
        "--icon",
        "build/app.png",
        "--name",
        "RedactMotion",
        "--log-level",
        "WARN",
        "--collect-all",
        "av",
        "--collect-binaries",
        "onnxruntime",
        "--hidden-import",
        "PySide6.QtSvg",
        "--add-data",
        "src/redactor/icons:redactor/icons",
        "--add-data",
        "src/redactor/models:redactor/models",
        "--exclude-module",
        "pytest",
        "--exclude-module",
        "tkinter",
        "run.py",
    ],
    check=True,
)
out = Path("dist/RedactMotion")
notices = out / "licenses"
notices.mkdir(exist_ok=True)
for name in [
    "av",
    "numpy",
    "scipy",
    "PySide6-Essentials",
    "shiboken6",
    "opencv-python-headless",
    "onnxruntime",
    "packaging",
    "flatbuffers",
    "protobuf",
    "pyinstaller",
    "typing-extensions",
]:
    dist = metadata.distribution(name)
    for file in dist.files or ():
        if any(
            k in file.name.lower() for k in ("license", "notice", "copying", "authors")
        ) and file.suffix in ("", ".md", ".txt", ".rst", ".BSD", ".APACHE"):
            target = notices / name / str(file).replace("..", "_")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(dist.locate_file(file), target)
license_file = Path(sys.base_prefix) / "LICENSE.txt"
if license_file.exists():
    shutil.copyfile(license_file, notices / "Python.txt")
shutil.copy("src/redactor/icons/LICENSE", notices / "Lucide.txt")
shutil.copytree("docs", out / "docs", dirs_exist_ok=True)
for f in ("README.md", "requirements.lock"):
    shutil.copy(f, out)
(notices / "ffmpeg-build.json").write_text(json.dumps(av._core.library_meta, indent=2), "utf-8")
archive = Path(
    shutil.make_archive("dist/RedactMotion-0.1.0-win-x64", "zip", "dist", "RedactMotion")
)
with archive.open("rb") as f:
    digest = hashlib.file_digest(f, "sha256").hexdigest()
archive.with_suffix(".zip.sha256").write_text(f"{digest}  {archive.name}\n", encoding="ascii")
print(archive, digest)
