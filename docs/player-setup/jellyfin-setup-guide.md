# Jellyfin setup guide

The in-app version is the "Set up Jellyfin" page in StreamGaffer (from the Jellyfin card in Setup). This is the same content for handing to testers.

Jellyfin is a media server, so StreamGaffer talks to the server itself (on this PC or another computer at home) and asks it what is playing on this PC. It needs the server's address and an API key.

## 1. In Jellyfin

1. **Open the dashboard.** In a web browser go to your server's address, for example `http://192.168.1.50:8096` (or `http://localhost:8096` on the PC that runs Jellyfin). Sign in as an administrator and open Dashboard.
2. **Make an API key.** Dashboard, under Advanced, API Keys, press the plus button, name it StreamGaffer, and copy the key. Anyone with this key can control your server, so do not share it.
3. **Choose how you will watch.** In the Jellyfin desktop app (Jellyfin Media Player or Jellyfin Desktop) on this PC there is nothing to set: StreamGaffer recognises it by this PC's name. In a web browser on this PC, fill in the browser's name (step 4).
4. **Find the browser's name (browser only).** Start a film in the browser, open Dashboard, Devices in Jellyfin, and copy the name of the entry that is playing, for example `Chrome`. If Jellyfin itself runs on this PC, a browser on this PC is recognised without it.
5. **Dolby and DTS straight to the receiver (optional).** Only in the desktop app, only if your receiver decodes them: Audio settings, turn on the pass-through options for your receiver's formats. A browser cannot do this. Not confirmed with StreamGaffer on every version.

## 2. In StreamGaffer

- **Server address:** `localhost:8096` on this PC, or the other computer's address (for example `192.168.1.50:8096`).
- **API key:** the key from step 2. Kept encrypted for this Windows account, never shown again, leave empty to keep the saved one.
- **Browser name:** only if you watch in a browser.
- **Playback monitoring:** tick Jellyfin. Without it StreamGaffer does not watch. It takes effect after StreamGaffer restarts.
- **Advanced:** tick "My receiver decodes Dolby and DTS itself" only if you set up pass-through; StreamGaffer then leaves Windows' spatial-audio setting alone.

## 3. Check it works

The page's checks: address set, API key saved, the port free (only reported when Windows has reserved it), StreamGaffer reaches Jellyfin and the key works, it really is Jellyfin (not Emby at the same address), a film is playing on this PC, and StreamGaffer is watching it.

## Good to know

- Jellyfin is a shared server: phones, tablets and TVs may play from it at the same time. StreamGaffer ignores them on purpose.
- A session counts as this PC's if it comes from the PC itself, from a device named after this PC (the desktop app), or from the browser name you typed.
- Pause and Stop are sent to the server, so the app stays open either way.
- To move around the desktop app from your phone (the arrow pad), tick **Allow full control from the mobile app** in Setup, and in the Jellyfin desktop app open Settings, then Display, switch to TV mode and restart the app. Keep the app in front: the keys go to the window that is on top.
- Jellyfin and Emby both use port 8096 by default; the check names it if the two addresses are swapped.
