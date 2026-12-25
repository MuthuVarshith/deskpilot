"""Named pipe for Windows. NOT TESTED: written on Linux, waiting for check W-2."""

import secrets

import pywintypes
import win32api
import win32con
import win32file
import win32pipe
import win32security

FIRST_PIPE_INSTANCE = 0x00080000
REJECT_REMOTE_CLIENTS = 0x00000008
SE_GROUP_LOGON_ID = 0xC0000000


def logon_sid():
    token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    for sid, attributes in win32security.GetTokenInformation(token, win32security.TokenGroups):
        if attributes & 0xFFFFFFFF & SE_GROUP_LOGON_ID == SE_GROUP_LOGON_ID:
            return sid
    raise RuntimeError("this process has no logon session")


def security_attributes():
    """Only the current logon session. The Windows default would let Everyone read."""
    acl = win32security.ACL()
    # Individual rights: FILE_GENERIC_WRITE would also allow creating more pipe instances.
    rights = (win32con.FILE_READ_DATA | win32con.FILE_WRITE_DATA | win32con.SYNCHRONIZE
              | win32con.FILE_READ_ATTRIBUTES | win32con.FILE_WRITE_ATTRIBUTES)
    acl.AddAccessAllowedAce(win32security.ACL_REVISION, rights, logon_sid())
    sd = win32security.SECURITY_DESCRIPTOR()
    sd.SetSecurityDescriptorDacl(True, acl, False)
    sa = win32security.SECURITY_ATTRIBUTES()
    sa.SECURITY_DESCRIPTOR = sd
    sa.bInheritHandle = False
    return sa


class PipeSocket:
    """Enough of the socket interface for framing.py."""

    def __init__(self, handle):
        self.handle = handle

    def sendall(self, data: bytes) -> None:
        try:
            win32file.WriteFile(self.handle, data)
        except pywintypes.error as exc:
            raise BrokenPipeError from exc

    def recv(self, n: int) -> bytes:
        try:
            return win32file.ReadFile(self.handle, n)[1]
        except pywintypes.error:
            return b""

    def close(self) -> None:
        self.handle.Close()


def new_name() -> str:
    return rf"\\.\pipe\deskpilot-{secrets.token_hex(16)}"


def create(name: str, first: bool) -> PipeSocket:
    """Raises if `first` and another program has already claimed the name."""
    mode = win32pipe.PIPE_ACCESS_DUPLEX | (FIRST_PIPE_INSTANCE if first else 0)
    return PipeSocket(win32pipe.CreateNamedPipe(
        name, mode,
        win32pipe.PIPE_TYPE_BYTE | win32pipe.PIPE_READMODE_BYTE | win32pipe.PIPE_WAIT
        | REJECT_REMOTE_CLIENTS,
        8, 65536, 65536, 0, security_attributes()))


def accept(pipe: PipeSocket) -> None:
    win32pipe.ConnectNamedPipe(pipe.handle, None)


def connect(name: str) -> PipeSocket:
    return PipeSocket(win32file.CreateFile(
        name, win32con.FILE_READ_DATA | win32con.FILE_WRITE_DATA, 0, None,
        win32con.OPEN_EXISTING, 0, None))


def client_pid(pipe: PipeSocket) -> int:
    return win32pipe.GetNamedPipeClientProcessId(pipe.handle)
