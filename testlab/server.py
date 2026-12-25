"""Start the mock applications in their own process."""

import http.client
import json
import os
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path

if sys.platform == "win32":
    import win32job
    from deskpilot.supervisor.windows_job import Job
    LINUX = {}
else:
    from deskpilot.supervisor.process_control import die_with_parent
    LINUX = {"preexec_fn": die_with_parent}


class Lab:
    def __init__(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.admin = secrets.token_hex(16)
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "testlab.mock_apps:app", "--port", str(self.port),
             "--log-level", "error", "--no-access-log"],
            cwd=Path(__file__).parents[1], env={**os.environ, "TESTLAB_ADMIN": self.admin},
            stdout=subprocess.DEVNULL, **LINUX)
        if sys.platform == "win32":
            self.job = Job()                      # the applications end when this process does
            win32job.AssignProcessToJobObject(self.job.handle, int(self.proc._handle))
        for _ in range(200):
            try:
                self.call("GET", "/docs")
                return
            except OSError:
                time.sleep(0.05)
        raise RuntimeError("mock applications did not start")

    def __getstate__(self):
        """A copy in a core process can call the applications, but does not own them."""
        return {"port": self.port, "admin": self.admin}

    def call(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.request(method, path, json.dumps(body) if body is not None else None,
                  {"X-Admin": self.admin, "Content-Type": "application/json"})
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, data

    def world(self, **cfg) -> str:
        status, _ = self.call("POST", "/admin/worlds", cfg)
        assert status == 200
        return f"http://127.0.0.1:{self.port}/w/{cfg['id']}"

    def close(self):
        self.proc.terminate()
        self.proc.wait(5)
