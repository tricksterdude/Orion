# Plex setup guide

The in-app version is the "Set up Plex" page in StreamGaffer (from the Plex card in Setup). This is the same content for handing to testers.

Plex is a media server, so StreamGaffer talks to the server itself (on this PC or another computer at home) and asks it what is playing on this PC. It needs the server's address and your Plex token. Plex has had less testing with StreamGaffer than Jellyfin and Emby: treat Plex-specific behaviour as unconfirmed until tried on your own setup.

## 1. In Plex

1. **Find the server's address.** The PC or device that runs Plex Media Server, for example `192.168.1.50:32400` (or `localhost:32400` on that PC). It must be on your home network: StreamGaffer refuses internet addresses so your token is never sent out.
2. **Find your Plex token.** In Plex Web, open any film or episode, three dots, Get Info, View XML. In the new tab's address bar find `X-Plex-Token=` and copy what follows, up to the next `&`. Treat it like a password.
3. **Choose how you will watch.** In the Plex desktop app (Plex for Windows or Plex HTPC) on this PC there is nothing to set: StreamGaffer recognises it by this PC's name. In a web browser on this PC, fill in the browser's name (step 4).
4. **Find the browser's name (browser only).** Start a film in the browser, open Settings, Status, Dashboard in Plex, and copy the name shown for the player that is playing, for example `Chrome`. Menu names differ between Plex versions.
5. **Sound to the receiver (optional).** Desktop app only: Audio settings, turn on the pass-through options for your receiver's formats. Not confirmed with StreamGaffer.

## 2. In StreamGaffer

- **Server address:** `localhost:32400` on this PC, or the other computer's address.
- **Plex token:** the token from step 2. Kept encrypted for this Windows account, never shown again, leave empty to keep the saved one.
- **Browser name:** only if you watch in a browser.
- **Playback monitoring:** tick Plex. Without it StreamGaffer does not watch. It takes effect after StreamGaffer restarts.
- **If you use pass-through,** set Windows spatial audio to Guided in Setup. StreamGaffer cannot see whether Plex is passing sound through.

## 3. Check it works

The page's checks: address set, token saved, the port free (only reported when Windows reserved it), StreamGaffer reaches Plex and the token works, a film is playing on this PC, and StreamGaffer is watching it.

## Good to know

- Plex is a shared server: phones, tablets and TVs may play from it at the same time. StreamGaffer ignores them on purpose.
- A session counts as this PC's if it comes from the PC itself, from a player named after this PC (the desktop app), or from the browser name you typed.
- StreamGaffer has no display setting to hand over to Plex: it always switches the screen itself.
