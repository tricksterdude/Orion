# Emby

StreamGaffer can watch an Emby server for playback that starts on this PC, then
switch the display and audio path for it exactly as it does for Stremio, Nuvio,
Jellyfin, Plex and Kodi, and restore everything afterwards. Emby playback is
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
`AudioSpatialFormat`; Emby's API description has nothing like it). StreamGaffer
therefore reports Dolby Atmos or DTS:X only when the playing track's own
description says so, as a whole word, in `Profile` (for example
`Dolby TrueHD + Dolby Atmos`) or Emby's `DisplayTitle`. It does not guess from
the codec alone (TrueHD and E-AC-3 are often plain 5.1/7.1, and DTS-HD MA is not
DTS:X), and it ignores the free-text `Title` tag, which a release can set to
anything. If Emby does not say it, the record does not claim it.

## What has and has not been verified

- Checked against a real Emby Server 4.10.0.40: the server's public replies, the
  `/emby` prefix being optional, the `X-Emby-Token` header, and every field name
  above from the server's own API description.
- Covered by tests with pretend Emby replies: every case in the table, transcoded
  audio and video, several audio tracks, several versions of one title, and
  the Jellyfin/Emby mix-up warnings, in both directions.
- Not yet confirmed here: a genuine Atmos or DTS:X title playing in Emby. Until
  that has been played and read back, treat Atmos/DTS:X detection for Emby as
  unproven; it fails safe (no claim) rather than over-claiming.
