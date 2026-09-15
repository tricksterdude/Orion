# StreamGaffer — Ideas to Make It Stand Out
*Roadmap updated 14 September 2026. Current code baseline reviewed: `fd1844c` on `main`. Jellyfin, Kodi, Nuvio, and Plex are working. Stremio is on hold pending its WebView2 shell change.*

**Naming decision:** StreamGaffer is the final public product name, replacing Orion. The rename must be completed as its own feature branch before installer identities, install folders, shortcuts, registry entries, and user-facing packaging are frozen. Preserve existing users' settings and provide a deliberate migration path from legacy Orion locations; do not mix the rename into an unrelated feature branch.

## 1. More players/platforms to support

| Player | Why it's worth it | Technical notes |
|---|---|---|
| **Emby** | Same API family as Jellyfin (Jellyfin was forked from it) — likely the cheapest addition on the whole list given the local-session-matching pattern already exists for Jellyfin | Reuse the Jellyfin provider almost directly |
| **MPC-HC / MPC-BE** | Classic videophile HTPC player, especially paired with madVR. Real, active community | Has an official built-in web interface. Much safer than the Stremio approach |
| **VLC** | Widely installed as a fallback and used as a primary player by some | Has an official built-in web interface (`--extraintf http`) |
| **mpv** | The power-user/reference-quality pick, often used with HDR tone-mapping configurations | No official remote API by default — investigate before committing |
| **PotPlayer** | Large potential Windows HTPC audience | No clean documented API; Windows messaging would make it relatively fragile |

**Important nuance for MPC-HC/mpv users:** when madVR already performs refresh-rate switching, StreamGaffer's value shifts to receiver, audio, television, verification, and recovery coordination.

**Suggested order:** Emby → MPC-HC/VLC → mpv → PotPlayer.

## 2. Expand TV control beyond LG

The LG webOS integration is solid and well-tested on the LG C3. Natural next candidates are **Samsung (Tizen)**, **Sony (Android TV/Google TV)**, then generic **Android TV/Google TV**. Add one at a time and require real-world hours on each before treating it as proven.

## 2a. Receivers — current status

- **Denon/Marantz: done and proven.** It ran real receiver actions in live testing: power, input selection, mute, and sound-mode readout.
- **Yamaha: built, but not verified against real hardware.** Unit tests cover the documented YNCA protocol and safe failures, but it should stay out of the beginner walkthrough until a real Yamaha owner confirms setup, observation, control, restoration, and failure handling.

## 2b. Community testing plan

Community testing is about **hardware breadth**, not player breadth, so it does not need to wait on the player additions in section 1.

**Prerequisite for releasing anything to testers:** a proper installer, the diagnostics-export mechanism (see section 4), and the first-run walkthrough described in section 8 must all be complete and verified together. Building installer mechanics internally can happen earlier, but no installer should be given to a community tester before the walkthrough passes its packaged-build test. The walkthrough must let people skip optional hardware cleanly; testers should never be trapped because they do not own an LG TV or supported AVR.

**Phase 1 — narrow, quiet round:** recruit a handful of people with **LG TVs and Denon/Marantz receivers**. The goal is to learn whether StreamGaffer works across different models and firmware, not merely repeat Richard's test.

**Phase 2 — broader public call:** begin once a second TV brand and Yamaha are verified. Recruit through communities such as r/htpc, r/selfhosted, r/Jellyfin, r/PleX, and r/Kodi, targeting hardware that remains unproven.

**Mechanics for both phases:**

- Shared spreadsheet: tester name, TV brand/model, AVR brand/model, and pass/fail/notes per feature
- Bug reports through StreamGaffer's diagnostics export rather than descriptions from memory
- Plain expectations: early-stage, free, and not yet a finished product
- Consider a small thank-you, such as free lifetime access if StreamGaffer later becomes paid

## 3. Lean into the trust/verification angle

`OutputSignalReadModel` and local-session matching for Jellyfin/Plex are genuinely differentiating. Surface this explicitly: *“StreamGaffer tells you what it can actually verify, and says plainly when proof is unavailable.”*

That wording is more accurate than promising that StreamGaffer always sees the final HDMI signal. The current LG, Denon/Marantz, and Yamaha adapters do **not** expose independently observed picture or received-audio signal formats. StreamGaffer correctly labels that proof as unavailable.

## 4. Quality-of-life additions

- **Shareable device profiles** — export/import known-good settings for receiver or TV models.
- **Background app suspension during cinema mode** — pause or minimise unnecessary Windows apps during playback to reduce stutter risk on lower-power hardware.
- **One-click diagnostics export** — bundle health-check output into one privacy-safe file suitable for a bug report or help post.

## 5. Business-readiness and tester-readiness

Complete these as separate feature branches and pull requests:

1. Internal Windows packaging and installer plumbing
2. Native desktop window
3. First-run walkthrough
4. Diagnostics export
5. Nuitka-compiled release build, final installer verification, and narrow community-testing release

“Installer plumbing first” means building the packaging mechanics early enough to test the native window and walkthrough inside a real installed copy of StreamGaffer. It does **not** mean releasing an unguided installer. The native window and walkthrough should be designed to fit together, but should not be mixed into one implementation branch. Each needs its own regression run and applicable Windows/live test. The final tester installer must package versions that have independently passed those checks, and the installed first-run journey must pass end to end before distribution.

### Source-code distribution boundary

The early private-runtime payload is **internal test scaffolding only** and may contain readable Python source while installer mechanics are being developed. It must never be distributed to community testers or customers.

Before any external test or commercial release:

- Compile StreamGaffer with **Nuitka in standalone mode**, then package that compiled output with WiX. Standalone mode is the initial target because Flask templates, static assets, `pywebview`, startup behaviour, and missing-file failures are easier to inspect than with a self-extracting one-file build.
- Do not include first-party `.py` source files in the external installer. Inspect the final MSI/Burn payload rather than assuming the compiler excluded them.
- Include Flask templates, static assets, icons, required native libraries, licences, and third-party notices deliberately. Do not harvest the source checkout directly into the public installer.
- Run the full regression suite against the source baseline, then test the compiled executable and installed copy separately: startup, dashboard rendering, live updates, player detection, display selection, TV/AVR connections, close-to-tray, restart, repair, upgrade, rollback, and uninstall.
- Keep Nuitka compilation reproducible and version-pinned. Record the source commit, compiler version, dependency lock, artifact checksum, and unsigned/signed status in the release manifest.
- Treat compilation as a barrier to casually reading the original source, not as an absolute defence against reverse engineering. Proprietary licence terms and code signing remain separate requirements.

Nuitka one-file mode is deferred until standalone packaging is proven. It may add extraction/startup complexity and antivirus noise without improving the first tester release.

Commercial decisions can follow broader hardware and player validation:

- Freemium split: free core switching for one player; paid Pro tier for multi-player support, TV control, and remote/Docker diagnostics
- One-time price or “pay what you want,” rather than a subscription

## 6. Longer-term

- Oracle Cloud / remote-hosted server support — make Docker and diagnostics backend-agnostic, with player detection based on each player's supported session API
- Revisit Stremio once its WebView2 shell settles and environment-variable inheritance is properly diagnosed

## 7. Native desktop window instead of a browser tab

### Proposal

Use `pywebview` as a thin Windows shell around the existing Flask dashboard at `http://127.0.0.1:8765`. Do not rewrite the dashboard or replace Flask. Keep ordinary browser access as a fallback and troubleshooting route.

### Why it is a reasonable fit

- StreamGaffer already runs Flask on a background thread and the dashboard already polls for live updates.
- `pywebview` can display a URL in a resizable native window without browser tabs, an address bar, or navigation chrome.
- Its Windows backend uses WebView2 and exposes close, minimise, restore, resize, and window lifecycle events.

### Integration boundary

The native window should be a **separate UI shell process**, not folded into StreamGaffer's long-running playback loop. Flask and the tray must remain alive when the window is closed. The tray's **Open StreamGaffer** command should show or restore the shell, while **Exit StreamGaffer** remains the deliberate way to stop StreamGaffer itself.

For the first release, closing the window should ask whether to **keep StreamGaffer running in the tray** or **exit StreamGaffer**, with “keep running” as the normal choice. If the user chooses the tray, hide or close only the window and show a short confirmation that StreamGaffer is still running. Reopening must not create duplicate windows.

### Release gates

- Add and pin `pywebview` through the project's normal dependency process.
- Verify the required WebView2 runtime during installation; allow the installer to add it or use an explicitly packaged fixed runtime if needed.
- Confirm single-instance behaviour across Start Menu, tray, and Windows-startup launches.
- Confirm dashboard polling/live updates, navigation, forms, downloads/exports, external links, keyboard focus, DPI scaling, multi-monitor placement, resizing, minimise/restore, close-to-tray, and clean exit on Windows.
- Keep browser fallback available if WebView2 initialisation fails.

**Recommendation:** proceed with `pywebview` as a small proof-of-fit branch. It matches StreamGaffer's architecture, but acceptance depends on packaged Windows tests. If packaging or WebView2 reliability fails, the next-best option is a dedicated WebView2 host; that is more Windows-native but adds another language and build toolchain.

## 8. First-run walkthrough after install

### Existing foundation to reuse

- `SetupProfileManager` already stores setup completion in `data/profile/setup.json` as `completed`; extend this rather than creating a competing flag.
- `OnboardingAssistant` gathers safe first-run suggestions for display mode, Windows audio, local Docker services, Stremio/Nuvio status, and Denon/Marantz discovery.
- `DisplayRegistry` and saved `monitor_id` logic enumerate connected screens and fail closed when a saved screen disappears or becomes ambiguous.
- The setup page already has LG read-only pairing, Denon/Marantz and Yamaha configuration, receiver discovery, backups, validation, and recovery-conscious controls.
- `CinemaCheckup` and `OutputSignalReadModel` distinguish requested state from independently observed output proof.

### Important corrections to the original proposal

1. The existing completion state is real, but the home route does not send incomplete setup to a walkthrough. Add that routing behavior and a Settings action to re-run the walkthrough without erasing settings.
2. `OnboardingAssistant` does **not** currently auto-detect and connect Jellyfin, Kodi, and Plex. Its direct installed-player catalogue covers Stremio and Nuvio; it also discovers selected Docker services and Denon/Marantz receivers. Jellyfin/Kodi/Plex need guided manual connection until each has a trustworthy discovery mechanism.
3. LG pairing is read-only monitoring, not TV control. Describe it that way.
4. Yamaha is code-complete but lacks real-hardware verification. Keep it in advanced Settings, but leave it out of the beginner walkthrough until a controlled Yamaha test passes.
5. No current supported adapter can prove final HDMI picture format or received audio format. A first-run test must not claim independently verified output today.

### Recommended launch walkthrough: four solid steps

1. **Welcome** — explain that StreamGaffer watches playback, coordinates approved Windows/display/AVR changes, restores previous state, and reports what it could or could not verify.
2. **Choose and connect players** — reuse `OnboardingAssistant` and the shared player/profile logic. Auto-suggest Stremio/Nuvio only when genuinely detected; offer guided existing connection fields for Jellyfin, Kodi, and Plex. Never label a manually entered or merely configured player as “found running.”
3. **Pick the cinema display** — reuse `DisplayRegistry` and saved stable monitor identity. If one display exists, explain the suggestion; if several exist, require an explicit choice or an explicit “use Windows default.” Never guess when a saved display is missing or ambiguous.
4. **Connect optional equipment** — reuse LG read-only pairing and proven Denon/Marantz discovery/configuration. Both must be skippable. Keep automatic AVR actions off by default and separate from the safe read-only connection test. Do not show Yamaha in this beginner step until live verification is complete.

Finishing step 4 stores the existing completion state and opens the normal dashboard. Settings should include **Run first-time walkthrough again**; this changes walkthrough state only and preserves saved settings, credentials, pairing keys, and profiles.

### Deferred fifth step: verified test run

Do not include a green “output verified” step in the first release. The current code can truthfully show that playback was detected, a Windows display mode was requested, and cleanup/recovery completed, but LG, Denon/Marantz, and Yamaha all declare independent received-signal proof unavailable.

Keep the fifth step behind this gate: at least one supported hardware adapter must declare and live-prove the relevant signal capabilities, and `OutputSignalReadModel` must return `verified` from independently observed values on a real playback. Until then, the walkthrough may link to **Cinema Checkup** after completion and explain its honest “Ready with notes” result, but it must not turn absence of proof into success.

### Walkthrough release gates

- Fresh profile opens directly into the walkthrough; completed profiles still open the dashboard.
- Re-run from Settings preserves the whole profile and secure credentials.
- Back, next, skip, refresh, browser reload, app restart, and partial completion behave predictably.
- Saving each step uses existing validation and backup paths rather than a parallel configuration format.
- No detection failure exposes local addresses, credentials, or low-level error text.
- The walkthrough remains usable with no TV, no AVR, one display, several displays, and a disconnected saved display.
- Automated regression suite passes, followed by a controlled Windows walkthrough test with a real supported player, multiple displays where available, LG pairing, and a Denon/Marantz receiver.

## 9. Correct near-term order

1. Build the clean installer **plumbing for internal use only**: private runtime, dependencies, install/repair/upgrade/uninstall behavior, rollback, clean public defaults, and reproducible artifacts. Do not distribute it to community testers yet.
2. Prove the `pywebview` shell and close-to-tray lifecycle in its own branch, including a test inside the installed build rather than only from a source checkout.
3. Build the four-step walkthrough in its own branch, using the existing completion state and configuration paths. Confirm that a genuinely fresh installed profile opens into the walkthrough rather than the normal dashboard.
4. Add diagnostics export and verify that it excludes credentials, addresses, history, logs, recovery data, and other private material not intended for a tester report.
5. Compile the verified application with Nuitka in standalone mode, then produce a WiX release-candidate installer containing the native window, walkthrough, and diagnostics export. Confirm that no first-party `.py` files are present, inspect all included templates/assets/native libraries, run the full regression suite, and complete the installed “new user” click-through on Windows.
6. **Only after step 5 passes**, give the installer to the narrow LG + Denon/Marantz community-testing group. An installer without the walkthrough must never be treated as a tester release.
7. Live-test Yamaha hardware, then decide whether to add Yamaha to the walkthrough.
8. Add a genuinely verified test-run step only after a supported adapter can independently observe the final output signal.

### Why this order

Packaging is built early only as test scaffolding. The native window and walkthrough then get exercised in the environment community testers will actually run. Once those features are verified, Nuitka creates the standalone compiled release input and WiX packages that output rather than the source checkout. External distribution happens only after the compiled, installed guided first-run path and privacy-safe diagnostics have passed together, preventing setup confusion from contaminating the hardware-compatibility evidence or exposing the original Python source.

