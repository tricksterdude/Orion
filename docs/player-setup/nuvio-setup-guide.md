# Nuvio setup guide

The in-app version is the "Set up Nuvio" page in StreamGaffer. This is the same content for handing to testers.

Nuvio Desktop gets its streams from your own AIOStreams. For StreamGaffer to see what Nuvio plays, Nuvio is pointed at a small local address that StreamGaffer provides. It passes everything through to your AIOStreams unchanged and notes what Nuvio picks.

## 1. In StreamGaffer and Nuvio

1. **Link your AIOStreams setup.** StreamGaffer needs your local AIOStreams running (from Setup). Open the AIOStreams service page and press Link existing configuration. StreamGaffer wraps your configuration without replacing or resetting it.
2. **Tick Nuvio monitoring** on the page. It only works once Nuvio's version has been checked.
3. **Put StreamGaffer's address into Nuvio.** Press Copy next to the address on the page. In Nuvio open Addons, add that address, and remove the direct AIOStreams entry. If AIOStreams later reports a configuration change, add the same address again.
4. **Close Nuvio completely and open it from StreamGaffer** (Launch Nuvio in the tray menu or dashboard) so StreamGaffer can see its playback.
5. **After a Nuvio update** detection can switch itself off until the new version has been checked; the version check on the page says so.

## 2. In StreamGaffer

- **Playback monitoring:** tick Nuvio. It takes effect after StreamGaffer restarts.
- **Advanced:** "Try flicker-free Nuvio episode changes" (off by default); also needs a restart.

## 3. Check it works

The page's checks: Nuvio installed, this version checked, local AIOStreams set up, configuration linked, StreamGaffer watching it, and whether Nuvio was opened from StreamGaffer.

## Good to know

- StreamGaffer never reads Nuvio's account, add-ons or private settings.
- The address is local to this PC and cannot be reached from other devices.
- Going straight from one episode to the next counts as one viewing session. Details are in [../nuvio.md](../nuvio.md).
