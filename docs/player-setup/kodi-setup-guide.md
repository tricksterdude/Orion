# Kodi setup guide

The in-app version is the "Set up Kodi" page in StreamGaffer (from the Kodi card in Setup). This is the same content for handing to testers.

Kodi is controlled through its web interface. StreamGaffer needs to know where Kodi is (this PC or another device at home) and, if you set them, the username and password. Kodi is a single-user player, not a shared server.

## 1. In Kodi

1. **Turn on remote control over HTTP.** Settings (the cog), Services, Control, tick "Allow remote control via HTTP". If you cannot see it, raise the settings level from Standard to Advanced or Expert.
2. **Choose a username and password.** On the same screen you can turn on authentication. If you do, set a username and a non-blank password and put the same two in StreamGaffer. If it is off, leave both empty in StreamGaffer.
3. **Check the port.** Kodi uses 8080 unless changed; so does VLC's web interface. If both are on one PC, give one another number (for example 8081) and use it in the address.
4. **Leave Kodi's own refresh-rate switching off.** Settings, Player, Videos, "Adjust display refresh rate" Off, so StreamGaffer switches the screen. If you turn it on, Kodi does it and StreamGaffer steps aside.
5. **Dolby and DTS straight to the receiver (optional).** Settings, System, Audio, "Allow passthrough" and the formats your receiver supports. StreamGaffer reads this from Kodi itself; there is nothing to tick in StreamGaffer.

## 2. In StreamGaffer

- **Address:** `localhost:8080` on this PC, or the other device's address (for example `192.168.1.60:8080`). It must be on your home network.
- **Username and password:** only if Kodi's authentication is on. The password is kept encrypted for this Windows account and never shown again; leave empty to keep the saved one.
- **Playback monitoring:** tick Kodi. Without it StreamGaffer does not watch. It takes effect after StreamGaffer restarts.

## 3. Check it works

The page's checks: address set, password saved (only advice if none is saved), the port free (only reported when Windows reserved it), StreamGaffer reaches Kodi, a film is playing in Kodi, and StreamGaffer is watching it.

## Good to know

- StreamGaffer reads Kodi's pass-through setting while a film plays.
- If Kodi is on another device, StreamGaffer cannot start it; its Launch button only works for a Kodi on this PC.
- Kodi's web interface is not encrypted, so keep it on your home network.
