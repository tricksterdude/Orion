# mpv

mpv does not accept remote control unless it is started with an IPC pipe.
StreamGaffer only reads that pipe. It does not change mpv's picture settings
or send playback commands.

In Setup, tick **mpv player — JSON IPC pipe** and set the pipe name to
`\\.\pipe\mpv`, unless mpv is already using a different pipe.

Start mpv with:

```text
mpv --input-ipc-server=\\.\pipe\mpv
```

The same flag can live in mpv's own `mpv.conf` as:

```text
input-ipc-server=\\.\pipe\mpv
```

While a file is playing, StreamGaffer reads its path and, when the file is
on this PC, inspects the audio track mpv has selected, along with the frame
rate and HDR. Changing that track during the film starts a new reading, so
a switch such as Dolby to DTS is visible. An extra audio file loaded beside
the video is not one of the film's own tracks, so StreamGaffer uses the
details mpv reports for that instead. If the film itself cannot be read
directly, StreamGaffer uses the frame rate and picture details mpv reports.
Pausing keeps the cinema session. Stopping, or mpv going idle, ends it.

A network URL that this PC cannot open as a file still switches from the
details mpv reports. StreamGaffer does not treat mpv as a player that owns
Windows refresh-rate switching.

## Known limitation - receiver labels

Live-tested on 23 September 2026. StreamGaffer sees the selected audio
track, keeps the film's frame rate when only the track changes, and resets
the HDMI sound link when the Windows sound format changes. A plain
surround track in the same film puts the saved Windows sound format back
and resets that link too.

mpv, as normally started, decodes the soundtrack and sends ordinary sound
through Windows. The receiver then often shows Dolby Surround for both a
6-channel Dolby Digital track and a Dolby Atmos track. That label means
the receiver is processing ordinary sound. It does not mean the Dolby
Digital or Atmos track arrived unchanged. A DTS-HD Master Audio track can
still show as DTS:X MA, because StreamGaffer selects the Windows DTS:X
setting for that track.

StreamGaffer does not turn on mpv bitstream passthrough. Doing that is an
mpv setting, and it would mean StreamGaffer must leave the Windows sound
format alone, the same way it does when Kodi sends the soundtrack itself.
