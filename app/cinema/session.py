from app.cinema.engine import CinemaEngine


class CinemaSession:

    def __init__(self, engine=None):

        self.engine = engine or CinemaEngine()

    def begin(self, fps):

        result = self.engine.analyse(fps)

        print()
        print("=" * 60)
        print("              ORION CINEMA SESSION")
        print("=" * 60)
        print()

        print(f"Movie FPS : {fps:.3f}")
        print()

        if result["current"] is not None:

            print(
                f"Current : "
                f"{result['current'].width}x"
                f"{result['current'].height} @ "
                f"{result['current'].refresh} Hz"
            )

        else:

            print("Current : Unavailable")

        if result["target"] is not None:

            print(
                f"Target  : "
                f"{result['target'].width}x"
                f"{result['target'].height} @ "
                f"{result['target'].refresh} Hz"
            )

        else:

            print("Target  : No safe native rate")

        print()

        if not result["supported"]:

            result["switched"] = False

            if result.get("reason") == "unsupported_fps":
                print("✗ Source frame rate is not safely recognised.")
            else:
                print("✗ Unsupported display mode.")

            return result

        if not result["switch_verified"]:

            result["switched"] = False

            print("✗ Windows rejected the display mode.")

            return result

        if result["current"] == result["target"]:

            result["switched"] = True

            print("✓ Display is already using the target mode.")

            return result

        result["switched"] = self.engine.activate(result)

        if result["switched"]:
            print("✓ Display switched successfully.")
        else:
            print("✗ Display switch failed.")

        return result
