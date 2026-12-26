import os
import sys
from pathlib import Path

import pytest

from testlab.harness import Env
from testlab.server import Lab

ROOT = Path(__file__).parents[1]
os.environ["PYTHONPATH"] = f"{ROOT / 'src'}{os.pathsep}{ROOT}{os.pathsep}{ROOT / 'tests'}"      # for child processes

if sys.platform != "win32":                   # Windows uses its own Edge
    found = sorted(Path("/opt/pw-browsers").glob(
        "chromium_headless_shell-*/*/chrome-headless-shell"))
    if found:
        os.environ.setdefault("DESKPILOT_BROWSER", str(found[-1]))


@pytest.fixture(scope="session")
def lab():
    x = Lab()
    yield x
    x.close()


@pytest.fixture
def env(lab, tmp_path):
    count = iter(range(99))

    def new(*a, **kw):
        root = tmp_path / f"e{next(count)}"
        root.mkdir()
        return Env(lab, root, *a, **kw)
    return new
