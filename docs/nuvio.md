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

The Windows integration provides only capabilities Orion can verify safely:

- detect a machine-wide or per-user Nuvio Desktop installation;
- report the packaged application version;
- detect whether Nuvio is already running;
- launch, restore and foreground the process-owned Nuvio window without
  starting a duplicate process or selecting a similarly named document;
- suggest Nuvio Desktop during first-time setup when Stremio is unavailable;
- proxy a linked local AIOStreams add-on through an Orion manifest; and
- match the exact short-lived stream selected by Nuvio to FFprobe metadata.

Orion does not read Nuvio credentials, account data, add-ons, local storage or
private configuration. It does not infer that playback started merely because
the application is running.

When Nuvio moves directly from one episode to the next, Orion treats the short
player-disposal interval as a handover rather than the end of the cinema
session. The original desktop, spatial-audio and AVR recovery checkpoints stay
in place while the next stream is identified. Orion then applies the new
metadata and any genuinely different cinema requirements without first
restoring the desktop or resetting the active HDMI audio path. A real stop is
confirmed after a short grace period, or immediately when Nuvio itself exits.

## Local AIOStreams bridge

Recent AIOStreams responses create a fresh signed stream URL for each request.
Nuvio deliberately logs only the URL length and Java string hash, so Orion
cannot safely recover a selected URL by requesting the list a second time.

Orion solves that boundary without intercepting network traffic. Nuvio requests
the AIOStreams stream list through a local Orion manifest. Orion passes the
response through unchanged and retains its URL fingerprints in memory for no
more than three minutes. When the tested Nuvio player emits a matching attach
event, Orion can recover the exact URL it already supplied and run the same
FFprobe analysis used for Stremio.

Orion does not convert, clone or reset AIOStreams. It wraps an existing local
configuration after the user links that configuration's UUID and password.
The direct Stremio installation can remain in place.

To enable it, open **Operations** from Orion's homepage and expand
**AIOStreams via Orion for Nuvio**. Its readiness list brings the existing
steps together:

1. link the local AIOStreams configuration on Orion's AIOStreams page;
2. enable the `Nuvio` playback provider with the protected one-click action or
   from Setup, then restart Orion;
3. copy the local manifest into Nuvio's Addons page and remove Nuvio's direct
   AIOStreams entry; and
4. close Nuvio fully, then launch it from Orion so its playback-event stream is
   captured without saving a raw debug log.

Template updates remain owned by Orion's AIOStreams service page. After a
template is reviewed and saved, the bridge immediately uses the updated linked
configuration for subsequent requests. If AIOStreams reports that the add-on
manifest itself changed, reinstall the same credential-free Orion bridge URL
in Nuvio. The URL remains stable.

The bridge is loopback-only and works only while Orion is running. The manifest
URL contains no AIOStreams UUID or credential. Raw Nuvio output is consumed and
discarded because unrelated debug lines may contain private add-on URLs.

Nuvio's player-event format is not a documented public API. StreamGaffer
therefore tries the provider with every installed Nuvio Desktop version,
remembers on this PC which versions have actually been seen to report
playback, and shows a plain-language note while the installed version has
not been seen to work yet (the note clears by itself after the first
confirmed playback). There is no version list in the code any more.

Windows HDMI audio must also remain evidence-based. The current public Nuvio
Desktop work tracks native Dolby/DTS bitstream passthrough separately; Orion
must not claim that an Atmos or DTS:X source reached the AVR when Nuvio decoded
it to PCM.

An optional, off-by-default Nuvio handover setting keeps a silent 48 kHz
stereo Windows output open during verified Nuvio playback. When it was already
active before a same-rate handover, and Windows did not need to change spatial
format for the next title, StreamGaffer leaves the display unchanged. If the
silent output is unavailable or the spatial-audio decision changes or fails,
the existing sound-safe display reconnection remains the fallback. The silent
output stops before final display and audio restoration and on shutdown.

The setting does not prove that the receiver heard the intended format. Atmos,
DTS:X, ordinary Dolby and PCM must be compared through controlled playback
before enabling it for normal use.

Separately from that off-by-default handover helper, Automatic spatial-audio
mode now selects the Windows DTS:X output setting when the selected audio codec
is DTS, including DTS-HD Master Audio. Live tests of one DTS-HD MA file and one
plain DTS file in Nuvio had audible sound and a Denon `DTS:X MSTR` display;
stopping each file restored the previous Atmos setting and 120 Hz desktop.
The receiver label does not establish that Nuvio passed the original compressed
bitstream through untouched; see [audio handling](audio.md).

## Remaining boundary

The bridge provides playback lifecycle, the exact stream URL and technical
metadata for AIOStreams selections. Other Nuvio add-ons remain unobserved. A
future upstream Nuvio telemetry interface would remove the version-specific
log parser and could support every playback source directly. It should expose:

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
