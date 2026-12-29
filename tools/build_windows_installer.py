"""Build the Windows x64 installer and its release files with Inno Setup 7."""

import argparse
import hashlib
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "installer"
PYTHON_ARCHIVE = "python-3.14.10-embed-amd64.zip"
PYTHON_URL = f"https://www.python.org/ftp/python/3.14.10/{PYTHON_ARCHIVE}"
PYTHON_SHA256 = "90905e64a840557d8c1bc4f5b74db3d7ee85e3ffb217611cac1c7813acea4159"
QT_SOURCE_HASHES = {
    "qtbase-everywhere-src-6.12.0.tar.xz": "a951bd163c7b80fc6b8c88d7668fb56abf91c152373e13c10666763238131307",
    "qtsvg-everywhere-src-6.12.0.tar.xz": "e4ab39534ec97987b1b9b60ef7f4d3253d5912a69f8c713a01753174a4029331",
    "qtimageformats-everywhere-src-6.12.0.tar.xz": "0943132b5db8de6b6a7f1d162682173e8763c7ed94e80fd39113292845f67762",
    "pyside-setup-everywhere-src-6.12.0.tar.xz": "099c1a597cf33c1b000e11cf68a0b82d216fb802bf81726efc720394f10c7751",
}


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def stage_runtime(staging, payload, archive, wheel_dir):
    if archive is None:
        archive = staging / PYTHON_ARCHIVE
        with urlopen(PYTHON_URL, timeout=60) as response, archive.open("wb") as output:
            shutil.copyfileobj(response, output)
    if sha256(archive) != PYTHON_SHA256:
        raise ValueError("The embedded Python archive does not match the Python.org checksum.")

    runtime = payload / "runtime"
    with ZipFile(archive) as distribution:
        distribution.extractall(runtime)
    (runtime / "python314._pth").write_text(
        "python314.zip\n.\nLib\\site-packages\n..\nimport site\n", encoding="ascii"
    )
    wheels = staging / "installed-wheels"
    package_index = ["--index-url", "https://pypi.org/simple"] if wheel_dir is None else [
        "--no-index", "--find-links", str(wheel_dir)
    ]
    subprocess.run([
        sys.executable, "-m", "pip", "--isolated", "--disable-pip-version-check", "install",
        *package_index, "--target", str(wheels), "--no-compile", "--only-binary=:all:",
        "--platform", "win_amd64", "--implementation", "cp", "--python-version", "3.14",
        "--abi", "cp314", "--require-hashes", "--requirement", str(CONFIG / "requirements-win-x64.txt"),
    ], check=True)

    packages = runtime / "Lib" / "site-packages"
    packages.mkdir(parents=True)
    for entry in wheels.iterdir():
        # pip's unused entry-point launchers point at the build interpreter.
        if entry.name in {"bin", "PySide6"}:
            continue
        if entry.is_dir():
            shutil.copytree(entry, packages / entry.name)
        else:
            shutil.copy2(entry, packages)
    stage_qt(wheels / "PySide6", packages / "PySide6")


def stage_qt(source, destination):
    # Qt Core, GUI, Widgets and SVG, with ICO, PNG, JPEG, SVG and WebP rendering.
    # Include the Windows and offscreen platforms and their required runtimes.
    files = [
        "__init__.py", "_config.py", "_git_pyside_version.py", "pyside6.abi3.dll",
        "QtCore.pyd", "QtGui.pyd", "QtWidgets.pyd", "QtSvg.pyd",
        "Qt6Core.dll", "Qt6Gui.dll", "Qt6Widgets.dll", "Qt6Svg.dll",
        "plugins/platforms/qwindows.dll", "plugins/platforms/qoffscreen.dll",
        "plugins/imageformats/qsvg.dll", "plugins/iconengines/qsvgicon.dll",
        "plugins/imageformats/qico.dll", "plugins/imageformats/qjpeg.dll", "plugins/imageformats/qwebp.dll",
    ]
    files.extend(item.name for item in source.glob("*.dll")
                 if item.name.startswith(("msvcp", "vcruntime", "concrt")))
    for name in files:
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / name, target)
    shutil.copytree(source / "support", destination / "support")


def stage_sources(payload):
    for name in ("app.py", "app.pyw", "LazyRef.ico", "API_KEYS.md", "START_HERE.md"):
        shutil.copy2(ROOT / name, payload)
    # Omit source-only links to build scripts and tests in the installed manual.
    guide = (ROOT / "README.md").read_text(encoding="utf-8").partition("\n## Development\n")[0]
    (payload / "README.md").write_text(
        guide.rstrip() + "\n\n[Third-party notices](THIRD_PARTY_NOTICES.txt)\n", encoding="utf-8"
    )
    (payload / "lazyref").mkdir()
    for module in (ROOT / "lazyref").glob("*.py"):
        shutil.copy2(module, payload / "lazyref")
    model = ROOT / "lazyref" / "pose_data"
    target = payload / "lazyref" / "pose_data"
    target.mkdir()
    for name in ("pose_estimation_mediapipe_2023mar.onnx",
                 "person_detection_mediapipe_2023mar.onnx", "rtmpose-s_body7_256x192.onnx",
                 "object_detection_nanodet_2022nov.onnx", "LICENSE", "LICENSE-MMPose", "README.md"):
        shutil.copy2(model / name, target / name)
    artwork = payload / "lazyref" / "ui_assets"
    artwork.mkdir()
    for name in ("down.svg", "check.svg"):
        shutil.copy2(ROOT / "lazyref" / "ui_assets" / name, artwork / name)
    # The in-app guide uses these helpers with the installed runtime.
    (payload / "tools").mkdir()
    for helper in ("setup_openverse.py", "setup_pexafy.py"):
        shutil.copy2(ROOT / "tools" / helper, payload / "tools")
    shutil.copy2(CONFIG / "THIRD_PARTY_NOTICES.txt", payload)


def stage_qt_licenses(source_dir, payload, version, dist):
    source_archive = dist / f"LazyRefHybrid-{version}-Qt-sources.zip"
    with ZipFile(source_archive, "w") as source_bundle:
        for name, checksum in QT_SOURCE_HASHES.items():
            upstream = source_dir / name
            if sha256(upstream) != checksum:
                raise ValueError(f"The Qt source archive checksum did not match for {name}.")
            source_bundle.write(upstream, name)
            with tarfile.open(upstream, "r:xz") as archive:
                # Pick only top-level license files. Keep each project's licenses together.
                for member in archive:
                    parts = member.name.split("/")
                    if member.isfile() and len(parts) == 3 and parts[1] == "LICENSES":
                        folder = payload / "licenses" / name.removesuffix(".tar.xz")
                        folder.mkdir(parents=True, exist_ok=True)
                        with archive.extractfile(member) as license_file:
                            (folder / Path(parts[2]).name).write_bytes(license_file.read())
        source_bundle.write(CONFIG / "THIRD_PARTY_NOTICES.txt", "THIRD_PARTY_NOTICES.txt")
    if not list((payload / "licenses").glob("*/LGPL-3.0-only.txt")):
        raise ValueError("The Qt source archives must contain the LGPLv3 license text.")
    return source_archive


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iscc", required=True, type=Path, help="Inno Setup 7 ISCC.exe")
    parser.add_argument("--qt-source-dir", required=True, type=Path, help="Directory with the four Qt source archives")
    parser.add_argument("--python-archive", type=Path, help="Use a local copy of the verified Python embeddable ZIP")
    parser.add_argument("--wheel-dir", type=Path, help="Use existing wheels instead of downloading from PyPI")
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("Build the installer on Windows.")

    compiler = args.iscc.resolve(strict=True)
    version = runpy.run_path(str(ROOT / "lazyref" / "__init__.py"))["__version__"]
    build, dist = ROOT / "build", ROOT / "dist"
    build.mkdir(exist_ok=True)
    dist.mkdir(exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix="installer-", dir=build))
    payload = staging / "payload"
    payload.mkdir()
    stage_runtime(staging, payload, args.python_archive, args.wheel_dir)
    stage_sources(payload)
    qt_source = stage_qt_licenses(args.qt_source_dir, payload, version, dist)
    subprocess.run([
        str(compiler), "/Q", f"/DAppVersion={version}", f"/DPayload={payload}", f"/DOutputDir={dist}",
        str(CONFIG / "LazyRef.iss"),
    ], check=True)
    installer = dist / f"LazyRefHybrid-{version}-Windows-x64-Setup.exe"
    (dist / "SHA256SUMS.txt").write_text(
        "".join(f"{sha256(path)}  {path.name}\n" for path in (installer, qt_source)), encoding="ascii"
    )
    print(f"Installer: {installer}\nBuild payload: {payload}")


if __name__ == "__main__":
    main()
