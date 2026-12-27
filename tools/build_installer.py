"""Windows only: put DeskPilot, its own Python and the panel into one folder, and make the
installer from it. Everything downloaded here is checked against a fixed hash.

    python tools/get_sqlite.py                      first
    python tools/get_webview.py                     and build the panel in desktop
    python tools/build_installer.py                 writes build/DeskPilot-Setup-<version>.exe
"""

import hashlib
import io
import shutil
import subprocess
import sys
import tomllib
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).parents[1]
BUILD = ROOT / "build"
# Hash from python.org's release page, also in the SPDX file next to the download.
PYTHON = ("https://www.python.org/ftp/python/3.13.17/python-3.13.17-embed-amd64.zip",
          "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38")
# Hash from Chocolatey's reviewed package of the same version.
INNO = ("https://github.com/jrsoftware/issrc/releases/download/is-6_7_1/innosetup-6.7.1.exe",
        "4d11e8050b6185e0d49bd9e8cc661a7a59f44959a621d31d11033124c4e8a7b0")
# These lines are all that the installed Python looks at. PYTHONPATH, another Python on the
# computer and the user's own packages play no part. Paths start at the python folder.
PATHS = "python313.zip\n.\n..\\src\nimport site\n"
# Parts of the packages that DeskPilot never loads: AVIF pictures, help pages, a text editor, tests.
UNUSED = ("PIL/_avif*.pyd", "PyWin32.chm", "pythonwin/scintilla.dll", "*/test", "*/tests",
          "**/demos", "**/*.pyi", "**/*.lib")


def fetch(url: str, sha256: str) -> bytes:
    with urllib.request.urlopen(url, timeout=120) as r: 
        data = r.read(100_000_000)
    if (found := hashlib.sha256(data).hexdigest()) != sha256:
        sys.exit(f"{url} does not match the expected hash: {found}")
    return data


def copy_program(root: Path, app: Path) -> None:
    """The same layout as in the repository, so the program finds its parts in the same way."""
    if not (root / "src/deskpilot/core/db/bin/sqlite3.dll").exists():
        sys.exit("SQLite is missing. Run: python tools/get_sqlite.py")
    if not (root / "src/deskpilot/shell/bin/WebView2Loader.dll").exists():
        sys.exit("WebView2 is missing. Run: python tools/get_webview.py")
    if not (root / "desktop/dist/panel.html").exists():
        sys.exit("The panel is not built. In desktop: npm ci, then npm run build")
    shutil.copytree(root / "src/deskpilot", app / "src/deskpilot",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(root / "LICENSE", app / "LICENSE")
    shutil.copytree(root / "desktop/dist", app / "desktop/dist")


def add_python(app: Path) -> None:
    python = app / "python"
    zipfile.ZipFile(io.BytesIO(fetch(*PYTHON))).extractall(python)
    (python / "python313._pth").write_text(PATHS)
    packages = python / "Lib/site-packages"
    subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--require-hashes",
                    "--only-binary", ":all:", "--no-compile", "--target", str(packages),
                    "-r", str(ROOT / "requirements-runtime.lock")], check=True)
    shutil.rmtree(packages / "bin", ignore_errors=True)      # start scripts for this machine
    for part in {x for pattern in UNUSED for x in packages.glob(pattern)}:
        if part.is_dir():
            shutil.rmtree(part)
        else:
            part.unlink(missing_ok=True)
    # Compiled once here, so the first start is not slow. File times change on the way.
    subprocess.run([str(python / "python.exe"), "-m", "compileall", "-q", "-j", "0",
                    "--invalidation-mode", "unchecked-hash",
                    str(packages), str(app / "src")], check=True)


def make_setup(app: Path, version: str) -> Path:
    inno = BUILD / "inno"
    (BUILD / "inno.exe").write_bytes(fetch(*INNO))
    subprocess.run([str(BUILD / "inno.exe"), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
                    "/CURRENTUSER", "/NOICONS", f"/DIR={inno}"], check=True, timeout=300)
    subprocess.run([str(inno / "ISCC.exe"), "/Q", f"/DVersion={version}", f"/DApp={app}",
                    f"/O{BUILD}", str(ROOT / "installer/deskpilot.iss")], check=True)
    return BUILD / f"DeskPilot-Setup-{version}.exe"


def main() -> None:
    if sys.platform != "win32" or sys.version_info[:2] != (3, 13):
        sys.exit("This needs Windows and Python 3.13, the version that is packed")
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    app = BUILD / "DeskPilot"
    shutil.rmtree(BUILD, ignore_errors=True)
    copy_program(ROOT, app)
    add_python(app)
    setup = make_setup(app, version)
    data = setup.read_bytes()
    print(f"{setup.name}: {len(data) / 1e6:.1f} MB, SHA-256 {hashlib.sha256(data).hexdigest()}")


if __name__ == "__main__":
    main()
