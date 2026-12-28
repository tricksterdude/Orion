import json
import os
import re
import subprocess
import threading
import time
from ctypes import (
    POINTER,
    WINFUNCTYPE,
    byref,
    create_unicode_buffer,
    windll,
)
from ctypes import wintypes
from pathlib import Path

import psutil

from app.nuvio_bridge import nuvio_playback_telemetry


class WindowsWindowActivator:

    SW_SHOWNORMAL = 1
    SW_MAXIMIZE = 3
    SW_RESTORE = 9
    HWND_TOPMOST = -1
    HWND_NOTOPMOST = -2
    SWP_NOSIZE = 0x0001
    SWP_NOMOVE = 0x0002
    SWP_SHOWWINDOW = 0x0040
    WM_CLOSE = 0x0010

    @staticmethod
    def _windows_api():

        if os.name != "nt":
            return None

        try:
            user32 = windll.user32
            kernel32 = windll.kernel32
        except (AttributeError, OSError):
            return None

        callback = WINFUNCTYPE(
            wintypes.BOOL,
            wintypes.HWND,
            wintypes.LPARAM,
        )
        user32.EnumWindows.argtypes = [
            callback,
            wintypes.LPARAM,
        ]
        user32.GetWindowThreadProcessId.argtypes = [
            wintypes.HWND,
            POINTER(wintypes.DWORD),
        ]
        user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        user32.GetWindowTextLengthW.argtypes = [
            wintypes.HWND,
        ]
        user32.GetWindowTextLengthW.restype = wintypes.INT
        user32.GetWindowTextW.argtypes = [
            wintypes.HWND,
            wintypes.LPWSTR,
            wintypes.INT,
        ]
        user32.IsWindowVisible.argtypes = [wintypes.HWND]
        user32.IsWindowVisible.restype = wintypes.BOOL
        user32.IsIconic.argtypes = [wintypes.HWND]
        user32.IsIconic.restype = wintypes.BOOL
        user32.ShowWindowAsync.argtypes = [
            wintypes.HWND,
            wintypes.INT,
        ]
        user32.ShowWindowAsync.restype = wintypes.BOOL
        user32.BringWindowToTop.argtypes = [wintypes.HWND]
        user32.BringWindowToTop.restype = wintypes.BOOL
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.SetForegroundWindow.restype = wintypes.BOOL
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.AttachThreadInput.argtypes = [
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.BOOL,
        ]
        user32.AttachThreadInput.restype = wintypes.BOOL
        user32.SetWindowPos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            wintypes.INT,
            wintypes.INT,
            wintypes.INT,
            wintypes.INT,
            wintypes.UINT,
        ]
        user32.SetWindowPos.restype = wintypes.BOOL
        switch = getattr(user32, "SwitchToThisWindow", None)

        if switch is not None:
            switch.argtypes = [wintypes.HWND, wintypes.BOOL]

        user32.PostMessageW.argtypes = [
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        user32.PostMessageW.restype = wintypes.BOOL
        user32.IsWindow.argtypes = [wintypes.HWND]
        user32.IsWindow.restype = wintypes.BOOL

        kernel32.GetCurrentThreadId.restype = wintypes.DWORD
        return user32, kernel32, callback

    @staticmethod
    def _window_title(user32, handle):

        length = user32.GetWindowTextLengthW(handle)

        if length <= 0:
            return ""

        buffer = create_unicode_buffer(length + 1)
        user32.GetWindowTextW(handle, buffer, length + 1)
        return buffer.value

    def _find_window(self, api, process_ids, title_hint):

        user32, _, callback_type = api
        process_ids = set(process_ids)
        title_hint = str(title_hint or "").casefold()
        named_process_matches = []
        untitled_process_matches = []
        title_matches = []

        @callback_type
        def visit(handle, _):

            if not user32.IsWindowVisible(handle):
                return True

            process_id = wintypes.DWORD()
            user32.GetWindowThreadProcessId(
                handle,
                byref(process_id),
            )
            title = self._window_title(user32, handle)

            if process_id.value in process_ids:
                if title.strip():
                    named_process_matches.append(
                        (handle, title.strip().casefold())
                    )
                else:
                    untitled_process_matches.append(handle)
                return True

            # An exact title remains a safe fallback while a launcher hands
            # its window to a child process. A broader title match is allowed
            # only when no process identity is available, so an unrelated
            # document containing the player name can never be selected.
            if title_hint:
                normalised_title = title.strip().casefold()

                if (
                    normalised_title == title_hint
                    or (
                        not process_ids
                        and title_hint in normalised_title
                    )
                ):
                    title_matches.append(handle)

            return True

        user32.EnumWindows(visit, 0)

        for handle, title in named_process_matches:
            if title_hint and title_hint in title:
                return handle

        if named_process_matches:
            return named_process_matches[0][0]

        if title_matches:
            return title_matches[0]

        if untitled_process_matches:
            return untitled_process_matches[0]

        return None

    @staticmethod
    def _bring_forward(api, handle, show_command=None):

        user32, kernel32, _ = api
        current_thread = kernel32.GetCurrentThreadId()
        target_thread = user32.GetWindowThreadProcessId(
            handle,
            None,
        )
        foreground = user32.GetForegroundWindow()
        foreground_thread = (
            user32.GetWindowThreadProcessId(foreground, None)
            if foreground
            else 0
        )
        attached = []

        try:
            for thread in (foreground_thread, target_thread):
                if thread and thread != current_thread:
                    if user32.AttachThreadInput(
                        current_thread,
                        thread,
                        True,
                    ):
                        attached.append(thread)

            user32.ShowWindowAsync(
                handle,
                (
                    WindowsWindowActivator.SW_RESTORE
                    if show_command is None
                    else int(show_command)
                ),
            )
            user32.BringWindowToTop(handle)
            user32.SetForegroundWindow(handle)

            if user32.GetForegroundWindow() != handle:
                flags = (
                    WindowsWindowActivator.SWP_NOMOVE
                    | WindowsWindowActivator.SWP_NOSIZE
                    | WindowsWindowActivator.SWP_SHOWWINDOW
                )
                user32.SetWindowPos(
                    handle,
                    WindowsWindowActivator.HWND_TOPMOST,
                    0,
                    0,
                    0,
                    0,
                    flags,
                )
                user32.SetWindowPos(
                    handle,
                    WindowsWindowActivator.HWND_NOTOPMOST,
                    0,
                    0,
                    0,
                    0,
                    flags,
                )
                user32.SetForegroundWindow(handle)

            if user32.GetForegroundWindow() != handle:
                switch = getattr(
                    user32,
                    "SwitchToThisWindow",
                    None,
                )

                if switch is not None:
                    switch(handle, True)

            return (
                user32.GetForegroundWindow() == handle
                and not user32.IsIconic(handle)
            )
        finally:
            for thread in reversed(attached):
                user32.AttachThreadInput(
                    current_thread,
                    thread,
                    False,
                )

    # _bring_forward() below calls AttachThreadInput/SetForegroundWindow
    # against another process's window - if that window's own thread
    # isn't currently pumping messages (busy, or a second launched
    # instance stuck mid-handoff to the first), those calls can block
    # this thread indefinitely. Confirmed live (2026-09-30): a second
    # Nuvio launch spawned a genuine duplicate process, and StreamGaffer
    # froze trying to activate its window - killing the stray process
    # was what freed it, not anything timing out on its own. Running the
    # attempt on its own thread and abandoning it past a bound is the
    # only way to enforce a real timeout on a call Python itself cannot
    # interrupt once it's blocked inside the Windows API.
    def _bring_forward_bounded(self, api, handle, show_command, timeout):

        result = {"value": False}

        def attempt():
            result["value"] = self._bring_forward(
                api,
                handle,
                show_command,
            )

        worker = threading.Thread(target=attempt, daemon=True)
        worker.start()
        worker.join(max(float(timeout), 0.0))

        if worker.is_alive():
            # Still stuck against an unresponsive window - abandon it
            # rather than let it block the caller forever. The thread
            # leaks (Python cannot force-kill a blocked one), but it's
            # pinned to this one stuck call, not something that
            # accumulates under normal use.
            return False

        return result["value"]

    def activate(
        self,
        process_ids=None,
        process_id_supplier=None,
        title_hint="Nuvio",
        timeout=10.0,
        settle_seconds=0.6,
        show_command=None,
    ):

        api = self._windows_api()

        if api is None:
            return False

        deadline = time.monotonic() + max(float(timeout), 0.0)
        stable_handle = None
        stable_since = None

        while True:
            current_process_ids = set(process_ids or ())

            if callable(process_id_supplier):
                try:
                    current_process_ids.update(
                        process_id_supplier() or ()
                    )
                except (OSError, RuntimeError, TypeError, ValueError):
                    pass

            handle = self._find_window(
                api,
                current_process_ids,
                title_hint,
            )

            attempt_budget = min(
                3.0,
                max(deadline - time.monotonic(), 0.1),
            )

            if handle is not None and self._bring_forward_bounded(
                api,
                handle,
                show_command,
                attempt_budget,
            ):
                now = time.monotonic()

                if stable_handle != handle:
                    stable_handle = handle
                    stable_since = now
                elif (
                    stable_since is not None
                    and now - stable_since
                    >= max(float(settle_seconds), 0.0)
                ):
                    return True
            else:
                stable_handle = None
                stable_since = None

            if time.monotonic() >= deadline:
                return False

            time.sleep(0.2)

    def close(
        self,
        process_ids=None,
        process_id_supplier=None,
        title_hint="",
        timeout=10.0,
    ):
        """Closes a window the same way its own titlebar X button does
        (WM_CLOSE), not a process kill - lets the app run its own
        normal shutdown/save routine rather than skipping it.

        Confirmed necessary for MPC-HC specifically (2026-10-01):
        MPC-HC only writes a file's final resume position to its
        history on a graceful exit - a hard kill, or its own Stop menu
        command, both lose or reset it instead.
        """

        api = self._windows_api()

        if api is None:
            return False

        current_process_ids = set(process_ids or ())

        if callable(process_id_supplier):
            try:
                current_process_ids.update(
                    process_id_supplier() or ()
                )
            except (OSError, RuntimeError, TypeError, ValueError):
                pass

        handle = self._find_window(
            api,
            current_process_ids,
            title_hint,
        )

        if handle is None:
            return False

        return self._request_close(api, handle, timeout)

    @staticmethod
    def _request_close(api, handle, timeout):

        user32, _, _ = api

        user32.PostMessageW(handle, WindowsWindowActivator.WM_CLOSE, 0, 0)

        deadline = time.monotonic() + max(float(timeout), 0.0)

        while time.monotonic() < deadline:
            if not user32.IsWindow(handle):
                return True
            time.sleep(0.2)

        return not user32.IsWindow(handle)


class NuvioController:

    TRACE_MARKERS = (
        "(StreamsRepo)",
        "(NativePlayerControls)",
    )
    TRACE_URL = re.compile(r"https?://[^\s\"']+")
    TRACE_HEADERS = re.compile(
        r"(?i)\bheaders\s*=.*$"
    )
    TRACE_SECRET = re.compile(
        r"(?i)\b(authorization|cookie|token|password|api[_-]?key)"
        r"\s*[=:]\s*\S+"
    )
    TRACE_MAX_LENGTH = 800

    PROCESS_NAME = "nuvio.exe"
    # Nuvio versions this PC's StreamGaffer has actually seen report
    # playback the way it reads telemetry. Evidence, not a gate: every
    # installed version is attempted (see playback_detection_supported);
    # this saved list only powers the "not yet confirmed" on-screen note
    # and disappears by itself after the first confirmed playback.
    CONFIRMED_VERSIONS_FILENAME = "nuvio_telemetry_confirmed.json"
    VERSION_PATTERN = re.compile(
        r"-Djpackage\.app-version=([^\r\n]+)"
    )

    # A freshly launched Nuvio process is not always visible to
    # is_running()'s process-name scan the instant Popen returns - a
    # click on "Launch" arriving in that gap saw "not running" and
    # spawned a genuine second instance (confirmed live 2026-09-30, two
    # nuvio.exe processes in Task Manager, one of them stuck). Trusting
    # the concrete process we just spawned ourselves, for this many
    # seconds after launching it, closes that gap without waiting on the
    # name scan to catch up.
    LAUNCH_SETTLE_SECONDS = 15

    def __init__(
        self,
        process_iter=None,
        process_launcher=None,
        executable=None,
        environment=None,
        window_activator=None,
        telemetry=None,
        confirmed_versions_path=None,
    ):

        self.process_iter = (
            process_iter or psutil.process_iter
        )
        self.process_launcher = (
            process_launcher or subprocess.Popen
        )
        self.environment = (
            dict(environment)
            if environment is not None
            else os.environ
        )
        self.window_activator = (
            window_activator or WindowsWindowActivator()
        )
        self.telemetry = (
            telemetry or nuvio_playback_telemetry
        )
        self._capture_active = False
        self.executable = (
            Path(executable)
            if executable is not None
            else self.nuvio_path(self.environment)
        )
        self._recent_launch_process = None
        self._recent_launch_at = None
        self.confirmed_versions_path = (
            Path(confirmed_versions_path)
            if confirmed_versions_path is not None
            else None
        )
        self._confirmed_versions = self._load_confirmed_versions()

    def _recently_launched_process(self):

        if (
            self._recent_launch_process is None
            or self._recent_launch_at is None
        ):
            return None

        age = time.monotonic() - self._recent_launch_at

        if age > self.LAUNCH_SETTLE_SECONDS:
            return None

        if self._recent_launch_process.poll() is not None:
            # It already exited (crashed, or a fast clean run) - nothing
            # to protect against re-launching over.
            return None

        return self._recent_launch_process

    @staticmethod
    def candidate_paths(environment=None):

        environment = environment or os.environ
        candidates = []

        for variable in (
            "ProgramFiles",
            "ProgramW6432",
        ):

            root = environment.get(variable)

            if root:
                candidates.append(
                    Path(root) / "Nuvio" / "Nuvio.exe"
                )

        local = environment.get("LOCALAPPDATA")

        if local:
            candidates.extend(
                (
                    Path(local)
                    / "Programs"
                    / "Nuvio"
                    / "Nuvio.exe",
                    Path(local)
                    / "Nuvio"
                    / "Nuvio.exe",
                )
            )

        unique = []
        seen = set()

        for candidate in candidates:
            key = str(candidate).casefold()

            if key not in seen:
                unique.append(candidate)
                seen.add(key)

        return unique

    @classmethod
    def nuvio_path(cls, environment=None):

        candidates = cls.candidate_paths(environment)

        for candidate in candidates:
            try:
                if candidate.is_file():
                    return candidate
            except OSError:
                continue

        return candidates[0] if candidates else Path()

    def is_installed(self):

        try:
            return self.executable.is_file()
        except OSError:
            return False

    def is_running(self):

        try:
            processes = self.process_iter(
                ["name", "exe"]
            )

            for process in processes:
                try:
                    name = str(
                        process.info.get("name") or ""
                    ).casefold()
                    executable = str(
                        process.info.get("exe") or ""
                    ).casefold()
                except (
                    psutil.NoSuchProcess,
                    psutil.AccessDenied,
                ):
                    continue

                if name == self.PROCESS_NAME:
                    return True

                if executable and executable == str(
                    self.executable
                ).casefold():
                    return True

        except (psutil.Error, OSError):
            return False

        return False

    def _running_process_ids(self):

        identifiers = set()

        try:
            processes = self.process_iter(
                ["name", "exe", "pid"]
            )

            application_root = str(
                self.executable.parent
            ).rstrip("\\/").casefold()

            for process in processes:
                try:
                    name = str(
                        process.info.get("name") or ""
                    ).casefold()
                    executable = str(
                        process.info.get("exe") or ""
                    ).casefold()
                    matches = (
                        name == self.PROCESS_NAME
                        or (
                            executable
                            and executable
                            == str(self.executable).casefold()
                        )
                        or (
                            application_root
                            and executable.startswith(
                                application_root + os.sep.casefold()
                            )
                        )
                    )

                    if not matches:
                        continue

                    process_id = process.info.get("pid")

                    if process_id:
                        identifiers.add(int(process_id))

                    children = getattr(process, "children", None)

                    if callable(children):
                        for child in children(recursive=True):
                            identifiers.add(int(child.pid))
                except (
                    psutil.NoSuchProcess,
                    psutil.AccessDenied,
                    KeyError,
                    TypeError,
                    ValueError,
                ):
                    continue
        except (psutil.Error, OSError):
            pass

        return identifiers

    def _activate(self, process_ids=None):

        try:
            return bool(
                self.window_activator.activate(
                    process_ids=(
                        set(process_ids or ())
                        | self._running_process_ids()
                    ),
                    process_id_supplier=self._running_process_ids,
                    title_hint="Nuvio",
                    timeout=10.0,
                )
            )
        except (OSError, RuntimeError, TypeError, ValueError):
            return False

    def installed_version(self):

        configuration = (
            self.executable.parent
            / "app"
            / "nuvio.cfg"
        )

        try:
            text = configuration.read_text(
                encoding="utf-8",
                errors="replace",
            )
        except OSError:
            return None

        match = self.VERSION_PATTERN.search(text)

        if match is None:
            return None

        return match.group(1).strip() or None

    def _load_confirmed_versions(self):

        if self.confirmed_versions_path is None:
            return set()

        try:
            document = json.loads(
                self.confirmed_versions_path.read_text(
                    encoding="utf-8"
                )
            )
        except (OSError, ValueError):
            return set()

        versions = (
            document.get("versions")
            if isinstance(document, dict)
            else None
        )

        if not isinstance(versions, list):
            return set()

        return {
            str(version)
            for version in versions
            if version
        }

    def _save_confirmed_versions(self):

        if self.confirmed_versions_path is None:
            return

        try:
            self.confirmed_versions_path.parent.mkdir(
                parents=True,
                exist_ok=True,
            )
            self.confirmed_versions_path.write_text(
                json.dumps(
                    {
                        "versions": sorted(
                            self._confirmed_versions
                        )
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
        except OSError:
            pass

    def telemetry_confirmed(self):
        """Whether StreamGaffer has seen the installed Nuvio version
        report playback. Detection is attempted for every installed
        version; this only says whether the attempt has been seen to
        work on this PC, and it is what the on-screen notes ask about."""

        version = self.installed_version()

        return bool(version) and version in self._confirmed_versions

    def _note_telemetry_evidence(self):
        """One captured console line containing a telemetry marker is
        direct evidence that the installed version reports playback the
        way StreamGaffer reads it, so remember that version as
        confirmed. Called from the capture thread only."""

        version = self.installed_version()

        if not version or version in self._confirmed_versions:
            return

        self._confirmed_versions.add(version)
        self._save_confirmed_versions()

    def playback_detection_supported(self):
        """Detection is attempted for every installed Nuvio version.
        StreamGaffer no longer keeps a hard list of supported versions;
        it learns which versions actually report playback (see
        telemetry_confirmed()) and says so on screen while the installed
        version has not been seen to work yet."""

        return self.is_installed()

    def status(self):

        installed = self.is_installed()
        running = self.is_running()
        version = (
            self.installed_version()
            if installed
            else None
        )

        if running:
            state = "running"
            message = "Nuvio Desktop is already running."
        elif installed:
            state = "stopped"
            message = "Nuvio Desktop is installed and ready to launch."
        else:
            state = "unavailable"
            message = "StreamGaffer could not find Nuvio Desktop."

        return {
            "state": state,
            "installed": installed,
            "running": running,
            "ready": installed,
            "can_launch": installed and not running,
            "version": version,
            "executable": (
                str(self.executable)
                if installed
                else None
            ),
            "playback_detection": installed,
            "telemetry_confirmed": (
                bool(version)
                and version in self._confirmed_versions
            ),
            "playback_capture_active": (
                self._capture_active
            ),
            "message": message,
        }

    def launch(self):

        status = self.status()
        settling = self._recently_launched_process()

        if settling is not None and not status["running"]:
            # is_running()'s process scan hasn't caught up to the
            # process we ourselves spawned moments ago - trust that
            # concrete process instead of falling through and spawning
            # a genuine duplicate (confirmed live 2026-09-30: two real
            # nuvio.exe processes, one of them stuck).
            foregrounded = self._activate({settling.pid})

            return {
                "ok": True,
                "foregrounded": foregrounded,
                "playback_capture_active": self._capture_active,
                "message": "Nuvio Desktop is still starting up.",
            }

        if status["running"]:
            foregrounded = self._activate()

            if self._capture_active:
                message = (
                    "Nuvio Desktop brought to the foreground."
                    if foregrounded
                    else "Nuvio Desktop is already running."
                )
            else:
                message = (
                    "Nuvio Desktop was already running. Close it fully "
                    "and launch it again from StreamGaffer to enable automatic "
                    "cinema switching."
                )

            return {
                "ok": True,
                "foregrounded": foregrounded,
                "playback_capture_active": (
                    self._capture_active
                ),
                "message": message,
            }

        if not status["can_launch"]:
            return {
                "ok": False,
                "message": status["message"],
            }

        try:
            process = self.process_launcher(
                [str(self.executable)],
                cwd=str(self.executable.parent),
                creationflags=getattr(
                    subprocess,
                    "CREATE_NO_WINDOW",
                    0,
                ),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
        except (OSError, subprocess.SubprocessError):
            return {
                "ok": False,
                "message": "StreamGaffer could not launch Nuvio Desktop.",
            }

        self._recent_launch_process = process
        self._recent_launch_at = time.monotonic()

        self._capture_output(process)

        process_id = getattr(process, "pid", None)
        foregrounded = self._activate(
            {process_id} if process_id else None
        )

        return {
            "ok": True,
            "foregrounded": foregrounded,
            "playback_capture_active": (
                self._capture_active
            ),
            "message": (
                "Nuvio Desktop launched in the foreground."
                if foregrounded
                else "Nuvio Desktop launched."
            ),
        }

    def _capture_output(self, process):

        output = getattr(process, "stdout", None)

        if output is None:
            return

        self._capture_active = True

        def consume():

            last_playback_title = None

            try:
                for line in output:
                    trace = self._safe_telemetry_trace(line)

                    if trace is not None:
                        self._note_telemetry_evidence()

                    if trace and "updateControls" in trace:
                        update = re.search(
                            r"title=(.*?)\s+pos=",
                            trace,
                        )
                        title = (
                            update.group(1).strip()
                            if update is not None
                            else None
                        )

                        if title == last_playback_title:
                            trace = None
                        elif title:
                            last_playback_title = title

                    if trace:
                        print(f"Nuvio trace: {trace}")

                    self.telemetry.consume(line)
            except (OSError, ValueError):
                pass
            finally:
                try:
                    output.close()
                except (OSError, ValueError):
                    pass

                self.telemetry.process_stopped()
                self._capture_active = False

        threading.Thread(
            target=consume,
            name="orion-nuvio-telemetry",
            daemon=True,
        ).start()

    @classmethod
    def _safe_telemetry_trace(cls, line):

        trace = str(line or "").strip()

        if not any(
            marker in trace
            for marker in cls.TRACE_MARKERS
        ):
            return None

        trace = cls.TRACE_URL.sub("<url>", trace)
        trace = cls.TRACE_HEADERS.sub(
            "headers=<redacted>",
            trace,
        )
        trace = cls.TRACE_SECRET.sub(
            lambda match: (
                f"{match.group(1)}=<redacted>"
            ),
            trace,
        )

        return trace[:cls.TRACE_MAX_LENGTH]
