# Playback Subsystem

## Purpose

The Playback subsystem is responsible for detecting media playback and preparing the Home Cinema environment for optimal viewing.

---

## Responsibilities

- Detect playback sessions
- Track active playback
- Analyse media properties
- Coordinate the Cinema Engine
- Restore desktop settings after playback

---

## Planned Components

### Playback Session

Maintains information about the current playback session.

Stores:

- Title
- Resolution
- Frame rate
- HDR format
- Audio format

---

### Playback Detector

Detects when playback starts and stops.

Initially developed for Stremio but intended to support additional media players in the future.

### AIOStreams and Stremio

Orion reads the selected AIOStreams playback from Stremio's local metadata endpoint. Open the AIOStreams service page in Orion and use **Launch Stremio** so that endpoint is enabled with the WebView2 debugging and local-origin compatibility flags required by current Stremio releases. Orion does not silently start or close Stremio.

Stremio plays through its own direct AIOStreams add-on. Orion monitors that
selection; it is not in Stremio's playback path. Nuvio is deliberately
different: Nuvio playback uses the local **AIOStreams via Orion** bridge so
Orion can match the selected stream to the native player lifecycle without
persisting the signed stream URL.

If Stremio is already open without playback detection, close it first and then use the launch action on the AIOStreams service page. UsenetStreamer detection remains independent and continues to use its Docker stream events.

Playback metadata is kept in session history even when Orion deliberately blocks a display change because a recovery checkpoint could not be created.

Completed history entries include a compact session timeline. It explains
playback detection, display and spatial-audio decisions, AVR actions,
next-title handovers, startup retries, skipped actions, failures and recovery.
Timeline text is generated from a small set of Orion-owned outcomes. Raw
component errors, stream URLs, tokens, executable paths, device IDs and
receiver addresses are never copied into timeline events. Older history
entries remain readable and show that timeline detail was not recorded.

When the optional LG webOS monitor is paired, a playback record also keeps the
TV model, reported power state, current picture preset and foreground TV app or
input observed for that session. It never stores the TV address or pairing key.
Playback History presents these values as what the television reported. It
adds a signal-verification line under the **Television** or **Receiver** entry
only when the television or receiver you configured declares that it can report
the signal it receives; with equipment that cannot, no verification line
appears. See [Video signals](video-signals.md).

When Orion starts with an unfinished cinema recovery checkpoint, it gives the
enabled playback providers a short, bounded opportunity to report real active
media. If supported playback is confirmed, Orion retains the original desktop,
spatial-audio and receiver checkpoints and rejoins that session. If no active
media evidence appears, the normal interrupted-session restoration runs. A
player process by itself is never treated as proof of playback.

Orion resolves FFprobe from the active command path, an explicit
`STREAMGAFFER_FFPROBE` override (legacy `ORION_FFPROBE` is still accepted),
the current user's WinGet links, standard FFmpeg installations, or Chocolatey.
This keeps technical analysis available when Orion runs in the background with
a different `PATH` from an interactive terminal.

### Provider failover

Playback providers remain independent and all enabled providers are monitored
by default. Setup can instead enable one preferred provider and one distinct,
enabled backup. Orion checks the provider capability and, when the provider has
a configured local service, its HTTP health without exposing the service URL in
the status shown on the homepage.

An unavailable or unhealthy preferred provider selects a healthy backup at
startup so playback recovery can hear either path. Once the preferred provider
has started healthy, it must fail three consecutive checks before Orion changes
detectors. Orion requires two healthy checks before returning from the backup.
It never starts or stops a provider detector during an active playback session;
a pending change waits until playback has ended. If neither choice is healthy,
the local homepage reports that provider attention is required. The policy does
not reroute stream URLs, change add-on configuration or launch a player.

---

### Cinema Engine

Coordinates playback optimisation.

Responsibilities include:

- Refresh-rate switching
- HDR verification
- Audio verification
- Desktop restoration

---

## Next playback goals

- ✅ Emby playback provider (see `docs/emby.md`)
- ✅ MPC-HC 2.8.2 playback provider implemented through its localhost-only
  JSON status feed (see `docs/mpc-hc.md`); controlled Windows playback,
  selected-track changes, display/audio restoration and receiver observation
  passed on 23 September 2026
- Add stable Jellyfin and Plex adapters through the common provider contract
- Generate setup, homepage and tray player choices from one capability registry
- Offer additional provider health adapters through the failover contract
- ✅ Add a compact, privacy-safe summary to Playback History by reusing its local
  session records. Keep it inside the existing page rather than adding a
  separate Insights section, menu or settings area
