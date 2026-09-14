# Orion Architecture

## Overview

Orion is a local-first Windows application. Playback and hardware decisions
remain on the cinema PC even if an optional remote control plane is added in
the future.

```text
                         Orion runtime
                               |
         +---------------------+---------------------+
         |                     |                     |
     Local API            Playback pipeline      Operations
         |                     |                     |
 Dashboard/settings      Provider adapters       Docker services
 History/checkup         FFprobe analysis        Health and updates
         |                     |
 Encrypted secrets       Cinema coordinator
                               |
                    +----------+----------+
                    |                     |
              Display adapter       Audio/AVR adapters
```

## Current subsystems

### Local API and dashboard

The Flask server listens on `127.0.0.1`. Its homepage is a compact control
surface with one player-launch area, the live cinema signal and colour-coded
links to deeper pages. Service health, discovery, updates and bridge setup
live only on Operations. State-changing forms use per-process security tokens.

A shared player-capability registry owns player identity, profile wording,
installation status and protected launch dispatch. Setup, the homepage and the
Windows tray consume that registry, so a future player adapter can be added
without creating separate hard-coded menus. The registry describes and opens
players only; playback observation remains in the independent provider
adapters below.

Cinema Scenes are a separate, opt-in preference layer over that registry.
Each scene stores only a friendly name, room label, registered player ID and
allow-listed content category in the ignored local profile directory. Starting
a scene selects it and asks the shared registry to launch that player; it does
not contain receiver commands, addresses, stream details or permission to
bypass the existing display, audio and AVR safety policies. Direct player and
tray launches clear the selected scene so the homepage does not imply that an
unrelated launch used it.

Cinema Checkup composes the existing diagnostic adapters with setup-profile,
desktop-baseline, recovery-checkpoint and recent-playback evidence checks. It
is read-only, refuses to run during playback, and stores only its latest local
result.

### Service operations

Configured Docker services are monitored through their Windows host
addresses. Orion can discover published containers, register them safely,
control an explicitly configured container, and perform guarded image
updates with configuration backups.

### Playback providers

Provider adapters translate player-specific observations into Orion’s common
playback model. AIOStreams/Stremio, UsenetStreamer and version-gated Nuvio
Desktop playback through Orion's local AIOStreams bridge are supported. The
Nuvio bridge registers exact response URL fingerprints briefly in memory and
combines them with captured native-player lifecycle events; the application
process alone is never treated as proof of playback. NuvioTV's Android
MediaSession, deep links and external-player intents remain platform-specific
and are not a Windows playback API.

Bridge readiness is derived without exposing credentials from four explicit
facts: a configured local AIOStreams service, a protected linked configuration,
a verified Nuvio Desktop version and the enabled Nuvio provider. The dashboard
can enable only the provider; credential linking and final add-on installation
remain explicit user actions.

Nuvio next-episode navigation is modelled as a bounded handover. A new matched
selection cancels the pending stop from the old player, while a late disposal
event from that old player is ignored. The runtime finalises the previous
history record but retains the original display, spatial-audio and receiver
recovery checkpoints, then applies the new stream metadata. A genuine stop is
confirmed after the grace period or immediately when the Nuvio process exits.

Playback History owns the durable cinema-session record and its append-only
plain-language timeline. The runtime reports typed outcomes to this boundary;
the history layer translates them into fixed safe wording and stores only
elapsed time, category, outcome, title and explanation. It does not persist raw
component errors or low-level identifiers in timeline events. This keeps the
history/API/page backward-compatible while avoiding a second logging system.

Provider wording preserves the playback boundary: Stremio plays through its
own direct AIOStreams add-on and Orion only monitors the selected stream,
whereas Nuvio uses the local **AIOStreams via Orion** bridge.

### Technical analysis

FFprobe resolves the selected stream’s resolution, video codec/profile,
frame rate, Dolby Vision/HDR10+/HDR10/HLG metadata, bit depth, chroma,
colour characteristics, audio codec/profile, channel layout, sample rate and
bitrate. The Windows Core Audio observer reports the active default multimedia
output without changing it. A vendor-neutral receiver boundary supports
optional Denon/Marantz monitoring and narrowly scoped cinema-session control
while keeping its network protocol out of cinema logic. An opt-in
spatial-audio coordinator can use separately installed
SoundVolume helpers to checkpoint, switch, verify and restore the Windows
endpoint's Atmos/DTS:X GUID. Guided mode remains the default. Stronger
signal-format observation remains a later hardware-specific analysis layer.

Source-signal classification is deliberately distinct from output
verification. Orion can compare source metadata with the configured display
capability, but it does not claim that Windows, the GPU, HDMI path or television
rendered HDR until a future output adapter can measure that independently.

One fail-closed output-signal read model owns that boundary for history,
diagnostics and Cinema Checkup. It accepts only allow-listed values accompanied
by an adapter capability, an explicit verified status and an independent-
observation marker. Legacy records, Windows mode requests, TV picture presets
and AVR listening-mode labels cannot satisfy the contract. Unsupported facts
are **Unavailable**; malformed or contradictory claims are **Unclear** and their
values are hidden. The model copies no titles, addresses, device names or URLs.

An optional LG OLED/webOS adapter adds television-side observations without
becoming a remote control. Its protocol allowlist contains only power-state,
foreground-app, system-information and picture-preset reads. The approval key
is protected for the current Windows account, while the local address stays in
the ignored machine profile. Live status and history explicitly keep this TV
report separate from source facts and do not claim independent HDMI-signal,
HDR, QMS or refresh-rate verification.

### Cinema and display

The cinema coordinator chooses a display refresh rate from the analysed
media. Orion saves a recovery checkpoint before switching and restores the
configured desktop baseline after normal, manual or interrupted playback
termination.

The receiver coordinator follows the same recovery model. In automatic mode,
it can power on, select one configured input and unmute a supported receiver.
It writes an atomic checkpoint first, verifies each command, restores only
reversible input or mute values Orion changed, and does not overwrite manual
changes made during the session. A receiver powered on by Orion remains on for
the next title.
Observe-only mode is the default; volume and listening mode are not controlled.

At startup, pending recovery data is resolved only after a bounded playback
evidence window. A supported provider can report the active stream and let the
runtime retain and validate the existing display, spatial-audio and receiver
checkpoints. Without real playback metadata, Orion follows the ordinary safe
restoration path. This avoids restoring the desktop or audio path underneath a
film that survived an Orion restart.

While a session is active, a separate state monitor compares the
confirmed display target, the default Windows audio endpoint and any selected
spatial format, plus explicitly enabled AVR targets, with fresh observations.
It publishes a sanitized in-memory snapshot to the loopback dashboard and is
fully useful in its default read-only mode. Optional bounded correction is a
policy layer over the existing checkpoint owners: three matching observations,
two attempts per component and a cooldown precede any action. Each owner then
requires its exact checkpoint, configuration and capability evidence, and only
accepts the saved pre-session value as a transient fallback. The monitor holds
its session boundary through correction, stops before restoration, preserves
manual changes, and never writes checkpoints. Device IDs, receiver addresses
and raw adapter errors are excluded from its status document. See
[state monitoring](state-monitoring.md).

Playback-provider selection has a separate optional failover policy. The
default starts every enabled detector independently, preserving the historic
behavior. When a preferred provider and backup are explicitly selected, the
manager combines each provider's local capability check with any matching
configured service health. Repeated failures and recoveries are debounced, and
the manager will not change the active detector set while playback is in
progress. Its shared status contains provider names and fixed explanations
only; service addresses and raw health errors remain private.

### Private settings

Non-secret defaults remain in tracked JSON configuration. Private settings
are encrypted with Windows Data Protection API for the current Windows
account and stored only in ignored local data files. They are never rendered
back into a page or included in diagnostic reports.

## Planned extension contracts

### AVR adapters

Cinema logic depends on a common AVR interface, not a Denon-specific
implementation. Each adapter reports supported capabilities such as status,
power, input, mute, volume and listening mode. Denon/Marantz is the first
adapter and supports read-only observation plus explicitly enabled, verified
power, input and mute commands.

Receiver discovery is a separate read-only boundary. It uses short SSDP/UPnP
searches on active local interfaces and returns adapter suggestions to setup;
it never enables control or mutates a saved profile by itself. This allows
future receiver families to add their own identification evidence without
changing the cinema coordinator.

### Installation profiles

Service identities, ports, player choices, the active display baseline and up
to 16 reusable display profiles are stored in ignored local profile files
under `data/profile`. A saved display profile is configuration only: selecting
one copies its validated values into the existing active display structure, so
runtime switching and recovery retain one source of truth. Existing
installations are migrated from the legacy tracked files on first use.
Profiles can be validated, backed up, imported and exported; exports omit
secrets, machine-private playback history and recovery state. Future device
adapters will extend this versioned schema.

### Optional remote control plane

A later self-hosted component may run on Oracle Cloud or another user-managed
private server to provide remote status, notifications and a responsive
PWA/mobile companion. The local Windows agent will retain playback detection,
credentials, recovery and hardware control. It will connect outward through an
authenticated channel, so the remote service does not require inbound access
to the home network. Stream URLs, private credentials and raw local logs remain
local by default. Loss of the remote service must not interrupt local playback.

The same boundary can support multiple rooms or homes later: each local agent
advertises capabilities and accepts only explicitly approved actions. Remote
coordination must never weaken the local read-only defaults, recovery rules or
device-level permissions.

## Design rules

- One responsibility per subsystem
- Stable common models with replaceable provider/device adapters
- Capability checks before offering hardware actions
- Local-only and read-only behaviour by default
- Atomic writes and recovery data around risky state changes
- Secrets excluded from source control, templates, URLs, logs and reports
- External dependencies isolated behind small, testable boundaries
- Public StreamGaffer identity with first-release Orion AppData, environment
  aliases and dual instance locks; see [legacy compatibility](legacy-compatibility.md)
