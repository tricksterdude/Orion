import ctypes
import os
import subprocess
import threading
import time
from ctypes import wintypes
from pathlib import Path


class MpcBeSlaveError(RuntimeError):
    pass


# MPC-BE's own unofficial remote-control API (src/apps/mplayerc/mpcapi.h in
# Aleksoid1978/MPC-BE - read directly from that source, not assumed from
# MPC-HC). This is a completely separate channel from the web interface
# variables.html already uses: it is a WM_COPYDATA protocol, and unlike
# variables.html it does carry the currently selected audio track. See
# docs/mpc-be.md for the full research trail and why this exists.
#
# The handshake is one-directional and launch-time only: a host cannot
# attach this channel to an MPC-BE instance that is already running. MPC-BE
# must be started with "/slave <hwnd>" (its own header's wording), where
# <hwnd> is a window handle the host already owns; MPC-BE then sends a
# CMD_CONNECT message back to that window containing MPC-BE's own handle.
# There is no host-to-MPC "CMD_CONNECT" - every 0x5xxxxxxx command below is
# sent BY MPC-BE; every 0xAxxxxxxx command is sent TO MPC-BE.
CMD_CONNECT = 0x50000000
CMD_STATE = 0x50000001
CMD_PLAYMODE = 0x50000002
CMD_NOWPLAYING = 0x50000003
CMD_LISTSUBTITLETRACKS = 0x50000004
CMD_LISTAUDIOTRACKS = 0x50000005
CMD_PLAYLIST = 0x50000006
CMD_CURRENTPOSITION = 0x50000007
CMD_NOTIFYSEEK = 0x50000008
CMD_NOTIFYENDOFSTREAM = 0x50000009
CMD_VERSION = 0x5000000A
CMD_DISCONNECT = 0x5000000B

CMD_SETAUDIOTRACK = 0xA0002004
CMD_SETSUBTITLETRACK = 0xA0002005
CMD_GETSUBTITLETRACKS = 0xA0003000
CMD_GETAUDIOTRACKS = 0xA0003001
CMD_GETNOWPLAYING = 0xA0003002
CMD_GETCURRENTPOSITION = 0xA0003004
CMD_GETVERSION = 0xA0003006
CMD_TOGGLEFULLSCREEN = 0xA0004000

WM_COPYDATA = 0x004A
HWND_MESSAGE = -3
SMTO_ABORTIFHUNG = 0x0002
WM_QUIT = 0x0012

PROCESS_NAMES = {"mpc-be64.exe", "mpc-be.exe"}


def decode_params(text):
    """MPC-BE joins multi-value payloads with '|' (mpcapi.h's own wording).
    A payload with no '|' is still a single one-item list.
    """

    return (text or "").split("|")


def parse_audio_tracks(payload):
    """CMD_LISTAUDIOTRACKS's payload: one parameter per track name, then a
    final parameter that is the active track's index. An idle/track-less
    reply is a single sentinel value (-1 no tracks, -2 no file loaded,
    mirroring MPC-HC's own JSON status using the same sentinels) rather than
    a real track list - treated the same way here: no active track.
    """

    parts = decode_params(payload)

    if len(parts) == 1 and parts[0].lstrip("-").isdigit() and int(parts[0]) < 0:
        return [], None

    if len(parts) < 2:
        return [], None

    *names, active_text = parts

    try:
        active_index = int(active_text)
    except (TypeError, ValueError):
        return [name.strip() for name in names], None

    if not 0 <= active_index < len(names):
        return [name.strip() for name in names], None

    return [name.strip() for name in names], active_index


def selected_audio_track(payload):
    """(index, name) of the active track from a CMD_LISTAUDIOTRACKS payload,
    or (None, None) if nothing is genuinely selected.
    """

    names, active_index = parse_audio_tracks(payload)

    if active_index is None:
        return None, None

    return active_index, names[active_index] or None


class _CopyDataStruct(ctypes.Structure):
    _fields_ = [
        ("dwData", ctypes.c_size_t),
        ("cbData", wintypes.DWORD),
        ("lpData", ctypes.c_void_p),
    ]


class _WndClass(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", ctypes.c_void_p),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


_WNDPROC = ctypes.WINFUNCTYPE(
    ctypes.c_ssize_t,
    wintypes.HWND,
    wintypes.UINT,
    wintypes.WPARAM,
    wintypes.LPARAM,
)


def _bind_api(user32, kernel32):
    # Every one of these must have explicit argtypes/restype. Without them,
    # ctypes falls back to guessing each argument's marshaling from its
    # Python type, which silently mis-handles pointer-sized values (HWND,
    # HINSTANCE, LRESULT) on 64-bit Windows - confirmed live: CreateWindowExW
    # genuinely failed until this was added (24 September 2026).
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    kernel32.GetCurrentThreadId.argtypes = []
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD

    user32.RegisterClassW.argtypes = [ctypes.POINTER(_WndClass)]
    user32.RegisterClassW.restype = wintypes.ATOM

    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HWND,
        wintypes.HMENU,
        wintypes.HINSTANCE,
        wintypes.LPVOID,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND

    user32.DefWindowProcW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    user32.DefWindowProcW.restype = ctypes.c_ssize_t

    user32.GetMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG),
        wintypes.HWND,
        wintypes.UINT,
        wintypes.UINT,
    ]
    user32.GetMessageW.restype = ctypes.c_int

    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.TranslateMessage.restype = wintypes.BOOL

    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.restype = ctypes.c_ssize_t

    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.DestroyWindow.restype = wintypes.BOOL

    user32.UnregisterClassW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.HINSTANCE,
    ]
    user32.UnregisterClassW.restype = wintypes.BOOL

    user32.SendMessageTimeoutW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
        wintypes.UINT,
        wintypes.UINT,
        ctypes.POINTER(wintypes.DWORD),
    ]
    user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t

    user32.PostThreadMessageW.argtypes = [
        wintypes.DWORD,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    user32.PostThreadMessageW.restype = wintypes.BOOL


class MpcBeSlaveSession:
    """A live WM_COPYDATA session with one StreamGaffer-launched MPC-BE
    instance. This is deliberately separate from MpcBeController's existing,
    already live-tested variables.html polling, which keeps working exactly
    as before regardless of this class. A session only exists for MPC-BE
    processes StreamGaffer itself starts in slave mode - it cannot attach to
    an MPC-BE window the user opened normally; see the module docstring.

    NOT YET LIVE-VERIFIED. The protocol constants and payload parsing above
    are read directly from MPC-BE's own source and are covered by unit
    tests. The Win32 message-only-window plumbing below follows the
    standard, well-documented WM_COPYDATA pattern but has not been run
    against a real MPC-BE process yet - see docs/mpc-be.md for the required
    live-test procedure before this is relied on.
    """

    CLASS_NAME = "OrionMpcBeSlaveListener"
    CONNECT_TIMEOUT = 8.0
    REQUEST_TIMEOUT = 3.0
    SEND_TIMEOUT_MS = 2000

    def __init__(self, executable=None, user32=None, kernel32=None):

        self.executable = (
            Path(executable) if executable is not None else None
        )
        self._user32 = user32 or ctypes.windll.user32
        self._kernel32 = kernel32 or ctypes.windll.kernel32
        _bind_api(self._user32, self._kernel32)

        self._lock = threading.Lock()
        # Serializes whole _request() calls (send through wait), separate
        # from _lock above which only ever guards brief dict mutations.
        # Without this, two callers requesting the same
        # response_command_id at once (the 1-second background playback
        # poller and a mobile-triggered call both list audio tracks, for
        # example) silently clobber each other's entry in self._events -
        # whichever request's reply actually arrives signals whoever is
        # currently registered, not necessarily its own caller, so the
        # other caller waits out the full timeout for a reply that will
        # never come. Confirmed live 2026-09-29: this is what was
        # actually behind "MPC-BE hangs/audio doesn't come back" after
        # a mobile track switch, not just the extra round trips fixed
        # separately.
        self._request_lock = threading.Lock()
        self._responses = {}
        self._events = {}
        self._hwnd = None
        self._mpc_hwnd = None
        self._thread = None
        self._thread_id = None
        self._process = None
        self._wndproc = None
        self._class_atom = None

    @classmethod
    def candidate_paths(cls, environment=None):

        environment = environment or os.environ
        candidates = []

        for variable, folder, filename in (
            # The installer's real default folder is plain "MPC-BE" even
            # for the 64-bit build - confirmed on Richard's actual PC
            # (24 September 2026), not the "MPC-BE x64" folder name several
            # download sites describe. Both are kept as candidates since
            # that naming isn't guaranteed identical across installer
            # versions.
            ("ProgramFiles", "MPC-BE", "mpc-be64.exe"),
            ("ProgramFiles", "MPC-BE x64", "mpc-be64.exe"),
            ("ProgramFiles(x86)", "MPC-BE", "mpc-be.exe"),
        ):
            root = environment.get(variable)

            if not root:
                continue

            path = Path(root) / folder / filename

            if path not in candidates:
                candidates.append(path)

        return tuple(candidates)

    @classmethod
    def installed_path(cls, environment=None):

        for path in cls.candidate_paths(environment):
            try:
                if path.is_file():
                    return path
            except OSError:
                continue

        return None

    def _resolve_executable(self):

        if self.executable is not None:
            return self.executable

        return self.installed_path()

    def _wndproc_callback(self, hwnd, message, wparam, lparam):

        if message == WM_COPYDATA:
            data = ctypes.cast(
                lparam, ctypes.POINTER(_CopyDataStruct)
            ).contents

            command_id = int(data.dwData)
            text = ""

            if data.lpData and data.cbData:
                # mpcapi.h: payloads are null-terminated Unicode (UTF-16LE)
                # strings; cbData is the byte length including that
                # terminator.
                raw = ctypes.string_at(data.lpData, data.cbData)
                text = raw.decode("utf-16-le", errors="replace").rstrip(
                    "\x00"
                )

            if command_id == CMD_CONNECT:
                try:
                    self._mpc_hwnd = int(text.split("|")[0])
                except (TypeError, ValueError, IndexError):
                    self._mpc_hwnd = None

            with self._lock:
                self._responses[command_id] = text
                event = self._events.get(command_id)

            if event is not None:
                event.set()

            return 1

        return self._user32.DefWindowProcW(
            hwnd, message, wparam, lparam
        )

    def _run_message_loop(self, ready_event, error_box):

        try:
            hinstance = self._kernel32.GetModuleHandleW(None)
            self._wndproc = _WNDPROC(self._wndproc_callback)

            wndclass = _WndClass()
            wndclass.style = 0
            wndclass.lpfnWndProc = ctypes.cast(
                self._wndproc, ctypes.c_void_p
            )
            wndclass.hInstance = hinstance
            wndclass.lpszClassName = self.CLASS_NAME

            self._class_atom = self._user32.RegisterClassW(
                ctypes.byref(wndclass)
            )

            if not self._class_atom:
                raise MpcBeSlaveError(
                    "Could not register the listener window class "
                    f"(GetLastError={ctypes.GetLastError()})."
                )

            self._hwnd = self._user32.CreateWindowExW(
                0,
                self.CLASS_NAME,
                "OrionMpcBeSlaveListener",
                0,
                0,
                0,
                0,
                0,
                wintypes.HWND(HWND_MESSAGE),
                None,
                hinstance,
                None,
            )

            if not self._hwnd:
                raise MpcBeSlaveError(
                    "Could not create the listener window "
                    f"(GetLastError={ctypes.GetLastError()})."
                )

            self._thread_id = self._kernel32.GetCurrentThreadId()
        except Exception as error:  # noqa: BLE001 - surfaced to caller
            error_box.append(error)
            ready_event.set()
            return

        ready_event.set()

        message = wintypes.MSG()

        while self._user32.GetMessageW(
            ctypes.byref(message), None, 0, 0
        ) > 0:
            self._user32.TranslateMessage(ctypes.byref(message))
            self._user32.DispatchMessageW(ctypes.byref(message))

        if self._hwnd:
            self._user32.DestroyWindow(self._hwnd)

        if self._class_atom:
            self._user32.UnregisterClassW(self.CLASS_NAME, hinstance)

    def connect(self, timeout=None):

        if self._thread is not None:
            raise MpcBeSlaveError("Already connected.")

        executable = self._resolve_executable()

        if executable is None:
            raise MpcBeSlaveError(
                "MPC-BE was not found in its default install location."
            )

        ready_event = threading.Event()
        error_box = []

        self._thread = threading.Thread(
            target=self._run_message_loop,
            args=(ready_event, error_box),
            name="orion-mpc-be-slave-listener",
            daemon=True,
        )
        self._thread.start()

        if not ready_event.wait(5.0) or error_box or not self._hwnd:
            self.close()

            if error_box:
                raise error_box[0]

            raise MpcBeSlaveError(
                "The listener window did not start in time."
            )

        connect_event = threading.Event()

        with self._lock:
            self._events[CMD_CONNECT] = connect_event

        try:
            self._process = subprocess.Popen(
                [
                    str(executable),
                    "/slave",
                    str(int(self._hwnd)),
                ],
                creationflags=getattr(
                    subprocess, "CREATE_NO_WINDOW", 0
                ),
            )
        except (OSError, subprocess.SubprocessError) as error:
            self.close()
            raise MpcBeSlaveError(
                "Could not launch MPC-BE in slave mode."
            ) from error

        deadline = timeout if timeout is not None else self.CONNECT_TIMEOUT

        if not connect_event.wait(deadline) or self._mpc_hwnd is None:
            self.close()
            raise MpcBeSlaveError(
                "MPC-BE did not report its handshake in time."
            )

        # Confirmed live (2026-09-28) that MPC-BE's own "/fullscreen"
        # CLI switch does nothing in slave mode. CMD_TOGGLEFULLSCREEN is
        # the one lever this WM_COPYDATA channel actually has, so it is
        # sent right after the handshake - there is no CMD_OPENFILE in
        # this protocol for a later "file just loaded" moment to hook
        # instead.
        self.toggle_fullscreen()

        return True

    def _send(self, command_id, param=""):

        if self._hwnd is None or self._mpc_hwnd is None:
            return False

        text = (param or "") + "\x00"
        encoded = text.encode("utf-16-le")
        buffer = ctypes.create_string_buffer(encoded, len(encoded))

        data = _CopyDataStruct()
        data.dwData = command_id
        data.cbData = len(encoded)
        data.lpData = ctypes.cast(buffer, ctypes.c_void_p)

        result = wintypes.DWORD()

        sent = self._user32.SendMessageTimeoutW(
            self._mpc_hwnd,
            WM_COPYDATA,
            self._hwnd,
            # WM_COPYDATA's lParam is a POINTER(COPYDATASTRUCT) reused as a
            # plain LPARAM integer - SendMessageTimeoutW's own lParam
            # argtype must stay a plain integer type (WPARAM/LPARAM are
            # also used for ordinary non-pointer messages elsewhere), so
            # the pointer has to be passed as its numeric address rather
            # than a byref()/POINTER object, which ctypes refuses for a
            # plain-integer argtype.
            ctypes.addressof(data),
            SMTO_ABORTIFHUNG,
            self.SEND_TIMEOUT_MS,
            ctypes.byref(result),
        )

        return bool(sent)

    def _request(self, command_id, response_command_id, param="", timeout=None):

        if self._hwnd is None or self._mpc_hwnd is None:
            return None

        # Held for the whole send-through-wait round trip, not just the
        # dict setup below - see the comment on _request_lock in
        # __init__ for why this has to cover the full request, not only
        # the brief self._lock critical sections.
        with self._request_lock:

            event = threading.Event()

            with self._lock:
                self._events[response_command_id] = event
                self._responses.pop(response_command_id, None)

            if not self._send(command_id, param):
                return None

            deadline = (
                timeout if timeout is not None else self.REQUEST_TIMEOUT
            )

            if not event.wait(deadline):
                return None

            with self._lock:
                return self._responses.get(response_command_id)

    def toggle_fullscreen(self):

        # CMD_TOGGLEFULLSCREEN (mpcapi.h) is fire-and-forget - MPC-BE
        # sends no reply to it, unlike the CMD_GET* commands above, so
        # this only confirms the message was delivered, not that the
        # toggle actually happened.
        return self._send(CMD_TOGGLEFULLSCREEN)

    def set_audio_track(self, index):

        # CMD_SETAUDIOTRACK (mpcapi.h): "Parameter 1: index of the
        # audio track" - also fire-and-forget, same as
        # toggle_fullscreen(). A later CMD_GETAUDIOTRACKS confirms
        # whether it actually took.
        return self._send(CMD_SETAUDIOTRACK, str(int(index)))

    def set_subtitle_track(self, index):

        # CMD_SETSUBTITLETRACK (mpcapi.h): "Parameter 1: index of the
        # subtitle track, -1 for disabling subtitles".
        return self._send(CMD_SETSUBTITLETRACK, str(int(index)))

    def selected_audio_track(self, timeout=None):

        payload = self._request(
            CMD_GETAUDIOTRACKS, CMD_LISTAUDIOTRACKS, timeout=timeout
        )

        if payload is None:
            return None, None

        return selected_audio_track(payload)

    def audio_track_names(self, timeout=None):

        payload = self._request(
            CMD_GETAUDIOTRACKS, CMD_LISTAUDIOTRACKS, timeout=timeout
        )

        if payload is None:
            return []

        names, _active_index = parse_audio_tracks(payload)
        return names

    def subtitle_track_names(self, timeout=None):

        # CMD_LISTSUBTITLETRACKS's payload shares CMD_LISTAUDIOTRACKS's
        # own format (mpcapi.h) - one parameter per track name, then the
        # active index - so the same parser applies.
        payload = self._request(
            CMD_GETSUBTITLETRACKS, CMD_LISTSUBTITLETRACKS, timeout=timeout
        )

        if payload is None:
            return []

        names, _active_index = parse_audio_tracks(payload)
        return names

    def list_audio_tracks(self, timeout=None):

        # (names, active_index) from a single CMD_LISTAUDIOTRACKS round
        # trip - audio_track_names() and selected_audio_track() above
        # each separately re-request this exact same payload, which
        # doubles tracks()'s real-world wait time for no reason since
        # both are already derived from one response. Used by
        # MpcBeController.tracks() specifically for that reason.
        payload = self._request(
            CMD_GETAUDIOTRACKS, CMD_LISTAUDIOTRACKS, timeout=timeout
        )

        if payload is None:
            return [], None

        return parse_audio_tracks(payload)

    def list_subtitle_tracks(self, timeout=None):

        # Same one-request shape as list_audio_tracks(), for subtitles.
        payload = self._request(
            CMD_GETSUBTITLETRACKS, CMD_LISTSUBTITLETRACKS, timeout=timeout
        )

        if payload is None:
            return [], None

        return parse_audio_tracks(payload)

    def selected_subtitle_track(self, timeout=None):

        # Same payload shape as selected_audio_track() above - see
        # subtitle_track_names()'s own note on why parse_audio_tracks
        # applies here too.
        payload = self._request(
            CMD_GETSUBTITLETRACKS, CMD_LISTSUBTITLETRACKS, timeout=timeout
        )

        if payload is None:
            return None, None

        return selected_audio_track(payload)

    def is_connected(self):

        if self._hwnd is None or self._mpc_hwnd is None:
            return False

        if self._process is not None and self._process.poll() is not None:
            # The slave-launched MPC-BE process has exited; our own
            # listener window can still be alive even though this session
            # is now stale - a gap flagged as unverified after the first
            # live test, closed here.
            return False

        return True

    def close(self):

        if self._thread_id:
            self._user32.PostThreadMessageW(
                self._thread_id, WM_QUIT, 0, 0
            )

        if self._thread is not None:
            self._thread.join(timeout=5)

        if self._process is not None and self._process.poll() is None:
            # Slave mode is an StreamGaffer-owned session, not ownership of
            # the player itself - closing our listener must never also
            # close MPC-BE or interrupt playback.
            pass

        self._thread = None
        self._hwnd = None
        self._mpc_hwnd = None
        self._thread_id = None


# A process-wide shared session, not a per-instance one. MpcBeController
# instances are created independently in more than one place (a launch
# route in app/api/routes.py, and separately by ProviderManager for the
# actual polling MpcBePlaybackProvider) with no direct link between them -
# the same pattern app/televisions/android_tv.py already uses (a class-level
# cache) for the same underlying reason: whichever controller instance is
# actually polling playback needs to see the session a launch action
# connected, regardless of which object made that connection.
_shared_lock = threading.Lock()
_shared_session = None


def get_shared_slave_session():

    with _shared_lock:
        return _shared_session


def start_shared_slave_session(timeout=None, session_factory=None):

    global _shared_session

    with _shared_lock:
        if _shared_session is not None and _shared_session.is_connected():
            return _shared_session

        if _shared_session is not None:
            try:
                _shared_session.close()
            except Exception:
                pass

        session = (session_factory or MpcBeSlaveSession)()
        session.connect(timeout=timeout)
        _shared_session = session
        return session


def stop_shared_slave_session():

    global _shared_session

    with _shared_lock:
        if _shared_session is not None:
            try:
                _shared_session.close()
            except Exception:
                pass

        _shared_session = None
