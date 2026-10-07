# VLC setup guide

The in-app version is the "Set up VLC" page in StreamGaffer (from VLC's card in Setup, or the "VLC was found on this PC" notice). This is the same content for handing to testers.

VLC only talks to StreamGaffer through its web interface, and that always needs a password.

## 1. In VLC

1. **Show all settings.** Tools, Preferences. At the bottom left choose "Show settings: All". The options below are hidden until you do.
2. **Turn on the web interface.** Interface, Main interfaces, tick **Web**. Do not use the Telnet option: it is a different thing and StreamGaffer does not use it.
3. **Set a password.** Still under Main interfaces, open Lua, and type a password under Lua HTTP. VLC's web interface will not start without one.
4. **Use the same port as the address.** VLC uses 8080 unless changed, and the address you give StreamGaffer must end in the same number. If something else uses 8080, or Windows has reserved it after a restart, the web interface fails without a message. Search the advanced preferences for "HTTP server port", pick another number such as 8085, and change StreamGaffer's address to match.
5. **Close VLC and open it again.** The web interface only starts when VLC starts.
6. **Dolby and DTS straight to the receiver (optional).** Preferences, Audio, tick "Use S/PDIF when available", restart VLC. Not yet confirmed on real hardware with StreamGaffer: treat as try-it.

## 2. In StreamGaffer

- **Address:** `localhost:8080` (or your port). VLC on another home computer works too, for example `192.168.1.70:8080`; it must be on your home network.
- **Password:** the one from step 3. Kept encrypted for this Windows account; never shown again; leave empty to keep the saved one.
- **Playback monitoring:** tick VLC. Without this StreamGaffer does not watch it. It takes effect after StreamGaffer restarts.

## 3. Check it works

The page's checks cover: VLC installed, the address set, the port free (reported only when Windows has reserved it), StreamGaffer can reach the web interface (open VLC first), the password saved, and StreamGaffer watching VLC.

## Good to know

- StreamGaffer always switches the screen for VLC: VLC has no refresh-rate setting to hand over.
- VLC does not report which audio track is playing, so a mid-film switch (Dolby to DTS) is invisible to StreamGaffer and the sound can stay silent until the film restarts. Leave films on their default audio track. Details in [../vlc.md](../vlc.md).
- StreamGaffer reads the film's file, so a network stream or disc is reported with less detail.
- Opening Stremio's films in VLC is not supported yet.
