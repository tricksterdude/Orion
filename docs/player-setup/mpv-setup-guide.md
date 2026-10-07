# mpv setup guide

The in-app version is the "Set up mpv" page in StreamGaffer (from the mpv card in Setup). This is the same content for handing to testers.

mpv does not accept remote control unless it is started with a pipe turned on. StreamGaffer only reads that pipe: it never changes mpv's picture or sound.

## 1. In mpv

1. **Open mpv's settings folder.** Press Windows key + R, type `%APPDATA%\mpv`, press Enter. If the folder is missing, create a folder called `mpv` inside your Roaming AppData folder.
2. **Add the pipe line.** In that folder open `mpv.conf` in Notepad (create it if missing; make sure it is not `mpv.conf.txt`). On a line of its own type `input-ipc-server=\\.\pipe\mpv` and save.
3. **Use the same pipe name** in StreamGaffer (below). If you used the line exactly as written, the box already holds it.
4. **Close mpv completely and open it again.** mpv reads `mpv.conf` only when it starts.

## 2. In StreamGaffer

- **mpv pipe name:** `\\.\pipe\mpv` unless mpv already uses a different one. It must match the `input-ipc-server` line.
- **Playback monitoring:** tick mpv. Without it StreamGaffer does not watch. It takes effect after StreamGaffer restarts.
- **If Stremio should open its films in mpv:** set Stremio's external player to mpv, press "Choose Stremio's player in Windows", More apps, Look for another app on this PC, browse to `mpv.exe`, choose Always.

## 3. Check it works

The page's checks: mpv installed, StreamGaffer can reach mpv's pipe (open mpv first), StreamGaffer is watching it, and, if Stremio's external player is mpv, whether Windows hands Stremio's films to it.

## Good to know

- As normally started, mpv decodes the sound itself. The receiver may say Dolby Surround for both a 6-channel Dolby Digital track and an Atmos one; that label means ordinary sound, not that the track was changed.
- StreamGaffer does not turn on mpv's pass-through and does not treat mpv as owning the screen's refresh rate.
- A change of audio track during a film is noticed and re-read. Details and live-test notes are in [../mpv.md](../mpv.md).
