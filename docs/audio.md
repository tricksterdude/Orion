# Audio and AVR subsystem

## Goal

Verify the audio path from the selected media through Windows and HDMI to an
AV receiver, then optionally coordinate the receiver as part of a cinema
session.

## Current status

The AIOStreams and UsenetStreamer probes now populate codec, profile, channel
layout, sample rate, audio bitrate and immersive-format hints from FFprobe.
Orion reads the default Windows multimedia output through the Core Audio API,
compares its name with the configured receiver description, and records the
observed endpoint with playback history.

Dolby Access and DTS Sound Unbound are treated as optional Windows processing
adapters, not AVR brands. Orion detects whether each app is installed and
maps Atmos or DTS:X content to the relevant processor in playback history.
Guided mode does not change the Windows spatial-sound mode. An explicitly
enabled automatic mode can coordinate the endpoint through separately
installed NirSoft helpers.

Receiver listening-mode observation is not proof of the signal received or
decoded by the AVR. That comparison requires a receiver adapter capable of
reporting its input and output formats.

An opt-in Cinema Session Coordinator can prepare a Denon/Marantz receiver by
powering it on, selecting one configured input and unmuting it. Each action is
enabled separately. Orion saves the previous receiver state before the first
command, verifies every change, and restores only reversible input or mute
values it changed. If the user changes a value during playback, Orion leaves
that manual choice alone.
Power-on is intentionally retained when playback ends so another title can be
started immediately. Volume and listening mode are never controlled by this
first version.

Receiver listening-mode observation is not proof of the exact input signal.
Orion may note that a listening-mode label is consistent with, or differs from,
the source family, but that note never verifies the received or decoded format.
A Denon without configured height speakers may report `DOLBY AUDIO-DSUR` for a
Dolby path instead of `DOLBY ATMOS`.

Windows' public Spatial Audio APIs let applications render spatial objects and
test whether spatial streams are available. Microsoft documents the selected
output format as a user-controlled endpoint setting; it does not publish an
application setter for switching between Dolby Access and DTS Sound Unbound.
Orion therefore does not use undocumented registry edits or simulated Settings
clicks for automatic switching. See Microsoft's
[Spatial Sound guidance](https://learn.microsoft.com/windows/win32/coreaudio/spatial-sound).

For users who opt in, Orion can use NirSoft SoundVolumeView to read the exact
current endpoint and spatial-format GUID, and SoundVolumeCommandLine's
documented `/SetSpatial` command to select the GUID required by the stream.
The tools are not bundled with Orion and must be installed separately from
NirSoft's [SoundVolumeView documentation](https://www.nirsoft.net/utils/sound_volume_view.html).
Orion looks for the two executables at these per-user locations by default
(override with `STREAMGAFFER_DATA_DIR`, see
[legacy compatibility](legacy-compatibility.md)):

- `%LOCALAPPDATA%\StreamGaffer\tools\SoundVolumeView\SoundVolumeView.exe`
- `%LOCALAPPDATA%\StreamGaffer\tools\SoundVolumeCommandLine\svcl.exe`

If those copies are missing, StreamGaffer copies the matching folders from
`%LOCALAPPDATA%\Orion\tools\` once, and never overwrites files that are
already in the StreamGaffer folder.

Orion writes an atomic recovery checkpoint first, changes only the active
default multimedia endpoint, verifies the selected GUID, and restores the
previous GUID after normal, manual, or interrupted playback termination.

In Automatic mode, a selected DTS audio codec (including DTS-HD Master Audio)
selects Windows' DTS:X for home theater setting. This follows a controlled
same-file comparison on the configured HDMI receiver: the sound was audible
and the receiver changed from Dolby Surround to DTS:X Master Audio in both
Stremio and Nuvio. This is a Windows output choice, **not** a claim that the
source contains DTS:X objects or that its original DTS-HD bitstream was passed
through untouched. Dolby and PCM tracks do not trigger this DTS rule, and
players confirmed to own HDMI passthrough keep control of their own audio.

While playback is active, Orion publishes a live audio-guidance state on the
homepage. It waits for the receiver mode to settle, identifies a confirmed
Atmos/DTS:X mismatch, names the installed processor suited to the stream, and
offers a protected button that opens the official `ms-settings:sound` page.
In automatic mode the panel reports the verified switch and falls back to a
guided instruction if automation cannot be completed. The guidance disappears
when playback ends.

In guided mode, StreamGaffer does not wait for that mismatch check before
saying anything. As soon as it can name the title's immersive format, it
recommends the matching Windows Sound setting up front - as a homepage line
and, with the tray icon running, a one-time Windows notification for that
session (`SpatialAudioController.guided_recommendation`, `app/tray.py`). This
recommendation is hedged ("appears to be"), the same way the reactive
mismatch message is, because the format name itself can come from a filename
guess rather than confirmed stream data. It stays silent when the current
player already sends the format straight to the receiver itself - Kodi
passthrough, or Jellyfin's own desktop player - since Windows' setting plays
no part in those cases, the same ownership check Automatic mode already uses
before switching anything. VLC has no equivalent ownership signal Orion can
read, so its guidance is never suppressed for VLC playback.

VLC's own status.json (its official web interface, enabled with
`--extraintf http`) reports playback state, position/length, and a
per-stream list of Type/Codec/Resolution, but - like Kodi - never reports
HDR, Dolby Vision, Atmos/DTS:X presence or frame rate; Orion fills those in
by running FFprobe on the real local file VLC reports playing, falling back
to VLC's own reported stream properties only when the file can't be probed
(a network stream or optical/disc source rather than a genuine local file).
Unlike Kodi's and MPC-HC's own status pages, VLC's status.json does not say
which audio track is currently selected when a file holds more than one -
its "Stream N" entries just list every track present in the file, and each
gains extra `Decoded_*` detail once it has been played at any point in the
session, confirmed live not to mean "currently playing." There is no
reliable way to match a "currently playing" index the way Kodi's and
MPC-HC's probes do, so Orion always analyses the file's default audio
track for VLC and does not claim to know which track VLC is actually
outputting when a title has several. A live test on 23 September 2026
confirmed the practical effect: switching VLC's audio track mid-file (e.g.
Dolby to DTS) is invisible to Orion, so the reported format does not
update and the automatic same-rate HDMI reconnect (see the guided/automatic
mode note above) does not fire for that change. See `docs/vlc.md` for the
full write-up.

The first-run wizard asks this question directly (step 4, alongside the
optional television/receiver fields) and steers a new user toward Automatic
as the recommended choice, since that is StreamGaffer's central value: it
switches Windows itself rather than asking the user to. Guided remains the
fallback for anyone who would rather not install the two NirSoft tools. The
wizard shows a live found/not-found check for both tools with a "Check
again" button, and will not finish with Automatic selected while either
tool is missing - the same rule Setup enforces when saving outside the
wizard (`SetupProfileManager.save`). A profile that has already been
completed keeps whatever it was explicitly set to on a wizard re-run,
rather than being pushed back to Automatic each time.

The separate cinema state monitor also checks that the default
Windows endpoint remains the one observed at session start. When automatic
spatial audio confirmed a target GUID, it observes that format too. For the
AVR it compares only power, input or unmute targets that were explicitly
enabled; observe-only setups receive no invented target. Mismatches are
reported without raw device IDs, receiver addresses or adapter error details.
Optional bounded self-healing can reapply only a checkpointed automatic spatial
GUID on the same endpoint after three identical observations. A Windows output
device change is always preserved because Orion has no verified default-output
setter. Guided spatial mode and observe-only AVR mode remain reporting only.

## Delivery stages

### 1. Observe media and Windows — implemented

- Extract codec, channels, sample rate and bitrate from the selected stream
- Identify the default active Windows multimedia output endpoint
- Compare the configured receiver description with that endpoint
- Detect Dolby Access and DTS Sound Unbound for the current Windows account
- Report stream and Windows observations without changing the system
- Offer cautious review guidance when source metadata and the receiver's
  listening-mode label differ
- Optionally checkpoint, switch, verify and restore Atmos/DTS:X endpoint GUIDs
  with separately installed SoundVolume helpers

### 2. Define a vendor-neutral AVR contract — implemented

Adapters will expose only capabilities actually supported by a receiver:

- Availability and identity
- Power state
- Selected input
- Volume and mute state
- Listening/sound mode
- Reported input and output signal format where available

Orion’s cinema logic will call this common interface. Vendor command formats,
authentication and discovery remain inside individual adapters.

Orion can find compatible Denon/Marantz receivers through their standard
SSDP/UPnP announcements. Discovery is bounded to active local interfaces,
accepts only local addresses, and reads a device description only when its
host matches the announcing device. It does not scan every address, enable
control, or change the receiver. When exactly one compatible receiver is found
during first-time setup, its family and address are pre-filled; the user still
confirms the profile and separately opts into any automatic actions. Existing
profiles are never overwritten, and manual address entry remains available.
When a saved address already exists, an explicit search can confirm it with
the same read-only status query even if multicast discovery is temporarily
silent.

### 3. Add vendor adapters — Denon/Marantz implemented

- Denon/Marantz status is read through its documented network-control protocol
- The first adapter reports power, input, volume, mute and sound mode
- Explicit opt-in control supports power, input and mute; volume and listening
  mode remain read-only
- Playback history labels receiver sound-mode text as a listening-mode label
  and keeps it separate from independent input-signal proof
- Yamaha and Onkyo/Pioneer next where their network APIs permit
- Additional manufacturers without changes to the playback pipeline
- Manual IP configuration whenever automatic discovery is unavailable

### 4. Optional cinema coordination — first safe version implemented

- Let the user opt into power-on, approved-input and unmute changes separately
- Record the previous receiver state before the first reversible change
- Verify each command and restore only settings Orion changed when still safe
- Preserve any manual receiver change made during playback
- Leave a receiver powered on after playback so it is ready for the next title
- Keep read-only verification available when control is disabled

## Formats to recognise

- Dolby Digital and Dolby Digital Plus
- Dolby TrueHD and Dolby Atmos
- DTS, DTS-HD Master Audio and DTS:X
- PCM and multichannel PCM
- FLAC and other decoded formats exposed by the player

## Safety principles

- No assumption that every AVR supports every command
- Guided audio handling remains the default; automatic spatial switching is
  explicit and requires locally installed helpers
- Every automatic endpoint change is checkpointed, verified and recoverable
- No volume or listening-mode control in the first automatic version
- Timeouts and fail-safe behaviour for network loss
- Credentials stored through Orion’s private settings layer

The current Denon/Marantz and Yamaha network adapters do not expose a supported
input-format query, so Playback History shows no received-audio verification
line for them: a receiver that cannot report the incoming audio format is not a
fault and is not displayed as one. A source codec, Windows endpoint or
listening-mode label is never promoted to a received-audio fact. When a
configured receiver adapter declares `signal_format` and reports an explicit,
independently observed value, Playback History shows "Signal reported by the
receiver" (green); unclear readings show "Audio check gave mixed results" and a
capable receiver that did not answer shows "could not report the audio format
this time" (both amber).
