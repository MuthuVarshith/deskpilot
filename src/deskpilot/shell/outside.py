"""Opens a page in the browser that the person uses themselves."""

import sys


def open_page(address: str) -> bool:
    if not address.startswith("https://"):
        return False
    if sys.platform != "win32":
        import webbrowser
        return webbrowser.open(address)
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    try:                                          # Windows Explorer opens it, so that the browser
        windows = win32com.client.Dispatch("{9BA05972-F6A8-11CF-A442-00A0C90A8F39}")
        empty = win32com.client.VARIANT(pythoncom.VT_EMPTY, None)      # does not end with DeskPilot
        windows.FindWindowSW(0, empty, 8, 0, 1).Document.Application.ShellExecute(
            address, "", "", "open", 1)
        return True
    except (pythoncom.com_error, AttributeError):
        return False
    finally:
        pythoncom.CoUninitialize()
