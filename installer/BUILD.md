# Windows build notes

The [main guide](../README.md) covers running the source directly. Building an installer is optional.

## Source releases

Use a fresh copy of the reviewed source. Do not zip a working installation. Keep the two dotfiles `.gitignore` and `.gitattributes`, the four ONNX models, their licenses, the icon, UI assets, manuals and setup helpers together. Run the tests from the main guide in a disposable checkout.

Before sharing, check the exact files in the archive. Exclude local settings, credentials, sign-in files, virtual environments, generated images, imports, result folders, API usage records, logs, backups and any Git history. Check custom output folders separately. Git ignore rules are a convenience when adding files. They cannot clean already tracked files or a ZIP created in File Explorer.

## Installer

Use Windows x64, a Python environment with pip and Inno Setup 7. Use a clean source tree. The [build script](../tools/build_windows_installer.py) reads the application version from `lazyref/__init__.py`. It uses the embedded CPython 3.14 runtime, a [Windows wheel lock](requirements-win-x64.txt) and four upstream source archives.

Place the following archives in a single directory without changing the filenames.

- [Qt Base 6.12.0](https://download.qt.io/archive/qt/6.12/6.12.0/submodules/qtbase-everywhere-src-6.12.0.tar.xz)
- [Qt SVG 6.12.0](https://download.qt.io/archive/qt/6.12/6.12.0/submodules/qtsvg-everywhere-src-6.12.0.tar.xz)
- [Qt Image Formats 6.12.0](https://download.qt.io/archive/qt/6.12/6.12.0/submodules/qtimageformats-everywhere-src-6.12.0.tar.xz)
- [Qt for Python 6.12.0](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.0-src/pyside-setup-everywhere-src-6.12.0.tar.xz)

From the repository root, adjust the two paths for your build machine.

```powershell
.\.venv\Scripts\python.exe -B tools\build_windows_installer.py --iscc "C:\Tools\Inno Setup 7\ISCC.exe" --qt-source-dir "C:\Build\QtSources"
```

The build checks the embedded Python and Qt archive digests and verifies the hashes of the Windows packages. Use `--python-archive` and `--wheel-dir` to provide matching local copies. Release files go into `dist`. Keep the Windows installer, matching Qt source ZIP and `SHA256SUMS.txt` together. Review the [third-party notices](THIRD_PARTY_NOTICES.txt) and [model documentation](../lazyref/pose_data/README.md).

Install and test on a fresh Windows profile. Confirm the guide switches language, the source helpers show `.\runtime\python.exe`, no optional source is selected and direct API access is off. A previous installation under the same Windows account may already have local settings and catalog credentials.
