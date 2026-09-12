from app.display.controller import DisplayController

controller = DisplayController()

tests = [
    (23.976, 23),
    (24.000, 24),
    (25.000, 25),
    (29.970, 29),
    (30.000, 30),
    (50.000, 50),
    (59.940, 59),
    (60.000, 60),
]

print()
print("DISPLAY CONTROLLER")
print("------------------")

for fps, expected in tests:

    refresh = controller.choose_refresh(fps)

    assert refresh == expected

    print(f"{fps:.3f} fps  ->  {refresh} Hz")

assert controller.choose_refresh(23.98) == 23
assert controller.choose_refresh(24.10) is None
assert controller.choose_refresh(120) is None
assert controller.choose_refresh(None) is None
assert controller.choose_refresh(float("nan")) is None

print("✓ Native rates are mapped without preserving 120 Hz")
print("✓ Unclear source rates are rejected instead of guessed")
