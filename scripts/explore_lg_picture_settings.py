"""Throwaway, read-only probe: what picture settings does this LG TV report?

NOT part of the shipped app. It is never imported by anything under app/ or
config/, and Nuitka's build only bundles --include-package=app and
--include-package=config (see scripts/build-nuitka-standalone.ps1), so this
file cannot end up in a release build no matter what.

This script exists to answer one question honestly instead of guessing: does
this LG webOS TV's settings API report anything about motion smoothing
(TruMotion / judder reduction / motion clarity), if StreamGaffer asks for it?
Today StreamGaffer only ever asks for "pictureMode" - see
app/televisions/lg_webos.py. This script asks the same TV, through the same
paired connection, for more.

Read-only guarantee: this script only ever calls LGWebOSTelevision's own
_connect() / _register() / _request() methods, unmodified, and _request()
itself hard-refuses any endpoint that is not already in the production
READ_ENDPOINTS allowlist (app/televisions/lg_webos.py). The only endpoint
used here is "ssap://settings/getSystemSettings", which is LG's *read*
settings call - webOS uses a separate setSystemSettings endpoint for writes,
which this script never references and could not reach even if it tried,
since _request() would refuse it. No new connection code, no new endpoints,
nothing added to the TV-facing surface.

Privacy: the paired client key is read from StreamGaffer's own encrypted
secure settings, used only to open the connection, and is never printed,
logged, or written anywhere by this script.

How to run it (from a StreamGaffer checkout, with StreamGaffer's own venv):

    C:\\Projects\\Orion\\.venv\\Scripts\\python.exe scripts/explore_lg_picture_settings.py

It prints what it's doing as it goes, and also writes a plain-text copy of
the same output to lg_picture_settings_probe.log next to this script (also
outside app/ and config/, also never shipped) so it's easy to copy and send
back. Nothing private is written to that file either.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.televisions.manager import TelevisionManager  # noqa: E402
from app.televisions.base import (  # noqa: E402
    TelevisionConfigurationError,
    TelevisionPairingError,
    TelevisionUnavailableError,
)
from app.televisions.lg_webos import LGWebOSTelevision  # noqa: E402


# Candidate key names that might relate to TruMotion / motion smoothing /
# judder reduction / motion clarity on an LG webOS "picture" settings read.
# These are educated guesses based on general knowledge of how LG webOS
# names picture settings, NOT confirmed documentation - that is exactly
# what this script exists to check. Expect some, most, or all of these to
# come back missing; that is a useful (and likely) result, not a bug.
CANDIDATE_MOTION_KEYS = [
    "pictureMode",  # known-good baseline, confirms the call still works
    "truMotionMode",
    "trumotionMode",
    "motionPro",
    "motionProMode",
    "motionEyeCare",
    "realCinema",
    "judderReduction",
    "judderCtrl",
    "ossJudderCtrl",
    "motionClarity",
    "smoothGradation",
    "dynamicColor",
    "superResolution",
    "tvSettingMotion",
    # Round 2 (2026-09-28): every key that actually worked above
    # (realCinema, motionEyeCare, smoothGradation, dynamicColor,
    # superResolution) is a bare, no-suffix camelCase word - none of them
    # end in "Mode"/"Ctrl". Every earlier motion-related guess had one of
    # those suffixes tacked on and came back empty. These follow the
    # naming style that's actually confirmed to work on this TV.
    "truMotion",
    "motionSmoothing",
    "motionEnhancer",
    "cinemaMotion",
    "naturalMotion",
    "motionSpeed",
    "clearMotion",
    "motionJudder",
    # Round 3 (2026-09-28): these key names are now confirmed real by a
    # third-party source (LGTVCompanion's command-line docs -
    # github.com/JPersson77/LGTVCompanion), not guessed - truMotionMode,
    # truMotionJudder, truMotionBlur, motionPro and motionProOLED are all
    # genuine, settable LG webOS keys. motionProOLED (OLED-specific) is
    # the one of these never tried yet; the others were already guessed
    # and came back empty when read, consistent with LG's own developer
    # forum saying getSystemSettings officially only reads back
    # contrast/backlight/brightness/color - motion settings may simply be
    # write-only via this API, not a naming miss.
    "truMotionJudder",
    "truMotionBlur",
    "motionProOLED",
]


def log_lines(lines, log_file):
    for line in lines:
        print(line)
    log_file.write("\n".join(lines) + "\n")
    log_file.flush()


def probe():
    log_path = Path(__file__).resolve().parent / "lg_picture_settings_probe.log"

    with log_path.open("w", encoding="utf-8") as log_file:

        log_lines(
            [
                "=" * 60,
                "LG PICTURE SETTINGS PROBE (read-only, throwaway)",
                "=" * 60,
                "",
            ],
            log_file,
        )

        manager = TelevisionManager()

        try:
            adapter = manager.configured()
        except TelevisionConfigurationError as error:
            log_lines([f"Could not read the configured television: {error}"], log_file)
            return

        if adapter is None:
            log_lines(
                [
                    "No television is configured in Setup. Configure and pair "
                    "the LG television first, then run this again."
                ],
                log_file,
            )
            return

        if not isinstance(adapter, LGWebOSTelevision):
            log_lines(
                [
                    f"The configured television is a {type(adapter).__name__}, "
                    "not an LG webOS television. This probe only understands "
                    "LG webOS's settings API."
                ],
                log_file,
            )
            return

        client_key = manager.secure_settings.get(adapter.SECURE_SETTINGS_KEY)

        if not client_key:
            log_lines(
                [
                    "The LG television is not paired yet. Pair it from Setup "
                    "first, then run this again."
                ],
                log_file,
            )
            return

        log_lines(
            [
                f"Connecting to the configured LG television at {adapter.host} ...",
                "(Using the same read-only connection and pairing key "
                "StreamGaffer already has - not re-pairing, not printing "
                "the key.)",
                "",
            ],
            log_file,
        )

        connection = None
        try:
            connection = adapter._connect(adapter.timeout)
            adapter._register(connection, client_key=client_key)

            log_lines(["Connected and registered. Running probes...", ""], log_file)

            # Probe 2 (an earlier version of this script) asked for all 15
            # candidate keys in one request and got back a totally empty
            # {} - including for "pictureMode", which works fine alone.
            # That means the TV's getSystemSettings call is all-or-nothing:
            # one unrecognized key in a request appears to blank the whole
            # response, rather than returning just the keys it knows. So
            # each candidate is now asked for on its own, one request per
            # key, to stop a bad guess from hiding a good one.
            requests = [
                (
                    "Baseline (what StreamGaffer normally asks for today)",
                    {"category": "picture", "keys": ["pictureMode"]},
                ),
            ]
            individual_key_labels = []
            for key in CANDIDATE_MOTION_KEYS:
                if key == "pictureMode":
                    continue
                label = f"Candidate key on its own: {key}"
                individual_key_labels.append(label)
                requests.append(
                    (label, {"category": "picture", "keys": [key]})
                )
            requests.append(
                (
                    "Whole 'picture' category, no key filter at all",
                    {"category": "picture"},
                )
            )

            found_anything = {}

            for request_id, (label, payload) in enumerate(requests, start=1):
                log_lines([f"--- Probe {request_id}: {label} ---", f"Sent: {json.dumps(payload)}"], log_file)
                try:
                    response = adapter._request(
                        connection,
                        f"probe_{request_id}",
                        adapter.READ_ENDPOINTS["picture"],
                        payload,
                    )
                    log_lines(
                        [
                            "Received:",
                            json.dumps(response, indent=2, sort_keys=True),
                            "",
                        ],
                        log_file,
                    )
                    if label in individual_key_labels and response.get("settings"):
                        found_anything[label] = response["settings"]
                except TelevisionUnavailableError as error:
                    log_lines([f"Error: {error}", ""], log_file)

            log_lines(["--- Summary ---"], log_file)
            if found_anything:
                log_lines(
                    ["These candidate keys returned an actual value:"], log_file
                )
                for label, settings in found_anything.items():
                    log_lines([f"  {label}: {json.dumps(settings)}"], log_file)
            else:
                log_lines(
                    [
                        "None of the individual candidate keys returned a "
                        "value - every one of them came back empty on its "
                        "own, same as the baseline confirms 'pictureMode' "
                        "does work when it's the key being asked for."
                    ],
                    log_file,
                )
            log_lines([""], log_file)

        except (TelevisionUnavailableError, TelevisionPairingError) as error:
            log_lines([f"Could not complete the probe: {error}"], log_file)
        finally:
            if connection is not None:
                try:
                    connection.close()
                except Exception:
                    pass

        log_lines(
            [
                "=" * 60,
                "Done. Copy this output (or send lg_picture_settings_probe.log) back.",
                "Nothing on the television was changed - every request above",
                "used LG's own read-only settings call.",
                "=" * 60,
            ],
            log_file,
        )


if __name__ == "__main__":
    probe()
