# MPC-BE setup guide for StreamGaffer

Written 5 October 2026 from Richard's own cinema PC. Tested with MPC-BE 1.9.1.0 and the nightly build 1.9.1.157 (5 October 2026), on Windows 11, with StreamGaffer 0.7.0.

This guide covers everything you need to set in MPC-BE and in StreamGaffer so the two work together, and what to do if something goes wrong. It is one of a series, one guide per player.

## What you get

- StreamGaffer sees when MPC-BE starts and stops a film, switches the screen to the right refresh rate, restores it afterwards, and (if you use them) coordinates the receiver and Dolby Atmos / DTS:X switching.
- Stremio can hand its films to MPC-BE, and StreamGaffer still follows them.
- StreamGaffer can pause MPC-BE and close it cleanly from the phone app.

## Before you start

- Install MPC-BE from its official download page. Use the 64-bit version.
- If MPC-HC is also on this PC, give each player its own web-interface port (step 2 below). They must not share one.
- Close MPC-BE while you change its settings, then open it again once you have finished (see the note about audio pass-through).

## Part 1: settings inside MPC-BE

### 1. Turn on its web interface

1. Open MPC-BE, then View, then Options.
2. Open the Webinterface page.
3. Tick **Listen on Port**.
4. Tick **Allow access from localhost only**. This is a separate box. Leave it off and anyone on your home network can control MPC-BE with no password.

### 2. Choose a port that is not shared and not blocked

1. In the same Webinterface page, type a port number in the port box. On Richard's PC MPC-BE uses **24685** and MPC-HC uses **24680**.
2. Do not use 13579. It is MPC-HC's default, and Windows can reserve ports in that area after a restart, which makes the web interface fail without any message.
3. Remember the number. You will type the same one into StreamGaffer in Part 2.

### 3. Remember where you stopped

1. Open Options, then Player.
2. Tick **Remember file position**.
3. Without this, a film never resumes where you left off, however it is closed.

### 4. Start on the right audio track

1. Open Options, then Playback.
2. Find **Default track preference** and set Audio to `eng` (or the three-letter code for your own language).
3. Without this, MPC-BE can start on the first track in the file, which may be a foreign-language one, instead of your language.
4. Use this setting. The nearby "audio language priority" setting is not the same thing.

### 5. Audio pass-through (only if your receiver decodes Dolby and DTS itself)

Skip this section if you let Windows decode the sound.

1. Open Options, then Playback, then Internal Filters, then Audio Decoders.
2. Under Pass-through (S/PDIF, HDMI), tick **AC-3**, **E-AC-3**, **TrueHD**, **DTS** and **DTS-HD**.
3. Leave **Encode to AC-3** and dynamic range compression (DRC) unticked.
4. Set the audio renderer to **MPC Audio Renderer**.
5. **Close MPC-BE and open it again.** Changing these boxes while a film is open was the only time the player crashed in testing.

Important: installing a new MPC-BE version, including nightly builds, unticks every one of these boxes. After any MPC-BE update, come back here and tick them again.

## Part 2: settings inside StreamGaffer

Open StreamGaffer's Setup page, then Player connection settings. Players that are not installed are hidden. If MPC-BE is not listed, press **Detect players**. If you installed it somewhere unusual, press "Installed somewhere else?" next to MPC-BE and type its folder.

Open the **MPC-BE** card and set:

1. **Web-interface port**: the same number you chose in Part 1, step 2.
2. **MPC-BE owns display switching**: leave **off**. Turn it on only if MPC-BE or madVR already changes the refresh rate itself. StreamGaffer then stays out of it.
3. **MPC-BE sends audio directly to the receiver**: turn **on** if you ticked the pass-through boxes in Part 1, step 5. This tells StreamGaffer to leave Windows' own audio format alone. Leave it **off** if you did not.

Under Playback monitoring, tick **MPC-BE**. Press **Save changes**.

### If Stremio should open its films in MPC-BE

1. In Setup, under Player connection settings, set **Stremio's external player** to **MPC-BE**.
2. Press **Choose Stremio's player in Windows**. Windows opens an "Open with" window for a `.m3u` file.
3. Choose **More apps**, then **Look for another app on this PC**, and browse to MPC-BE (`mpc-be64.exe`). Choose **Always** if Windows offers it. Some Windows 11 versions offer only **Just once**: choose that, and the check at the end of the guide in StreamGaffer shows whether the choice took.

MPC-BE rarely shows in Windows' own list, so the browse step is normal.

## Check it works

1. Open **Diagnostics**. There should be no warning under "Player and phone connections".
2. Play a film in MPC-BE.
3. The screen should change to the film's refresh rate. The StreamGaffer dashboard shows the film as playing.
4. Stop the film. The desktop refresh rate should return after about 10 seconds.

## Things that look odd but are normal

- **A short skip and a few seconds of silence right after the screen flickers at the start of a film.** When the screen changes mode the HDMI link drops, and MPC-BE's raw audio does not come back by itself. StreamGaffer waits about 2.5 seconds, then jumps MPC-BE forward and straight back, which makes it reopen its audio output. You may notice about a second of skip. This is expected. StreamGaffer writes "MPC-BE audio nudge" in its log each time. It only happens after a real screen change, so it does not happen when the screen was already at the right rate.
- **The phone app says "No active session was found" for audio and subtitles.** MPC-BE has no way to report its audio track to StreamGaffer unless StreamGaffer itself started it. If you start MPC-BE with the **Launch MPC-BE** button (on the dashboard or in the phone app), the track list works. If Stremio starts it, the track list stays empty, and the audio track has to be changed in MPC-BE's own menu. Everything else (screen switching, pause, closing) still works. When you change the track from the phone (Launch button only), StreamGaffer reopens MPC-BE's sound afterwards, because MPC-BE otherwise goes quiet.
- **Switching audio track in MPC-BE is not noticed by StreamGaffer** when MPC-BE was started by Stremio. The Live cinema signal on the home page can then show the first track's format, with an amber note, while you play a different one (a DTS track in a Dolby Atmos file, for example). The receiver shows the real format. Windows spatial sound may also need to be Off while a DTS track plays.

## If something goes wrong

| What you see | What to do |
| --- | --- |
| Diagnostics warns about MPC-BE's connection, or StreamGaffer cannot see MPC-BE | The port may be taken or blocked. On Diagnostics, press **Fix MPC-BE for me**. If it says Windows has reserved the port, press **Protect my connections** (Windows asks once for permission), then restart StreamGaffer. |
| MPC-BE starts a film but there is no sound | Switch audio track in MPC-BE and back. If it keeps happening, check the "MPC-BE audio nudge" lines in StreamGaffer's log and tell Richard what they say. |
| Silence began after updating MPC-BE | The update unticked the pass-through boxes. Repeat Part 1, step 5. |
| MPC-BE freezes when you switch audio track (video stops, will not close) | Close it from the Task Manager. Untick the pass-through boxes (Part 1, step 5, in reverse), open MPC-BE again, and tell Richard. It happened once in September with the pass-through boxes ticked. The MPC-BE developer could not reproduce it, and it did not recur in October testing. |
| The film starts on the wrong language | Check Part 1, step 4. |
| A film never resumes | Check Part 1, step 3. |
| The Launch MPC-BE button does not give you the track list | The button starts a new, separate MPC-BE. It cannot attach to a copy that is already open. Close the other copy, then press Launch MPC-BE. |

## Record of what was verified

- Web interface, status reading, screen switching and restoring: verified on Richard's PC, September 2026.
- Audio track switching and reading through StreamGaffer's Launch button: verified, September 2026.
- Pass-through with TrueHD Atmos, DTS-HD MA and AC-3 tracks on a Denon receiver: verified, 5 October 2026 (MPC-BE 1.9.1.157). One crash in the Windows audio component (`AUDIOSES.DLL`) happened after the boxes were changed with the player already open. It did not recur after a restart of MPC-BE.
- Audio nudge after a screen change: verified, 5 October 2026. Seven successful nudges in a row, each reported as forward and back both accepted.
- Not yet verified: MPC-BE and MPC-HC playing at the same time, and an MPC-BE running with administrator rights.
