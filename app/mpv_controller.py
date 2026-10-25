import json
import re
import time

from app.local_configuration import local_configuration
from app.windows_named_pipe import (
    PipeAccessDeniedError,
    PipeIpcError,
    close_pipe,
    open_pipe,
    read_chunk,
    write_pipe,
)


class MpvConfigurationError(RuntimeError):
    pass


class MpvIpcError(RuntimeError):
    pass


class MpvAccessDeniedError(MpvIpcError):
    """mpv's pipe exists but Windows denied the connection.

    Almost always a Mandatory Integrity Control mismatch: mpv launched by
    Stremio ends up at a higher integrity level than StreamGaffer itself,
    and Windows blocks the "write up" connection. Callers use this to
    decide whether to retry through the elevated detection helper instead
    of just reporting mpv unreachable.
    """


class MpvController:

    DEFAULT_PIPE = r"\\.\pipe\mpv"
    PIPE_PATTERN = re.compile(
        r"^\\\\\.\\pipe\\[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$"
    )

    def __init__(
        self,
        configuration=None,
        opener=None,
        elevated_bridge=None,
    ):

        self.configuration = (
            configuration or local_configuration
        )
        self.opener = opener or NamedPipeClient
        self._elevated_bridge = elevated_bridge

    def _bridge(self):

        # Imported lazily: app.mpv_privilege_bridge imports MpvController
        # itself (to run detection from inside the elevated helper), so a
        # module-level import here would be circular.
        #
        # One bridge for the whole process, not one per controller:
        # several controllers exist at once (diagnostics, the mpv
        # playback watcher), and each owning its own bridge meant each
        # could launch its own helper and show its own UAC prompt, with
        # a decline on one not stopping the others asking again.
        if self._elevated_bridge is None:
            from app.mpv_privilege_bridge import shared_elevated_bridge

            self._elevated_bridge = shared_elevated_bridge()

        return self._elevated_bridge

    @classmethod
    def validate_pipe(cls, value):

        raw = str(value or "").strip()

        if not raw:
            return ""

        if cls.PIPE_PATTERN.fullmatch(raw) is None:
            raise MpvConfigurationError(
                "The mpv pipe name is invalid. "
                "Use a name like \\\\.\\pipe\\mpv."
            )

        return raw

    def pipe_name(self):

        try:
            media = self.configuration.read("media")
            playback = media.get("playback") or {}
        except Exception:
            return ""

        try:
            return self.validate_pipe(
                playback.get("mpv_ipc")
            )
        except MpvConfigurationError:
            return ""

    def is_configured(self):

        return bool(self.pipe_name())

    def is_reachable(self):

        if not self.is_configured():
            return False

        try:
            with self.opener(self.pipe_name()) as client:
                client.request(
                    ["get_property", "idle-active"]
                )
        except MpvAccessDeniedError:
            return self._bridge().request("is_reachable") is True
        except Exception:
            return False

        return True

    def now_playing(self):

        if not self.is_configured():
            return None

        try:
            with self.opener(self.pipe_name()) as client:
                return self._snapshot(client)
        except MpvAccessDeniedError:
            return self._bridge().request("now_playing")
        except Exception:
            return None

    def tracks(self):

        snapshot = self.now_playing()

        if snapshot is None:
            return None

        track_list = snapshot.get("track_list") or []

        def labelled(track_type):

            filtered = [
                track
                for track in track_list
                if isinstance(track, dict) and track.get("type") == track_type
            ]

            entries = []

            for position, track in enumerate(filtered, start=1):
                title = str(track.get("title") or "").strip()
                lang = str(track.get("lang") or "").strip()
                codec = str(track.get("codec") or "").strip()

                # mpv's own track-list rarely carries a real "title" for
                # a file with no embedded track names - lang/codec is
                # the best available label in that case.
                label = title or " ".join(
                    part for part in (lang, codec) if part
                )

                if not label:
                    continue

                entries.append(
                    {
                        "index": position,
                        "label": label,
                        # mpv's own track-list already reports which
                        # track is active - no need to infer it.
                        "selected": bool(track.get("selected")),
                    }
                )

            return entries

        return {
            "audio": labelled("audio"),
            "subtitle": labelled("sub"),
        }

    def close(self):

        if not self.is_configured():
            return False

        try:
            with self.opener(self.pipe_name()) as client:
                client.request(["quit"])
        except MpvAccessDeniedError:
            return self._bridge().request("close") is True
        except Exception:
            return False

        return True

    def toggle_pause(self):

        if not self.is_configured():
            return False

        try:
            with self.opener(self.pipe_name()) as client:
                # mpv's own real toggle command - flips whichever state
                # it's actually in, same shape as Kodi's "toggle" play
                # parameter.
                client.request(["cycle", "pause"])
        except MpvAccessDeniedError:
            return self._bridge().request("toggle_pause") is True
        except Exception:
            return False

        return True

    def nudge_audio(self, sleep=time.sleep):
        """Jumps one second forward and straight back, but only for a film
        mpv is reading over the network (a Stremio stream).

        After an audio-track change in such a stream mpv can sit silent for
        10 to 20 seconds while it fetches data for the new track; a seek
        makes it fetch again at once (found 11 October 2026: a tap of
        fast-forward brought the sound back, and the same film played from
        mpv on its own switched instantly). Always the same two fixed
        commands, no parameter, so it is safe to offer through the elevated
        helper as well. Returns True only when the nudge was sent."""

        if not self.is_configured():
            return False

        try:
            with self.opener(self.pipe_name()) as client:
                return self._nudge(client, sleep)
        except MpvAccessDeniedError:
            return self._bridge().request("nudge_audio") is True
        except Exception:
            return False

    @staticmethod
    def _nudge(client, sleep):

        path = str(client.request(["get_property", "path"]) or "")

        if not path.lower().startswith(("http://", "https://")):
            return False

        client.request(["seek", 1, "relative+exact"])
        sleep(0.5)
        client.request(["seek", -1, "relative+exact"])

        return True

    def set_audio_track(self, index):

        return self._set_track("aid", "set_audio_track", index)

    def set_subtitle_track(self, index):

        return self._set_track("sid", "set_subtitle_track", index)

    def _set_track(self, mpv_property, bridge_op, index):

        try:
            index = int(index)
        except (TypeError, ValueError):
            return False

        if not self.is_configured():
            return False

        # mpv's own "sid" property doesn't accept -1 as a value - track
        # ids are positive integers from 1, and "no"/"auto" are the
        # only valid non-numeric values. -1 is this codebase's shared
        # "disable subtitles" convention (matching MPC-HC/MPC-BE/Kodi),
        # so it has to be translated into mpv's own "no" rather than
        # sent through as the raw int - confirmed live (2026-09-29)
        # that sending -1 as-is gets rejected by mpv's IPC and surfaces
        # to the app as "Couldn't switch that track." Audio has no such
        # "off" concept in mpv or in how this codebase uses "aid", so
        # this only applies to sid.
        value = (
            "no"
            if mpv_property == "sid" and index == -1
            else index
        )

        try:
            with self.opener(self.pipe_name()) as client:
                client.request(
                    ["set_property", mpv_property, value]
                )
        except MpvAccessDeniedError:
            return self._bridge().request(bridge_op, index) is True
        except Exception:
            return False

        return True

    @staticmethod
    def _snapshot(client):

        idle = client.request(
            ["get_property", "idle-active"]
        )

        if idle is True:
            return None

        path = client.request(["get_property", "path"])

        if not str(path or "").strip():
            return None

        title = client.request(
            ["get_property", "media-title"]
        )
        filename = client.request(
            ["get_property", "filename"]
        )
        fps = _optional_property(
            client,
            "container-fps",
        )
        video = _optional_property(
            client,
            "video-params",
        )
        tracks = _optional_property(
            client,
            "current-tracks",
        )
        track_list = _optional_property(
            client,
            "track-list",
        )

        return {
            "path": str(path),
            "title": title or filename or path,
            "filename": filename or path,
            "fps": fps,
            "video": video if isinstance(video, dict) else {},
            "tracks": tracks if isinstance(tracks, dict) else {},
            "track_list": (
                track_list if isinstance(track_list, list) else []
            ),
        }


class NamedPipeClient:

    # How long to wait for mpv's answer to one request.
    REPLY_TIMEOUT_SECONDS = 5.0

    def __init__(self, name):

        self.name = name
        self._handle = None
        self._pending = b""
        self._next_request_id = 0

    def __enter__(self):

        try:
            self._handle = open_pipe(self.name)
        except PipeAccessDeniedError as error:
            raise MpvAccessDeniedError(str(error)) from error
        except PipeIpcError as error:
            raise MpvIpcError(str(error)) from error

        return self

    def __exit__(self, exc_type, exc, traceback):

        close_pipe(self._handle)
        self._handle = None
        return False

    def _read_reply(self, request_id):
        """The reply to `request_id`. mpv also pushes its own event lines
        (pause, seek, file-loaded ...) to every client at any time, and
        a reply can arrive in the same read as an event; an event, or a
        late answer to an earlier request, is skipped, never taken for
        this reply (code review B2, 10 October 2026)."""

        deadline = time.monotonic() + self.REPLY_TIMEOUT_SECONDS

        while True:

            while b"\n" in self._pending:

                line, _separator, self._pending = self._pending.partition(
                    b"\n"
                )

                if not line.strip():
                    continue

                try:
                    payload = json.loads(line.decode("utf-8"))
                except (UnicodeError, json.JSONDecodeError) as error:
                    raise MpvIpcError(
                        "mpv returned an unreadable reply."
                    ) from error

                if not isinstance(payload, dict):
                    raise MpvIpcError(
                        "mpv returned an unreadable reply."
                    )

                if "event" in payload:
                    continue

                if payload.get("request_id") != request_id:
                    continue

                return payload

            remaining = deadline - time.monotonic()

            if remaining <= 0:
                raise MpvIpcError("mpv did not answer in time.")

            self._pending += read_chunk(self._handle, remaining)

    def request(self, command):

        self._next_request_id += 1
        request_id = self._next_request_id

        message = json.dumps(
            {
                "command": command,
                "request_id": request_id,
            },
            ensure_ascii=False,
        ).encode("utf-8") + b"\n"

        try:
            write_pipe(self._handle, message)
            payload = self._read_reply(request_id)
        except PipeIpcError as error:
            raise MpvIpcError(str(error)) from error

        if payload.get("error") not in (None, "success"):
            raise MpvIpcError(
                str(payload.get("error"))
            )

        return payload.get("data")


def _optional_property(client, name):

    try:
        return client.request(["get_property", name])
    except MpvIpcError:
        return None
