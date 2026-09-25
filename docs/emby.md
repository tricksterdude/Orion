# Emby

StreamGaffer can watch an Emby server for playback that starts on this PC, then
coordinate the display and audio path as it does for Stremio, Nuvio, Jellyfin,
Plex and Kodi. It can switch and restore the refresh rate itself or leave that
part to the Emby desktop app. Emby playback is
recorded in Playback History with the source **Emby**.

## Set it up

1. **Setup → Playback monitoring:** tick **Emby server — direct Sessions API**.
2. Enter the **Emby server address**, for example `192.168.1.50:8097`. It must
   be on your local network.
3. **Settings → Emby:** create an API key in Emby's own dashboard, under
   Advanced, in the **Api Keys** section, and paste it in. StreamGaffer stores it
   encrypted for your Windows account (the same store as the Jellyfin key), never
   shows it again, never puts it in a web address and never includes it in
   diagnostic reports.
4. Restart StreamGaffer when Setup asks you to.

## Emby and Jellyfin both want port 8096

Emby and Jellyfin both listen on port **8096** unless you change one of them.
If both run on the same PC only one of them can have it, and `localhost` may
quietly reach the other one (Windows can answer `localhost` over IPv6 from one
server and `127.0.0.1` from the other). The symptom is opening Emby and seeing
Jellyfin, or StreamGaffer talking to the wrong server.

Give each server its own port. The simplest way is to run Emby in its own
container on a different host port, for example 8097. StreamGaffer only talks to
an address over the network, so a native install and a container work the same.

```yaml
services:
  emby:
    image: emby/embyserver:latest
    container_name: Emby
    restart: unless-stopped
    ports:
      - "8097:8096"          # host port 8097 -> Emby's own 8096 inside
    volumes:
      - ./emby-config:/config
      - C:\Media\Movies:/media/movies:ro
      - C:\Media\TV Shows:/media/tv:ro
```

Emby inside a container sees Linux paths, so add libraries as `/media/movies`
and `/media/tv`, not `C:\Media\Movies`.

Windows can hand a port you rely on to something else. To keep 8097 for the
container, reserve it once from an Administrator terminal:

```
netsh int ipv4 add excludedportrange protocol=tcp startport=8097 numberofports=1
```

StreamGaffer also tells you when this has gone wrong. On **Setup** and
**Settings**, if the saved Jellyfin address is answered by Emby (or the saved
Emby address by Jellyfin), a plain amber warning names the other server. It
uses the one verified difference between them: Jellyfin's public information
says `ProductName: Jellyfin Server`, and Emby's has no `ProductName`. An
address that is empty, offline or answered by something else says nothing.

## Which playback counts

An Emby server is shared, and its session list includes every device in the
house. StreamGaffer only acts on a session it can positively tell is on this PC:

- a connection from this computer (`127.0.0.1`, `::1` and `::ffff:127.0.0.1`,
  with or without a port), or
- a device named after this PC (Emby's own Windows app is), or
- the exact **Emby device name** you type in Setup, for example `Chrome`.

If Emby runs in Docker on this PC, a player on this PC reaches it through the
Docker network and no longer looks local, so it is recognised by its device
name instead. A phone or tablet elsewhere in the house is never picked up.

## Set up Emby for Windows for the right sound

The Emby app on this PC (Emby for Windows, from the Microsoft Store) decides how
sound reaches the receiver, and its default is not what a home cinema wants.
Live testing on 21 September 2026 (Windows, a Denon receiver over HDMI) showed:

- **With Emby's default audio** the app decodes the sound itself and hands
  Windows plain PCM. The receiver then showed whatever Windows was set to (for
  example "DTS:X MSTR" for an ordinary Dolby Digital Plus film, or "MULTI CH IN"
  for an Atmos film after StreamGaffer switched Windows to Dolby Atmos), never the
  film's real format. Changing the audio track during a movie also lost the
  sound.
- **After turning on exclusive audio and the passthrough options** for the
  formats the receiver supports (in the app under Emby Windows Settings, then
  **Video Player**) the receiver showed each film's real format: Dolby Digital
  Plus for a Dolby Digital Plus 5.1 film, TrueHD for a TrueHD 5.1 film and Dolby
  Atmos for a TrueHD Atmos film, and it followed the audio track when it was
  changed mid-movie. Setting names can differ between app versions.

Recommended:

1. In Emby for Windows, **Video Player**: turn on exclusive audio and the
   passthrough options for the formats your receiver supports. While a film
   plays, other Windows sounds will not come out of that output.
2. In StreamGaffer **Setup**, choose who switches refresh rate for the Emby
   desktop app. Emby Web and unknown clients keep StreamGaffer's switching.
   **StreamGaffer** is the default and preserves the earlier behavior: turn
   Emby's own automatic refresh switching off under **Settings → Display
   Control** in the Emby desktop app, on the screen you use, so the two do not
   compete. If you choose **Emby**, turn that switch on for the same screen;
   StreamGaffer stands aside and observes the Windows mode without switching or
   restoring it. The published Emby server session API does not expose this
   per-screen app setting. Emby's automatic HDR switch is separate and may
   remain enabled; this ownership choice controls refresh switching only.
   The dashboard and Diagnostics warn only after a sustained mismatch between
   Windows' reported refresh rate and a usable title frame rate. This is not an
   independent measurement of the final HDMI signal or HDR state.
3. In StreamGaffer **Setup**, set Windows spatial audio to **Guided**. With
   passthrough the receiver decodes the film itself, so Windows' Dolby or DTS
   setting is not involved. StreamGaffer cannot see whether the Emby app is
   passing sound through, and changing Windows audio after playback has begun can
   interrupt an app that is holding the audio device. (Automatic mode did not
   break the live test, but it is not needed.)

StreamGaffer records the audio track that is playing when the movie starts. A
track changed later in the movie is not followed, so Playback History can show
the starting track while the receiver (correctly) shows the new one.

## What StreamGaffer reads

Field names were checked against the API description published by a real Emby
Server 4.10 (`/openapi`), not assumed from Jellyfin:

| Emby field | Used for |
|---|---|
| `PlayState.MediaSource`, `MediaSources`, `MediaStreams` | the streams of the version actually playing |
| `PlayState.AudioStreamIndex`, `DefaultAudioStreamIndex` | which audio track is playing |
| `Width`, `Height`, `Codec`, `RealFrameRate` / `AverageFrameRate` | resolution, video codec, frame rate |
| `ExtendedVideoType`, `ExtendedVideoSubType`, `VideoRange`, `ColorTransfer` | Dolby Vision, HDR10, HDR10+, HLG, SDR |
| `ChannelLayout`, `Channels`, `SampleRate`, `BitRate`, `Profile` | audio codec, layout and profile |
| `TranscodingInfo.IsVideoDirect` / `IsAudioDirect` | whether the picture and sound are untouched |

Video and audio are judged separately. If Emby transcodes the audio, StreamGaffer
reports the audio that actually reaches the screen (for example AAC), never the
source track, and it never reports Atmos for it. A transcoded picture is not
reported as HDR or Dolby Vision.

### How Atmos and DTS:X are recognised

Emby has **no** field that says a track is Atmos or DTS:X (Jellyfin has
`AudioSpatialFormat`; Emby's API description has nothing like it). Worse, on a
real TrueHD Atmos film in a real Emby library, Emby left `Profile` **empty**:
the only place the word "Atmos" appeared was the track's own name, for example
`TrueHD Atmos 7.1 / 2781 kbps / Lossless`. So StreamGaffer reads the playing
track's own text (`Profile`, Emby's `DisplayTitle` and the track name `Title`) as
whole words, and reports Dolby Atmos or DTS:X only when **the codec can really
carry that format**:

- Dolby Atmos: the track's codec must be TrueHD or E-AC-3 (the only codecs
  Atmos rides on).
- DTS:X: the track's codec must be DTS.

It never guesses from the codec alone (TrueHD and E-AC-3 are often plain
5.1/7.1, and DTS-HD MA is not DTS:X), ignores an "Atmos" label on an AC3, AAC or
PCM track, and ignores look-alikes and denials such as "Atmosphere", "non-Atmos"
or "no Atmos". A track name is written by whoever made the file, so a wrong label
on a genuine Atmos-capable codec would still be believed; if Emby's text does not
say it, the record does not claim it.

## What has and has not been verified

- Checked against a real Emby Server 4.10.0.40: the server's public replies, the
  `/emby` prefix being optional, the `X-Emby-Token` header, and every field name
  above from the server's own API description.
- Covered by tests with pretend Emby replies: every case in the table, transcoded
  audio and video, several audio tracks, several versions of one title, and
  the Jellyfin/Emby mix-up warnings, in both directions.
- Live playback (21 September 2026, Emby for Windows against an Emby container,
  a Denon receiver over HDMI, several films of 30 to 60 seconds each). Every
  session was detected as source Emby, the display switched to the film's rate
  (23 Hz) and display, audio and receiver were restored afterwards, and picture
  details (Dolby Vision, HDR, resolution, 23.976 fps) and the audio codec and
  layout were recorded correctly.
  - The first version did **not** recognise the Atmos (Emby leaves `Profile`
    empty; see above), so Windows spatial audio was not switched and the receiver
    showed DTS. The track-name rule above fixed the recognition: both Atmos films
    were then recorded as Dolby Atmos, while a Dolby Digital Plus 5.1 film and a
    TrueHD 5.1 film were correctly not called Atmos.
  - Recognition alone did not put the right format on the receiver, because the
    app was decoding the sound itself. With exclusive audio and passthrough on in
    the app (see above) the receiver showed Dolby Digital Plus, TrueHD and Dolby
    Atmos for those films, and followed the track when it was changed mid-movie.
- The refresh-ownership choice was live-tested on 21 September 2026 in an
  isolated branch. With Emby's automatic refresh off and automatic HDR on,
  StreamGaffer switched five Emby Windows playbacks from the 120 Hz desktop to
  23 Hz and restored 120 Hz after each stop. Picture and sound worked, including
  audio-stream changes. An AC3 stereo track appeared as “Dolby D Sur” on the
  receiver; its cause has not been established. With Emby's automatic refresh
  on and Emby selected in the temporary StreamGaffer profile, Emby reached
  23 Hz while StreamGaffer skipped its own display switch and restore. Emby
  returned Windows to 120 Hz at stop. A brief false warning seen during that
  restore led to the sustained-mismatch check; a live retest ended without the
  warning. The original runtime and Emby's refresh-off setting were restored.
- Not verified: a DTS, DTS-HD or DTS:X title; a natively installed Emby server
  (only the container was used); other Emby apps (browser, phone, TV); other
  receivers; and StreamGaffer detecting whether the Emby app is passing sound
  through (today that is the Guided setting above, chosen by you).
- Not built: following an audio track changed after the movie has started.
