from dataclasses import dataclass


@dataclass
class PlaybackRequest:

    title: str | None = None

    content_type: str | None = None

    imdb_id: str | None = None

    tmdb_id: int | None = None

    filename: str | None = None

    resolution: str | None = None

    fps: float | None = None

    hdr: bool = False

    dolby_vision: bool = False

    video_codec: str | None = None

    video_profile: str | None = None

    pixel_format: str | None = None

    video_bit_depth: int | None = None

    chroma_subsampling: str | None = None

    color_range: str | None = None

    color_space: str | None = None

    color_transfer: str | None = None

    color_primaries: str | None = None

    dynamic_range: str | None = None

    video_signal_source: str | None = None

    hdr10_plus: bool = False

    audio_codec: str | None = None

    audio_channels: str | None = None

    audio_sample_rate: int | None = None

    audio_bitrate: int | None = None

    audio_profile: str | None = None

    immersive_audio: str | None = None

    bitrate: int | None = None

    source: str | None = None

    playback_client: str | None = None

    audio_passthrough: bool | None = None

    display_refresh_managed: bool | None = None
