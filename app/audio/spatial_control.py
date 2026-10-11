import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from app.local_configuration import local_configuration
from app.product_identity import (
    local_data_directory,
    migrate_legacy_sound_volume_tools,
)


class SpatialAudioControlError(RuntimeError):
    pass


class SoundVolumeTools:

    VIEW_RELATIVE_PATH = (
        Path("tools")
        / "SoundVolumeView"
        / "SoundVolumeView.exe"
    )
    COMMAND_RELATIVE_PATH = (
        Path("tools")
        / "SoundVolumeCommandLine"
        / "svcl.exe"
    )

    def __init__(
        self,
        view_path=None,
        command_path=None,
        runner=None,
        sleeper=None,
    ):

        if view_path is None and command_path is None:
            migrate_legacy_sound_volume_tools()

        local_root = local_data_directory()

        self.view_path = Path(
            view_path
            or (
                local_root / self.VIEW_RELATIVE_PATH
                if local_root
                else shutil.which("SoundVolumeView.exe")
                or "SoundVolumeView.exe"
            )
        )
        self.command_path = Path(
            command_path
            or (
                local_root / self.COMMAND_RELATIVE_PATH
                if local_root
                else shutil.which("svcl.exe")
                or "svcl.exe"
            )
        )
        self.runner = runner or subprocess.run
        self.sleeper = sleeper or time.sleep

    def available(self):

        return (
            self.view_path.is_file()
            and self.command_path.is_file()
        )

    def folder_paths(self):

        # The two folders Setup tells the user to extract each tool
        # into - the real, resolved per-user location, not a
        # "your_username" placeholder.
        return {
            "view": str(self.view_path.parent),
            "command": str(self.command_path.parent),
        }

    def open_tools_folder(self, opener=None):

        opener = (
            opener
            if opener is not None
            else getattr(os, "startfile", None)
        )
        root = self.view_path.parent.parent

        if opener is None:
            return {
                "ok": False,
                "message": (
                    "StreamGaffer could not open the tools folder "
                    "on this system."
                ),
            }

        try:
            root.mkdir(parents=True, exist_ok=True)
            opener(str(root))
        except OSError:
            return {
                "ok": False,
                "message": (
                    "StreamGaffer could not open the tools folder."
                ),
            }

        return {
            "ok": True,
            "message": "Tools folder opened.",
        }

    @staticmethod
    def _creation_flags():

        return getattr(
            subprocess,
            "CREATE_NO_WINDOW",
            0,
        )

    def _run(self, arguments, timeout=10):

        try:

            return self.runner(
                [str(argument) for argument in arguments],
                check=False,
                capture_output=True,
                timeout=timeout,
                creationflags=self._creation_flags(),
            )

        except (OSError, subprocess.SubprocessError) as error:

            raise SpatialAudioControlError(
                "The SoundVolume helper could not be started."
            ) from error

    @staticmethod
    def _read_export(path):

        content = Path(path).read_bytes()

        if content.startswith((b"\xff\xfe", b"\xfe\xff")):

            text = content.decode("utf-16")

        else:

            text = content.decode("utf-8-sig")

        document = json.loads(text)

        if not isinstance(document, list):

            raise SpatialAudioControlError(
                "SoundVolume returned an invalid device inventory."
            )

        return document

    def _inventory(self):

        if not self.available():

            raise SpatialAudioControlError(
                "Install SoundVolumeView and SoundVolumeCommandLine "
                "before enabling automatic spatial audio."
            )

        descriptor, report_name = tempfile.mkstemp(
            prefix="orion-audio-",
            suffix=".json",
        )
        os.close(descriptor)
        report = Path(report_name)
        report.unlink(missing_ok=True)

        try:

            completed = self._run(
                [
                    self.view_path,
                    "/sjson",
                    report,
                ]
            )

            if completed.returncode != 0 or not report.is_file():

                raise SpatialAudioControlError(
                    "SoundVolume could not inspect the default audio output."
                )

            rows = self._read_export(report)

        except (OSError, UnicodeError, ValueError) as error:

            raise SpatialAudioControlError(
                "SoundVolume returned an invalid device inventory."
            ) from error

        finally:

            report.unlink(missing_ok=True)

        return rows

    @staticmethod
    def _endpoint(row):

        device_id = str(
            row.get("Command-Line Friendly ID") or ""
        ).strip()
        spatial_guid = str(
            row.get("Spatial Guid") or ""
        ).strip().upper()

        if not device_id:

            raise SpatialAudioControlError(
                "An audio output has no safe command identifier."
            )

        return {
            "name": str(row.get("Name") or "").strip(),
            "device_id": device_id,
            "spatial_guid": spatial_guid,
        }

    def default_multimedia_endpoint(self):

        endpoints = [
            row
            for row in self._inventory()
            if (
                isinstance(row, dict)
                and row.get("Type") == "Device"
                and row.get("Direction") == "Render"
                and row.get("Default Multimedia") == "Render"
                and row.get("Device State") == "Active"
            )
        ]

        if len(endpoints) != 1:

            raise SpatialAudioControlError(
                "Windows did not identify one active default multimedia output."
            )

        return self._endpoint(endpoints[0])

    def endpoint(self, device_id):

        requested = str(device_id or "").strip()
        endpoints = [
            row
            for row in self._inventory()
            if (
                isinstance(row, dict)
                and row.get("Type") == "Device"
                and row.get("Direction") == "Render"
                and str(
                    row.get("Command-Line Friendly ID") or ""
                ).strip()
                == requested
            )
        ]

        if len(endpoints) != 1:

            raise SpatialAudioControlError(
                "The saved audio output is no longer available."
            )

        return self._endpoint(endpoints[0])

    def set_spatial(self, device_id, spatial_guid):

        completed = self._run(
            [
                self.command_path,
                "/SetSpatial",
                device_id,
                spatial_guid,
            ]
        )

        return completed.returncode == 0

    def wait_for_guid(
        self,
        expected_guid,
        device_id=None,
        attempts=10,
        delay=0.5,
    ):

        expected = str(expected_guid or "").strip().upper()

        for _ in range(attempts):

            try:

                current = (
                    self.endpoint(device_id)
                    if device_id
                    else self.default_multimedia_endpoint()
                )

                if current["spatial_guid"] == expected:

                    return True

            except SpatialAudioControlError:

                pass

            self.sleeper(delay)

        return False


class SpatialAudioController:

    CHECKPOINT_VERSION = 1
    GUIDED = "guided"
    AUTOMATIC = "automatic"
    FORMAT_GUIDS = {
        "Dolby Atmos": "{A289735D-FA3E-4E35-9D7D-B6F896ACB2E7}",
        "DTS:X": "{10201B4A-3322-4967-BF40-2CAA9BAFCA44}",
    }
    # The exact text Windows' own Sound settings page shows for each
    # format - not the same as the plain names above, so a recommendation
    # naming this label is naming something the user will actually see.
    WINDOWS_LABELS = {
        "Dolby Atmos": "Dolby Atmos for home theater",
        "DTS:X": "DTS:X for home theater",
    }

    @staticmethod
    def _kodi_audio_ownership(request):

        source = str(
            getattr(request, "source", None) or ""
        ).strip().casefold()

        if source != "kodi":
            return None

        passthrough = getattr(
            request,
            "audio_passthrough",
            None,
        )

        return (
            passthrough
            if isinstance(passthrough, bool)
            else "unknown"
        )

    # An explicit, user-confirmed Setup toggle - never guessed from the
    # client name alone. Jellyfin was previously assumed to be
    # passing audio straight through whenever the client name matched
    # a known desktop player ("Jellyfin Desktop"/"Jellyfin Media
    # Player"); a tester found a real Jellyfin Media Player on default
    # settings sending plain stereo while StreamGaffer still left
    # Windows' spatial format alone. Jellyfin now shares this same
    # confirmed-only mechanism with MPC-HC and PotPlayer instead of
    # its own separate, unverified one.
    @staticmethod
    def _configured_player_audio_ownership(request):

        source = str(
            getattr(request, "source", None) or ""
        ).strip().casefold()

        if source not in {"mpc-hc", "potplayer", "jellyfin"}:
            return None

        passthrough = getattr(
            request,
            "audio_passthrough",
            None,
        )

        return (
            passthrough
            if isinstance(passthrough, bool)
            else "unknown"
        )

    def __init__(
        self,
        configuration=None,
        tools=None,
        checkpoint_path="data/audio_spatial_recovery.json",
    ):

        self.configuration = configuration or local_configuration
        self.tools = tools or SoundVolumeTools()
        self.checkpoint_path = Path(checkpoint_path)
        self._lock = threading.RLock()

    def mode(self):

        try:

            audio = self.configuration.read("media").get(
                "audio",
                {},
            )

            return str(
                audio.get("spatial_control") or self.GUIDED
            ).strip()

        except Exception:

            return self.GUIDED

    def status(self):

        return {
            "mode": self.mode(),
            "helpers_available": self.tools.available(),
            "checkpoint_pending": self.checkpoint_path.is_file(),
        }

    def guided_recommendation(self, request):

        # Guided mode's whole point is telling the user what to pick
        # themselves; Automatic mode already does the switch itself, so
        # it has nothing to say here.
        if self.mode() != self.GUIDED:
            return None

        expected = str(
            getattr(request, "immersive_audio", None) or ""
        ).strip()
        windows_label = self.WINDOWS_LABELS.get(expected)

        # No immersive format, or one Windows' own Sound settings page
        # has no matching entry for: nothing to recommend.
        if windows_label is None:
            return None

        kodi_ownership = self._kodi_audio_ownership(request)

        if kodi_ownership in (True, "unknown"):
            # Passthrough bypasses Windows' spatial-audio setting
            # entirely, so recommending it would be pointless at best
            # and misleading at worst. An unconfirmed ownership state
            # gets the same cautious silence Automatic mode already
            # gives it.
            return None

        player_ownership = (
            self._configured_player_audio_ownership(request)
        )

        if player_ownership in (True, "unknown"):
            return None

        # Hedged like the existing reactive mismatch message
        # ("consistent with", never stated as flat fact): the format
        # name itself can come from a filename guess, not confirmed
        # stream data.
        return (
            f"This title appears to be {expected} - in Windows Sound "
            f"settings, consider selecting {windows_label} for your "
            "receiver's output."
        )

    @classmethod
    def target_for(cls, request):

        # Windows' DTS:X setting also handled an ordinary DTS-HD Master
        # Audio track on the verified HDMI receiver. Use the selected
        # stream's codec, not a filename-only immersive hint, for this.
        audio_codec = str(
            getattr(request, "audio_codec", None) or ""
        ).strip().casefold()

        if re.match(r"^(?:dts|dca)(?:$|[\s:.-])", audio_codec):
            return cls.FORMAT_GUIDS["DTS:X"]

        immersive_audio = str(
            getattr(request, "immersive_audio", None) or ""
        ).strip()

        return cls.FORMAT_GUIDS.get(immersive_audio)

    @staticmethod
    def _normalise_guid(value):

        return str(value or "").strip().upper()

    def _write_checkpoint(self, endpoint, target_guid):

        self.checkpoint_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )
        temporary = self.checkpoint_path.with_name(
            f"{self.checkpoint_path.name}.tmp"
        )
        document = {
            "version": self.CHECKPOINT_VERSION,
            "saved_at": datetime.now(
                timezone.utc
            ).isoformat(),
            "device_id": endpoint["device_id"],
            "device_name": endpoint.get("name"),
            "previous_guid": endpoint.get("spatial_guid") or "",
            "target_guid": target_guid,
        }

        try:

            temporary.write_text(
                json.dumps(document, indent=2) + "\n",
                encoding="utf-8",
            )
            os.replace(temporary, self.checkpoint_path)

        except OSError as error:

            temporary.unlink(missing_ok=True)

            raise SpatialAudioControlError(
                "StreamGaffer could not save the spatial-audio recovery checkpoint."
            ) from error

    def _read_checkpoint(self):

        try:

            document = json.loads(
                self.checkpoint_path.read_text(
                    encoding="utf-8-sig"
                )
            )

        except (OSError, ValueError, UnicodeError) as error:

            raise SpatialAudioControlError(
                "The spatial-audio recovery checkpoint is invalid."
            ) from error

        if (
            not isinstance(document, dict)
            or document.get("version") != self.CHECKPOINT_VERSION
            or not str(document.get("device_id") or "").strip()
        ):

            raise SpatialAudioControlError(
                "The spatial-audio recovery checkpoint is invalid."
            )

        return document

    def _clear_checkpoint(self):

        try:

            self.checkpoint_path.unlink(missing_ok=True)

            return True

        except OSError:

            return False

    def begin(self, request, release_plain=False):

        target = self.target_for(request)

        if self.mode() != self.AUTOMATIC:

            return {
                "status": "guided",
                "changed": False,
                "message": "Automatic spatial-audio switching is disabled.",
            }

        if target is None:

            return {
                "status": "not_required",
                "changed": False,
                "message": "The stream does not require an automatic spatial-format switch.",
            }

        kodi_ownership = self._kodi_audio_ownership(request)

        if kodi_ownership is True:

            return {
                "status": "kodi_passthrough",
                "changed": False,
                "message": (
                    "Kodi is using audio passthrough; the Windows "
                    "spatial format was left unchanged."
                ),
            }

        if kodi_ownership == "unknown":

            return {
                "status": "kodi_audio_unknown",
                "changed": False,
                "message": (
                    "Kodi's audio ownership could not be confirmed; "
                    "the Windows spatial format was left unchanged."
                ),
            }

        player_ownership = (
            self._configured_player_audio_ownership(request)
        )

        if player_ownership is True:

            player_name = getattr(request, "source", None) or "The player"

            return {
                "status": "player_passthrough",
                "changed": False,
                "message": (
                    f"{player_name} is configured for direct HDMI "
                    "audio; the Windows spatial format was left "
                    "unchanged."
                ),
            }

        if player_ownership == "unknown":

            player_name = getattr(request, "source", None) or "The player"

            return {
                "status": "player_audio_unknown",
                "changed": False,
                "message": (
                    f"{player_name}'s audio ownership could not be "
                    "confirmed; the Windows spatial format was left "
                    "unchanged."
                ),
            }

        with self._lock:

            if self.checkpoint_path.exists():

                return {
                    "status": "failed",
                    "changed": False,
                    "message": (
                        "A previous spatial-audio recovery checkpoint is pending."
                    ),
                }

            try:

                endpoint = self.tools.default_multimedia_endpoint()
                current = self._normalise_guid(
                    endpoint.get("spatial_guid")
                )
                target = self._normalise_guid(target)

                if current == target:

                    if release_plain:

                        return {
                            "status": "current",
                            "changed": True,
                            "target_guid": target,
                            "device_name": endpoint.get("name"),
                            "message": (
                                "A different audio track in the same "
                                "title needed the HDMI audio link "
                                "refreshed, even though the Windows sound "
                                "format stayed the same."
                            ),
                        }

                    return {
                        "status": "current",
                        "changed": False,
                        "target_guid": target,
                        "device_name": endpoint.get("name"),
                        "message": "The required spatial format is already selected.",
                    }

                self._write_checkpoint(endpoint, target)

                if (
                    not self.tools.set_spatial(
                        endpoint["device_id"],
                        target,
                    )
                    or not self.tools.wait_for_guid(
                        target,
                        endpoint["device_id"],
                    )
                ):

                    restored = self.restore()

                    return {
                        "status": "failed",
                        "changed": False,
                        "restored": restored,
                        "message": (
                            "Windows did not confirm the requested spatial format."
                        ),
                    }

                return {
                    "status": "switched",
                    "changed": True,
                    "target_guid": target,
                    "device_name": endpoint.get("name"),
                    "message": "Windows spatial audio was selected for this stream.",
                }

            except SpatialAudioControlError as error:

                return {
                    "status": "failed",
                    "changed": False,
                    "message": str(error),
                }

    def restore(self):

        with self._lock:

            if not self.checkpoint_path.exists():

                return True

            try:

                checkpoint = self._read_checkpoint()
                previous = self._normalise_guid(
                    checkpoint.get("previous_guid")
                )

                if not self.tools.set_spatial(
                    checkpoint["device_id"],
                    previous,
                ):

                    return False

                if not self.tools.wait_for_guid(
                    previous,
                    checkpoint["device_id"],
                ):

                    return False

                return self._clear_checkpoint()

            except SpatialAudioControlError:

                return False

    OVERRIDE_CHOICES = ("Dolby Atmos", "DTS:X", "Off")

    def override(self, choice):
        """Switches Windows' Spatial sound to what the user says they are
        playing, for the rest of this film.

        Some players cannot tell StreamGaffer which audio track is playing
        (MPC-BE when Stremio starts it, for one), so StreamGaffer's own
        choice follows the file's first track. The user picks the right
        format instead. A recovery checkpoint is saved first when there is
        none, so the normal end-of-film restore puts Windows back to how it
        was. "Off" means that: back to the saved format, the one before the
        film. Only in Automatic mode."""

        if choice not in self.OVERRIDE_CHOICES:

            return {
                "ok": False,
                "message": "That audio format is not one StreamGaffer can set.",
            }

        if self.mode() != self.AUTOMATIC:

            return {
                "ok": False,
                "message": (
                    "Automatic spatial-audio switching is turned off in "
                    "Setup."
                ),
            }

        with self._lock:

            try:

                if choice == "Off":

                    if not self.checkpoint_path.exists():

                        return {
                            "ok": True,
                            "choice": choice,
                            "status": "current",
                            "message": (
                                "Windows spatial sound is already as it was "
                                "before the film."
                            ),
                        }

                    restored = self.restore()

                    return {
                        "ok": bool(restored),
                        "choice": choice,
                        "status": "restored" if restored else "failed",
                        "message": (
                            "Windows spatial sound was put back to how it "
                            "was before the film."
                            if restored
                            else "Windows did not confirm the change."
                        ),
                    }

                target = self._normalise_guid(self.FORMAT_GUIDS[choice])
                created = False

                if self.checkpoint_path.exists():

                    checkpoint = self._read_checkpoint()
                    endpoint = self.tools.endpoint(checkpoint["device_id"])

                else:

                    endpoint = self.tools.default_multimedia_endpoint()

                current = self._normalise_guid(endpoint.get("spatial_guid"))

                if current == target:

                    return {
                        "ok": True,
                        "choice": choice,
                        "status": "current",
                        "target_guid": target,
                        "device_name": endpoint.get("name"),
                        "message": f"{choice} is already selected.",
                    }

                if not self.checkpoint_path.exists():

                    self._write_checkpoint(endpoint, target)
                    created = True

                if (
                    not self.tools.set_spatial(endpoint["device_id"], target)
                    or not self.tools.wait_for_guid(
                        target, endpoint["device_id"]
                    )
                ):

                    if created:

                        self.restore()

                    return {
                        "ok": False,
                        "choice": choice,
                        "status": "failed",
                        "message": "Windows did not confirm the change.",
                    }

                return {
                    "ok": True,
                    "choice": choice,
                    "status": "switched",
                    "changed": True,
                    "target_guid": target,
                    "device_name": endpoint.get("name"),
                    "message": f"Windows spatial sound set to {choice}.",
                }

            except SpatialAudioControlError as error:

                return {"ok": False, "message": str(error)}

    def heal_active_target(self, target_guid):

        with self._lock:

            target = self._normalise_guid(target_guid)
            allowed = {
                self._normalise_guid(guid)
                for guid in self.FORMAT_GUIDS.values()
            }

            if (
                self.mode() != self.AUTOMATIC
                or target not in allowed
                or not self.checkpoint_path.exists()
            ):

                return {
                    "status": "unsupported",
                    "attempted": False,
                    "message": (
                        "Windows audio correction was skipped because automatic "
                        "spatial control and its checkpoint were not verified."
                    ),
                }

            try:

                if not self.tools.available():

                    return {
                        "status": "unsupported",
                        "attempted": False,
                        "message": (
                            "Windows audio correction was skipped because the "
                            "configured helpers are unavailable."
                        ),
                    }

                checkpoint = self._read_checkpoint()
                endpoint = self.tools.default_multimedia_endpoint()

                if (
                    str(endpoint.get("device_id") or "").strip()
                    != str(checkpoint.get("device_id") or "").strip()
                ):

                    return {
                        "status": "manual",
                        "attempted": False,
                        "message": (
                            "The Windows audio-output change appears manual and "
                            "was preserved."
                        ),
                    }

                current = self._normalise_guid(
                    endpoint.get("spatial_guid")
                )
                previous = self._normalise_guid(
                    checkpoint.get("previous_guid")
                )

                if current == target:

                    return {
                        "status": "current",
                        "attempted": False,
                        "message": (
                            "The verified Windows spatial-audio target already matches."
                        ),
                    }

                # Only a return to the checkpointed pre-session format is a
                # known transient. Another format can be a manual selection.
                if current != previous:

                    return {
                        "status": "manual",
                        "attempted": False,
                        "message": (
                            "The Windows spatial-audio change appears manual and "
                            "was preserved."
                        ),
                    }

                if (
                    not self.tools.set_spatial(
                        checkpoint["device_id"],
                        target,
                    )
                    or not self.tools.wait_for_guid(
                        target,
                        checkpoint["device_id"],
                    )
                ):

                    return {
                        "status": "failed",
                        "attempted": True,
                        "message": (
                            "Windows did not confirm the bounded spatial-audio "
                            "correction."
                        ),
                    }

                return {
                    "status": "corrected",
                    "attempted": True,
                    "message": (
                        "StreamGaffer restored the verified active-session spatial format."
                    ),
                }

            except SpatialAudioControlError:

                return {
                    "status": "failed",
                    "attempted": False,
                    "message": (
                        "Windows audio correction stopped safely because its "
                        "recovery state could not be verified."
                    ),
                }

    def transition(self, request, release_plain=False):

        if not self.checkpoint_path.exists():
            return self.begin(request, release_plain=release_plain)

        target = self.target_for(request)

        if self.mode() != self.AUTOMATIC:
            return {
                "status": "guided",
                "changed": False,
                "message": "Automatic spatial-audio switching is disabled.",
            }

        # A later episode that is ordinary surround keeps the current
        # format, so the handover does not detach a player already
        # showing the next video. A plain track in the same film is
        # different: put the saved Windows format back so the receiver
        # can lock onto that track.
        if target is None:
            if release_plain and self.checkpoint_path.exists():
                restored = self.restore()
                return {
                    "status": "restored" if restored else "failed",
                    "changed": bool(restored),
                    "message": (
                        "The saved Windows sound format was restored "
                        "for a plain audio track in the same film."
                        if restored
                        else
                        "The saved Windows sound format could not be "
                        "restored for this plain audio track."
                    ),
                }
            return {
                "status": "retained",
                "changed": False,
                "message": (
                    "The current Windows audio path was retained across "
                    "the playback handover."
                ),
            }

        kodi_ownership = self._kodi_audio_ownership(request)

        if kodi_ownership is True:

            return {
                "status": "kodi_passthrough",
                "changed": False,
                "message": (
                    "Kodi is using audio passthrough; the Windows "
                    "spatial format was retained."
                ),
            }

        if kodi_ownership == "unknown":

            return {
                "status": "kodi_audio_unknown",
                "changed": False,
                "message": (
                    "Kodi's audio ownership could not be confirmed; "
                    "the Windows spatial format was retained."
                ),
            }

        player_ownership = (
            self._configured_player_audio_ownership(request)
        )

        if player_ownership is True:

            player_name = getattr(request, "source", None) or "The player"

            return {
                "status": "player_passthrough",
                "changed": False,
                "message": (
                    f"{player_name} is configured for direct HDMI "
                    "audio; the Windows spatial format was retained."
                ),
            }

        if player_ownership == "unknown":

            player_name = getattr(request, "source", None) or "The player"

            return {
                "status": "player_audio_unknown",
                "changed": False,
                "message": (
                    f"{player_name}'s audio ownership could not be "
                    "confirmed; the Windows spatial format was "
                    "retained."
                ),
            }

        with self._lock:
            try:
                checkpoint = self._read_checkpoint()
                endpoint = self.tools.endpoint(
                    checkpoint["device_id"]
                )
                current = self._normalise_guid(
                    endpoint.get("spatial_guid")
                )
                target = self._normalise_guid(target)

                if current == target:
                    if release_plain:
                        return {
                            "status": "current",
                            "changed": True,
                            "target_guid": target,
                            "device_name": endpoint.get("name"),
                            "message": (
                                "A different audio track in the same title "
                                "needed the HDMI audio link refreshed, even "
                                "though the Windows sound format stayed the "
                                "same."
                            ),
                        }
                    return {
                        "status": "current",
                        "changed": False,
                        "target_guid": target,
                        "device_name": endpoint.get("name"),
                        "message": (
                            "The required spatial format remained selected "
                            "for the next title."
                        ),
                    }

                if (
                    not self.tools.set_spatial(
                        endpoint["device_id"],
                        target,
                    )
                    or not self.tools.wait_for_guid(
                        target,
                        endpoint["device_id"],
                    )
                ):
                    return {
                        "status": "failed",
                        "changed": False,
                        "message": (
                            "Windows did not confirm the spatial format for "
                            "the next title. The original recovery checkpoint "
                            "was retained."
                        ),
                    }

                return {
                    "status": "switched",
                    "changed": True,
                    "target_guid": target,
                    "device_name": endpoint.get("name"),
                    "message": (
                        "Windows spatial audio was updated for the next title."
                    ),
                }
            except SpatialAudioControlError as error:
                return {
                    "status": "failed",
                    "changed": False,
                    "message": str(error),
                }

    def recover_pending(self):

        if not self.checkpoint_path.exists():

            return {
                "status": "none",
                "message": None,
            }

        if self.restore():

            return {
                "status": "restored",
                "message": (
                    "StreamGaffer restored the spatial-audio format from an "
                    "interrupted playback session."
                ),
            }

        return {
            "status": "failed",
            "message": (
                "StreamGaffer could not restore the saved spatial-audio format. "
                "Automatic audio switching is disabled until this is resolved."
            ),
        }

    def has_pending_recovery(self):

        return self.checkpoint_path.exists()
