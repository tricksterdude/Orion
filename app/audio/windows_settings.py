import os


class WindowsSoundSettings:

    URI = "ms-settings:sound"

    def __init__(
        self,
        launcher=None,
        platform_name=None,
    ):

        self.platform_name = platform_name or os.name
        self.launcher = (
            launcher
            if launcher is not None
            else getattr(os, "startfile", None)
        )

    @staticmethod
    def _message(output_name, recommendation):
        # Written for any setup. With a TV in the middle the receiver is not
        # a Windows output at all; the only output is the one StreamGaffer
        # is already using, so name that one.
        output_name = str(output_name or "").strip()
        recommendation = str(recommendation or "").strip()

        if output_name and recommendation:
            return (
                "Windows sound settings opened. StreamGaffer is using "
                f"{output_name}. {recommendation}"
            )

        if output_name:
            return (
                "Windows sound settings opened. StreamGaffer is using "
                f"{output_name}; its Spatial sound setting is on that "
                "output's page."
            )

        return (
            "Windows sound settings opened. Choose the output StreamGaffer "
            "is using; its Spatial sound setting is on that output's page."
        )

    def open(self, output_name=None, recommendation=None):

        if self.platform_name != "nt":

            return {
                "ok": False,
                "message": (
                    "Windows sound settings are available only on Windows."
                ),
            }

        if self.launcher is None:

            return {
                "ok": False,
                "message": (
                    "Windows could not open the sound settings page."
                ),
            }

        try:

            self.launcher(self.URI)

        except OSError:

            return {
                "ok": False,
                "message": (
                    "Windows could not open the sound settings page."
                ),
            }

        return {
            "ok": True,
            "message": self._message(output_name, recommendation),
        }
