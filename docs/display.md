# Display Subsystem

## Purpose

The Display subsystem manages all interaction with Windows display devices.

Its primary responsibility is to ensure that the display configuration matches the requirements of the media being played.

---

## Current Features

- Display detection
- Resolution detection
- Refresh-rate detection
- Safe refresh-rate switching
- Automatic display restoration
- Atomic crash-recovery checkpoints
- Startup recovery after interrupted cinema sessions
- Read-only active-session comparison against the confirmed display target
- Stable selection of a specific connected Windows display
- Reusable display profiles for different screens and television adapters

---

## Planned Features

- Friendly display-mode selection from enumerated Windows modes
- HDR state verification
- Independent output-signal verification

---

## Display Profiles

Setup can keep up to 16 named display profiles. Each profile contains the
physical Windows monitor identifier, normal desktop resolution and refresh
rate, HDR capability, and optional read-only television adapter. Selecting a
profile fills those fields; saving both updates the chosen profile and makes it
Orion's active display configuration. Choosing **Create a new profile** keeps
the current settings as another reusable profile.

The active display fields remain the runtime source of truth. This preserves
the existing display-switching, checkpoint and restoration pipeline: profiles
only choose which validated settings feed that pipeline. A profile whose
physical screen is disconnected remains visible and selected in Setup, but the
runtime target is unavailable and Orion must not act on another display.

The active profile cannot be deleted. Select and save another profile first;
deleting an inactive profile creates the same pre-change backup as every other
Setup save. Saved profiles are included in Orion's safe profile export and
import format. Profiles created by older Orion versions remain valid and begin
with no reusable display entries until Setup is next saved.

---

## Recovery Safety

Before Orion can change the Windows display mode, it writes the
configured desktop mode to `data/display_recovery.json` using atomic
file replacement. Orion reads the desktop refresh rate from the active
display configuration in `data/profile/media.json` (120 Hz for the LG C3);
stream FPS controls only the temporary cinema rate. If the checkpoint cannot
be saved, or the configured desktop mode is unsupported, Orion continues
monitoring playback but does not change the display.

After a normal playback session, Orion restores the desktop mode and
removes the checkpoint. If Orion is interrupted, the next startup reads
the checkpoint and attempts restoration before the API or playback
providers start. Failed recovery checkpoints are retained for retry and
reported on the homepage.

During playback, the state monitor reads the current mode at a bounded interval
and compares it with the safe session baseline or a successfully confirmed
cinema target. It reports drift on the local homepage but never calls the
display switcher or changes restoration behavior.

For recognised source frame rates, Orion requests the matching native Windows
refresh-rate mode while preserving resolution and bit depth. A 120 Hz desktop
therefore switches to the native 23/24/25/29/30/50/59/60 Hz mode rather than
keeping playback at a multiplied 120 Hz cadence. A refresh-only transition is
recorded as a possible QMS transition, never as proof that QMS engaged. Orion
does not guess when a source frame rate is outside the recognised tolerance.

---

## Design

Only the Display Controller should be permitted to change Windows display settings.

Other Orion components request changes through the Display Controller.

This separation keeps display management isolated and easy to maintain.

---

## Long-Term Goal

Provide seamless display optimisation requiring no user interaction during playback.
