# StreamGaffer — Ideas to Make It Stand Out
*Roadmap status updated 29 September 2026 (previously 23 September 2026 - most of what that pass called "planned" or "awaiting review" is now done; see the current-status note below before trusting anything else in this document dated 23 September). Jellyfin, Kodi, MPC-HC, MPC-BE, Nuvio, Plex, and Stremio have all passed real playback on the designated tester PC. MPC-HC 2.8.2 and MPC-BE support are both live-proven and merged into `main`.*

**Current status as of 29 September 2026:** the player table in section 1 is now fully resolved - mpv and PotPlayer (the two remaining "investigate"/open rows) were both investigated and decided: mpv got a real, documented IPC-based integration (built and live-tested); PotPlayer was deliberately kept read-only-only, since it has no official remote-control API and only unofficial reverse-engineered Windows messages exist for it - sending unverified "set" commands through those was judged too fragile to trust, so it reports status only and never accepts a track switch or any other control. A parallel body of work not originally in this roadmap - a companion Android mobile app (separate repo) with its own StreamGaffer-side API surface - has grown substantially: remote audio/subtitle track switching (live-tested against all six supported local/network players: mpv, MPC-HC, MPC-BE, Kodi, Jellyfin, Emby) and a matching track-listing endpoint so the app can show real track names instead of numbered buttons. See [[project_mobile_companion_app]] equivalent context in memory for the day-to-day state of that thread. **The actual current blocker on Phase 1 community testing is not technical** - every prerequisite in section 2b (installer, walkthrough, diagnostics export, capability wording) is complete - **it's the outstanding third-party licensing sign-off** (FFprobe subprocess-vs-linking, NirSoft confirmation) from independent counsel, still awaited as of 29 September with no reply yet to even the initial scoping email; see the licensing memory for detail.

**Status:** This is the canonical StreamGaffer product and delivery roadmap.

**Naming decision:** StreamGaffer is the final public product name, replacing Orion. The rename was completed in PR `#78` as its own feature branch before installer identities, install folders, shortcuts, registry entries, and user-facing packaging were frozen. Existing Orion settings remain supported through the deliberate compatibility path; future work must not remove or move legacy locations without a migration plan.

## Current delivery status

The naming prerequisite and first five near-term foundations have been implemented and merged:

- Public StreamGaffer naming with Orion data compatibility (`#78`)
- Reproducible internal Windows packaging (`#79`)
- Native desktop window and tray lifecycle (`#80`, then hardened through `#103`)
- Four-step first-run walkthrough (`#82`, then hardened in `#103`)
- Privacy-safe diagnostics export including Cinema Checkup (`#87`)
- Nuitka standalone compilation and WiX MSI packaging with no first-party Python source (`#88`, `#89`, and `#96`)

PR `#96` completed the last full installed proof on 17 September: install, native window and tray, fresh first-run with optional equipment skipped, dashboard, diagnostics download, and uninstall while preserving the cinema source installation. Installer lifecycle and display-safety fixes were merged afterwards through PR `#103`. PR `#103` passed the automated Windows safe suite and a read-only display-enumeration check, but its MSI was deliberately not rebuilt or installed and the cinema runtime was not restarted.

**Completed installer gate:** the controlled 0.6.1-to-0.6.2 upgrade and prompt-free Repair test passed with the exact unsigned candidate on the designated Windows tester PC. Configuration and Start with Windows were preserved, and Stremio and Nuvio passed real playback, switching, and restoration. The tested MSI was built with `source_dirty: true` and is retained as test evidence only; any candidate intended for wider use must be rebuilt from the clean committed source and receive a new recorded identity and hash.

The current-build validation must confirm:

- the default install folder and a tester-selected **Browse** folder both work;
- the compiled payload and MSI contain no first-party `.py` files, and the release manifest records the source commit, Nuitka version, dependency lock, checksum, and unsigned status;
- clean install, Start Menu launch, Windows startup, native window, browser fallback, tray open/restore, and tray Exit all behave correctly, including tray Exit closing the native window;
- a fresh profile completes the four-step walkthrough with optional TV and AVR equipment skipped, and an existing profile is preserved;
- live settings remain under `%LOCALAPPDATA%\Orion` across repair, upgrade, uninstall, reinstall, and a non-default install location;
- Setup Restart waits for a genuinely new runtime rather than accepting the instance that is shutting down;
- diagnostics download remains privacy-safe and usable for a tester report;
- repair, upgrade, rollback/failure handling, and uninstall affect only the packaged installation and do not disturb the cinema source runtime; and
- Docker-backed service checks are judged only after Docker Desktop's Linux engine is running; testers can use `scripts/tester-wait-for-docker.cmd` when needed.

**Current next milestone:** the narrow LG + Denon/Marantz community-testing round is the only thing left before Phase 1, and it is blocked purely on the outstanding third-party licensing sign-off (see the 29 September status note above), not on any remaining technical work. The Kodi reliability, capability-driven results, Emby, MPC-HC, MPC-BE, VLC, and mpv provider milestones are all complete (Emby was live-tested on 21 September 2026: detection, display switch and restore worked; Atmos recognition needed the track-name fix; and the receiver showed each film's real format once Emby for Windows was set to exclusive audio with passthrough. Not yet tried: a DTS/DTS:X title, a native Emby install and other Emby apps; see `docs/emby.md`. MPC-HC 2.8.2 was live-tested on 23 September 2026; see `docs/mpc-hc.md`. VLC was live-tested on 23 September 2026: detection, display switch and receiver switch worked; a genuine VLC limitation means mid-file audio-track switches are invisible to StreamGaffer and are documented rather than worked around; see `docs/vlc.md`. MPC-BE was live-tested on 23 September 2026 for its original display/detection path, then again on 29 September 2026 for its newly-built remote track switching, both passing; see `docs/mpc-be.md`). Yamaha real-hardware verification and a genuinely verified output-signal step remain later roadmap items.

## 1. More players/platforms to support

| Player | Why it's worth it | Technical notes |
|---|---|---|
| **Emby** ✅ | Same API family as Jellyfin (Jellyfin was forked from it), so the local-session-matching pattern was reused. **The value pitch differs from Jellyfin's:** Emby's own Windows app already does automatic refresh-rate and HDR switching, so StreamGaffer is not filling a gap the way it does for Jellyfin; the situation is closer to Kodi's. Emby's community forum has recent user reports of that switching being unreliable (refresh rate changing when the setting is off, HDR auto-switching not working, a reported regression causing unwanted switches). So for Emby users the value is receiver and television control, consistency across their other players, and, once a configured device can independently report the signal (the roadmap's "blocked by capability" verification step), confirming that the switching actually landed correctly | Built and tested (`docs/emby.md`). Not a copy of Jellyfin: checked against Emby Server 4.10's own API description, Emby uses `X-Emby-Token`, names Dolby Vision through `ExtendedVideoType`, and has no `AudioSpatialFormat`, so Atmos/DTS:X is read only from the track's own text (`Profile`, `DisplayTitle` or the track name) and only when the codec can carry it; Emby leaves `Profile` empty for TrueHD/E-AC-3, so the track name is often the only evidence. Emby and Jellyfin both default to port 8096; StreamGaffer warns when a saved address is answered by the other server. A refresh-ownership choice (StreamGaffer by default, or Emby, set in Setup) passed automated and controlled live tests on 21 September 2026, then was recovered from an earlier unpushed branch and re-integrated onto this codebase on 25 September 2026 (86/86 Windows checks passing again) - still worth a fresh live check after the re-integration before it's fully trusted. Emby's desktop Display Control is configured per screen and is not exposed in the published server session API, so the user must align that refresh toggle with StreamGaffer's choice. When Emby owns refresh, StreamGaffer observes Windows' reported mode and warns only on a sustained mismatch; this is not yet independent HDMI-signal verification |
| **MPC-HC** ✅ | Classic videophile HTPC player, especially paired with madVR. Real, active community | MPC-HC 2.8.2 support uses its built-in localhost JSON status page and the real selected file/audio track. Display ownership and direct HDMI audio ownership are separate, off-by-default choices because the status page cannot read either setting. Controlled Windows playback, selected-track changes, display/audio restoration and receiver observation passed on 23 September 2026. Player-owned refresh switching checked live 29 September 2026: the renderer was MPC Video Renderer, not madVR (madVR wasn't even installed - it doesn't appear in the renderer dropdown at all), so there is currently no independent refresh-switching capability to observe StreamGaffer stepping aside from; genuinely untestable without installing and configuring madVR first, not a StreamGaffer gap; see `docs/mpc-hc.md` |
| **MPC-BE** ✅ (merged) | Closely related videophile player with its own active development and madVR use | Built from a source-level read of MPC-BE's own C++ web-interface code, not MPC-HC assumptions: no JSON endpoint, only an HTML `variables.html` page, parsed narrowly for its known fields. Its status page reports no audio-track information (worse than VLC/MPC-HC for that), but its separate slave-mode IPC protocol (`CMD_GETAUDIOTRACKS`/`CMD_GETSUBTITLETRACKS`, only available when StreamGaffer itself launches it in slave mode) does expose real track names and supports remote track switching - built and live-tested 29 September 2026 as part of the mobile-app track-switching work, including catching and fixing a real zero-based-vs-one-based indexing bug found only through live testing. Display and direct-audio ownership are separate, off-by-default choices, the same shape as MPC-HC's; the display switch/restore path was live-tested (120Hz↔23Hz). Direct-audio ownership live-tested 29 September 2026: with MPC-BE's own "sends compressed audio directly to the receiver" setting enabled, StreamGaffer correctly detected it and stood aside from the Windows audio format while still switching the display correctly - confirming StreamGaffer's own behaviour is right. Getting MPC-BE/LAV Audio to actually bitstream TrueHD to the AVR turned out to be a separate, unresolved LAV Audio/WASAPI/AVR configuration puzzle (DTS-HD bitstreamed correctly once enabled; TrueHD didn't, even with the same settings) - real, but entirely below the layer StreamGaffer touches, and would exist identically without StreamGaffer installed at all; see `docs/mpc-be.md` |
| **VLC** ✅ (with a documented limitation) | Widely installed as a fallback and used as a primary player by some | Has an official built-in web interface (`--extraintf http`), the same shape as Kodi's own remote-control API. Built the same way: status.json gives state, position and per-stream Type/Codec/Resolution but not HDR, Atmos/DTS:X or frame rate, so StreamGaffer probes the real local file with FFprobe (falling back to VLC's own reported properties for a non-file source it can't reach). Live-tested 23 September 2026: detection, display switch and receiver switch confirmed on a real title. Unlike Kodi and MPC-HC, VLC's status.json does not say which audio track is currently selected when a file has more than one - confirmed live, not just assumed - so a mid-file track switch (e.g. Dolby to DTS) is invisible to StreamGaffer and the automatic HDMI audio reconnect does not fire; see `docs/vlc.md`. VLC always requires a web-interface password (blank username); there is no authentication-off mode like Kodi's, and no VLC setting of its own for refresh-rate switching, so StreamGaffer always owns the display switch for it |
| **mpv** ✅ (built) | The power-user/reference-quality pick, often used with HDR tone-mapping configurations | Uses mpv's own real, documented JSON IPC pipe (`--input-ipc-server`) rather than an unofficial protocol. Detection, display switch/restore, and remote audio/subtitle track switching (including a real track-listing endpoint, falling back to language+codec when a file has no embedded track title) were all built and live-tested. Stremio's own external-player launch uses mpv under the hood too, so mpv's controller doubles as Stremio's local-file playback path |
| **PotPlayer** — deliberately read-only | Large potential Windows HTPC audience | Investigated and decided against remote control: PotPlayer has no official API, only unofficial community-reverse-engineered `POT_GET_*` Windows messages, explicitly documented in-code as "playback is never controlled." Status-only detection (file/position/resolution) is built and works; sending unofficial `POT_COMMAND_*`-style "set" messages was judged too fragile to trust for actual playback control (no fallback if the message ID/parameter shape is wrong, unlike a web API that just returns an error), so no track switching or other remote control is planned for it |

**Important nuance for MPC-HC/mpv users:** when madVR already performs refresh-rate switching, StreamGaffer's value shifts to receiver, audio, television, verification, and recovery coordination.

**Important nuance for Kodi users:** Kodi can perform its own refresh-rate
switching ("Adjust display refresh rate"), which is off by default. StreamGaffer
reads that setting: when it is on, Kodi keeps ownership and StreamGaffer stands
aside; when it is off or unreadable, StreamGaffer switches automatically, as it
does for the other players. Kodi audio passthrough never suppresses the display
switch; it only stops StreamGaffer changing the Windows spatial-audio format.
StreamGaffer's value is the work around the player: one
consistent system across Kodi, Jellyfin, Plex, Nuvio and the other supported
clients; opt-in receiver preparation and restoration; read-only LG status;
safe Windows display targeting and observation; shared history, diagnostics
and recovery; and one local dashboard. StreamGaffer can confirm the Windows
display state it requested for players it manages, but it must not present
that as independent proof of the final HDMI signal.

**Suggested order:** ~~Emby~~ (done) → ~~MPC-HC~~ (done) → ~~MPC-BE~~ (done) → ~~VLC~~ (done, documented limitation) → ~~mpv~~ (done) → ~~PotPlayer~~ (decided: read-only, see above). All six players in this section now have a settled outcome.

## 2. Expand TV control beyond LG

The LG webOS integration is solid and well-tested on the LG C3. **Sony (Android TV/Google TV)** and **Samsung (Tizen)** are also now real-hardware-verified: both were physically tested on 26 September 2026 (Sony Bravia, alongside the full 11-player retest; Samsung Tizen the week prior), not just code/unit-tested. Generic Android TV/Google TV beyond the tested Sony set remains the next untested candidate. Add one at a time and require real-world hours on each before treating it as proven.

## 2a. Receivers — current status

- **Denon/Marantz: done and proven.** It ran real receiver actions in live testing: power, input selection, mute, and sound-mode readout.
- **Yamaha, Onkyo/Pioneer/Integra, NAD, Rotel, Anthem, Sony (mainstream/Songpal): built, not yet verified against real hardware.** Unit tests cover each documented protocol and safe failures, but none has had a real owner confirm setup, observation, control, restoration, and failure handling.
- **2026-09-27: all receiver brands now offered in the beginner walkthrough, not just Denon/Marantz.** Previously the walkthrough offered only hardware-verified brands and unverified ones were reachable through Setup only. Reversed so that wizard-specific integration bugs (capability-driven action hiding, AVR-coordination wiring, etc.) surface from the same one path every brand goes through, rather than only being exercised via Setup. This does not change the community-testing recruitment order in 2b below - it only changes what the wizard itself offers.

## 2b. Community testing plan

Community testing is about **hardware breadth**, not player breadth, so it does not need to wait on the player additions in section 1.

**Prerequisite for releasing anything to testers:** a proper installer, the diagnostics-export mechanism (see section 4), and the first-run walkthrough described in section 8 must all be complete and verified together. Building installer mechanics internally can happen earlier, but no installer should be given to a community tester before the walkthrough passes its packaged-build test. The walkthrough must let people skip optional hardware cleanly; testers should never be trapped because they do not own an LG TV or supported AVR.

**As of 29 September 2026, all of the above is done.** The only remaining prerequisite is legal: FFprobe and NirSoft's bundling terms need independent counsel's sign-off before any installer goes to an outside tester (see the third-party-licensing memory/briefing). Two India-based independent lawyers were sent a short scoping email; no reply yet as of 29 September, and a backup search in another comparably-priced jurisdiction may be needed if that continues.

**Phase 1 — narrow, quiet round:** recruit a handful of people with **LG TVs and Denon/Marantz receivers**. The goal is to learn whether StreamGaffer works across different models and firmware, not merely repeat Richard's test.

**Phase 2 — broader public call:** begin once a second TV brand and Yamaha are verified. The TV-brand half of this is already satisfied twice over - Sony Bravia/Android TV and Samsung Tizen were both physically verified on real hardware on 26 September 2026 (see section 2). **Yamaha real-hardware verification is now the only remaining gate before Phase 2 can start.** Recruit through communities such as r/htpc, r/selfhosted, r/Jellyfin, r/PleX, and r/Kodi, targeting hardware that remains unproven.

**Mechanics for both phases:**

- Shared spreadsheet: tester name, TV brand/model, AVR brand/model, and pass/fail/notes per feature
- Bug reports through StreamGaffer's diagnostics export rather than descriptions from memory
- Plain expectations: early-stage, free, and not yet a finished product
- Consider a small thank-you, such as free lifetime access if StreamGaffer later becomes paid

## 3. Lean into the trust/verification angle

`OutputSignalReadModel` and local-session matching for Jellyfin/Plex are genuinely differentiating. Surface this explicitly: *“StreamGaffer shows what it requested and what your configured devices actually report.”*

Do not imply that StreamGaffer always sees the final HDMI signal. The current LG, Denon/Marantz, and Yamaha adapters do **not** expose independently observed picture or received-audio signal formats. Missing measurement capability is not a fault and must not appear as a warning, counted note, empty proof section, or repeated “unavailable” line. Show verification only when the TV or receiver configured in Setup declares the relevant capability: confirmed readings are positive, contradictory readings remain visible, and a capable device that could not be read this time is actionable. StreamGaffer must not scan for unrelated equipment merely to find a device that can measure the signal.

## 4. Quality-of-life additions

- **Shareable device profiles** — built and merged 30 September 2026. Scoped narrowly to what's genuinely device-specific and safe to hand to a stranger: the receiver's coordination switches (never its address or the input name, which depend on the user's own network/wiring) and the same-shaped ownership switches for MPC-HC, MPC-BE, PotPlayer and Emby (never their connection ports). Lives on Setup as a small export/import panel next to the receiver section and the player connection settings, meant to feed the Phase 1 tester spreadsheet (section 2b) once community testing starts. `SetupProfileManager.receiver_share_snippet()`/`apply_receiver_share_snippet()` and the player equivalents in `app/setup_profile.py`.
- **Background app suspension during cinema mode** — pause or minimise unnecessary Windows apps during playback to reduce stutter risk on lower-power hardware.
- **One-click diagnostics export** — bundle health-check output into one privacy-safe file suitable for a bug report or help post.
- **Desktop remote-control page — built, then deliberately removed, 30 September 2026.** Briefly existed at `/remote` (now-playing status, volume, mute and track-switch controls in the browser, no phone app needed), built by reusing the mobile API's own underlying payload builders so no business logic was duplicated. Richard tried it for real and found the actual flaw: using it while something is playing fullscreen means alt-tabbing away from the player to reach a browser, which breaks the viewing experience it was meant to serve - exactly the moment a "remote control" is needed. The mobile app doesn't have this problem, since it's a genuinely separate device. Removed rather than kept dormant, since installed software should stay as small as possible - no code sitting in the app unused. The extracted shared payload builders (`_confirmed_status_payload()`, `_receiver_status_payload()`, `_players_catalog_with_track_switch_ids()`, `_player_tracks_payload()`) stayed, since the mobile routes use them directly too and they remove duplication there regardless of `/remote/*`'s fate.

## 5. Business-readiness and tester-readiness

Complete these as separate feature branches and pull requests:

1. Internal Windows packaging and installer plumbing
2. Native desktop window
3. First-run walkthrough
4. Diagnostics export
5. Nuitka-compiled release build and final installer verification
6. Kodi passthrough ownership and configuration guidance
7. Capability-driven verification presentation and actionable status wording
8. Narrow community-testing release

“Installer plumbing first” means building the packaging mechanics early enough to test the native window and walkthrough inside a real installed copy of StreamGaffer. It does **not** mean releasing an unguided installer. The native window and walkthrough should be designed to fit together, but should not be mixed into one implementation branch. Each needs its own regression run and applicable Windows/live test. The final tester installer must package versions that have independently passed those checks, and the installed first-run journey must pass end to end before distribution.

### Source-code distribution boundary

The early private-runtime payload is **internal test scaffolding only** and may contain readable Python source while installer mechanics are being developed. It must never be distributed to community testers or customers.

Before any external test or commercial release:

- Compile StreamGaffer with **Nuitka in standalone mode**, then package that compiled output with WiX. Standalone mode is the initial target because Flask templates, static assets, `pywebview`, startup behaviour, and missing-file failures are easier to inspect than with a self-extracting one-file build.
- Do not include first-party `.py` source files in the external installer. Inspect the final MSI/Burn payload rather than assuming the compiler excluded them.
- Include Flask templates, static assets, icons, required native libraries, licences, and third-party notices deliberately. Do not harvest the source checkout directly into the public installer.
- Run the full regression suite against the source baseline, then test the compiled executable and installed copy separately: startup, dashboard rendering, live updates, player detection, display selection, TV/AVR connections, close-to-tray, restart, repair, upgrade, rollback, and uninstall.
- Keep Nuitka compilation reproducible and version-pinned. Record the source commit, compiler version, dependency lock, artifact checksum, and unsigned/signed status in the release manifest.
- Treat compilation as a barrier to casually reading the original source, not as an absolute defence against reverse engineering. The GPL-3.0 terms and code signing remain separate requirements.

Nuitka one-file mode is deferred until standalone packaging is proven. It may add extraction/startup complexity and antivirus noise without improving the first tester release.

Commercial decisions can follow broader hardware and player validation:

- Split decided 28 December 2026: the Windows application is free and open source under GPL-3.0; the Android and Apple companion apps stay closed and carry the paid side
- One-time price or “pay what you want” for the companion apps, rather than a subscription; donations and paid support stay optional

## 6. Longer-term

- Oracle Cloud / remote-hosted server support — make Docker and diagnostics backend-agnostic, with player detection based on each player's supported session API
- Revisit Stremio once its WebView2 shell settles and environment-variable inheritance is properly diagnosed

## 7. Native desktop window instead of a browser tab — implemented design record

### Implemented approach

StreamGaffer uses `pywebview` as a thin Windows shell around the existing Flask dashboard at `http://127.0.0.1:8765`. The dashboard remains in Flask, and ordinary browser access remains available as a fallback and troubleshooting route.

### Why it remains a good fit

- StreamGaffer already runs Flask on a background thread and the dashboard already polls for live updates.
- `pywebview` can display a URL in a resizable native window without browser tabs, an address bar, or navigation chrome.
- Its Windows backend uses WebView2 and exposes close, minimise, restore, resize, and window lifecycle events.

### Integration boundary

The native window is a **separate UI shell process**, not part of StreamGaffer's long-running playback loop. Flask and the tray remain alive when the window is closed. The tray's **Open StreamGaffer** command focuses an existing shell or opens one when needed, while **Exit StreamGaffer** closes the native window and stops StreamGaffer deliberately.

Closing the window ends only the viewer process, like closing a browser tab, and keeps StreamGaffer running in the tray. Reopening focuses or creates one window without allowing duplicates. Exiting from the tray closes any native window before stopping the background runtime.

### Release gates

- Keep `pywebview` pinned through the project's normal dependency process.
- Recheck WebView2 runtime detection and ordinary-browser fallback in installed builds.
- Reconfirm single-instance behaviour across Start Menu, tray, and Windows-startup launches after lifecycle changes.
- Reconfirm dashboard polling/live updates, navigation, forms, downloads/exports, external links, keyboard focus, DPI scaling, multi-monitor placement, resizing, minimise/restore, close-to-tray, and clean exit on Windows.
- Keep browser fallback available if WebView2 initialisation fails.

**Implemented decision:** keep `pywebview`. It matches StreamGaffer's architecture and has passed source and installed-build proof. Packaged Windows testing remains a release gate after relevant lifecycle or packaging changes. If future WebView2 reliability becomes unacceptable, the fallback design is a dedicated WebView2 host; that is more Windows-native but adds another language and build toolchain.

## 8. First-run walkthrough after install — implemented design record

### Foundation reused

- `SetupProfileManager` stores setup completion in `data/profile/setup.json` as `completed`; the walkthrough extends this state rather than creating a competing flag.
- `OnboardingAssistant` gathers safe first-run suggestions for display mode, Windows audio, local Docker services, Stremio/Nuvio status, and Denon/Marantz discovery.
- `DisplayRegistry` and saved `monitor_id` logic enumerate connected screens and fail closed when a saved screen disappears or becomes ambiguous.
- The setup page already has LG read-only pairing, every registered receiver adapter's configuration, receiver discovery, backups, validation, and recovery-conscious controls.
- `CinemaCheckup` and `OutputSignalReadModel` distinguish requested state from independently observed output proof.

### Corrections preserved in the implementation

1. The home route sends incomplete setup to the walkthrough, and Settings can re-run it without erasing saved settings or credentials.
2. `OnboardingAssistant` does **not** currently auto-detect and connect Jellyfin, Kodi, and Plex. Its direct installed-player catalogue covers Stremio, Nuvio and MPC-HC; it also discovers selected Docker services and Denon/Marantz receivers. Jellyfin/Kodi/Plex need guided manual connection until each has a trustworthy discovery mechanism.
3. LG pairing remains explicitly described as read-only monitoring, not TV control.
4. Yamaha, Onkyo/Pioneer/Integra, NAD, Rotel, Anthem and Sony (mainstream/Songpal) are code-complete but lack real-hardware verification. As of 2026-09-27 they are offered in the beginner walkthrough alongside Denon/Marantz (see 2a) rather than held back for advanced Settings only, so integration bugs surface from the same path every brand goes through.
5. No current supported adapter can prove final HDMI picture format or received audio format. A first-run test must not claim independently verified output today or present that missing capability as a fault.

### Implemented launch walkthrough: four solid steps

1. **Welcome** — explains that StreamGaffer watches playback, coordinates approved Windows/display/receiver changes, restores previous state, and reports only useful facts from the source, Windows, and configured devices.
2. **Choose and connect players** — reuses `OnboardingAssistant` and the shared player/profile logic. It auto-suggests Stremio, Nuvio or MPC-HC only when genuinely detected, offers guided connection fields for Jellyfin, Kodi, and Plex, and never labels a manually entered or merely configured player as “found running.”
3. **Pick the cinema display** — reuses `DisplayRegistry` and the saved stable monitor identity. With one display it explains the suggestion; with several it requires an explicit choice or “use Windows default.” It fails closed rather than guessing when a saved display is missing or ambiguous.
4. **Connect optional equipment** — reuses LG read-only pairing and every registered `ReceiverManager` adapter, proven or not (see 2a). Both are skippable. Automatic AVR actions remain off by default and separate from the safe read-only connection test.

Finishing step 4 stores the existing completion state and opens the normal dashboard. Settings includes **Run first-time walkthrough again**; it changes walkthrough state only and preserves saved settings, credentials, pairing keys, and profiles.

### Deferred fifth step: verified test run

Do not include an “output verified” step in the first release. The current code can truthfully show that playback was detected, a Windows display mode was requested, and cleanup/recovery completed, but LG, Denon/Marantz, and Yamaha do not currently declare independent received-signal capabilities.

Keep the fifth step behind this gate: at least one supported hardware adapter must declare and live-prove the relevant signal capabilities, and `OutputSignalReadModel` must return `verified` from independently observed values on a real playback. Until then, the walkthrough may link to **Cinema Checkup** after completion, but no proof heading, row, warning, counted note, or downgraded headline should be shown merely because the configured equipment lacks that capability. Absence of proof must not be presented as proof of success either; the verification UI simply does not apply until capable equipment is configured.

### Walkthrough release gates

- Fresh profile opens directly into the walkthrough; completed profiles still open the dashboard.
- Re-run from Settings preserves the whole profile and secure credentials.
- Back, next, skip, refresh, browser reload, app restart, and partial completion behave predictably.
- Saving each step uses existing validation and backup paths rather than a parallel configuration format.
- No detection failure exposes local addresses, credentials, or low-level error text.
- The walkthrough remains usable with no TV, no AVR, one display, several displays, and a disconnected saved display.
- Automated regression suite passes, followed by a controlled Windows walkthrough test with a real supported player, multiple displays where available, LG pairing, and a Denon/Marantz receiver.

## 9. Correct near-term order and status

1. **Complete** — Build the clean installer plumbing for internal use: private runtime, dependencies, install/repair/upgrade/uninstall behavior, rollback, clean public defaults, and reproducible artifacts.
2. **Complete** — Prove the `pywebview` shell and close-to-tray lifecycle in its own branch and inside an installed build.
3. **Complete** — Build the four-step walkthrough using the existing completion state and configuration paths, including the fresh-profile redirect.
4. **Complete** — Add diagnostics export and verify that it excludes credentials, addresses, history, logs, recovery data, and other private material not intended for a tester report.
5. **Complete** — The exact unsigned 0.6.2 candidate passed the complete safe Windows regression suite, package inspection, a normal non-elevated upgrade from 0.6.1, and a prompt-free Repair while StreamGaffer was running. Configuration and Start with Windows survived; the shutdown helper prevented in-use replacement; and Stremio and Nuvio passed real playback, switching, and restoration. The tested `source_dirty: true` MSI is evidence only, not a wider release candidate.
6. **Complete** — Kodi reliability (PR `#113`). StreamGaffer detects Kodi's passthrough and native refresh-switching ownership through its existing remote-control connection, leaves Windows spatial audio alone while Kodi holds exclusive WASAPI output, records the audio track Kodi is actually playing, and makes no competing display switch or restore only when Kodi's own refresh switching is on (with it off, the default, StreamGaffer switches and restores automatically). Setup/Settings no longer present authentication-on with a blank Kodi password as valid. The owner re-ran real Kodi playback on the cinema setup and it passed.
7. **Complete** — Capability-driven results (PRs `#114`, `#115` and the wording pass after them). Picture and audio components carry a plain `capable` flag derived only from the configured adapters. Playback History, Diagnostics, Cinema Checkup and the safe report show no verification lines, headings, rows or counted notes when the configured equipment cannot report the signal, and Cinema Checkup and Diagnostics say plain **Ready** / **Healthy** in that case (this deliberately replaces the older “honest Ready with notes” behaviour). With a capable device they show verified, unclear or could-not-read results, and preserve source analysis, requested changes, device-reported state, failures and restoration evidence. Covered by no-capability and fake-capable adapter tests. The next roadmap item is the Emby provider (section 1).
8. **Blocked on licensing sign-off, not technical readiness** — Steps 5-7 have all passed. The only thing left before starting the narrow LG + Denon/Marantz community-testing round (mechanics in section 2b: a tester spreadsheet, a plain-language expectations note, and clear instructions for sending the privacy-safe diagnostics export) is independent legal sign-off on FFprobe/NirSoft bundling terms - two India-based lawyers messaged, no reply yet as of 29 September 2026. An installer without the walkthrough must never be treated as a tester release.
9. **Pending hardware** — Live-test Yamaha, Onkyo/Pioneer/Integra, NAD, Rotel, Anthem and Sony hardware as owners become available; each is already in the walkthrough (2026-09-27) rather than waiting on verification first.
10. **Blocked by capability** — Add a genuinely verified test-run step only after a supported adapter can independently observe the final output signal.
11. **Actively growing, separate repo** — 2026-09-27 onward: a native Android companion app is being built as its own project (not this repo), primarily to remove the manual IP-hunting/PIN-relay faff in Android TV pairing, secondarily as a 24/7-instance status/remote-control companion. This repo's side of it has grown well past the original proof-of-concept endpoint: a persistent, DPAPI-encrypted mobile API token distinct from the page-embedded CSRF tokens, gated behind a `mobile_api_enabled` opt-in that requires `network_access_enabled`; Now Playing status; remote stop for Stremio/mpv/MPC-HC; and, as of 29 September 2026, remote audio/subtitle track switching plus a track-listing endpoint, both live-tested against all six locally/network-controllable players (mpv, MPC-HC, MPC-BE, Kodi, Jellyfin, Emby - Plex and PotPlayer deliberately excluded, see section 1). ~~Add the network-access/mobile-API toggles to the first-run wizard~~ — already done: this note was stale. `first_run.html` already has a dedicated "Connect StreamGaffer mobile app" step (step 3 of 5) with both toggles, found and corrected 30 September 2026 while checking on this exact item. ~~QR-code pairing for the token instead of typing it~~ — already done: `mobile_connect.html` (built 27 September 2026) shows a scannable QR alongside the copyable address/token fields. The `/pair` page's success screen briefly offered the same QR after finishing TV pairing (30 September 2026) but this was removed the same evening: a security review correctly flagged that `/pair`'s own short-lived TV-pairing token has no business also handing over the separate, longer-lived mobile app bearer token to whoever holds that link. As of 30 September 2026, the mobile app connects over its own dedicated TLS port (8766) alongside the existing plain one (8765), with certificate pinning from first pairing - see `docs/mobile-tls.md`.

Tester findings that are real but remain separate follow-ups: identify the actual Plex version when titles are merged; treat an HTTP 401 as responding rather than offline where safe; replace unverified Jellyfin “player managed” claims with checked facts; validate FFprobe compatibility rather than mere presence; migrate the misleading `cinema.simulation` history field; and warn when Dolby Vision source streams lack usable colour metadata instead of reporting an apparently healthy result with wrong colours. Each belongs with its behaviour fix and regression/live-test evidence, not inside the Kodi or wording branches.

**"Hung player launch blocks the tray menu" — fixed 30 September 2026, and the real trigger turned out to be different than assumed.** Live-confirmed: clicking "Launch Nuvio" a second time (while it was already running) spawned a genuine second `nuvio.exe` process rather than just re-focusing the window - `is_running()`'s process-name scan can lag a moment behind a process StreamGaffer only just spawned itself, and nothing stopped a second click landing in that gap. The resulting duplicate then got stuck (visible as "Nuvio (2)" in Task Manager), and StreamGaffer's own window-activation code (`WindowsWindowActivator`, shared by Nuvio, MPC-HC and Stremio) has no real protection against a target window that isn't responding - `AttachThreadInput`/`SetForegroundWindow` blocked the whole request, and with it the tray's own synchronous call, until the stray process was killed by hand. Fixed both pieces: each of the three controllers now trusts the process it just spawned for a 15-second settle window instead of racing the scan into a duplicate launch, and the shared activator's window-focus attempt now runs on its own thread with a real enforced bound, so even a genuinely unresponsive window can no longer freeze the caller. MPC-BE doesn't use this activation path at all, so it was never exposed. See `app/nuvio_controller.py`, `app/mpc_hc_controller.py`, `app/stremio_controller.py`.

### Why this order

Packaging is built early only as test scaffolding. The native window and walkthrough then get exercised in the environment community testers will actually run. Once those features are verified, Nuitka creates the standalone compiled release input and WiX packages that output rather than the source checkout. External distribution happens only after the compiled, installed guided first-run path and privacy-safe diagnostics have passed together, preventing setup confusion from contaminating the hardware-compatibility evidence or exposing the original Python source.

