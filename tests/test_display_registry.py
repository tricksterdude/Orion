from app.display.registry import DisplayRegistry

registry = DisplayRegistry()
displays = registry.list_displays()

print()
print("CONNECTED DISPLAYS")
print("-------------------")

for display in displays:

    marker = "*" if display.primary else " "

    print(
        f"{marker} {display.device_name} | "
        f"{display.friendly_name} | "
        f"{display.resolution or '(mode unavailable)'} | "
        f"{display.monitor_id or '(no stable id)'}"
    )

print()
print("FIND BY MONITOR ID")
print("-------------------")

if not displays:
    print("No displays detected.")
else:
    sample = displays[0]
    found = registry.find_by_monitor_id(sample.monitor_id)
    print(f"Looked up: {sample.monitor_id or '(none)'!r}")
    print(f"Result: {found}")

print()
print("UNKNOWN MONITOR ID")
print("-------------------")
print(registry.find_by_monitor_id("not-a-real-monitor-id"))
