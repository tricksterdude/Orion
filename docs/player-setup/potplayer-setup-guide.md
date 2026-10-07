# PotPlayer setup guide

The in-app version is the "Set up PotPlayer" page in StreamGaffer (from the PotPlayer card in Setup). This is the same content for handing to testers.

PotPlayer has no setting to turn on: StreamGaffer asks the PotPlayer window what it is playing. This is experimental and strict by design. StreamGaffer never sends PotPlayer a play, pause or stop.

## 1. In PotPlayer

1. **Check the version.** Right-click the window, About (or F1). It must be 26.08.19 (release 260819, runtime 1.7.23122.0). Any other version is ignored on purpose; updating PotPlayer can turn this off.
2. **Keep exactly one PotPlayer window open.** StreamGaffer will not guess between two.
3. **Do not run PotPlayer as administrator.** Start it normally, in the same Windows account as StreamGaffer; otherwise Windows stops them talking.

## 2. In StreamGaffer

- **Playback monitoring:** tick PotPlayer. Without it StreamGaffer does not watch. It takes effect after StreamGaffer restarts.
- **Advanced:** "PotPlayer already matches the screen to each film itself" (leave off unless you set that up), and "My receiver decodes Dolby and DTS itself" (only if you turned on pass-through in PotPlayer; only tried with decoded output so far).

## 3. Check it works

The page's checks: PotPlayer installed, a supported PotPlayer is open (the reason is shown if not), and StreamGaffer is watching it.

## Good to know

- PotPlayer does not report which audio track is selected, so StreamGaffer reports the film's default track.
- A film path StreamGaffer cannot read as a file on this PC is ignored.
- Details and the evidence for the message interface are in [../potplayer.md](../potplayer.md).
