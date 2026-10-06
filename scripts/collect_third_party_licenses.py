import argparse
import importlib.metadata
import re
import shutil
from pathlib import Path


NOTICE_NAME = "THIRD-PARTY-NOTICES.txt"
LICENSE_DIRECTORY = "THIRD-PARTY-LICENSES"
LICENSE_NAMES = re.compile(
    r"^(licen[cs]e|copying|notice|authors?)(\..*)?$", re.IGNORECASE
)


def normalise_name(value):
    return re.sub(r"[-_.]+", "-", value).lower()


def requirement_name(value):
    match = re.match(r"\s*([A-Za-z0-9_.-]+)", value or "")
    return normalise_name(match.group(1)) if match else None


def runtime_roots(requirements_path):
    roots = []
    for raw_line in requirements_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        name = requirement_name(line)
        if not name:
            raise RuntimeError(f"Could not read dependency name from: {raw_line}")
        roots.append(name)
    return roots


def selected_distributions(site_packages, requirements_path):
    available = {}
    for distribution in importlib.metadata.distributions(path=[str(site_packages)]):
        name = distribution.metadata.get("Name")
        if name:
            available[normalise_name(name)] = distribution

    selected = {}
    pending = runtime_roots(requirements_path)
    while pending:
        name = pending.pop(0)
        if name in selected:
            continue
        distribution = available.get(name)
        if distribution is None:
            raise RuntimeError(f"Runtime dependency is not installed: {name}")
        selected[name] = distribution
        for requirement in distribution.requires or ():
            dependency = requirement_name(requirement)
            if dependency and dependency in available and dependency not in selected:
                pending.append(dependency)
    return [selected[name] for name in sorted(selected)]


def licence_files(distribution):
    matches = []
    for relative in distribution.files or ():
        parts = Path(str(relative)).parts
        if not parts or not parts[0].lower().endswith(".dist-info"):
            continue
        leaf = parts[-1]
        if "licenses" in {part.lower() for part in parts} or LICENSE_NAMES.match(leaf):
            source = Path(distribution.locate_file(relative))
            if source.is_file():
                matches.append((relative, source))
    return matches


def safe_component(value):
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", value).strip("-.")


def metadata_licence(distribution):
    expression = distribution.metadata.get("License-Expression")
    if expression:
        return expression.strip()
    classifiers = distribution.metadata.get_all("Classifier") or ()
    licence_classifiers = [
        item.removeprefix("License :: ").strip()
        for item in classifiers
        if item.startswith("License :: ")
    ]
    if licence_classifiers:
        return "; ".join(licence_classifiers)
    value = distribution.metadata.get("License")
    if value and len(value.strip()) <= 200 and "\n" not in value.strip():
        return value.strip()
    return "See copied licence material"


def copy_distribution_licences(distribution, destination_root, fallback_root):
    name = distribution.metadata["Name"]
    version = distribution.version
    files = licence_files(distribution)
    destination = destination_root / (
        f"{safe_component(name)}-{safe_component(version)}"
    )
    copied = 0
    if files:
        for relative, source in files:
            relative_parts = Path(str(relative)).parts[1:]
            target = destination.joinpath(*relative_parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            copied += 1
    else:
        fallback = fallback_root / (
            f"{safe_component(name)}-{safe_component(version)}"
        )
        if not fallback.is_dir():
            raise RuntimeError(f"No licence material found for {name} {version}")
        for source in sorted(path for path in fallback.rglob("*") if path.is_file()):
            target = destination / source.relative_to(fallback)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            copied += 1
    if copied == 0:
        raise RuntimeError(f"No licence material copied for {name} {version}")
    return name, version, metadata_licence(distribution), copied


def collect(args):
    output_root = args.output_root.resolve()
    licence_root = output_root / LICENSE_DIRECTORY
    if licence_root.exists():
        shutil.rmtree(licence_root)
    licence_root.mkdir(parents=True)

    python_destination = (
        licence_root
        / f"Python-{safe_component(args.python_version)}"
        / "LICENSE.txt"
    )
    if not args.python_license.is_file():
        raise RuntimeError(
            f"CPython licence file is missing: {args.python_license}"
        )
    python_destination.parent.mkdir(parents=True)
    shutil.copyfile(args.python_license, python_destination)

    bundled = args.fallback_root.resolve() / (
        f"Python-{safe_component(args.python_version)}-bundled"
    )
    bundled_inventory = False
    if bundled.is_dir():
        for source in sorted(path for path in bundled.rglob("*") if path.is_file()):
            target = licence_root / bundled.name / source.relative_to(bundled)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
        bundled_inventory = True

    inventory = []
    for distribution in selected_distributions(
        args.site_packages.resolve(), args.requirements.resolve()
    ):
        inventory.append(
            copy_distribution_licences(
                distribution, licence_root, args.fallback_root.resolve()
            )
        )

    if not inventory:
        raise RuntimeError("No third-party runtime dependencies were inventoried")

    base_notice = args.notice_template.read_text(encoding="utf-8").rstrip()
    lines = [
        base_notice,
        "",
        "STREAMGAFFER'S OWN THIRD-PARTY COMPONENTS (PACKAGED INVENTORY)",
        "",
        f"- CPython {args.python_version} — see {LICENSE_DIRECTORY}/Python-{safe_component(args.python_version)}/LICENSE.txt",
    ]
    if bundled_inventory:
        lines.append(
            f"- Components bundled with the Python runtime (OpenSSL, libffi, expat, "
            f"libmpdec, zlib, bzip2, xz) — see {LICENSE_DIRECTORY}/"
            f"Python-{safe_component(args.python_version)}-bundled/LICENSE.txt"
        )
    for name, version, licence, count in inventory:
        folder = f"{safe_component(name)}-{safe_component(version)}"
        lines.append(
            f"- {name} {version} — {licence}; {count} licence/notice file(s) "
            f"under {LICENSE_DIRECTORY}/{folder}/"
        )
    (output_root / NOTICE_NAME).write_text(
        "\n".join(lines) + "\n", encoding="utf-8", newline="\n"
    )


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--site-packages", type=Path, required=True)
    parser.add_argument("--requirements", type=Path, required=True)
    parser.add_argument("--notice-template", type=Path, required=True)
    parser.add_argument("--python-license", type=Path, required=True)
    parser.add_argument("--python-version", required=True)
    parser.add_argument("--fallback-root", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    return parser.parse_args()


if __name__ == "__main__":
    collect(parse_args())
