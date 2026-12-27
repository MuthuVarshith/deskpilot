"""Download Microsoft's library for the browser engine that Windows already has (WebView2), and check
it against a fixed hash. It is about 1 MB; the engine itself is not in it."""

import hashlib
import io
import sys
import urllib.request
import zipfile
from pathlib import Path

VERSION = "1.0.4443.33"
URL = ("https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/"
       f"{VERSION}/microsoft.web.webview2.{VERSION}.nupkg")
SHA256 = "a570cb0767db31c525040c4f889aa32cedbd71ff92d5fc2e0e98b85f9530d44b"
TARGET = Path(__file__).parents[1] / "src/deskpilot/shell/bin"
FILES = ("lib/net462/Microsoft.Web.WebView2.Core.dll", "runtimes/win-x64/native/WebView2Loader.dll",
         "LICENSE.txt", "NOTICE.txt")

with urllib.request.urlopen(URL, timeout=60) as r:          # noqa: S310  fixed https address
    data = r.read(50_000_000)
found = hashlib.sha256(data).hexdigest()
if found != SHA256:
    sys.exit(f"The download does not match the expected hash: {found}")
TARGET.mkdir(exist_ok=True)
with zipfile.ZipFile(io.BytesIO(data)) as z:
    for name in FILES:
        (TARGET / name.rsplit("/", 1)[-1]).write_bytes(z.read(name))
print("saved", TARGET)
