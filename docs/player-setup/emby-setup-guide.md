# Emby setup guide

The in-app version is the "Set up Emby" page in StreamGaffer (from the Emby card in Setup). This is the same content for handing to testers.

Emby is a media server, so StreamGaffer talks to the server itself (on this PC or another computer at home) and asks it what is playing on this PC. It needs the server's address and an API key.

## 1. In Emby

1. **Open the dashboard.** In a web browser go to your server's address, for example `http://192.168.1.50:8096` (or `http://localhost:8096` on the PC that runs Emby). Sign in as an administrator.
2. **Make an API key.** Dashboard, under Advanced, API Keys, New API Key, name it StreamGaffer, and copy the key. Anyone with this key can control your server, so do not share it.
3. **Choose how you will watch.** In the Emby desktop app (Emby for Windows) on this PC there is nothing to set: StreamGaffer recognises it by this PC's name. In a browser, or if Emby runs in Docker on this PC (a player here then reaches it through Docker and does not look local), fill in the player's name (step 4).
4. **Find the player's name (browser or Docker only).** Start a film, open Dashboard, Devices, and copy the name of the entry that is playing, for example `Chrome`.
5. **Sound to the receiver (optional).** In Emby for Windows, Settings, Video Player: turn on exclusive audio and the pass-through options for your receiver's formats. While a film plays, other Windows sounds will not come out of that output.
6. **Refresh rate in the Emby app.** Emby for Windows, Settings, Display Control, for the screen you use: switch Emby's automatic refresh switching off if StreamGaffer does the switching (the default), on if you chose Emby. Never both on.

## 2. In StreamGaffer

- **Server address:** `localhost:8096` on this PC, or the other computer's address (for example `192.168.1.50:8096`).
- **API key:** the key from step 2. Kept encrypted for this Windows account, never shown again, leave empty to keep the saved one.
- **Player's name:** only for a browser or Emby in Docker.
- **Playback monitoring:** tick Emby. Without it StreamGaffer does not watch. It takes effect after StreamGaffer restarts.
- **Advanced:** who switches the refresh rate for the Emby desktop app (StreamGaffer by default).
- **If you use pass-through,** set Windows spatial audio to Guided in Setup. StreamGaffer cannot see whether the Emby app is passing sound through.

## 3. Check it works

The page's checks: address set, API key saved, port free (only reported when Windows reserved it), StreamGaffer reaches Emby and the key works, it really is Emby (not Jellyfin at the same address), a film is playing on this PC, and StreamGaffer is watching it.

## Good to know

- Emby is a shared server: phones, tablets and TVs may play from it at the same time. StreamGaffer ignores them on purpose.
- A session counts as this PC's if it comes from the PC itself, from a device named after this PC (the desktop app), or from the name you typed.
- Emby's web player and unknown players always keep StreamGaffer's refresh switching; the Advanced choice is for the desktop app.
- StreamGaffer notes the audio track playing when the film starts; a track changed later is not followed.
- Details and live-test notes are in [../emby.md](../emby.md).
