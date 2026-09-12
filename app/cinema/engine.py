from app.display.adapter import DisplayAdapter
from app.display.controller import DisplayController
from app.display.mode import DisplayMode
from app.display.switcher import DisplaySwitcher


class CinemaEngine:

    def __init__(
        self,
        adapter=None,
        controller=None,
        switcher=None,
    ):

        self.adapter = adapter or DisplayAdapter()
        self.controller = controller or DisplayController()
        self.switcher = switcher or DisplaySwitcher()

    def analyse(self, fps):

        current = self.adapter.current_mode()
        refresh = self.controller.choose_refresh(fps)

        if current is None or refresh is None:
            return {
                "fps": fps,
                "current": current,
                "target": None,
                "supported": False,
                "simulation": False,
                "reason": (
                    "display_unavailable"
                    if current is None
                    else "unsupported_fps"
                ),
                "native_rate": True,
                "refresh_only": False,
                "qms_candidate": False,
            }

        target = DisplayMode(
            width=current.width,
            height=current.height,
            bits=current.bits,
            refresh=refresh,
        )

        already_native = current == target
        supported = (
            already_native
            or self.switcher.can_switch(target)
        )

        simulation = (
            supported
            and (
                already_native
                or self.switcher.test_switch(target)
            )
        )

        refresh_only = (
            not already_native
            and current.width == target.width
            and current.height == target.height
            and current.bits == target.bits
        )

        return {
            "fps": fps,
            "current": current,
            "target": target,
            "supported": supported,
            "simulation": simulation,
            "reason": None,
            "native_rate": True,
            "refresh_only": refresh_only,
            "qms_candidate": (
                refresh_only
                and current.refresh in {100, 119, 120}
            ),
        }

    def activate(self, analysis):

        if not analysis["supported"]:
            return False

        if not analysis["simulation"]:
            return False

        if analysis["current"] == analysis["target"]:
            return True

        return self.switcher.switch(
            analysis["target"]
        )
