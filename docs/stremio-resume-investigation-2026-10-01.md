# Stremio resume-on-close investigation — 1-2 October 2026

## The report

While live-testing PR #265 (MPC-BE Pause/Stop/Close), Richard found: resuming a
title works if he stops playback and leaves Stremio open, but not if he uses
the full "Close Stremio" action afterwards. He believes MPC-HC has always had
the same problem. This is scoped separately from #265, which is otherwise
complete and live-verified. Stremio's configured external player in Richard's
real setup is MPC-BE.

`StremioController.close()` (app/stremio_controller.py) is the full "Close
Stremio" action — distinct from `stop_playback()`'s soft stop, which only
closes the external player's window and leaves Stremio running.

## Attempt 1: reorder close() — PR #271 — LIVE-TESTED, DID NOT FIX IT

Original theory: `close()` used to terminate Stremio's process *first*, then
close the external player second. By the time the player's window actually
closed, Stremio was already gone, so nothing was left running to notice the
exit and persist anything. PR #271 reordered this to close the player first,
then terminate Stremio.

**Richard live-tested PR #271** (rebased onto main, tip `f8da455`) with his
real MPC-BE/debrid setup. Confirmed via `orion.log`: play started 07:29:41,
Close Stremio sent at 07:30:42 (the hard-close route, not soft-stop), MPC-BE's
session genuinely ended before Stremio was killed (no hang, no race — the
reorder worked mechanically), Stremio relaunched at 07:30:53, same title
reselected, new MPC-BE handoff at 07:31:10 — **no resume, started from
scratch.**

Conclusion: the premise behind #271 (Stremio needs to be alive to "notice" the
player's exit) is wrong, or at least insufficient, for the real MPC-BE/debrid
case. The reorder is still arguably more correct than the old order and is
harmless, but it is **not a fix** and PR #271 should not be merged on the
strength of it alone.

## Attempt 2: read MPC-BE's actual source — root cause found

Three candidate directions were raised after the failed live test:

- **(a)** MPC-BE's remembered position may be keyed to the exact file/stream
  path, which for debrid content can differ on every hand-off even for "the
  same title" — Richard's working case (Stop, stay in Stremio, play again)
  might be reusing an already-resolved stream rather than proving any
  progress-tracking actually works.
- **(b)** MPC-BE might only write its position after its window is fully
  destroyed, in which case `WindowsWindowActivator.close()` (which returns as
  soon as `IsWindow()` goes false) might not actually be waiting long enough
  for that write to land before Stremio is killed.
- **(c)** Stremio's own continue-watching might only ever persist on a clean
  exit of its own player/webview, independent of MPC-BE entirely — which the
  reorder doesn't address since it still ends with Stremio being hard-killed,
  just later.

**(b) is ruled out.** Read `Aleksoid1978/MPC-BE`'s actual source
(`src/apps/mplayerc/MainFrm.cpp`, matching this codebase's existing standard
of reading real MPC-HC/MPC-BE source rather than assuming):

- `CMainFrame::OnClose()` (line 1006) calls `CloseMedia()` (line 1040)
  **before** `__super::OnClose()`, which is what eventually destroys the
  window.
- `CloseMedia()` → `CloseMediaPrivate()` (line 14717) calls `SaveHistory()` as
  its very first action (line 14727), **synchronously**, before any window
  teardown happens.
- `SaveHistory()` (line 21156) reads the real current position
  (`m_pMS->GetCurrentPosition`) and calls `historyFile.SaveSessionInfo(...)`
  — also synchronous, a direct file write, not deferred to a background
  thread or to window destruction.

So the position write is already guaranteed to complete *before* the window
is destroyed, i.e. before `IsWindow()` goes false. `WindowsWindowActivator`'s
existing wait-for-window-gone is already sufficient — there is no timing gap
to fix here.

**(a) is confirmed as the real root cause.** `HistoryFile.cpp`'s
`FindSessionInfo` (line 225) is how MPC-BE looks up a previous position for a
file it's about to open:

```cpp
else if (sesInfo.Path.GetLength()) {
    for (auto it = begin; it != m_SessionInfos.end(); ++it) {
        if (sesInfo.Path.CompareNoCase((*it).Path) == 0) {
            return it;
        }
    }
}
```

This is a **full, literal, case-insensitive string comparison of the exact
path MPC-BE was opened with.** No normalization, no hashing, no stripping of
query strings or tokens. Debrid-sourced stream URLs are generally signed and
session-specific — a fresh resolve of "the same title" through Stremio's
addon after a full relaunch very plausibly produces a different URL string
than the one from the previous session, even though it points at the same
underlying file. If so, MPC-BE's own history lookup simply never finds a
match, and playback starts from 0 — **regardless of whether MPC-BE or Stremio
closed gracefully, hard-killed, or in what order.** This also cleanly explains
Richard's "works if I stay in Stremio" case without needing any theory about
Stremio's own internal state: staying in Stremio and pressing play again on
the same title very plausibly reuses the already-resolved stream session
rather than asking the addon to resolve a fresh URL, so the `Path` MPC-BE
receives is byte-for-byte identical to last time and the history lookup
succeeds.

This is also consistent with — and gives a concrete mechanism for — an
existing comment already in this codebase, `app/api/routes.py:4505`:
"Stremio: streamed debrid content barely resumes reliably even on a graceful
stop (the streaming URL itself regenerates each session)." That was written
for a different route (the mobile stop API) but describes the same
underlying limitation.

**(c)** is subsumed by the above: it doesn't need to be separately true, since
(a) alone fully explains the symptom for debrid content through MPC-BE.

## What this means for a fix

Nothing StreamGaffer does with *how* or *when* it closes Stremio or MPC-BE can
fix this, because the failure happens entirely inside MPC-BE's own history
lookup, keyed on a URL string that Stremio itself regenerates. A real fix
would have to avoid relying on MPC-BE's own path-keyed history at all —
for example, Stremio passing an explicit start-time/seek argument into MPC-BE
at launch based on Stremio's own last-known position, rather than letting
MPC-BE try to recognise the file by path. Whether Stremio's handoff to
external players on Windows supports anything like that is unknown and would
need its own investigation — this is a much bigger and more uncertain change
than anything tried so far, and may not be something this app can fix at all
rather than something to report upstream to Stremio or work around with a
per-player quirk.

## Cheap diagnostic to confirm (a) directly, before building anything further

No code change needed — compare MPC-BE's own reported `filepath` (from its
`variables.html`, what `MpcBeController.now_playing()` already reads) across
the two scenarios for literally the same title:

1. Play, Stop (stay in Stremio), press Play again on the same title. Record
   the `filepath` MPC-BE reports once playback starts.
2. Play, Close Stremio, relaunch, select the same title. Record `filepath`
   again.

If the two strings differ, (a) is directly confirmed as the cause and no
further close()-ordering work will help. If they're identical and it still
doesn't resume, the theory needs revisiting.

## Status

- PR #271 (https://github.com/tricksterdude/Orion/pull/271): open, not
  merged. Mechanically correct (player closes before Stremio is killed, no
  race, no hang) but confirmed live not to fix Richard's actual symptom.
  Decide whether to keep it as a minor correctness improvement or close it,
  but don't merge it as "the fix."
- Root cause is very likely outside StreamGaffer's control for debrid content
  played through MPC-BE specifically — see "What this means for a fix" above.
