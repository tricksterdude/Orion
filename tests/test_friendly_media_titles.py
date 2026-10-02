from app.media.title import (
    friendly_media_title,
    title_or_cleaned_filename,
)


print("=" * 60)
print("FRIENDLY MEDIA TITLE TEST")
print("=" * 60)
print()

examples = {
    (
        "Minions.And.Monsters.2026."
        "2160p.iT.WEB-DL.DV.HDR10+."
        "MULTi-Ben.The.Men.mkv"
    ): "Minions And Monsters (2026)",

    (
        "The.Matrix.1999.2160p."
        "BluRay.HEVC.mkv"
    ): "The Matrix (1999)",

    (
        "Spider-Man.No.Way.Home.2021."
        "1080p.WEB-DL.mkv"
    ): "Spider-Man No Way Home (2021)",

    (
        "[YTS] The.Matrix.1999."
        "1080p.BluRay.mkv"
    ): "The Matrix (1999)",

    (
        "A.Movie.Without.A.Year."
        "2160p.WEB-DL.mkv"
    ): "A Movie Without A Year",
}

for filename, expected in examples.items():

    actual = friendly_media_title(
        filename
    )

    assert actual == expected, (
        f"Expected {expected!r}, "
        f"received {actual!r}"
    )

    print(
        f"✓ {actual}"
    )

assert friendly_media_title(None) is None
assert friendly_media_title("") is None

FULL_PATH = "C:\\Media\\Movies\\Dune.Part.Two.2024.2160p.UHD.BluRay.mkv"

# Every way a provider can hand back "the file name" as its title.
for disguised in (
    FULL_PATH,
    "Dune.Part.Two.2024.2160p.UHD.BluRay.mkv",
    "Dune.Part.Two.2024.2160p.UHD.BluRay",
):
    assert title_or_cleaned_filename(disguised, FULL_PATH) == (
        "Dune Part Two (2024)"
    )

print(
    "✓ A title that is really the file name - full path, bare name "
    "(MPC-HC/MPC-BE) or without its extension (mpv) - is tidied"
)

assert title_or_cleaned_filename("Dune: Part Two", FULL_PATH) == (
    "Dune: Part Two"
)

print(
    "✓ A real title is left exactly as reported, never re-cased"
)

assert title_or_cleaned_filename(None, FULL_PATH) is None
assert title_or_cleaned_filename("", FULL_PATH) == ""
assert title_or_cleaned_filename("Dune", None) == "Dune"

print("✓ A missing title or filename passes through safely")

print()
print(
    "✓ Friendly media title test passed"
)