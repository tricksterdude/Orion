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

    return display.device_name
