# Local system profiles

Orion keeps installation-specific choices in `data/profile`, away from
tracked repository defaults. This allows the same application to support different Docker
containers, ports, displays and playback choices without forking the code.

## Local files

The first component that needs configuration copies the existing installation
into `data/profile`:

- `services.json` — monitored service names, containers, ports and addresses
- `providers.json` — enabled playback-provider adapters and optional preferred
  and backup selection
- `media.json` — active display baseline, reusable display profiles, automatic
  audio policy and player
- `cinema_scenes.json` — opt-in room, player and content shortcuts
- `setup.json` — whether the guided setup has been reviewed

The whole directory is ignored by Git. Existing installations keep their
current values during migration; new installations begin with neutral safe
defaults.

## Guided setup

Open **Setup** directly from the homepage. Orion detects the current Windows
resolution and refresh rate, default audio output, Stremio readiness, known
playback providers and published Docker services. On a new installation it
pre-fills safe detected values and preselects recognised cinema containers so
the whole local profile can be confirmed once. Existing completed profiles are
never overwritten by later detection.

Confirm that **Desktop Hz** is the normal non-playback refresh rate that Orion
must restore after playback. If playback is active while setup is opened,
Orion preserves the stored desktop baseline rather than treating the temporary
cinema refresh rate as a new default.
Movie and television refresh targets are not profile settings: Orion measures
each stream's FPS and selects the closest supported display mode for that
playback session.

The Display section can keep up to 16 named profiles for different screens.
Each one remembers its stable Windows monitor identifier, normal desktop mode,
HDR capability and optional read-only television adapter. Selecting and saving
a profile makes a validated copy the active display configuration used by the
existing playback and recovery path. A disconnected saved screen is preserved
in Setup but remains unavailable at runtime; Orion never substitutes another
screen. The active display profile cannot be deleted until another profile has
been selected and saved.

Saving creates a timestamped ZIP backup, validates every field, writes the
local files atomically, and verifies the result. Restart Orion before the next
playback session so all runtime components reload the profile.

Receiver network monitoring is optional. Select a supported receiver family
and enter only a private/local IP address or host name. Orion's first
Denon/Marantz adapter sends documented status queries and does not expose
controls or change receiver state.

Docker services are discovered and added from the Operations page. Their
container names, ports and addresses are included in the local profile.
Unknown published containers remain unselected during onboarding and can be
added deliberately later.

Any monitored service can also be removed from StreamGaffer. Operations, the
service page, and Setup each offer the same remove control. Setup and Settings
offer it for a saved Jellyfin, Emby, Plex, or Kodi connection as well. Removal
forgets that service in StreamGaffer's own configuration: it leaves Operations,
and the matching saved address, device name, and API key or token are cleared.
Playback history, other services, and display or audio settings stay as they
are. StreamGaffer backs up `services.json` first and does not delete the
Docker container, image, volumes, config folder, or media, whether or not that
container is still installed. The separate NZBHydra2 remove on Operations is
unchanged and still uninstalls that optional add-on from Docker.

## Export and import

The Settings page exports `orion-profile.json`. Its versioned, allow-listed
schema contains only:

- Active media/display preferences and reusable display profiles
- Receiver description, optional local adapter/address, automatic
  content-directed audio and playback preferences
- Configured Docker service endpoints
- Enabled Orion playback providers
- Optional provider failover preference; health results remain live local
  state and are not exported

It does not include API keys, passwords, AIOStreams sessions, playback
history, recovery checkpoints or backup data.

Imports are limited to 256 KB. Orion validates the complete profile before
creating a backup and changing any local file. Unsupported providers,
malformed service URLs, invalid ports and duplicate services are rejected.
Enabled failover also requires two different providers that are both enabled
in the same profile.

Cinema Scenes are backed up with the local profile files but are not currently
part of `orion-profile.json`. They contain no secrets or playback history. See
[Cinema Scenes](cinema-scenes.md) for their behaviour and safety boundary.
