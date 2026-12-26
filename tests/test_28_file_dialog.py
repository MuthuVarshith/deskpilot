"""What an application may open and save in its own window for files. Without Windows here; the
real window is in test_22."""

import pytest

from deskpilot.core.broker import desktop
from deskpilot.core.broker.tools import Context


def shown(name, *extra):
    rows = [("Edit", "File name:", "1001", name), ("Button", "Save", "1", ""),
            ("Button", "Cancel", "2", ""), ("ListItem", "Other", "", ""), *extra]
    return {"title": "Save As", "elements": [
        {"n": i + 1, "id": [i], "role": r, "name": n, "auto": a, "value": v, "state": [],
         "rect": [0, 20 * i, 90, 20]} for i, (r, n, a, v) in enumerate(rows)]}


def says(tmp_path, before, action, now=None):
    s = desktop.Screens()
    s.windows["notepad"] = {"hwnd": 1, "pid": 1}
    s.add("notepad", shown(before))
    a = action(app="notepad", screen=1)
    return desktop.still_the_same(a, Context({}, [str(tmp_path)], screens=s), lambda req: {
        "outcome": "RESPONDED", "body": shown(before if now is None else now)})


def save(**kw):
    return desktop.Click(element=2, **kw)


def enter(**kw):
    return desktop.Press(keys=("Enter",), **kw)


NO = "FULL_PATH_IN_YOUR_FOLDERS_ONLY"


@pytest.mark.parametrize("name", [
    "{0}/run.bat", "{0}/config.json", "{0}/../x.txt", "note.txt", "/etc/x.txt", "{0}/x.txt.", "",
    '"{0}/x.txt" "{0}/y.txt"', "%APPDATA%/x.txt", "//server/share/x.txt", "*.txt", "{0}/x",
    "{0}//x.txt"])
def test_only_text_files_in_the_users_folders(tmp_path, name):
    name = name.format(tmp_path)
    assert says(tmp_path, name, save) == says(tmp_path, name, enter) == NO
    assert says(tmp_path, name, lambda **kw: desktop.Click(element=3, **kw)) is None      # Cancel
    if name:
        assert says(tmp_path, "*.txt", lambda **kw: desktop.TypeText(
            element=1, text=name, replace=True, **kw)) == NO


def test_a_file_in_the_folder_is_fine_and_the_newest_name_counts(tmp_path):
    good = f"{tmp_path}/note.txt"
    assert says(tmp_path, good, save) is says(tmp_path, good, enter) is None
    assert says(tmp_path, "*.txt", lambda **kw: desktop.TypeText(
        element=1, text=good, replace=True, **kw)) is None
    assert says(tmp_path, good, lambda **kw: desktop.TypeText(element=1, text=".bat", **kw)) == NO
    assert says(tmp_path, good, save, now=f"{tmp_path}/note.bat") == NO     # changed meanwhile
    assert says(tmp_path, "x.txt", lambda **kw: desktop.Click(element=4, double=True, **kw)) == NO
