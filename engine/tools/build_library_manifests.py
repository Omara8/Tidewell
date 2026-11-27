"""Builds library_manifests/<library>.json: the exact files (with sizes) each library instrument needs.

For every library in tidewell/libraries.py it makes a shallow, checkout-free clone at the pinned commit, lists the
repository's files with their sizes, reads each instrument's SFZ program (and its includes) to find the samples it
uses, and writes the list. Run it again after changing an instrument or a pinned commit:

    python tools/build_library_manifests.py [--only vsco2,meatbass] [--work /path/with/space]

Needs git and a few GB of free space for the biggest library (only one is kept at a time).
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tidewell import libraries, sfz  # noqa: E402


def git(arguments: list[str], folder: Path) -> str:
    return subprocess.run(["git", *arguments], cwd=folder, check=True, capture_output=True, text=True).stdout


def build(library: libraries.Library, work: Path) -> dict:
    owner_repo = library.raw_base.split("raw.githubusercontent.com/")[1].rsplit("/", 2)[0]
    commit = library.raw_base.rstrip("/").rsplit("/", 1)[1]
    folder = work / library.identifier
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    git(["init", "-q"], folder)
    git(["remote", "add", "origin", f"https://github.com/{owner_repo}"], folder)
    subprocess.run(["git", "fetch", "-q", "--depth", "1", "origin", commit], cwd=folder, check=True, env={"GIT_LFS_SKIP_SMUDGE": "1", **__import__("os").environ})
    sizes = {}
    for line in git(["ls-tree", "-r", "-l", "FETCH_HEAD"], folder).splitlines():
        meta, path = line.split("\t", 1)
        sizes[path] = int(meta.split()[3]) if meta.split()[3] != "-" else 0
    by_lower = {path.lower(): path for path in sizes}
    mapping_texts = {name: (libraries.MAPPINGS / name).read_text(encoding="utf-8") for name in library.mapping_files}

    def resolve(path: str) -> str | None:
        return path if path in sizes else by_lower.get(path.lower())

    def read_text(relative: str) -> str | None:
        if relative in mapping_texts:
            return mapping_texts[relative]
        real = resolve(relative)
        if real is None:
            return None
        return subprocess.run(["git", "show", f"FETCH_HEAD:{real}"], cwd=folder, check=True, capture_output=True).stdout.decode("utf-8", "replace")

    instruments = {}
    for instrument in library.instruments:
        program = sfz.read_program(read_text, instrument.sfz)
        files, missing = [], []
        for path in ([] if instrument.sfz in mapping_texts else [instrument.sfz]) + program.includes + program.samples:
            real = resolve(path)
            if real is None:
                missing.append(path)
            elif real not in [name for name, _ in files]:
                files.append((real, sizes[real]))
        if missing:
            raise SystemExit(f"{library.identifier}/{instrument.identifier}: {len(missing)} files not in the repository, e.g. {missing[:3]}")
        if not program.samples:
            raise SystemExit(f"{library.identifier}/{instrument.identifier}: the program uses no samples")
        instruments[instrument.identifier] = {"files": files, "bytes": sum(size for _, size in files), "low_key": program.low_key, "high_key": program.high_key}
        print(f"  {instrument.identifier}: {len(files)} files, {sum(size for _, size in files) / 1e6:.0f} MB")
    shutil.rmtree(folder, ignore_errors=True)
    return {"library": library.identifier, "commit": commit, "instruments": instruments}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", default="", help="comma-separated library ids")
    parser.add_argument("--work", default="", help="folder for the temporary clones")
    arguments = parser.parse_args()
    wanted = {item for item in arguments.only.split(",") if item}
    work = Path(arguments.work or tempfile.mkdtemp(prefix="tidewell-manifests-"))
    libraries.MANIFESTS.mkdir(exist_ok=True)
    for library in libraries.LIBRARIES:
        if wanted and library.identifier not in wanted:
            continue
        print(library.identifier)
        result = build(library, work)
        (libraries.MANIFESTS / f"{library.identifier}.json").write_text(json.dumps(result, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
