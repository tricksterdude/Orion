from app.display.registry import DisplayRegistry


def resolve_device_name(monitor_id, registry=None):

    # Never guess: a blank, missing, or ambiguous saved monitor falls
    # back to None, which is Orion's existing single-display behaviour
    # (act on whatever Windows currently treats as primary).
    if not monitor_id:
        return None

    registry = registry or DisplayRegistry()
    display = registry.find_by_monitor_id(monitor_id)

    if display is None:
        return None

    if getattr(display, "ambiguous", False):
        return None

    return display.device_name


def resolve_saved_display_target(get_monitor_id, resolver=resolve_device_name):

    try:
        monitor_id = get_monitor_id()
        device_name = resolver(monitor_id)
    except Exception:
        # Reading or resolving a saved choice failed. Treat that as an
        # unavailable target, never as permission to use the primary display.
        return None, True

    unavailable = bool(monitor_id) and device_name is None

    return device_name, unavailable
