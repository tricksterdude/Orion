from app.api.models import PlaybackRequest


class PlaybackController:

    def __init__(self, on_playback=None):

        self.on_playback = on_playback

    def set_handler(self, on_playback):

        self.on_playback = on_playback

    def play(self, request: PlaybackRequest):

        print(
            f"Playback API: title={request.title!r} "
            f"imdb_id={request.imdb_id!r} "
            f"filename={request.filename!r} "
            f"fps={request.fps!r}"
        )

        if self.on_playback is not None:

            self.on_playback(request)