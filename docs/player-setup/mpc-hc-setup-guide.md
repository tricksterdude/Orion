# MPC-HC setup guide for StreamGaffer

Written 5 October 2026 from the settings and findings recorded on Richard's own cinema PC (MPC-HC 2.8.2, live-tested 23 September and 1 October 2026), and being checked step by step on the test PC on 5 October. The record at the end says what has been confirmed and what has not.

This guide covers everything you need to set in MPC-HC and in StreamGaffer so the two work together, and what to do if something goes wrong. It is one of a series, one guide per player.

## What you get

- StreamGaffer sees when MPC-HC starts and stops a film, switches the screen to the right refresh rate, restores it afterwards, and (if you use them) coordinates the receiver and Dolby Atmos / DTS:X switching.
- MPC-HC reports which audio track is playing, so StreamGaffer notices when you switch track and reconnects the HDMI sound after a format change. The phone app's audio list works too. This is better than MPC-BE, which cannot report its track unless StreamGaffer started it.
- Stremio can hand its films to MPC-HC, and StreamGaffer still follows them.
- StreamGaffer can pause MPC-HC and close it cleanly from the phone app.

## Before you start

- Install **MPC-HC 2.8.2 or newer** (2.8.2 was tested). Use the 64-bit version. StreamGaffer cannot read what an older MPC-HC is playing: it is ignored, with every setting looking right. Check your version in MPC-HC under Help, About. StreamGaffer now says so on Diagnostics if it finds an older one running.
- If MPC-BE is also on this PC, give each player its own web-interface port (step 2 below). They must not share one.
- Close MPC-HC while you change its settings, then open it again once you have finished.

## Part 1: settings inside MPC-HC

### 1. Turn on its web interface

1. Open MPC-HC, then View, then Options.
2. Open the Player section, then Web Interface.
3. Tick **Listen on port**.
4. Tick the option that limits it to **localhost only**. The web interface has no password. Leave this off and anyone on your home network can reach it.

### 2. Choose a port that is not shared and not blocked

1. In the same page, type a port number. On Richard's PC MPC-HC uses **24680** and MPC-BE uses **24685**.
2. Do not use 13579 if you can avoid it. It is MPC-HC's default, and Windows can reserve ports near it after a restart, which makes the web interface fail without any message.
3. Remember the number. You will type the same one into StreamGaffer in Part 2.

### 3. Use MPC Audio Renderer

1. Open Options, then Playback, then Output.
2. Set the audio renderer to **MPC Audio Renderer**. Do not use "System Default", a named DirectSound device, or WASAPI exclusive.
3. On Richard's Denon receiver, the other choices caused a delay of several seconds before sound arrived at the start or on resume, and sometimes dropped the sound completely. MPC Audio Renderer was reliable every time. This was confirmed on one receiver and one PC only.

### 4. Remember where you stopped

1. Open Options, then Player.
2. Tick **Remember file position**.
3. Without this, a film never resumes where you left off.

### 5. Start on the right audio track

1. Open Options, then Playback.
2. Find **Default track preference** and set Audio to `eng` (or the three-letter code for your own language).
3. Without this, MPC-HC can start on the first track in the file, which may be a foreign-language one.

### 6. Sending Dolby and DTS straight to the receiver (optional)

Skip this section if you let Windows decode the sound.

If your receiver decodes Dolby and DTS itself, MPC-HC does this through its LAV Audio decoder: Options, Internal Filters, then the audio decoder's settings, where the bitstreaming (pass-through) formats are ticked. If you set this up, also turn on "MPC-HC sends audio directly to the receiver" in StreamGaffer (Part 2, step 3), so StreamGaffer leaves Windows' own audio format alone. This option has not yet been confirmed on real hardware (see the record at the end), so treat it as a try-it option.

## Part 2: settings inside StreamGaffer

Open StreamGaffer's Setup page, then Player connection settings. Players that are not installed are hidden. If MPC-HC is not listed, press **Detect players**. If you installed it somewhere unusual, press "Installed somewhere else?" next to MPC-HC and type its folder.

Open the **MPC-HC** card and set:

1. **Web-interface port**: the same number you chose in Part 1, step 2.
2. **MPC-HC owns display switching**: leave **off**. Turn it on only if MPC-HC or madVR already changes the refresh rate itself. StreamGaffer then stays out of it.
3. **MPC-HC sends audio directly to the receiver**: leave **off** unless you set up pass-through in Part 1, step 6.

Under Playback monitoring, tick **MPC-HC**. Without this, StreamGaffer does not watch MPC-HC at all. Press **Save changes**.

### If Stremio should open its films in MPC-HC

1. In Setup, under Player connection settings, set **Stremio's external player** to **MPC-HC**.
2. Press **Choose Stremio's player in Windows**. Windows opens an "Open with" window for a `.m3u` file.
3. Choose **More apps**, then **Look for another app on this PC**, and browse to MPC-HC (`mpc-hc64.exe`). Choose **Always** if Windows offers it. Some Windows 11 versions offer only **Just once**: choose that, and the check at the end of the guide in StreamGaffer shows whether the choice took.

MPC-HC rarely shows in Windows' own list, so the browse step is normal.

## Check it works

1. Open **Diagnostics**. There should be no warning under "Player and phone connections".
2. Play a film in MPC-HC.
3. The screen should change to the film's refresh rate. The StreamGaffer dashboard shows the film as playing.
4. Switch audio track in MPC-HC. If the format changes (for example Dolby to DTS), the screen may flicker once as the HDMI sound reconnects, and then the sound returns.
5. Stop the film. The desktop refresh rate should return after about 10 seconds.

## Things that look odd but are normal

- **The screen flickers once when you switch between a Dolby and a DTS track.** That is StreamGaffer reconnecting the HDMI sound after the format changed.
- **MPC-HC keeps showing the last file after you press Stop.** StreamGaffer ends the session on Stop anyway.

## If something goes wrong

| What you see | What to do |
| --- | --- |
| Diagnostics warns about MPC-HC's connection, or StreamGaffer cannot see MPC-HC | The port may be taken or blocked. On Diagnostics, press **Fix MPC-HC for me**. If it says Windows has reserved the port, press **Protect my connections** (Windows asks once for permission), then restart StreamGaffer. |
| Sound arrives several seconds late, or drops | Check Part 1, step 3: the audio renderer must be MPC Audio Renderer. |
| MPC-HC starts a film but there is no sound | Switch audio track in MPC-HC and back. If it keeps happening, tell Richard which player, which film and what the StreamGaffer log says. |
| The film starts on the wrong language | Check Part 1, step 5. |
| A film never resumes | Check Part 1, step 4. |
| Diagnostics says MPC-HC is too old, or StreamGaffer ignores a running MPC-HC | Update MPC-HC to 2.8.2 or newer (Part 1 does not matter until then). It was found on the test PC with 2.8.1: every setting was right and nothing was detected. |
| StreamGaffer does not react to MPC-HC at all | Check that MPC-HC is ticked under Playback monitoring (Part 2) and that the port in MPC-HC matches Setup. |

## Record of what was verified

- Detection, track reporting, display switch and restore, and the same-rate HDMI reconnect on a track change: verified on Richard's PC, 23 September 2026.
- MPC Audio Renderer removing the startup delay: verified on Richard's Denon receiver, 1 October 2026 (one receiver and one PC).
- MPC-HC or madVR switching the refresh rate itself, and pass-through through LAV Audio: not yet verified.
- Whether MPC-HC goes silent at the start of a film after the screen switches, as MPC-BE does: not yet known. The automatic fix StreamGaffer has for MPC-BE does not apply to MPC-HC.
- Setting up MPC-HC from scratch by following this guide on a second PC: all the settings were set as written on 5 October 2026, but nothing was detected because that PC had MPC-HC 2.8.1, older than the 2.8.2 StreamGaffer needs. This record is updated when it is retried on 2.8.2 or newer.
