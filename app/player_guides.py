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

    @property
    def also(self):
        """The StreamGaffer steps that are advice only: there is nothing to
        type or tick for them on the guide page itself."""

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
        "MPC-BE is found on this PC. These steps make StreamGaffer see what "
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
        "reopens MPC-BE's sound after the screen changes mode.",
        "If Stremio starts MPC-BE, the phone app cannot list its audio "
        "tracks. Starting MPC-BE with StreamGaffer's Launch button makes "
        "the list work.",
    ),
    document="mpc-be-setup-guide.md",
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
        "MPC-HC is found on this PC. These steps make StreamGaffer see what "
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
        "VLC is found on this PC. These steps make StreamGaffer see what it "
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
            "Preferences open Audio and tick \"Use S/PDIF when available\", "
            "then restart VLC. This has not been confirmed on real hardware "
            "with StreamGaffer yet, so treat it as a try-it option.",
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
    fields=(
        GuideField(
            "address",
            "VLC's address",
            "text",
            "The place StreamGaffer finds VLC's web interface, for example "
            "localhost:8080. VLC on another home computer works too.",
            "vlc_host",
            placeholder="localhost:8080",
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


GUIDES = {guide.identifier: guide for guide in (MPC_BE, MPC_HC, VLC)}


def guide_for(identifier):

    return GUIDES.get(str(identifier or "").strip().casefold())
