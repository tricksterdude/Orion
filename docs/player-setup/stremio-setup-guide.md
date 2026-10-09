# Stremio setup guide

The in-app version is the "Set up Stremio" page in StreamGaffer (from Stremio's section in Setup). This is the same content for handing to testers.

Stremio itself shows StreamGaffer nothing. Stremio hands each film to an outside player (mpv, MPC-HC, MPC-BE or VLC), and StreamGaffer watches that player. Stremio's own add-ons (such as AIOStreams) are yours; StreamGaffer does not change them.

## 1. In Stremio and Windows

1. **Turn on Stremio's External Player.** Settings, Player, External Player (wording differs a little between versions). Without it Stremio plays in its own window and StreamGaffer cannot see the film.
2. **Make the same player Windows' default for `.m3u` files.** In StreamGaffer's Setup press "Choose Stremio's player in Windows", choose More apps, Look for another app on this PC, and browse to the player. Choose Always if offered. StreamGaffer never changes this itself; the page's check shows whether it took.
3. **mpv only: allow the detection helper.** Press "Turn on Stremio/mpv detection" in Setup; Windows asks once, choose Yes. For MPC-HC, MPC-BE and VLC use their own setup pages to turn on their web interface (VLC also needs its password).
4. **Start Stremio and play a film,** then press Check again.

## 2. In StreamGaffer

- **The player Stremio opens its films in:** mpv, MPC-HC, MPC-BE or VLC, matching Stremio's setting.
- **Playback monitoring:** tick the box; it ticks the chosen player under Playback monitoring. It takes effect after StreamGaffer restarts.

## 3. Check it works

The page's checks: Stremio installed, StreamGaffer is detecting Stremio's playback (Stremio must be open), the chosen player installed and answering, whether Windows hands Stremio's films to it, and whether StreamGaffer is watching it.

## Good to know

- Only mpv, MPC-HC, MPC-BE and VLC work with Stremio this way. (VLC cannot report which audio track is playing, so a track change made inside VLC is not seen.)
- Closing Stremio from StreamGaffer closes it hard and can lose "continue watching" progress.
- Details of detection are in [../playback.md](../playback.md).
