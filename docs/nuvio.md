# Nuvio integration

Orion treats NuvioTV and Nuvio Desktop as related but separate applications.
NuvioTV is the Android TV client. Its Android MediaSession, application deep
links and external-player intents cannot be used to observe the Windows desktop
application.

The official NuvioTV project is nevertheless useful as a reference. It shows
that the wider Nuvio design includes Stremio add-on source resolution, internal
ExoPlayer/Media3 playback, an optional advanced MPV path, Android MediaSession
metadata, external-player handoff, content/add-on deep links and a streamlined
Essential mode. Those concepts can guide Orion's user experience, but their
Android implementations must not be copied into a Windows adapter.

The current Windows integration deliberately provides only capabilities Orion
can verify safely:

- detect a machine-wide or per-user Nuvio Desktop installation;
- report the packaged application version;
- detect whether Nuvio is already running;
- launch, restore and foreground Nuvio without starting a duplicate process;
  and
- suggest Nuvio Desktop during first-time setup when Stremio is unavailable.

Orion does not read Nuvio credentials, account data, add-ons, local storage or
private configuration. It does not infer that playback started merely because
the application is running.

## Playback boundary

Nuvio Desktop currently embeds its player through a native libmpv bridge. The
public project does not expose a stable Windows IPC, local HTTP debugger,
MediaSession endpoint or documented playback-event API that supplies Orion with
the active URL, frame rate, audio format and start/stop lifecycle.

Until such a signal exists, Nuvio launch does not create display, spatial-audio
or AVR recovery checkpoints. Doing so without a reliable playback-stop event
could leave the cinema system in a temporary state.

Windows HDMI audio must also remain evidence-based. The current public Nuvio
Desktop work tracks native Dolby/DTS bitstream passthrough separately; Orion
must not claim that an Atmos or DTS:X source reached the AVR when Nuvio decoded
it to PCM.

## Future provider

A full Nuvio playback adapter can be enabled once the Windows application
offers at least one stable, supported source of:

1. playback started, stopped and paused state;
2. the active stream URL or equivalent technical metadata;
3. frame rate and audio-format evidence; and
4. a reliable end-of-session event for safe restoration.

That adapter will feed Orion's existing common playback model, leaving the
Stremio/AIOStreams and UsenetStreamer providers independent.

## Official references

- [NuvioTV](https://github.com/NuvioMedia/NuvioTV) — Android TV application
- [NuvioTV Essential mode](https://github.com/NuvioMedia/NuvioTV/blob/dev/docs/essential-mode.md)
- [Nuvio Desktop](https://github.com/NuvioMedia/NuvioDesktop) — Windows,
  macOS and Linux application
- [Nuvio Desktop releases](https://github.com/NuvioMedia/NuvioDesktop/releases)
