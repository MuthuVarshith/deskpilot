"""Named pipe for Windows. Checked by tests/windows/test_w2_pipes.py."""

import secrets
import time

import ntsecuritycon as nt
import pywintypes
import win32api
import win32con
import win32event
import win32file
import win32pipe
import win32security
import winerror

from .framing import Closed

FIRST_PIPE_INSTANCE = 0x00080000
REJECT_REMOTE_CLIENTS = 0x00000008
SE_GROUP_LOGON_ID = 0xC0000000
# Individual rights: FILE_GENERIC_WRITE would also allow creating more pipe instances.
CLIENT_RIGHTS = (nt.FILE_READ_DATA | nt.FILE_WRITE_DATA | win32con.SYNCHRONIZE
                 | nt.FILE_READ_ATTRIBUTES | nt.FILE_WRITE_ATTRIBUTES)
GONE = (winerror.ERROR_BROKEN_PIPE, winerror.ERROR_NO_DATA, winerror.ERROR_PIPE_NOT_CONNECTED,
        winerror.ERROR_INVALID_HANDLE, winerror.ERROR_OPERATION_ABORTED)


def logon_sid():
    token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    for sid, attributes in win32security.GetTokenInformation(token, win32security.TokenGroups):
        if attributes & 0xFFFFFFFF & SE_GROUP_LOGON_ID == SE_GROUP_LOGON_ID:
            return sid
    raise RuntimeError("this process has no logon session")


def security_attributes(rights: int):
    """Only the current logon session. The Windows default would let Everyone read."""
    acl = win32security.ACL()
    acl.AddAccessAllowedAce(win32security.ACL_REVISION, rights, logon_sid())
    sd = win32security.SECURITY_DESCRIPTOR()
    sd.SetSecurityDescriptorDacl(True, acl, False)
    sa = win32security.SECURITY_ATTRIBUTES()
    sa.SECURITY_DESCRIPTOR = sd
    sa.bInheritHandle = False
    return sa


class PipeSocket:
    """Enough of the socket interface for framing.py, with time limits."""

    def __init__(self, handle):
        self.handle, self.timeout = handle, None

    def settimeout(self, seconds: float | None) -> None:
        self.timeout = seconds

    def _finish(self, ov) -> int:
        """Wait for one read or write. Windows needs the call cancelled after a time limit."""
        ms = win32event.INFINITE if self.timeout is None else max(0, int(self.timeout * 1000))
        if win32event.WaitForSingleObject(ov.hEvent, ms) == win32event.WAIT_TIMEOUT:
            win32file.CancelIo(self.handle)
            try:
                return win32file.GetOverlappedResult(self.handle, ov, True)   # finished after all
            except pywintypes.error as exc:
                raise TimeoutError from exc
        return win32file.GetOverlappedResult(self.handle, ov, False)

    @staticmethod
    def _overlapped():
        ov = pywintypes.OVERLAPPED()
        ov.hEvent = win32event.CreateEvent(None, True, False, None)
        return ov

    def sendall(self, data: bytes) -> None:
        while data:
            ov = self._overlapped()
            try:
                win32file.WriteFile(self.handle, data, ov)
                n = self._finish(ov)
            except pywintypes.error as exc:
                raise BrokenPipeError from exc
            data = data[n:]

    def recv(self, n: int) -> bytes:
        ov, buf = self._overlapped(), win32file.AllocateReadBuffer(n)
        try:
            win32file.ReadFile(self.handle, buf, ov)
            return bytes(buf[:self._finish(ov)])
        except pywintypes.error as exc:
            if exc.winerror in GONE:
                return b""
            raise OSError(exc.winerror, "pipe read failed") from exc

    def readable(self) -> bool:
        try:
            return win32pipe.PeekNamedPipe(self.handle, 0)[1] > 0
        except pywintypes.error as exc:
            raise Closed from exc

    def close(self) -> None:
        self.handle.Close()


def new_name() -> str:
    return rf"\\.\pipe\deskpilot-{secrets.token_hex(16)}"


def create(name: str, first: bool = True, instances: int = 1, node: bool = False) -> PipeSocket:
    """Raises if `first` and another program has already claimed the name.

    `node`: the shell connects, and Node asks for every write right. That includes making further
    instances, which `instances` still limits.
    """
    mode = (win32pipe.PIPE_ACCESS_DUPLEX | win32file.FILE_FLAG_OVERLAPPED
            | (FIRST_PIPE_INSTANCE if first else 0))
    # Windows checks these rights again for each further instance, also when we make it.
    rights = nt.FILE_GENERIC_READ | nt.FILE_GENERIC_WRITE if node or instances > 1 \
        else CLIENT_RIGHTS
    return PipeSocket(win32pipe.CreateNamedPipe(
        name, mode,
        win32pipe.PIPE_TYPE_BYTE | win32pipe.PIPE_READMODE_BYTE | win32pipe.PIPE_WAIT
        | REJECT_REMOTE_CLIENTS,
        instances, 65536, 65536, 0, security_attributes(rights)))


def create_all(name: str, instances: int) -> list[PipeSocket]:
    """Every instance the name may ever have, at once. Nobody can add one later, and if somebody
    got in between, the last one fails and the server does not start."""
    return [create(name, i == 0, instances) for i in range(instances)]


def accept(pipe: PipeSocket, timeout: float | None = None) -> None:
    ov = pipe._overlapped()
    if win32pipe.ConnectNamedPipe(pipe.handle, ov) == winerror.ERROR_PIPE_CONNECTED:
        return
    pipe.settimeout(timeout)
    try:
        pipe._finish(ov)
    finally:
        pipe.settimeout(None)


def disconnect(pipe: PipeSocket) -> None:
    """Drop this client. The instance stays ours and can accept the next one."""
    win32pipe.DisconnectNamedPipe(pipe.handle)


def connect(name: str, wait: float = 5.0) -> PipeSocket:
    limit = time.monotonic() + wait
    while True:
        try:
            return PipeSocket(win32file.CreateFile(
                name, nt.FILE_READ_DATA | nt.FILE_WRITE_DATA, 0, None,
                win32con.OPEN_EXISTING, win32file.FILE_FLAG_OVERLAPPED, None))
        except pywintypes.error as exc:
            if exc.winerror != winerror.ERROR_PIPE_BUSY or time.monotonic() > limit:
                raise
            time.sleep(0.01)


def client_pid(pipe: PipeSocket) -> int:
    return win32pipe.GetNamedPipeClientProcessId(pipe.handle)
