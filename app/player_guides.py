"""Step-by-step setup guides for players, shown inside StreamGaffer.

Richard's feedback from the second test PC (5 October 2026): after
installing a player a new user is left thinking "now what?". Each guide here
is the in-app version of the matching document in docs/player-setup/, so the
steps a person needs are one click from the player's card and from the "new
player found" notice. A player without a guide simply has none yet; nothing
else depends on it.

Wording here is written for a first-time user: plain words, menu paths as
they appear in the player, no assumptions about what StreamGaffer knows.
"""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class GuideStep:

    title: str
    detail: str

    @property
    def key(self):
        """A stable name for the step, used to remember that it was ticked."""

        return re.sub(r"[^a-z0-9]+", "-", self.title.casefold()).strip("-")


@dataclass(frozen=True)
class GuideField:
    """One StreamGaffer setting that can be changed from the guide page.

    kind is "number", "text" or "checkbox". profile_key is the key under
    media.playback in the saved profile. The kind "monitoring" is the
    player's entry under Playback monitoring instead, and "secret" is a
    password kept in the encrypted settings store (secret_name is its name on
    SecureSettingsStore): it is never shown, and leaving it blank keeps the
    saved one."""

    name: str
    label: str
    kind: str
    hint: str
    profile_key: str = ""
    secret_name: str = ""
    placeholder: str = ""
    advanced: bool = False
    # A text box that may be left empty (otherwise empty is refused).
    optional: bool = False
    # What a "secret" box holds, for the words around it.
    noun: str = "password"
    # For a "choice" box: (value, label) pairs.
    choices: tuple = ()
    # For a "monitoring" box that follows a choice: the name of that
    # choice box (Stremio: which player it opens its films in).
    monitoring_of: str = ""
    # For a "copy" box: the key of the value the page supplies.
    extra_key: str = ""


@dataclass(frozen=True)
class PlayerGuide:

    identifier: str
    name: str
    intro: str
    # "2.8.2" style, shown before anything else when the player has one.
    minimum_version: str | None
    in_player: tuple
    in_streamgaffer: tuple
    good_to_know: tuple
    document: str
    # The StreamGaffer settings the guide page lets the person change.
    fields: tuple = ()
    # "player" for a program on this PC, "server" for a media server that
    # may be on another computer (no install check, different checks).
    kind: str = "player"
    # One sentence after the intro of the player-side steps, for what
    # to do to make them stick (it differs from player to player).
    steps_note: str = ""
    # False for a single-user program (Kodi): its checks speak of the
    # film playing in it, not of this PC's session on a shared server.
    shared_server: bool = True

    @property
    def also(self):
        """The StreamGaffer steps that are advice only: there is nothing to
        type or tick for them on the guide page itself."""

        if self.kind == "server":
            return self.in_streamgaffer

        return tuple(
            step
            for step in self.in_streamgaffer
            if step.title.startswith("If Stremio")
        )


_PORT_STEP_TEXT = (
    "Use the port you chose in the StreamGaffer section above: type that "
    "same number here. If you have not chosen one yet, pick a number that "
    "no other player uses, for example {example}, and put it in the "
    "StreamGaffer box too. Avoid 13579: it is the usual default, and "
    "Windows can reserve ports near it after a restart, which makes the "
    "web interface fail without a message."
)


MPC_BE = PlayerGuide(
    identifier="mpc-be",
    name="MPC-BE",
    intro=(
        "These steps make StreamGaffer see what "
        "it is playing, switch the screen to the film's refresh rate, and "
        "keep the sound working."
    ),
    minimum_version=None,
    in_player=(
        GuideStep(
            "Turn on the web interface",
            "In MPC-BE open View, then Options, then Webinterface. Tick "
            "\"Listen on Port\". Also tick \"Allow access from localhost "
            "only\" - it is a separate box. Left off, anyone on your home "
            "network can control MPC-BE with no password.",
        ),
        GuideStep(
            "Use the same port",
            _PORT_STEP_TEXT.format(example="24685")
            + " If MPC-HC is on this PC too, give each its own number.",
        ),
        GuideStep(
            "Remember where you stopped",
            "Open Options, then Player, and tick \"Remember file "
            "position\". Without it a film never resumes where you left off.",
        ),
        GuideStep(
            "Start on your language",
            "Open Options, then Playback. Under \"Default track "
            "preference\" set Audio to eng (or the three-letter code for "
            "your language). Without it MPC-BE can start on the first track "
            "in the file, which may be a foreign-language one.",
        ),
        GuideStep(
            "Dolby and DTS straight to the receiver (optional)",
            "Only if your receiver decodes Dolby and DTS itself. Open "
            "Options, then Playback, then Internal Filters, then Audio "
            "Decoders. Under Pass-through tick AC-3, E-AC-3, TrueHD, DTS "
            "and DTS-HD. Leave \"Encode to AC-3\" and dynamic range "
            "compression off. Set the audio renderer to MPC Audio "
            "Renderer. Close MPC-BE and open it again afterwards. An MPC-BE "
            "update unticks these boxes, so tick them again after any "
            "update.",
        ),
    ),
    in_streamgaffer=(
        GuideStep(
            "Enter the same port",
            "In Setup, under Player connection settings, open the MPC-BE "
            "card and type the number from step 2.",
        ),
        GuideStep(
            "Leave screen switching to StreamGaffer",
            "Keep \"MPC-BE owns display switching\" off, unless MPC-BE or "
            "madVR already changes the refresh rate itself.",
        ),
        GuideStep(
            "Tell it about the pass-through",
            "Turn on \"MPC-BE sends audio directly to the receiver\" only "
            "if you set up pass-through above.",
        ),
        GuideStep(
            "Watch MPC-BE",
            "Tick MPC-BE under Playback monitoring. Without this "
            "StreamGaffer does not watch it at all. The checks on this page "
            "can do it for you.",
        ),
        GuideStep(
            "If Stremio should open its films in MPC-BE",
            "Set Stremio's external player to MPC-BE, press \"Choose "
            "Stremio's player in Windows\", then choose More apps, Look for "
            "another app on this PC, and browse to mpc-be64.exe. Choose "
            "Always if Windows offers it. If it offers only Just once, "
            "choose that: the check at the end of this page shows whether "
            "it took.",
        ),
    ),
    good_to_know=(
        "A short skip and a few seconds of silence right after the screen "
        "flickers at the start of a film are normal. StreamGaffer "
        "reopens MPC-BE's sound after the screen changes mode, and again "
        "after you change the audio track from the phone.",
        "If Stremio starts MPC-BE, the phone app cannot list its audio "
        "tracks, so change the track in MPC-BE's own menu. Starting "
        "MPC-BE with StreamGaffer's Launch button makes the list work.",
        "For the same reason StreamGaffer cannot tell which track you "
        "chose in MPC-BE when Stremio starts it. The Live cinema signal "
        "on the home page can show the first track's format, with an "
        "amber note, while you play a different one (a DTS track in a "
        "Dolby Atmos file, for example). Your receiver shows the real "
        "format.",
    ),
    document="mpc-be-setup-guide.md",
    steps_note="Close its Options window with OK so the settings are saved.",
    fields=(
        GuideField(
            "port",
            "MPC-BE web-interface port",
            "number",
            "The same number you typed into MPC-BE's Webinterface options. "
            "For example 24685. Avoid 13579, which Windows can reserve.",
            "mpc_be_port",
        ),
        GuideField(
            "monitoring",
            "Let StreamGaffer look after MPC-BE playback: screen refresh "
            "rate, receiver and spatial audio",
            "monitoring",
            "Turn this on for StreamGaffer to work. It takes effect after "
            "StreamGaffer restarts.",
        ),
        GuideField(
            "display",
            "MPC-BE already matches the screen to each film itself",
            "checkbox",
            "Leave off unless you set up madVR (or MPC-BE) to do this. "
            "When off, StreamGaffer does it for you.",
            "mpc_be_display_refresh_managed",
            advanced=True,
        ),
        GuideField(
            "passthrough",
            "My receiver decodes Dolby and DTS itself (pass-through)",
            "checkbox",
            "Tick only if you turned on pass-through in MPC-BE. "
            "StreamGaffer then leaves Windows' spatial-audio setting alone.",
            "mpc_be_audio_passthrough",
            advanced=True,
        ),
    ),
)


MPC_HC = PlayerGuide(
    identifier="mpc-hc",
    name="MPC-HC",
    intro=(
        "These steps make StreamGaffer see what "
        "it is playing, switch the screen to the film's refresh rate, and "
        "follow audio track changes."
    ),
    minimum_version="2.8.2",
    in_player=(
        GuideStep(
            "Check the version",
            "In MPC-HC open Help, then About. It must be 2.8.2 or newer. "
            "StreamGaffer cannot read an older MPC-HC: it is ignored even "
            "when every setting is right. Update it first if needed (it is "
            "free).",
        ),
        GuideStep(
            "Turn on the web interface",
            "Open View, then Options, then Player, then Web Interface. Tick "
            "\"Listen on port\" and the option that limits it to localhost "
            "only. The web interface has no password.",
        ),
        GuideStep(
            "Use the same port",
            _PORT_STEP_TEXT.format(example="24680")
            + " If MPC-BE is on this PC too, give each its own number.",
        ),
        GuideStep(
            "Use MPC Audio Renderer",
            "Open Options, then Playback, then Output, and set the audio "
            "renderer to MPC Audio Renderer. Not System Default, not a "
            "named DirectSound device, not WASAPI exclusive: those caused "
            "sound to arrive several seconds late or drop on a real "
            "receiver.",
        ),
        GuideStep(
            "Remember where you stopped",
            "Open Options, then Player, and tick \"Remember file "
            "position\".",
        ),
        GuideStep(
            "Start on your language",
            "Open Options, then Playback. Under \"Default track "
            "preference\" set Audio to eng (or the three-letter code for "
            "your language).",
        ),
        GuideStep(
            "Dolby and DTS straight to the receiver (optional)",
            "Only if your receiver decodes Dolby and DTS itself. MPC-HC "
            "does this in its LAV Audio decoder settings (Options, then "
            "Internal Filters), where the bitstreaming formats are ticked. "
            "This has not been confirmed on real hardware yet, so treat it "
            "as a try-it option.",
        ),
    ),
    in_streamgaffer=(
        GuideStep(
            "Enter the same port",
            "In Setup, under Player connection settings, open the MPC-HC "
            "card and type the number from step 3.",
        ),
        GuideStep(
            "Leave screen switching to StreamGaffer",
            "Keep \"MPC-HC owns display switching\" off, unless MPC-HC or "
            "madVR already changes the refresh rate itself.",
        ),
        GuideStep(
            "Tell it about any pass-through",
            "Turn on \"MPC-HC sends audio directly to the receiver\" only "
            "if you set up pass-through above.",
        ),
        GuideStep(
            "Watch MPC-HC",
            "Tick MPC-HC under Playback monitoring. Without this "
            "StreamGaffer does not watch it at all. The checks on this page "
            "can do it for you.",
        ),
        GuideStep(
            "If Stremio should open its films in MPC-HC",
            "Set Stremio's external player to MPC-HC, press \"Choose "
            "Stremio's player in Windows\", then choose More apps, Look for "
            "another app on this PC, and browse to mpc-hc64.exe. Choose "
            "Always if Windows offers it. If it offers only Just once, "
            "choose that: the check at the end of this page shows whether "
            "it took.",
        ),
    ),
    good_to_know=(
        "The screen may flicker once when you switch between a Dolby and a "
        "DTS track. That is StreamGaffer reconnecting the HDMI sound.",
        "MPC-HC reports its audio track, so the phone app can list and "
        "switch tracks even when Stremio started MPC-HC.",
    ),
    document="mpc-hc-setup-guide.md",
    steps_note="Close its Options window with OK so the settings are saved.",
    fields=(
        GuideField(
            "port",
            "MPC-HC web-interface port",
            "number",
            "The same number you typed into MPC-HC's Web Interface options. "
            "For example 24680. Avoid 13579, which Windows can reserve.",
            "mpc_hc_port",
        ),
        GuideField(
            "monitoring",
            "Let StreamGaffer look after MPC-HC playback: screen refresh "
            "rate, receiver and spatial audio",
            "monitoring",
            "Turn this on for StreamGaffer to work. It takes effect after "
            "StreamGaffer restarts.",
        ),
        GuideField(
            "display",
            "MPC-HC already matches the screen to each film itself",
            "checkbox",
            "Leave off unless you set up madVR (or MPC-HC) to do this. "
            "When off, StreamGaffer does it for you.",
            "mpc_hc_display_refresh_managed",
            advanced=True,
        ),
        GuideField(
            "passthrough",
            "My receiver decodes Dolby and DTS itself (pass-through)",
            "checkbox",
            "Tick only if you turned on pass-through in MPC-HC. "
            "StreamGaffer then leaves Windows' spatial-audio setting alone.",
            "mpc_hc_audio_passthrough",
            advanced=True,
        ),
    ),
)


VLC = PlayerGuide(
    identifier="vlc",
    name="VLC",
    intro=(
        "These steps make StreamGaffer see what it "
        "is playing and switch the screen to the film's refresh rate. VLC "
        "only talks to StreamGaffer through its web interface, and that "
        "always needs a password."
    ),
    minimum_version=None,
    in_player=(
        GuideStep(
            "Show all settings",
            "In VLC open Tools, then Preferences. At the bottom left, under "
            "\"Show settings\", choose All. The options below are hidden "
            "until you do.",
        ),
        GuideStep(
            "Turn on the web interface",
            "In the list on the left open Interface, then Main interfaces, "
            "and tick Web. Do not use the Telnet option for this: it is a "
            "different thing and StreamGaffer does not use it.",
        ),
        GuideStep(
            "Set a password",
            "Still under Main interfaces, open Lua, and under Lua HTTP "
            "type a password into the Password box. VLC's web interface will "
            "not start without one. Use letters and numbers; StreamGaffer "
            "accepts any plain keyboard characters. You will type the same "
            "password into StreamGaffer.",
        ),
        GuideStep(
            "Use the same port as the address above",
            "VLC uses port 8080 for its web interface unless you change it, "
            "and the address you typed in the StreamGaffer section above "
            "must end in the same number. If something else on this PC "
            "already uses 8080, or Windows has reserved it after a restart, "
            "the web interface fails without a message. In that case search "
            "VLC's advanced preferences for \"HTTP server port\", choose "
            "another number such as 8085, and change the address above to "
            "match (for example localhost:8085).",
        ),
        GuideStep(
            "Close VLC and open it again",
            "Click Save, then quit VLC completely and start it again. The "
            "web interface only starts when VLC starts, so none of the above "
            "works until you do this.",
        ),
        GuideStep(
            "Dolby and DTS straight to the receiver (optional)",
            "Only if your receiver decodes Dolby and DTS itself. In "
            "Preferences (Show settings: All) open Audio, then Output "
            "modules, then Windows Multimedia Device output, and set "
            "\"HDMI/SPDIF audio passthrough\" to Enabled. Click Save, quit "
            "VLC completely and open it again. This has not been confirmed "
            "on real hardware with StreamGaffer yet, so treat it as a "
            "try-it option.",
        ),
    ),
    in_streamgaffer=(
        GuideStep(
            "Enter VLC's address",
            "If VLC is on this PC type localhost:8080 (or the port from the "
            "step above). VLC on another computer at home works too: type "
            "that computer's address, for example 192.168.1.70:8080, and "
            "turn on VLC's web interface there. It must be on your home "
            "network.",
        ),
        GuideStep(
            "Enter the same password",
            "Type the password you set under Lua HTTP. StreamGaffer keeps it "
            "encrypted for this Windows account and never shows it again. "
            "Leave the box empty to keep the one already saved.",
        ),
        GuideStep(
            "Watch VLC",
            "Tick VLC under Playback monitoring. Without this StreamGaffer "
            "does not watch it at all. It takes effect after StreamGaffer "
            "restarts.",
        ),
    ),
    good_to_know=(
        "StreamGaffer always switches the screen for VLC: VLC has no "
        "refresh-rate setting of its own to hand over.",
        "VLC does not tell StreamGaffer which audio track is playing. "
        "Switching tracks halfway through a film (for example Dolby to DTS) "
        "is invisible to StreamGaffer, and the sound can stay silent until "
        "the film is restarted. Leave the film on its own default audio "
        "track.",
        "StreamGaffer reads the film's file to report its video and sound, "
        "so a film streamed over the network or played from a disc is "
        "reported with less detail.",
    ),
    document="vlc-setup-guide.md",
    steps_note="Press Save in VLC's Preferences window, then restart VLC.",
    fields=(
        GuideField(
            "address",
            "VLC's address",
            "text",
            "The place StreamGaffer finds VLC's web interface, for example "
            "localhost:8080. VLC on another home computer works too.",
            "vlc_host",
            placeholder="e.g. localhost:8080",
        ),
        GuideField(
            "password",
            "VLC's web-interface password",
            "secret",
            "The password you set under Lua HTTP in VLC. Kept encrypted for "
            "this Windows account. Leave empty to keep the one saved.",
            secret_name="VLC_PASSWORD",
        ),
        GuideField(
            "monitoring",
            "Let StreamGaffer look after VLC playback: screen refresh rate, "
            "receiver and spatial audio",
            "monitoring",
            "Turn this on for StreamGaffer to work. It takes effect after "
            "StreamGaffer restarts.",
        ),
    ),
)


JELLYFIN = PlayerGuide(
    identifier="jellyfin",
    name="Jellyfin",
    kind="server",
    intro=(
        "Jellyfin is a media server, so StreamGaffer talks to the server "
        "itself (it can be on this PC or on another computer at home) and "
        "asks it what is playing on this PC. It needs the server's address "
        "and an API key from the server's dashboard."
    ),
    minimum_version=None,
    in_player=(
        GuideStep(
            "Open the Jellyfin dashboard",
            "On any computer at home open a web browser and go to your "
            "server's address, for example http://192.168.1.50:8096 (or "
            "http://localhost:8096 on the PC that runs Jellyfin). Sign in "
            "as an administrator and open Dashboard.",
        ),
        GuideStep(
            "Make an API key",
            "In the Dashboard, under Advanced, open API Keys and press the "
            "plus button. Name it StreamGaffer. Copy the long key it shows: "
            "you will paste it into StreamGaffer's API key box above. Anyone "
            "with this key can control your server, so do not share it.",
        ),
        GuideStep(
            "Choose how you will watch",
            "If you watch in the Jellyfin desktop app (Jellyfin Media Player "
            "or Jellyfin Desktop) on this PC, there is nothing to set: "
            "StreamGaffer recognises it by this PC's name. If you watch in a "
            "web browser on this PC instead, fill in the browser's name box "
            "above (the next step shows where to find the name).",
        ),
        GuideStep(
            "Find the browser's name (browser only)",
            "Skip this if you use the desktop app. Start a film in the "
            "browser on this PC, then in the Jellyfin dashboard open Devices "
            "and look for the entry that is playing now. Copy its name "
            "exactly as shown, for example Chrome, and put it in the "
            "browser's name box above. If Jellyfin itself runs on this PC, "
            "a browser on this PC is recognised without it.",
        ),
        GuideStep(
            "Dolby and DTS straight to the receiver (optional)",
            "Only if your receiver decodes Dolby and DTS itself, and only in "
            "the desktop app (a web browser cannot do this). In the desktop "
            "app's settings open Audio and turn on the pass-through options "
            "for the formats your receiver supports. Names differ between "
            "versions, and this has not been confirmed with StreamGaffer on "
            "every version, so treat it as a try-it option.",
        ),
    ),
    in_streamgaffer=(),
    good_to_know=(
        "Jellyfin is a shared server: phones, tablets and TVs at home may be "
        "playing from it at the same time. StreamGaffer ignores them on "
        "purpose and only reacts to a film playing on this PC.",
        "StreamGaffer reads the film's file to report its video and sound, "
        "so a film must be one it can read from this PC.",
        "Pause and Stop from StreamGaffer are sent to the server, so the "
        "app stays open either way.",
        "To move around the desktop app from your phone (the arrow pad), "
        "tick \"Allow full control from the mobile app\" in Setup, and in the "
        "Jellyfin desktop app open Settings, then Display, switch to TV mode "
        "and restart the app. Keep the app in front: the keys go to the "
        "window that is on top.",
    ),
    document="jellyfin-setup-guide.md",
    fields=(
        GuideField(
            "address",
            "Jellyfin server address",
            "text",
            "Where the server is. On this PC type localhost:8096; on "
            "another computer type its address on your home network, for "
            "example 192.168.1.50:8096.",
            "jellyfin_host",
            placeholder="e.g. localhost:8096 or 192.168.1.50:8096",
        ),
        GuideField(
            "api_key",
            "Jellyfin API key",
            "secret",
            "Where to get it: in the Jellyfin dashboard open Advanced, then "
            "API Keys, press the plus button, name it StreamGaffer and copy "
            "the key. Kept encrypted for this Windows account and never "
            "shown again. Leave empty to keep the one already saved.",
            secret_name="JELLYFIN_API_KEY",
            noun="API key",
        ),
        GuideField(
            "browser_name",
            "Only if you watch in a web browser on this PC: the browser's "
            "name as Jellyfin shows it",
            "text",
            "Leave empty if you use the Jellyfin desktop app, which "
            "StreamGaffer recognises on its own. Steps 3 and 4 in the list below say "
            "where to find the name.",
            "jellyfin_device_name",
            placeholder="e.g. Chrome",
            optional=True,
        ),
        GuideField(
            "monitoring",
            "Let StreamGaffer look after Jellyfin playback: screen refresh "
            "rate, receiver and spatial audio",
            "monitoring",
            "Turn this on for StreamGaffer to work. It takes effect after "
            "StreamGaffer restarts.",
        ),
        GuideField(
            "passthrough",
            "My receiver decodes Dolby and DTS itself (pass-through)",
            "checkbox",
            "Tick only if you turned on pass-through in the Jellyfin "
            "desktop app. StreamGaffer then leaves Windows' spatial-audio "
            "setting alone.",
            "jellyfin_audio_passthrough",
            advanced=True,
        ),
    ),
)


EMBY = PlayerGuide(
    identifier="emby",
    name="Emby",
    kind="server",
    intro=(
        "Emby is a media server, so StreamGaffer talks to the server itself "
        "(it can be on this PC or on another computer at home) and asks it "
        "what is playing on this PC. It needs the server's address and an "
        "API key from the server's dashboard."
    ),
    minimum_version=None,
    in_player=(
        GuideStep(
            "Open the Emby dashboard",
            "On any computer at home open a web browser and go to your "
            "server's address, for example http://192.168.1.50:8096 (or "
            "http://localhost:8096 on the PC that runs Emby). Sign in as an "
            "administrator and open the dashboard.",
        ),
        GuideStep(
            "Make an API key",
            "In the dashboard, under Advanced, open API Keys and choose New "
            "API Key. Name it StreamGaffer. Copy the long key it shows: you "
            "will paste it into StreamGaffer's API key box above. Anyone "
            "with this key can control your server, so do not share it.",
        ),
        GuideStep(
            "Choose how you will watch",
            "If you watch in the Emby desktop app (Emby for Windows, from "
            "the Microsoft Store) on this PC, there is nothing to set: "
            "StreamGaffer recognises it by this PC's name. If you watch in "
            "a web browser on this PC instead, fill in the player's name "
            "box above (the next step shows where to find the name). The "
            "same applies if Emby runs in Docker on this PC: a player on "
            "this PC then reaches it through Docker and does not look "
            "local, so it is recognised by its name instead.",
        ),
        GuideStep(
            "Find the player's name (browser or Docker only)",
            "Skip this if you use the desktop app and Emby is not in "
            "Docker. Start a film in the browser on this PC, then in the "
            "Emby dashboard open Devices and look for the entry that is "
            "playing now. Copy its name exactly as shown, for example "
            "Chrome, and put it in the player's name box above.",
        ),
        GuideStep(
            "Sound to the receiver (optional)",
            "Only if you want the receiver to show each film's real format. "
            "In Emby for Windows open Settings, then Video Player, and turn "
            "on exclusive audio and the pass-through options for the "
            "formats your receiver supports. While a film plays, other "
            "Windows sounds will not come out of that output. Setting names "
            "differ between versions of the app.",
        ),
        GuideStep(
            "Refresh rate in the Emby app",
            "In Emby for Windows open Settings, then Display Control, for "
            "the screen you use. If StreamGaffer switches the refresh rate "
            "(the default, see the Advanced box above), turn Emby's own "
            "automatic refresh switching off. If you chose Emby, turn it "
            "on. Never leave both on: they would compete, and with both "
            "off there is no switch at all.",
        ),
    ),
    in_streamgaffer=(
        GuideStep(
            "If you use pass-through, set Windows spatial audio to Guided",
            "In Setup, under Windows spatial-audio switching, choose "
            "Guided. With pass-through the receiver decodes the film "
            "itself, so Windows' Dolby or DTS setting is not involved, and "
            "StreamGaffer cannot see whether the Emby app is passing the "
            "sound through.",
        ),
    ),
    good_to_know=(
        "Emby is a shared server: phones, tablets and TVs at home may be "
        "playing from it at the same time. StreamGaffer ignores them on "
        "purpose and only reacts to a film playing on this PC.",
        "Emby's web player and unknown players always keep StreamGaffer's "
        "own refresh switching; the Advanced choice is for the desktop app.",
        "StreamGaffer notes the audio track that is playing when the film "
        "starts. A track changed later in the film is not followed.",
        "Emby and Jellyfin both use port 8096 by default; a check tells you "
        "if the two addresses are swapped.",
    ),
    document="emby-setup-guide.md",
    fields=(
        GuideField(
            "address",
            "Emby server address",
            "text",
            "Where the server is. On this PC type localhost:8096; on "
            "another computer type its address on your home network, for "
            "example 192.168.1.50:8096.",
            "emby_host",
            placeholder="e.g. localhost:8096 or 192.168.1.50:8096",
        ),
        GuideField(
            "api_key",
            "Emby API key",
            "secret",
            "Where to get it: in the Emby dashboard open Advanced, then "
            "API Keys, choose New API Key, name it StreamGaffer and copy the "
            "key. Kept encrypted for this Windows account and never shown "
            "again. Leave empty to keep the one already saved.",
            secret_name="EMBY_API_KEY",
            noun="API key",
        ),
        GuideField(
            "browser_name",
            "Only if you watch in a web browser, or Emby runs in Docker on "
            "this PC: the player's name as Emby shows it",
            "text",
            "Leave empty if you use the Emby desktop app and Emby is not in "
            "Docker; StreamGaffer recognises that on its own. Steps 3 and 4 "
            "in the list below say where to find the name.",
            "emby_device_name",
            placeholder="e.g. Chrome",
            optional=True,
        ),
        GuideField(
            "monitoring",
            "Let StreamGaffer look after Emby playback: screen refresh "
            "rate, receiver and spatial audio",
            "monitoring",
            "Turn this on for StreamGaffer to work. It takes effect after "
            "StreamGaffer restarts.",
        ),
        GuideField(
            "display_control",
            "Emby desktop app: who switches the screen's refresh rate",
            "choice",
            "Leave on StreamGaffer unless you want Emby's own switching. "
            "Whichever you choose, set Emby's automatic refresh switching "
            "to match (step 6 below). This does not control HDR.",
            "emby_display_control",
            advanced=True,
            choices=(
                ("streamgaffer", "StreamGaffer (recommended)"),
                ("emby", "Emby does it itself"),
            ),
        ),
    ),
)


PLEX = PlayerGuide(
    identifier="plex",
    name="Plex",
    kind="server",
    intro=(
        "Plex is a media server, so StreamGaffer talks to the server itself "
        "(it can be on this PC or on another computer at home) and asks it "
        "what is playing on this PC. It needs the server's address and your "
        "Plex token. Plex has had less testing with StreamGaffer than "
        "Jellyfin and Emby, so tell me if a check or a switch behaves "
        "oddly."
    ),
    minimum_version=None,
    in_player=(
        GuideStep(
            "Find your server's address",
            "It is the PC or device that runs Plex Media Server. The "
            "address looks like 192.168.1.50:32400 (or localhost:32400 on "
            "the PC that runs Plex). It must be on your home network: "
            "StreamGaffer refuses internet addresses so your token is never "
            "sent out.",
        ),
        GuideStep(
            "Find your Plex token",
            "Open Plex in a web browser and sign in. Open any film or "
            "episode, press the three dots, choose Get Info, then View XML. "
            "A new tab opens: in its address bar find X-Plex-Token= and "
            "copy the letters and numbers after it, up to the next & sign. "
            "Paste them into StreamGaffer's Plex token box above. Treat the "
            "token like a password: anyone with it can use your Plex "
            "account.",
        ),
        GuideStep(
            "Choose how you will watch",
            "If you watch in the Plex desktop app (Plex for Windows or Plex "
            "HTPC) on this PC, there is nothing to set: StreamGaffer "
            "recognises it by this PC's name. If you watch in a web "
            "browser on this PC instead, fill in the browser's name box "
            "above (the next step shows where to find the name).",
        ),
        GuideStep(
            "Find the browser's name (browser only)",
            "Skip this if you use the desktop app. Start a film in the "
            "browser on this PC, then in Plex open Settings, then Status, "
            "then Dashboard, and look at the entry that is playing now. "
            "Copy the name shown for the player exactly, for example "
            "Chrome, and put it in the browser's name box above. Menu "
            "names differ between Plex versions.",
        ),
        GuideStep(
            "Sound to the receiver (optional)",
            "Only if your receiver decodes Dolby and DTS itself, and only "
            "in the desktop app (a web browser cannot do this). In the "
            "app's settings open Audio and turn on the pass-through "
            "options for the formats your receiver supports. Names differ "
            "between versions and this has not been confirmed with "
            "StreamGaffer, so treat it as a try-it option.",
        ),
    ),
    in_streamgaffer=(
        GuideStep(
            "If you use pass-through, set Windows spatial audio to Guided",
            "In Setup, under Windows spatial-audio switching, choose "
            "Guided. With pass-through the receiver decodes the film "
            "itself, so Windows' Dolby or DTS setting is not involved, and "
            "StreamGaffer cannot see whether Plex is passing the sound "
            "through.",
        ),
    ),
    good_to_know=(
        "Plex is a shared server: phones, tablets and TVs at home may be "
        "playing from it at the same time. StreamGaffer ignores them on "
        "purpose and only reacts to a film playing on this PC.",
        "StreamGaffer has no display setting to hand over to Plex: it "
        "always switches the screen itself.",
        "Choose the audio track before you press play. If you change the "
        "track inside the Plex desktop app, Plex does not tell StreamGaffer, "
        "so the receiver does not follow the change.",
        "After you tick Plex under Playback monitoring, restart "
        "StreamGaffer. Until it restarts nothing is watching Plex.",
        "Plex has had less testing with StreamGaffer than Jellyfin and "
        "Emby. Treat any Plex-specific behaviour as unconfirmed until it "
        "has been tried on your own setup.",
    ),
    document="plex-setup-guide.md",
    fields=(
        GuideField(
            "address",
            "Plex server address",
            "text",
            "Where the server is. On this PC type localhost:32400; on "
            "another computer type its address on your home network, for "
            "example 192.168.1.50:32400.",
            "plex_host",
            placeholder="e.g. localhost:32400 or 192.168.1.50:32400",
        ),
        GuideField(
            "plex_token",
            "Plex token",
            "secret",
            "Where to get it: open Plex in a web browser and sign in, open "
            "any film, press the three dots, choose Get Info, then View "
            "XML. In the new tab's address bar copy what comes after "
            "X-Plex-Token= up to the next & sign. Kept encrypted for this "
            "Windows account and never shown again. Leave empty to keep the "
            "one already saved.",
            secret_name="PLEX_TOKEN",
            noun="token",
        ),
        GuideField(
            "browser_name",
            "Only if you watch in a web browser on this PC: the browser's "
            "name as Plex shows it",
            "text",
            "Leave empty if you use the Plex desktop app, which "
            "StreamGaffer recognises on its own. Steps 3 and 4 in the list "
            "below say where to find the name.",
            "plex_device_name",
            placeholder="e.g. Chrome",
            optional=True,
        ),
        GuideField(
            "monitoring",
            "Let StreamGaffer look after Plex playback: screen refresh "
            "rate, receiver and spatial audio",
            "monitoring",
            "Turn this on for StreamGaffer to work. It takes effect after "
            "StreamGaffer restarts.",
        ),
    ),
)


KODI = PlayerGuide(
    identifier="kodi",
    name="Kodi",
    kind="server",
    shared_server=False,
    intro=(
        "Kodi is controlled through its web interface, so StreamGaffer "
        "needs to know where it is (on this PC, or on another device at "
        "home) and, if you set one, the username and password. Unlike "
        "Jellyfin, Emby and Plex, Kodi is a single-user player, not a "
        "shared server."
    ),
    minimum_version=None,
    in_player=(
        GuideStep(
            "Turn on remote control over HTTP",
            "In Kodi open Settings (the cog), then Services, then Control. "
            "Tick \"Allow remote control via HTTP\". If you cannot see the "
            "option, raise the settings level (the cog at the bottom left "
            "of the settings screen) from Standard to Advanced or Expert.",
        ),
        GuideStep(
            "Choose a username and password",
            "On the same screen you can turn on authentication. If you do, "
            "set a username and a password that is not blank, and put the "
            "same two in StreamGaffer above. If authentication is off, "
            "leave both empty in StreamGaffer.",
        ),
        GuideStep(
            "Check the port",
            "Kodi uses port 8080 for this unless you change it on the same "
            "screen. VLC's web interface uses 8080 by default too, so if "
            "both are on the same PC give one of them another number, for "
            "example 8081, and put that number in the address above.",
        ),
        GuideStep(
            "Leave Kodi's own refresh-rate switching off",
            "In Kodi open Settings, then Player, then Videos, and set "
            "\"Adjust display refresh rate\" to Off, so StreamGaffer does "
            "the switching. If you turn it on, Kodi does the switching "
            "and StreamGaffer steps aside, so the two never compete.",
        ),
        GuideStep(
            "Dolby and DTS straight to the receiver (optional)",
            "Only if your receiver decodes Dolby and DTS itself. In Kodi "
            "open Settings, then System, then Audio, turn on \"Allow "
            "passthrough\" and the formats your receiver supports. "
            "StreamGaffer reads this from Kodi by itself, so there is "
            "nothing to tick in StreamGaffer for it.",
        ),
    ),
    in_streamgaffer=(),
    good_to_know=(
        "StreamGaffer reads Kodi's own pass-through setting while a film "
        "plays, so you never have to tell it.",
        "If Kodi is on another device, StreamGaffer cannot start it for "
        "you; its Launch button only works for a Kodi on this PC.",
        "Kodi's web interface has no encryption, so keep it on your home "
        "network. StreamGaffer refuses internet addresses.",
    ),
    document="kodi-setup-guide.md",
    fields=(
        GuideField(
            "address",
            "Kodi address",
            "text",
            "Where Kodi is. On this PC type localhost:8080; on another "
            "device type its address on your home network, for example "
            "192.168.1.60:8080.",
            "kodi_host",
            placeholder="e.g. localhost:8080 or 192.168.1.60:8080",
        ),
        GuideField(
            "username",
            "Kodi username (only if Kodi asks for one)",
            "text",
            "Leave empty if Kodi's authentication is off.",
            "kodi_username",
            placeholder="kodi",
            optional=True,
        ),
        GuideField(
            "password",
            "Kodi password (only if Kodi asks for one)",
            "secret",
            "Kept encrypted for this Windows account and never shown "
            "again. Leave empty to keep the one already saved, or if "
            "Kodi's authentication is off.",
            secret_name="KODI_PASSWORD",
            noun="password",
            optional=True,
        ),
        GuideField(
            "monitoring",
            "Let StreamGaffer look after Kodi playback: screen refresh "
            "rate, receiver and spatial audio",
            "monitoring",
            "Turn this on for StreamGaffer to work. It takes effect after "
            "StreamGaffer restarts.",
        ),
    ),
)


MPV = PlayerGuide(
    identifier="mpv",
    name="mpv",
    intro=(
        "mpv does not accept remote control unless "
        "it is started with a pipe turned on, so these steps add one line to "
        "mpv's settings file and tell StreamGaffer its name. StreamGaffer "
        "only reads what mpv is playing: it never changes mpv's picture or "
        "sound."
    ),
    minimum_version=None,
    in_player=(
        GuideStep(
            "Open mpv's settings folder",
            "Press the Windows key and R together, type %APPDATA%\\mpv and "
            "press Enter. If Windows says the folder is missing, create a "
            "folder called mpv inside your Roaming AppData folder (the one "
            "above it is called Roaming).",
        ),
        GuideStep(
            "Add the pipe line",
            "In that folder open the file mpv.conf in Notepad (create it if "
            "it is not there, and make sure Windows has not called it "
            "mpv.conf.txt). On a line of its own, type: "
            "input-ipc-server=\\\\.\\pipe\\mpv  and save the file.",
        ),
        GuideStep(
            "Use the same pipe name",
            "The name after the last backslash must be the same as in the "
            "pipe name box above. If you used the line exactly as written "
            "here, the box already holds the right name.",
        ),
        GuideStep(
            "Close mpv completely and open it again",
            "mpv reads mpv.conf only when it starts, so nothing works until "
            "you do this.",
        ),
    ),
    in_streamgaffer=(
        GuideStep(
            "If Stremio should open its films in mpv",
            "Set Stremio's external player to mpv, press \"Choose Stremio's "
            "player in Windows\", then choose More apps, Look for another "
            "app on this PC, and browse to mpv.exe. Choose Always if "
            "Windows offers it. If it offers only Just once, choose that: "
            "the check at the end of this page shows whether it took.",
        ),
    ),
    good_to_know=(
        "mpv, as normally started, decodes the sound itself and sends "
        "ordinary sound through Windows. The receiver may then say Dolby "
        "Surround for both a 6-channel Dolby Digital track and a Dolby Atmos "
        "one. That label means the receiver is processing ordinary sound; it "
        "does not mean the track was changed.",
        "StreamGaffer does not turn on mpv's pass-through, and does not "
        "treat mpv as owning the screen's refresh rate: it switches the "
        "screen itself.",
        "If you change the audio track during a film, StreamGaffer notices "
        "and re-reads it.",
    ),
    document="mpv-setup-guide.md",
    steps_note="mpv has no settings window: its settings are lines in mpv.conf.",
    fields=(
        GuideField(
            "pipe",
            "mpv pipe name",
            "text",
            "Leave as it is unless mpv already uses a different pipe. It "
            "must match the input-ipc-server line in mpv.conf.",
            "mpv_ipc",
            placeholder="\\\\.\\pipe\\mpv",
            optional=True,
        ),
        GuideField(
            "monitoring",
            "Let StreamGaffer look after mpv playback: screen refresh "
            "rate, receiver and spatial audio",
            "monitoring",
            "Turn this on for StreamGaffer to work. It takes effect after "
            "StreamGaffer restarts.",
        ),
    ),
)


POTPLAYER = PlayerGuide(
    identifier="potplayer",
    name="PotPlayer",
    intro=(
        "PotPlayer has no setting to turn on: "
        "StreamGaffer asks the PotPlayer window what it is playing. This is "
        "experimental and fussy by design, so these steps are about keeping "
        "PotPlayer in the one state StreamGaffer can read. StreamGaffer "
        "never sends PotPlayer a play, pause or stop."
    ),
    minimum_version=None,
    in_player=(
        GuideStep(
            "Check the version",
            "Right-click PotPlayer's window and open About (or press F1). It "
            "must be version 26.08.19 (release 260819, runtime "
            "1.7.23122.0). StreamGaffer ignores any other version on "
            "purpose, and updating PotPlayer can turn this off.",
        ),
        GuideStep(
            "Keep exactly one PotPlayer window open",
            "StreamGaffer refuses to guess between two. Close any extra "
            "PotPlayer windows before you play.",
        ),
        GuideStep(
            "Do not run PotPlayer as administrator",
            "Start it normally, in the same Windows account as StreamGaffer. "
            "If one runs as administrator and the other does not, Windows "
            "stops them talking.",
        ),
    ),
    in_streamgaffer=(),
    good_to_know=(
        "PotPlayer does not tell StreamGaffer which audio track is "
        "selected, so it reports the film's default track. Switching tracks "
        "halfway through is invisible to StreamGaffer.",
        "The pass-through box below has only been tried with PotPlayer "
        "decoding the sound itself. Leave it off unless you have set up "
        "pass-through in PotPlayer.",
        "A film path StreamGaffer cannot read as a file on this PC is "
        "ignored.",
    ),
    document="potplayer-setup-guide.md",
    fields=(
        GuideField(
            "monitoring",
            "Let StreamGaffer look after PotPlayer playback: screen refresh "
            "rate, receiver and spatial audio",
            "monitoring",
            "Turn this on for StreamGaffer to work. It takes effect after "
            "StreamGaffer restarts.",
        ),
        GuideField(
            "display",
            "PotPlayer already matches the screen to each film itself",
            "checkbox",
            "Leave off unless you set up PotPlayer or madVR to do this. "
            "When off, StreamGaffer does it for you.",
            "potplayer_display_refresh_managed",
            advanced=True,
        ),
        GuideField(
            "passthrough",
            "My receiver decodes Dolby and DTS itself (pass-through)",
            "checkbox",
            "Tick only if you turned on pass-through in PotPlayer. "
            "StreamGaffer then leaves Windows' spatial-audio setting alone.",
            "potplayer_audio_passthrough",
            advanced=True,
        ),
    ),
)


STREMIO = PlayerGuide(
    identifier="stremio",
    name="Stremio",
    intro=(
        "Stremio itself shows StreamGaffer nothing. Instead Stremio hands "
        "each film to an outside player (mpv, MPC-HC, MPC-BE or VLC), and "
        "StreamGaffer watches that player. So this page is about three "
        "things: which player Stremio uses, making that player the one "
        "Windows opens, and letting StreamGaffer watch it. Stremio's own "
        "add-ons (such as AIOStreams) are yours; StreamGaffer does not "
        "change them."
    ),
    minimum_version=None,
    steps_note=(
        "These are done in Stremio and in Windows. Setting names can differ "
        "slightly between Stremio versions."
    ),
    in_player=(
        GuideStep(
            "Turn on Stremio's External Player",
            "In Stremio open Settings, then Player, and turn on External "
            "Player (the wording can differ a little between versions). "
            "Without it Stremio plays films in its own window and "
            "StreamGaffer cannot see them.",
        ),
        GuideStep(
            "Make the same player Windows' default for .m3u files",
            "Stremio hands films over as an .m3u file, and Windows decides "
            "which program opens it. In StreamGaffer's Setup press "
            "\"Choose Stremio's player in Windows\", then choose More apps, "
            "Look for another app on this PC, and browse to the player's "
            "program. Choose Always if Windows offers it. StreamGaffer "
            "never changes this itself, and the check below shows whether "
            "it took.",
        ),
        GuideStep(
            "mpv only: allow the detection helper",
            "If you chose mpv, press \"Turn on Stremio/mpv detection\" in "
            "Setup. Windows asks once for permission: choose Yes. For MPC-HC "
            "and MPC-BE use their own setup pages to turn on their web "
            "interface. For VLC use its setup page to turn on VLC's web "
            "interface and set its password.",
        ),
        GuideStep(
            "Start Stremio and play a film",
            "Then press Check again. A film must be playing for the fullest "
            "check.",
        ),
    ),
    in_streamgaffer=(),
    good_to_know=(
        "Only mpv, MPC-HC, MPC-BE and VLC work with Stremio this way. The "
        "other players on this PC can still be watched when you open "
        "films in them yourself.",
        "Closing Stremio from StreamGaffer closes it hard and can lose "
        "'continue watching' progress, so StreamGaffer asks first.",
        "After a Stremio update the first film may need the player set up "
        "again; the checks below show what changed.",
    ),
    document="stremio-setup-guide.md",
    fields=(
        GuideField(
            "external_player",
            "The player Stremio opens its films in",
            "choice",
            "Pick the one you set in Stremio's External Player setting. "
            "StreamGaffer watches this player.",
            "stremio_external_player",
            choices=(
                ("mpv", "mpv"),
                ("mpc-hc", "MPC-HC"),
                ("mpc-be", "MPC-BE"),
                ("vlc", "VLC"),
            ),
        ),
        GuideField(
            "monitoring",
            "Let StreamGaffer look after Stremio playback (through the "
            "player above): screen refresh rate, receiver and spatial audio",
            "monitoring",
            "Turn this on for StreamGaffer to work. It ticks the player "
            "chosen above under Playback monitoring and takes effect after "
            "StreamGaffer restarts.",
            monitoring_of="external_player",
        ),
    ),
)


NUVIO = PlayerGuide(
    identifier="nuvio",
    name="Nuvio",
    intro=(
        "Nuvio Desktop gets its streams from your own AIOStreams. For "
        "StreamGaffer to see what Nuvio is playing, Nuvio is pointed at a "
        "small local address that StreamGaffer provides. It passes "
        "everything through to your AIOStreams unchanged and takes note of "
        "what Nuvio picks. So this page links your AIOStreams, gives you "
        "that address, and checks the pieces."
    ),
    minimum_version=None,
    steps_note=(
        "These are done in StreamGaffer's Services page and in Nuvio. Menu "
        "names can differ between Nuvio versions."
    ),
    in_player=(
        GuideStep(
            "Link your AIOStreams setup",
            "StreamGaffer needs your local AIOStreams running (it comes "
            "from Setup). In StreamGaffer open the AIOStreams service page "
            "and press Link existing configuration. StreamGaffer wraps your "
            "configuration without replacing or resetting it.",
        ),
        GuideStep(
            "Tick Nuvio monitoring above",
            "The first part of this page has the tick. It only works once "
            "Nuvio's version has been checked (see the checks at the end).",
        ),
        GuideStep(
            "Put StreamGaffer's address into Nuvio",
            "Press Copy next to the address above. In Nuvio open Addons and "
            "add that address, then remove the direct AIOStreams entry so "
            "Nuvio uses StreamGaffer's. If AIOStreams later reports a "
            "change to its configuration, add the same address again.",
        ),
        GuideStep(
            "Close Nuvio completely and open it from StreamGaffer",
            "Quit Nuvio fully, then start it with StreamGaffer's Launch "
            "Nuvio (the tray menu or the dashboard). Started that way, "
            "StreamGaffer can see its playback.",
        ),
        GuideStep(
            "After a Nuvio update",
            "StreamGaffer only trusts Nuvio versions it has checked. After "
            "an update, detection can switch itself off until the new "
            "version is added; the version check below says so.",
        ),
    ),
    in_streamgaffer=(),
    good_to_know=(
        "StreamGaffer never reads Nuvio's account, add-ons or private "
        "settings. It sees only what the local address passes through.",
        "The address is local to this PC and cannot be reached from other "
        "devices.",
        "Going straight from one episode to the next is treated as one "
        "viewing session, not a stop.",
    ),
    document="nuvio-setup-guide.md",
    fields=(
        GuideField(
            "manifest",
            "StreamGaffer's address for Nuvio",
            "copy",
            "Add this in Nuvio's Addons instead of the direct AIOStreams "
            "entry. It appears once your AIOStreams is linked and Nuvio's "
            "version is checked.",
            extra_key="manifest_url",
        ),
        GuideField(
            "monitoring",
            "Let StreamGaffer look after Nuvio playback: screen refresh "
            "rate, receiver and spatial audio",
            "monitoring",
            "Turn this on for StreamGaffer to work. It takes effect after "
            "StreamGaffer restarts.",
        ),
        GuideField(
            "keepalive",
            "Try flicker-free Nuvio episode changes",
            "checkbox",
            "Off by default. StreamGaffer keeps a silent sound connection "
            "open while Nuvio plays. If it is not ready, the reliable "
            "screen refresh is used instead. Takes effect after "
            "StreamGaffer restarts.",
            "nuvio_audio_keepalive_enabled",
            advanced=True,
        ),
    ),
)


GUIDES = {
    guide.identifier: guide
    for guide in (
        MPC_BE, MPC_HC, VLC, JELLYFIN, EMBY, PLEX, KODI, MPV, POTPLAYER,
        STREMIO, NUVIO,
    )
}


def guide_for(identifier):

    return GUIDES.get(str(identifier or "").strip().casefold())
