from dataclasses import dataclass


@dataclass
class StreamInfo:

    provider: str | None = None

    title: str | None = None

    imdb_id: str | None = None

    url: str | None = None

    local_file: str | None = None

    mime_type: str |None = None

    fps: float | None = None

    hdr: bool | None = None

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

    dolby_vision: bool | None = None

    hdr10_plus: bool | None = None

    audio_codec: str | None = None

    audio_channels: str | None = None

    audio_sample_rate: int | None = None

    audio_bitrate: int | None = None

    immersive_audio: str | None = None
