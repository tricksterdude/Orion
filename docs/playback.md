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

When Orion starts with an unfinished cinema recovery checkpoint, it gives the
enabled playback providers a short, bounded opportunity to report real active
media. If supported playback is confirmed, Orion retains the original desktop,
spatial-audio and receiver checkpoints and rejoins that session. If no active
media evidence appears, the normal interrupted-session restoration runs. A
player process by itself is never treated as proof of playback.

Orion resolves FFprobe from the active command path, an explicit `ORION_FFPROBE` override, the current user's WinGet links, standard FFmpeg installations, or Chocolatey. This keeps technical analysis available when Orion runs in the background with a different `PATH` from an interactive terminal.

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

- Add stable Jellyfin and Plex adapters through the common provider contract
- Generate setup, homepage and tray player choices from one capability registry
- Offer opt-in, health-aware failover between a preferred provider and backup
- Add privacy-safe aggregate local playback insights
