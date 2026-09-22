from app.media_profile import MediaProfile
from app.playback.grace import STOP_GRACE_FIELDS


class MediaManager:

    def __init__(self):

        self.profile = MediaProfile()

    def get_desktop_refresh_rate(self):

        return self.profile.display["desktop_refresh_rate"]

    def get_display_name(self):

        return self.profile.display["name"]

    def get_resolution(self):

        return self.profile.display["resolution"]

    def hdr_enabled(self):

        return self.profile.display["hdr"]

    def get_selected_monitor_id(self):

        return self.profile.display.get("monitor_id", "")

    def get_receiver(self):

        return self.profile.audio["receiver"]

    def get_audio_format(self):

        return self.profile.audio["preferred_format"]

    def get_player(self):

        return self.profile.playback["player"]

    def restore_desktop_enabled(self):

        return self.profile.playback[
            "restore_desktop_after_playback"
        ]

    def nuvio_audio_keepalive_enabled(self):

        return self.profile.playback.get(
            "nuvio_audio_keepalive_enabled",
            False,
        ) is True

    def stop_grace_seconds(self, content_type):

        field = {
            "episode": "episode_stop_grace_seconds",
            "movie": "movie_stop_grace_seconds",
        }.get(content_type, "unknown_stop_grace_seconds")
        _, default, maximum = STOP_GRACE_FIELDS[field]
        value = self.profile.playback.get(field, default)

        if (
            isinstance(value, int)
            and not isinstance(value, bool)
            and 1 <= value <= maximum
        ):
            return value

        return default
