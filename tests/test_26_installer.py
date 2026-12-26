"""The installer and the setup program, as far as Linux can check them. The installer itself is made
and tried on Windows by .github/workflows/installer.yml."""

import io
import json
import re
import sys
from pathlib import Path

import pytest

from deskpilot import __main__ as program
from deskpilot import setup
from deskpilot.model_gateway import keys
from tools import build_installer

ROOT = Path(__file__).parents[1]
KEY = "nvapi-Q7hT2kLm9XwPz4RbN8vYc3JdF6sGaE1u"          # invented


class Vault:
    def __init__(self):
        self.saved = {}

    def set_password(self, service, name, key):
        self.saved[service, name] = key

    def get_password(self, service, name):
        return self.saved.get((service, name))


@pytest.fixture
def person(monkeypatch, tmp_path):
    """Types the given answers into the setup program."""
    vault, asked = Vault(), []
    monkeypatch.setattr(keys, "store", lambda: vault)
    monkeypatch.setattr(setup, "home", lambda: tmp_path / "DeskPilot")
    monkeypatch.setattr(setup, "documents", lambda: tmp_path / "Documents")
    monkeypatch.setattr(setup, "VOICE", "deskpilot.not_there")
    monkeypatch.setattr(setup.PROVIDERS["nvidia"], "probe",
                        lambda self, model: asked.append((model, self.key())) or {"text": True})

    def types(*answers, terminal=True):
        left = list(answers)
        monkeypatch.setattr(keys.getpass, "getpass", lambda _: left.pop(0))
        screen = io.StringIO()
        screen.isatty = lambda: terminal
        monkeypatch.setattr(sys, "stdin", screen)
        monkeypatch.setattr("builtins.input", lambda _="": left.pop(0))
        setup.main()
        assert not left
    types.vault, types.asked, types.config = vault, asked, tmp_path / "DeskPilot/config.json"
    return types


def test_setup_saves_the_key_apart_from_the_settings(person, tmp_path, capsys):
    person("not a key", KEY, "")
    assert person.vault.saved == {("DeskPilot", "nvidia"): KEY}
    work = tmp_path / "Documents/DeskPilot"
    assert program.settings(tmp_path / "DeskPilot") == {
        "provider": "nvidia", "model": setup.MODEL, "allowed_providers": ["nvidia"],
        "folders": [str(work)]}
    assert work.is_dir() and person.asked == [(setup.MODEL, KEY)]
    assert KEY not in capsys.readouterr().out
    assert not [f for f in tmp_path.rglob("*") if f.is_file() and KEY in f.read_text()]


def test_setup_again_keeps_what_the_person_chose(person):
    chosen = {"provider": "nvidia", "model": "nvidia/other", "allowed_providers": ["gemini"],
              "folders": ["D:\\Work"], "local_only": False}
    person.config.parent.mkdir()
    person.config.write_text(json.dumps(chosen))
    person(KEY, "")
    assert json.loads(person.config.read_text()) == {
        **chosen, "allowed_providers": ["gemini", "nvidia"]}


@pytest.mark.parametrize("answers,terminal", [(["", ""], True), (["x", "y", "z", ""], True),
                                              ([], False)])
def test_without_a_key_nothing_changes(person, answers, terminal):
    person(*answers, terminal=terminal)
    assert not person.vault.saved and not person.config.exists() and not person.asked


@pytest.mark.parametrize("answer,runs", [("y", True), ("", False)])
def test_the_speech_model_is_a_question(person, monkeypatch, tmp_path, answer, runs):
    done = tmp_path / "downloaded"
    (tmp_path / "pretend_voice.py").write_text(
        f"import pathlib, sys\npathlib.Path({str(done)!r}).touch()\nsys.exit('no network')")
    monkeypatch.syspath_prepend(tmp_path)
    monkeypatch.setattr(setup, "VOICE", "pretend_voice")
    person("", answer, "")
    assert done.exists() is runs


def test_the_start_menu_shows_why_it_does_not_start(monkeypatch, tmp_path):
    """pythonw.exe has no standard error, so nothing printed there would ever be seen."""
    told = []
    monkeypatch.setattr(program, "home", lambda: tmp_path)
    monkeypatch.setattr(program, "tell", told.append)
    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.setattr(program, "main", lambda: program.settings(tmp_path))
    (tmp_path / "config.json").write_text('{"provider": "nvidia"}')
    assert program.start() == 1 and "both provider and model" in told[0]
    (tmp_path / "config.json").write_text("{")
    monkeypatch.setattr(sys, "stderr", None)
    assert program.start() == 1 and "stderr.log" in told[1]
    assert "JSONDecodeError" in (tmp_path / "data/stderr.log").read_text()


def test_the_installed_layout_is_found(monkeypatch, tmp_path):
    root, app = tmp_path / "repository", tmp_path / "app"
    for name in ("src/deskpilot/__main__.py", "src/deskpilot/core/db/bin/sqlite3.dll",
                 "src/deskpilot/__pycache__/x.pyc", "desktop/package.json", "desktop/dist/main.js",
                 "desktop/node_modules/electron/dist/electron", "desktop/node_modules/react/x.js"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).touch()
    build_installer.copy_program(root, app)
    monkeypatch.setattr(program, "DESKTOP", app / program.DESKTOP.relative_to(ROOT))
    monkeypatch.setattr(sys, "platform", "linux")
    assert all(Path(p).exists() for p in program.shell_command())
    assert not list(app.rglob("*.pyc")) and not (app / "desktop/node_modules/react").exists()
    (root / "desktop/dist/main.js").unlink()
    (root / "desktop/dist").rmdir()
    with pytest.raises(SystemExit, match="panel is not built"):
        build_installer.copy_program(root, tmp_path / "again")


def test_the_installer_knows_the_program():
    text = (ROOT / "installer/deskpilot.iss").read_text()
    assert f"AppMutex={program.RUNNING}\n" in text and "PrivilegesRequired=lowest\n" in text
    for section in ("InstallDelete", "UninstallDelete"):      # never the user's own data
        body = text.split(f"[{section}]")[1].split("\n[")[0]
        assert re.findall(r'Name: "(.*?)"', body) == ["{app}\\python", "{app}\\src",
                                                      "{app}\\desktop"]


def test_the_runtime_lock_is_the_tested_lock():
    """The installed packages are the ones that were tested, without the test tools."""
    def pins(name):
        return set(re.findall(r"^(\S+==\S+)", (ROOT / name).read_text(), re.M))
    assert pins("requirements-runtime.lock") < pins("requirements.lock")
    assert not any(p.startswith("pytest") for p in pins("requirements-runtime.lock"))
