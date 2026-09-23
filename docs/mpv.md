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
on this PC, inspects it for frame rate, HDR and audio. If the file cannot
be read directly, StreamGaffer uses the frame rate and picture details mpv
itself reports. Pausing keeps the cinema session. Stopping, or mpv going
idle, ends it.

A network URL that this PC cannot open as a file still switches from the
details mpv reports. StreamGaffer does not treat mpv as a player that owns
Windows refresh-rate switching.
