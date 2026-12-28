# StreamGaffer

## Licence

StreamGaffer is free software: you can redistribute it and/or modify it under
the terms of the GNU General Public License as published by the Free Software
Foundation, either version 3 of the License, or (at your option) any later
version. Copyright (c) 2026 Richard Nelson. See [LICENSE](LICENSE) for the
full terms. Dependencies, including any bundled FFmpeg or FFprobe files,
remain under their own separate licences and notices; see
[THIRD-PARTY-NOTICES.txt](THIRD-PARTY-NOTICES.txt).

> A local-first Home Cinema Operations Centre for Windows.

StreamGaffer watches supported media players, analyses the selected stream,
switches the display to the content frame rate, and safely restores the
desktop when playback ends. Its local dashboard also discovers and manages
the Docker services that support the cinema system.

## Available today

### Playback and cinema mode

- AIOStreams/Stremio and UsenetStreamer playback detection
- FFprobe stream analysis for resolution, codec and frame rate
- Dolby Vision, HDR10+, HDR10 and HLG source classification with bit depth,
  chroma and colour metadata when the stream exposes it
- Live source-picture facts beside receiver-aware audio guidance
- Optional read-only LG OLED/webOS monitoring for power state, the active TV
  app or input and the current picture preset, with no television controls
- Active-session display, Windows audio and AVR state comparison, with
  read-only reporting by default and optional bounded correction of only
  verified, checkpointed transient fallbacks
- Opt-in health-aware selection between a preferred playback provider and one
  backup, with repeated-failure confirmation and no switching during playback
- One-click Stremio and Nuvio launch from one homepage player bar
- Automatic display refresh-rate switching
- Continuous Nuvio next-episode handovers that retain display, audio and AVR
  recovery checkpoints until playback genuinely ends
- Restoration to the configured desktop mode when playback ends
- Crash-safe display recovery after an interrupted StreamGaffer session
- A maximum of 15 local playback-history entries with individual and bulk
  deletion
- Fail-closed output-signal evidence: source metadata, Windows mode requests,
  television picture presets and receiver listening-mode labels stay separate;
  unsupported end-to-end facts are shown as unavailable

### Operations

- At-a-glance homepage with green, amber and red destination buttons
- Dedicated Operations page for service health, discovery and updates
- One-page setup that pre-fills safely detected display, audio, playback and
  Docker choices
- Docker service discovery and safe registration
- Service health, start, stop and restart controls
- Container update detection and controlled one-click updates
- AIOStreams Tamtaro template update assistance
- Guided AIOStreams-to-Nuvio bridge readiness and installation
- Privacy-safe health diagnostics and downloadable support report
- Windows notification-area controller for opening, starting, safely stopping
  and restarting StreamGaffer, launching installed Stremio or Nuvio players, with an
  optional Start with Windows setting
- Per-user Install, Repair and Uninstall entry points that create and verify
  StreamGaffer's private environment without deleting local profiles or settings
- One-button Cinema Checkup preflight with clear readiness guidance and no
  hardware or service changes
- Windows pull-request regression checks for critical workflows

### Safety

- Local-only web server on `127.0.0.1`
- Same-site or per-process form tokens for actions that change state
- Atomic configuration updates with backups where appropriate
- Windows-protected storage for private settings
- Display recovery checkpoints before temporary mode changes
- Opt-in, verified AVR preparation with crash-safe handling of reversible state

## Evolution roadmap

The roadmap is ordered by dependency and risk rather than by marketing
version numbers.

### 1. Secure setup and reusable profiles — foundation complete

- ✅ Move private values out of tracked configuration files
- ✅ Manage encrypted credentials from StreamGaffer’s Settings page
- ✅ Add a guided local system-setup screen
- ✅ Pre-fill safe detected choices and expose setup directly from the homepage
- ✅ Keep installation-specific service, provider and media settings outside
  tracked files
- ✅ Add validated import/export for non-secret system profiles
- Continue expanding the wizard as new playback and hardware adapters arrive

### 2. Complete playback verification — audio foundation complete

- ✅ Add a one-button, read-only cinema preflight that verifies the profile,
  playback dependencies, desktop baseline, recovery state, audio and AVR path
- ✅ Extract audio codec, profile, channel layout, sample rate and bitrate
- ✅ Improve HDR, HDR10+, HLG and Dolby Vision source identification
- ✅ Record picture-signal and configured display-capability evidence without
  claiming that Windows or the television output was directly measured
- ✅ Observe the default Windows audio output without changing it
- ✅ Compare the configured receiver with the Windows output
- ✅ Detect Dolby Access and DTS Sound Unbound and map immersive content
  to the relevant processor without changing Windows
- ✅ Surface stream audio and the observed output in playback history
- ✅ Add a vendor-neutral receiver contract and read-only Denon/Marantz
  monitoring
- ✅ Keep expected Atmos or DTS:X source metadata separate from the receiver's
  listening-mode label when network monitoring is configured
- ✅ Show live mismatch guidance and open the supported Windows sound
  settings page from a protected StreamGaffer action
- ✅ Offer opt-in automatic Atmos/DTS-family Windows output switching through
  separately installed NirSoft helpers, with exact-GUID verification and
  crash-safe restoration; selected DTS and DTS-HD tracks use the DTS:X Windows
  setting without being mislabelled as DTS:X source content
- Keep guided mode as the portable default because Microsoft does not publish
  a supported application setter for the endpoint spatial format

### 3. Vendor-neutral AVR control

- ✅ Define one AVR capability interface for power, input, volume, mute,
  listening mode and status
- ✅ Add read-only local-network discovery with a safe manual-address fallback
- ✅ Build read-only Denon/Marantz monitoring as the first adapter
- ✅ Add opt-in Denon/Marantz power-on, approved-input and unmute actions
  with command verification and a recovery checkpoint
- ✅ Add a Yamaha (YNCA) adapter without changing StreamGaffer’s cinema logic;
  not yet verified against real hardware
- Add Onkyo/Pioneer and other vendors the same way
- ✅ Allow read-only monitoring before users opt into control
- ✅ Restore reversible input/mute state safely, preserve manual changes,
  and leave an AVR powered on for the next title

### 4. More playback providers

- ✅ Detect and safely launch an installed Nuvio Desktop for Windows
- StreamGaffer tries playback detection with every installed Nuvio version;
  it remembers on this PC which versions have been seen to work, and says so
  on screen while one has not been yet (no more version list in the code)
- ✅ Consolidate existing-instance linking, provider enablement, bridge
  installation and template-update guidance into one readiness-driven flow
- Replace the Nuvio event parser when its Windows app exposes a
  stable, supported playback signal
- Retain Stremio/AIOStreams and UsenetStreamer as independent providers
- ✅ Stremio/AIOStreams detection confirmed working again (2026-09-13),
  reversing an earlier "paused" status - a prior Stremio desktop shell
  build appeared to have removed the Chrome DevTools debug signal this
  detection relies on, but the currently-installed build (`stremio-shell-ng.exe`)
  exposes it again. Live-verified against two different real files with
  distinct codecs (TrueHD/Atmos and Dolby Digital Plus/Atmos), both
  correctly detected with a real display switch, plus a clean stop that
  correctly restored the desktop. This is a WebView2 launch-configuration
  behaviour entirely on Stremio's own client side, not something StreamGaffer
  changed or controls - it could regress on a future Stremio update just
  as unpredictably as it started working again, so this is worth an
  occasional live re-check rather than treating it as permanently fixed.
  UsenetStreamer's own detection (Docker traffic log-scraping, unrelated
  to Stremio's internals) was never affected by any of this either way.
- ✅ Add a Jellyfin playback provider, detecting real sessions through
  its own Sessions API with direct-play-aware technical metadata
- ✅ Add an Emby playback provider (`docs/emby.md`), detecting real sessions
  through Emby's Sessions API. Built from Emby's own API description rather
  than copied from Jellyfin: Atmos/DTS:X is only reported when the playing
  track's own text says so, and Setup warns when a saved Jellyfin or Emby
  address (both default to port 8096) is answered by the other server
- ✅ Add a Plex playback provider, detecting real sessions through its own
  sessions API with direct-play-aware technical metadata, mirroring Jellyfin
- ✅ Confirm real Atmos/DTS:X detection against a genuine direct-play Plex
  desktop-app session - fixed and verified live: Plex only puts
  "audioProfile" on the outer Media object for a direct-play session, never
  the individual audio Stream, so the original stream-only check silently
  missed every real direct-play Atmos session until Media was added as a
  fallback (checked only once audio is confirmed direct, never for a
  transcoded session, where Media's own audioProfile still describes the
  untranscoded source and would be a false positive)
- ✅ Add a Kodi playback provider, detecting real playback through its own
  JSON-RPC API; unlike Jellyfin/Plex, Kodi is a single-user local player
  with no shared-server session ambiguity to filter against
- ✅ Fill the gap in Kodi's own API (it never exposes frame rate, HDR type,
  or Atmos/DTS:X presence, confirmed live) by probing the real local file
  directly with ffprobe - reusing the same analysis already built for
  Nuvio. Unlike Jellyfin/Plex, Kodi hands StreamGaffer a genuine local file path,
  so this reads confirmed data straight from the file, not a guess. Falls
  back to Kodi's own reported stream properties only if the file can't be
  probed (e.g. an unreachable network share)
- ✅ Add an MPC-HC 2.8.2 playback provider (`docs/mpc-hc.md`) using the
  player's localhost-only JSON status feed and the real selected file. Display
  switching and direct HDMI audio are separate, explicit ownership choices.
  Controlled cinema-PC playback, track switching, display/audio restoration
  and receiver observation passed on 23 September 2026
- ✅ Detect installed media players through one capability registry that drives
  setup, homepage and tray launch choices without hard-coded menus
- ✅ Add optional health-aware provider failover, allowing a user-selected
  backup such as UsenetStreamer when the primary AIOStreams path is unavailable

### 5. Broader cinema hardware

- ✅ Add reusable display profiles and safe multi-display targeting
- ✅ Add an optional read-only LG OLED/webOS television adapter
- Per-device capabilities so unsupported controls are never offered
- Guided audio/video calibration with reusable room and equipment profiles
- Add independent output-signal verification only where a supported local TV,
  GPU or HDMI adapter can provide trustworthy evidence

### 6. Resilient cinema orchestration

- ✅ Join an already-playing supported-provider session safely after StreamGaffer
  restarts, retaining valid display, audio and AVR recovery checkpoints
- ✅ Continuously compare intended and observed display, audio and AVR state
- ✅ Add opt-in bounded self-healing for transient mismatches without fighting
  manual user changes or interrupting healthy playback
- ✅ Record a privacy-safe, plain-language session timeline explaining playback
  detection, automatic actions, skipped actions, handovers, retries, failures
  and restoration
- Keep all recovery local, atomic and useful when network services are offline

### 7. Frictionless daily experience

- ✅ Reduce the homepage to an at-a-glance cinema control surface: health, player
  launch, live signal and items that genuinely need attention
- ✅ Keep Setup, Services, History and Diagnostics one clear level deeper
- ✅ Generate player choices automatically from the shared capability registry
- Removed opt-in Cinema Scenes (2026-09-25): it only ever wrapped the
  homepage's existing one-click player launch behind a saved name/room label,
  was off by default and had no discoverable way to turn on, so it added a
  second, longer path to the same action rather than earning its own place
- ✅ Add a compact, privacy-safe summary to the existing Playback History page;
  do not create a separate Insights page, menu or settings area. Export or
  remote sharing remains off unless the user explicitly enables it

### 8. Public application experience

- ✅ Add a safe per-user source installer with dependency checks and repair
- ✅ Add a Windows notification-area controller with safe start, stop,
  restart, open and per-user startup controls
- ✅ Add a dedicated multi-resolution StreamGaffer icon and silent, modern Start Menu,
  taskbar, startup and tray integration
- Package the controller and dependencies in a signed guided installer
- User-defined services and container-update policies
- Portable documentation for different Windows, Docker and home-cinema
  arrangements
- Add signed updates with preflight checks, rollback and a stable backup and
  recovery path

### 9. Optional hybrid/self-hosted mode

- Keep playback detection, credentials and hardware control on a local
  Windows agent
- Add an optional self-hosted control plane suitable for Oracle Cloud or
  another private server
- Connect the local agent outward through authenticated, user-controlled
  channels so a private VM never needs direct access to home-cinema devices
- Provide a responsive PWA/mobile companion for remote status, notifications
  and explicitly approved actions
- Keep stream URLs, playback credentials and raw local logs off the remote
  service by default
- Support multiple rooms or homes without weakening device-level permissions
- Never require cloud access for local cinema operation

## Design principles

- Local operation remains fully useful without a cloud service.
- Private credentials are encrypted and excluded from diagnostics and Git.
- Hardware integrations advertise capabilities instead of assuming a brand.
- External actions are explicit, validated and recoverable where possible.
- New players and devices are adapters around stable StreamGaffer contracts.
- Configuration should describe the user’s system; the code should not be
  tied to one installation.

See [the architecture guide](docs/architecture.md) for subsystem boundaries,
[the audio guide](docs/audio.md) for the wider audio path, and
[the Cinema Session Coordinator](docs/cinema-coordinator.md) for AVR safety
and restoration behaviour. The
[state-monitoring guide](docs/state-monitoring.md) defines the live comparison,
bounded correction policy and privacy boundary. The
[UI conventions guide](docs/ui-conventions.md) sets the shared rules for
every dashboard page - section title sizing, collapsible sections, button
layout, name capitalisation and a few confirmed CSS gotchas - apply these to
any new section or page rather than inventing a new layout.
