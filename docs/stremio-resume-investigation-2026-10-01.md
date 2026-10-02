# Stremio resume-on-close investigation — 1 October 2026

## The report

While live-testing PR #265 (MPC-BE Pause/Stop/Close), Richard found: resuming a
title works if he stops playback and leaves Stremio open, but not if he uses
the full "Close Stremio" action afterwards. He believes MPC-HC has always had
the same problem. This is scoped separately from #265, which is otherwise
complete and live-verified.

`StremioController.close()` (app/stremio_controller.py) is the full "Close
Stremio" action — distinct from `stop_playback()`'s soft stop, which only
closes the external player's window and leaves Stremio running.

## What the research found

**Stremio's external-player progress reporting is a known, long-standing,
cross-platform limitation, not something specific to StreamGaffer.** Several
issues on the official `Stremio/stremio-bugs` tracker (#1206, #1207, #1833,
#2441) describe the same shape of problem on Windows, Android and Apple TV,
across VLC, MX Player, Infuse and others: Stremio can push a saved resume
position *into* an external player at launch, but has no general mechanism to
read a position back out while — or after — that player is running. The only
exceptions are player-specific integrations built to explicitly report
position back through a custom channel (e.g. a Stremio-aware mpv fork), which
mpv/MPC-HC/MPC-BE as used here are not.

That alone would predict resume *never* working with an external player,
which doesn't match what Richard saw — it works when he stays in Stremio.
That points to Stremio's own process retaining some short-lived, in-memory
knowledge of where playback was (most plausibly: it notices when the external
player process it launched has exited, and updates its own "Continue
Watching" state at that point) — and that knowledge only gets persisted while
Stremio's own process is still alive to act on it.

**The likely StreamGaffer-side bug**: `close()` used to terminate Stremio's
process *first*, then close the external player. By the time the player's
window actually closed, Stremio was already gone — nothing was left running
to notice the exit and persist anything. This is wrong regardless of the
precise internal mechanism, since the old order could never give Stremio a
chance to react at all.

## What changed

`close()` now closes the configured external player (mpv/MPC-HC/MPC-BE)
*before* terminating Stremio's own process, giving Stremio's still-running
process a chance to notice the player exiting and update its library state
ahead of being killed itself. Stremio's own process is still hard-terminated
(`TerminateProcess`, via `process_terminator`) — this change is ordering
only, nothing about *how* Stremio itself is closed.

A second idea was considered and deliberately **not** built yet: sending
Stremio's own window a graceful `WM_CLOSE` (the same `WindowsWindowActivator`
mechanism already proven for MPC-HC/MPC-BE's own resume position) instead of
a hard kill. `WindowsWindowActivator` can already find Stremio's real window
reliably (`_activate()` already targets it by title for foregrounding), so
the plumbing exists. But stremio-shell-ng has been fragile around its own
process lifecycle all session — it hangs on **launch** given
`CREATE_NO_WINDOW`, certain environment variables, or a forced-maximize
`STARTUPINFO` (see the launch()-method comments in
`app/stremio_controller.py`) — and whether a graceful close on **exit** is
equally safe is unconfirmed. Given the reordering above already targets the
specific mechanism in Richard's report, it's the smaller, lower-risk change
to try first.

## Live test needed before this can be called fixed

Per the project's working agreement, this cannot be published as complete
without a real-world check on Windows with the actual apps involved:

1. Play a title in Stremio through to the configured external player.
2. Use **Close Stremio** (not stop-and-stay) to end the session.
3. Relaunch Stremio, select the same title, and confirm it actually resumes
   at the position left off, rather than restarting from 0.

If the reorder alone doesn't fix it, the next thing to try is the graceful
`WM_CLOSE` on Stremio's own window described above — built the same
disciplined way MPC-HC's resume bug was found and fixed: confirm live,
documented with evidence, not left as a guess.
