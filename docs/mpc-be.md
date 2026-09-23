# MPC-BE playback

## Status

**Research complete, implementation not started.** Richard asked to build MPC-BE
support and confirmed to proceed after seeing the research below. This is a
handoff for whichever session picks up the actual implementation next -
do not assume MPC-BE behaves like MPC-HC without re-reading this first.

## Why this needed its own research

The roadmap (`docs/standout-roadmap.md` section 1) explicitly warns not to
assume MPC-BE's web interface matches MPC-HC's just because the two players
are related. That warning turned out to be correct: MPC-BE's web interface
is a meaningfully different, and in one real way *weaker*, data source than
MPC-HC's. This was confirmed by reading MPC-BE's actual C++ source
(`Aleksoid1978/MPC-BE` on GitHub, files `src/apps/mplayerc/WebClient.cpp` and
`src/apps/mplayerc/res/web/variables.html`), not by assumption or by testing
against a running copy (nobody has installed MPC-BE for this yet).

## What MPC-BE's web interface actually offers

Enabled via View → Options → Webinterface → "Listen on Port" (default
**13579** - the same default as MPC-HC; document that running both on the
same PC needs different ports, the same warning `docs/emby.md` gives for
Jellyfin/Emby sharing port 8096). No password/authentication exists in the
web server code at all - same as MPC-HC, always localhost-only by design.

There is **no JSON status endpoint**. `/status.json` does not exist. The
machine-readable page is `/variables.html`, an HTML template
(`res/web/variables.html`) with `[token]` placeholders the C++ server
(`CWebClientSocket::OnVariables` in `WebClient.cpp`) substitutes with real
values before sending. StreamGaffer would need to parse this HTML (a small,
fixed, known template - reading the documented machine-readable page the
feature provides, not scraping arbitrary UI) rather than call `response.json()`
the way Kodi/VLC/MPC-HC's controllers do.

Confirmed fields and their real source, from `OnVariables`:

| Field | Source / meaning |
|---|---|
| `file` | filename only |
| `filepath` | full local path - usable as FFprobe's input, same role as Kodi/VLC/MPC-HC's `file`/`path` |
| `filedir` | folder only |
| `state` | integer: DirectShow's standard `OAFilterState` - `0` = Stopped, `1` = Paused, `2` = Running. Same values MPC-HC uses. |
| `statestring` | localised text version of `state` - do not parse this, use the integer |
| `position` / `duration` | integer **milliseconds** (`GetPos()/10000`, `GetPos()` is 100ns units) |
| `volumelevel` / `muted` | not needed for playback detection |
| `size` | **human-formatted string** (e.g. "4.2 GB"), not raw bytes - not machine-usable, do not parse it |
| `hdr` | one of `"HDR"`, `"HDR(HLG)"`, `"SDR"`, or `"n/a"` - read live from the connected video renderer's pin format, a real (if coarse) signal, not a filename guess. Useful only as a fallback fact if FFprobe can't read the file. |
| `version` | MPC-BE's own version string |

**The real gap, confirmed in source, not guessed:** `variables.html` carries
**no audio-track information whatsoever** - no track list, no selected
index, no codec name. MPC-HC's `status.json` has an `audio.tracks`/`audio.active`
structure that lets StreamGaffer know which track is selected (and catch a
mid-file Dolby→DTS switch, same as mpv). VLC lacks the *selected* index but
at least lists every track's Type/Codec in the file. **MPC-BE reports
neither** - it is a step below VLC here, not level with MPC-HC. There is a
separate, unused `OnStatus` handler in the same source file returning a
JS-callback string (`OnStatus('title', 'status', pos, ...)`), not JSON, and
it carries strictly less information than `variables.html` (no audio, no HDR) -
not worth using.

## Planned approach (not yet built)

Mirror the **VLC** pattern more closely than the MPC-HC pattern, since the
capability gap (no track selection) is the same shape as VLC's:

1. `app/mpc_be_controller.py`, `MpcBeController` - reads `/variables.html`
   with a small `re`-based parser pulling each `<p id="...">value</p>`
   (same technique already proven safe for a small, fixed HTML template -
   no general HTML parsing library needed). Config field: `mpc_be_port`
   only (no host field - always `127.0.0.1`, matching MPC-HC's
   localhost-only design, not VLC's networked one). No `SecureSettingsStore`
   key needed - no password exists to store.
2. Reuse **`app/technical/kodi_probe.py`'s `KodiProbe`** directly, the same
   way `MpcHcPlaybackProvider` already does - call `probe.analyse(file_path)`
   with no `audio_index`/`audio_codec` (both default `None`), since MPC-BE
   has no selected-track signal to pass in. Do not write a new probe class;
   `KodiProbe.analyse` already supports this call shape.
3. `app/providers/playback/mpc_be.py`, `MpcBePlaybackProvider` - poll loop
   keyed on `filepath` alone (not a `(path, audio_index)` tuple like
   MPC-HC's, since there is no audio index). On the properties-fallback path
   (file can't be probed), use `variables.html`'s `hdr` string as the only
   real technical fact available; everything else (frame rate, exact codec,
   Atmos/DTS:X) stays genuinely unknown, same posture as VLC's fallback path.
4. Two ownership toggles, same reasoning and wording as MPC-HC's (MPC-BE is
   also commonly paired with madVR per the roadmap): `mpc_be_display_refresh_managed`,
   `mpc_be_audio_passthrough`.
5. Registration: `ProviderManager.PROVIDERS["MPC-BE"]`,
   `SetupProfileManager.SUPPORTED_PROVIDERS`, `PLAYBACK_MONITOR_LABELS`,
   Setup/Settings fields (port only, no address/password fields - matches
   MPC-HC's layout, not VLC's/Kodi's).
6. Tests mirroring `tests/test_mpc_hc_controller.py` and
   `tests/test_mpc_hc_playback.py`, adjusted for the HTML-parsing controller
   and the no-audio-index provider key.
7. Document the no-audio-track-info limitation as plainly as VLC's was
   documented in `docs/vlc.md` and `docs/audio.md` - do not imply MPC-BE can
   do what MPC-HC/mpv/Kodi can here.

## What Richard already knows and approved

He was told, before approving this build: MPC-BE has no JSON API, uses an
HTML status page instead, and - the real limitation - reports nothing about
which audio track is playing, worse than VLC on that specific point. He said
to build it anyway, with Codex and another Claude session reviewing the
result once it exists.

## Handoff

- Branch: `claude/mpc-be-player-support`
- Baseline: `18dbd0c` (`main` after PR #130/mpv merged) - already includes
  VLC (#129) and MPC-HC.
- Source consulted: `Aleksoid1978/MPC-BE` on GitHub, specifically
  `src/apps/mplayerc/WebClient.cpp` (`OnVariables`, `OnStatus`),
  `src/apps/mplayerc/res/web/variables.html`, `src/apps/mplayerc/AppSettings.h`
  (`APP_WEBSRVPORT_DEF 13579`). No MPC-BE installation has been tested
  against live yet - this is source-code research only.
- Automated tests: none written yet.
- Live test: not started. MPC-BE is not installed on the cinema PC or
  anywhere else yet.
- Working tree: clean, no implementation files created yet as of this
  handoff.
- Remaining risks: the HTML-template parsing approach needs to handle a
  missing/empty file path (idle state) the same careful way MPC-HC's
  `-1`/`N/A` idle case was handled live; `size` being a formatted string
  rather than raw bytes means it should not be used for anything; running
  MPC-BE and MPC-HC on the same PC needs distinct ports (both default to
  13579) - Setup should probably warn about this the way Jellyfin/Emby's
  shared-port warning already works.
- Next concrete action: implement the controller/probe-reuse/provider
  described above, write tests mirroring MPC-HC's, run the full regression
  suite, open a PR (one branch, one PR, standard rules from `AGENTS.md`),
  and only then arrange a live test - do not merge on CI passing alone.
