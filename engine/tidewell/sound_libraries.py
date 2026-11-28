"""Downloads, removes and finds the optional realistic sound libraries, and the sfizz player that plays them.

Everything lives in the folder the listener picked in Settings > Sound libraries (never a default, never inside
Tidewell's own folder). Inside it:

    <folder>/sfizz/                      the sfizz player library (sfizz.dll, libsfizz.dylib or libsfizz.so)
    <folder>/<library id>/...            each library's files, in the same layout as its repository
    <folder>/tidewell-libraries.json     which instruments are fully downloaded
"""

from __future__ import annotations

import ctypes.util
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from . import libraries, paths

SFIZZ_VERSION = "1.2.3"
SFIZZ_RELEASES = f"https://github.com/sfztools/sfizz/releases/download/{SFIZZ_VERSION}/"
# SHA-256 of each official sfizz download: a damaged or swapped file is refused before anything is unpacked.
SFIZZ_DOWNLOADS = {
    "windows": (f"sfizz-{SFIZZ_VERSION}-win64.zip", "7431cbe9b7f2e71a9ff4b12fbbe82c766dbf75b1eedecca627e7506cb06a9fcc"),
    "macos": (f"sfizz-{SFIZZ_VERSION}-macos.tar.gz", "f3c2b4c562abfb1d182fb950503285637e7dee6c9b45baa2a06172923c76a4c7"),
    "source": (f"sfizz-{SFIZZ_VERSION}.tar.gz", "a9339eac7620d7f0f6b44bdfe860680fab73e66efad4b5f15b21198dd9436822"),
}
SFIZZ_LIBRARY_NAME = "sfizz.dll" if sys.platform == "win32" else "libsfizz.dylib" if sys.platform == "darwin" else "libsfizz.so"
STATE_FILE = "tidewell-libraries.json"


class LibraryError(RuntimeError):
    pass


# ---------------- the folder ----------------
def check_folder(folder: str) -> dict:
    """Whether a folder can hold the libraries: {"ok": bool, "problem": str, "warning": str}."""
    if not folder:
        return {"ok": False, "problem": "Pick a folder first.", "warning": ""}
    path = Path(folder).expanduser().resolve()
    tidewell_folder = paths.ENGINE_ROOT.parent.parent.resolve()
    if path == tidewell_folder or tidewell_folder in path.parents:
        return {"ok": False, "problem": "Pick a folder outside Tidewell's own folder, so updating Tidewell never touches your libraries.", "warning": ""}
    warning = ""
    if sys.platform == "win32":
        system_drive = (os.environ.get("SystemDrive") or "C:").upper()
        if path.drive.upper() == system_drive:
            warning = f"This folder is on your system drive ({system_drive}). Libraries can take several GB, so another drive is better if you have one."
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".tidewell-write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as error:
        return {"ok": False, "problem": f"Tidewell can't write to this folder: {error}", "warning": ""}
    free = shutil.disk_usage(path).free
    return {"ok": True, "problem": "", "warning": warning, "free_bytes": free}


def folder(settings: dict) -> Path | None:
    configured = settings.get("library_folder") or ""
    return Path(configured).expanduser() if configured else None


def _state(settings: dict) -> dict:
    root = folder(settings)
    if not root or not (root / STATE_FILE).exists():
        return {"installed": {}}
    return json.loads((root / STATE_FILE).read_text(encoding="utf-8"))


def _save_state(settings: dict, state: dict) -> None:
    root = folder(settings)
    (root / STATE_FILE).write_text(json.dumps(state, indent=1), encoding="utf-8")


def installed(settings: dict) -> dict[str, str]:
    """Fully downloaded built-in library instruments: {instrument id: library id}."""
    return dict(_state(settings).get("installed", {}))


# ---------------- what's on offer ----------------
def overview(settings: dict) -> list[dict]:
    """Every library and instrument for Settings > Sound libraries, with sizes and what's downloaded."""
    have = installed(settings)
    result = []
    for library in libraries.LIBRARIES:
        manifest = libraries.manifest(library.identifier)
        instruments = []
        for instrument in library.instruments:
            entry = manifest["instruments"].get(instrument.identifier, {})
            instruments.append({
                "id": instrument.identifier, "name": instrument.display, "kind": instrument.kind, "family": instrument.family,
                "bytes": entry.get("bytes", 0), "installed": instrument.identifier in have, "replaces": list(instrument.replaces),
            })
        # Instruments of one library often share recordings: the library's size counts each file once.
        files_of = {identifier: {str(item[0]): int(item[1]) for item in entry.get("files", []) if isinstance(item, (list, tuple)) and len(item) >= 2}
                    for identifier, entry in manifest["instruments"].items()}
        everything = {path: size for files in files_of.values() for path, size in files.items()}
        kept = {path for item in library.instruments if item.identifier in have for path in files_of.get(item.identifier, {})}
        result.append({
            "id": library.identifier, "name": library.name, "by": library.by, "license": library.license_name,
            "tag": library.tag, "tag_label": libraries.TAGS[library.tag], "source": library.source, "credit": library.credit,
            "instruments": instruments,
            "bytes": sum(everything.values()) or sum(item["bytes"] for item in instruments),
            "missing_bytes": sum(size for path, size in everything.items() if path not in kept) if everything
            else sum(item["bytes"] for item in instruments if not item["installed"]),
        })
    for own in settings.get("own_libraries") or []:
        result.append({
            "id": own_library_id(own), "name": own["name"], "by": "You", "license": "Your own", "tag": own.get("tag", "license"),
            "tag_label": libraries.TAGS.get(libraries.tier(own.get("tag", "license"))), "source": own["folder"], "credit": own.get("credit", ""),
            "own": True, "instruments": [{"id": item["id"], "name": item["name"], "kind": item["kind"], "family": "Your libraries", "bytes": 0, "installed": True, "replaces": []} for item in own_instruments(own)],
        })
    return result


# ---------------- downloading ----------------
class Download:
    """One instrument download; `cancel()` stops it between files. Files already complete are skipped, so a
    cancelled or interrupted download resumes where it left off."""

    def __init__(self, settings: dict, instrument_id: str, progress):
        self.settings = settings
        self.instrument_id = instrument_id
        self.progress = progress  # (done_bytes, total_bytes, file_name)
        self.cancelled = threading.Event()

    def cancel(self) -> None:
        self.cancelled.set()

    def run(self) -> None:
        root = folder(self.settings)
        if not root:
            raise LibraryError("Pick a folder for sound libraries in Settings first.")
        check = check_folder(str(root))
        if not check["ok"]:
            raise LibraryError(check["problem"])
        library, instrument = find_instrument(self.instrument_id)
        manifest = libraries.manifest(library.identifier)["instruments"].get(instrument.identifier)
        if not manifest:
            raise LibraryError(f"No file list for {instrument.display}; this Tidewell version can't download it.")
        target = root / library.identifier
        total = manifest["bytes"]
        if check.get("free_bytes", total + 1) < total * 1.05:
            raise LibraryError(f"{instrument.display} needs {total / 1e9:.1f} GB, and that folder's drive doesn't have room.")
        for name in library.mapping_files:
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(libraries.MAPPINGS / name, target / name)
        # Several files at once: libraries are made of hundreds of small samples, and one at a time is slow.
        from concurrent.futures import ThreadPoolExecutor

        lock = threading.Lock()
        done = 0

        def advance(amount: int, name: str) -> None:
            nonlocal done
            with lock:
                done += amount
                self.progress(done, total, name)

        def fetch(item) -> None:
            relative, size = item
            if self.cancelled.is_set():
                return
            destination = target / relative
            if destination.exists() and destination.stat().st_size == size:
                advance(size, relative)
                return
            destination.parent.mkdir(parents=True, exist_ok=True)
            partial = destination.with_name(destination.name + ".part")
            url = library.raw_base + urllib.parse.quote(relative)
            received = 0
            try:
                for attempt in range(3):
                    try:
                        with urllib.request.urlopen(url, timeout=60) as response, open(partial, "wb") as handle:
                            while chunk := response.read(1 << 20):
                                handle.write(chunk)
                                received += len(chunk)
                                advance(len(chunk), relative)
                                if self.cancelled.is_set():
                                    break
                        break
                    except OSError:
                        advance(-received, relative)
                        received = 0
                        if attempt == 2:
                            raise
            except OSError as error:
                partial.unlink(missing_ok=True)
                raise LibraryError(f"Downloading {relative} failed: {error}. Try again; finished files are kept.") from error
            if self.cancelled.is_set():
                partial.unlink(missing_ok=True)
                return
            if partial.stat().st_size != size:
                partial.unlink(missing_ok=True)
                raise LibraryError(f"{relative} arrived incomplete. Try again; finished files are kept.")
            partial.replace(destination)

        with ThreadPoolExecutor(max_workers=6) as pool:
            for future in [pool.submit(fetch, item) for item in manifest["files"]]:
                future.result()
        if self.cancelled.is_set():
            return
        state = _state(self.settings)
        state.setdefault("installed", {})[instrument.identifier] = library.identifier
        _save_state(self.settings, state)


def find_instrument(instrument_id: str) -> tuple[libraries.Library, libraries.LibraryInstrument]:
    for library in libraries.LIBRARIES:
        for instrument in library.instruments:
            if instrument.identifier == instrument_id:
                return library, instrument
    raise LibraryError(f"No library instrument '{instrument_id}'")


def remove(settings: dict, instrument_id: str) -> None:
    """Deletes an instrument's files, keeping files another downloaded instrument of the same library still uses."""
    root = folder(settings)
    library, instrument = find_instrument(instrument_id)
    state = _state(settings)
    others = [other for other, owner in state.get("installed", {}).items() if owner == library.identifier and other != instrument_id]
    manifest = libraries.manifest(library.identifier)["instruments"]
    still_needed = {relative for other in others for relative, _ in manifest.get(other, {}).get("files", [])}
    for relative, _ in manifest.get(instrument_id, {}).get("files", []):
        if relative not in still_needed:
            (root / library.identifier / relative).unlink(missing_ok=True)
    state.get("installed", {}).pop(instrument_id, None)
    _save_state(settings, state)
    library_folder = root / library.identifier
    if library_folder.exists() and not others:
        shutil.rmtree(library_folder, ignore_errors=True)


def program_path(settings: dict, instrument_id: str) -> Path:
    library, instrument = find_instrument(instrument_id)
    return folder(settings) / library.identifier / instrument.sfz


# ---------------- your own libraries ----------------
def own_library_id(own: dict) -> str:
    return "own_" + "".join(character.lower() if character.isalnum() else "_" for character in own["name"]).strip("_")


def own_instruments(own: dict) -> list[dict]:
    """Every .sfz program in a folder the listener added (subfolders too)."""
    root = Path(own["folder"]).expanduser()
    if not root.exists():
        return []
    found = []
    for path in sorted(root.rglob("*.sfz")):
        relative = path.relative_to(root).as_posix()
        name = path.stem.replace("_", " ").replace("-", " ").strip()
        identifier = own_library_id(own) + "_" + "".join(character.lower() if character.isalnum() else "_" for character in relative[:-4]).strip("_")
        found.append({"id": identifier, "name": f"{name} ({own['name']})", "path": str(path), "kind": "drums" if "drum" in relative.lower() or "kit" in relative.lower() else "melodic"})
    return found


# ---------------- the sfizz player ----------------
def sfizz_path(settings: dict) -> Path | None:
    """The sfizz library: the copy in the library folder, else the one in Tidewell's own folder (fetched for the
    built-in realistic sounds when no library folder is picked), else a system one (some Linux distributions
    package it)."""
    root = folder(settings)
    for base in ([root] if root else []) + [paths.tidewell_home()]:
        local = base / "sfizz" / SFIZZ_LIBRARY_NAME
        if local.exists():
            return local
    if sys.platform.startswith("linux"):
        found = ctypes.util.find_library("sfizz")
        if found:
            return Path(found)
    return None


def _download_checked(kind: str, target: Path) -> None:
    """Downloads one official sfizz file and refuses it unless its SHA-256 matches the pinned one."""
    name, expected = SFIZZ_DOWNLOADS[kind]
    urllib.request.urlretrieve(SFIZZ_RELEASES + name, target)
    digest = hashlib.sha256()
    with open(target, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    if digest.hexdigest() != expected:
        target.unlink(missing_ok=True)
        raise LibraryError(f"The sfizz download ({name}) doesn't match the official file, so Tidewell didn't use it. Try again later.")


def _build_from_source(temporary: Path, target: Path, progress) -> None:
    """Builds the sfizz library from the official source: Linux, and Apple Silicon Macs (sfizz's macOS build is
    Intel-only, and an Intel library can't load into Python on Apple Silicon)."""
    compiler = shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")
    if not (shutil.which("cmake") and compiler):
        fix = ('Install cmake ("brew install cmake") and Xcode\'s command line tools ("xcode-select --install"), then try again.'
               if sys.platform == "darwin" else "Install your distribution's sfizz package, or install cmake and a C++ compiler so Tidewell can build it (about 2 minutes).")
        raise LibraryError("Realistic sounds need the sfizz player. " + fix)
    archive = temporary / "sfizz.tar.gz"
    progress("Downloading the sfizz source (19 MB)")
    _download_checked("source", archive)
    with tarfile.open(archive) as bundle:
        bundle.extractall(temporary, filter="data")
    source = temporary / f"sfizz-{SFIZZ_VERSION}"
    build = source / "build"
    progress("Building the sfizz player (about 2 minutes)")
    options = ["-DCMAKE_BUILD_TYPE=Release", "-DSFIZZ_JACK=OFF", "-DSFIZZ_RENDER=OFF", "-DSFIZZ_SHARED=ON", "-DSFIZZ_TESTS=OFF", "-DSFIZZ_BENCHMARKS=OFF", "-DSFIZZ_DEMOS=OFF", "-DSFIZZ_DEVTOOLS=OFF"]
    completed = subprocess.run(["cmake", "-S", str(source), "-B", str(build), *options], capture_output=True, text=True, errors="replace")
    if completed.returncode != 0:
        raise LibraryError("Preparing the sfizz build failed. " + completed.stderr.strip()[-400:])
    # A fixed job count: "--parallel" alone lets make start unlimited compilers and run out of memory.
    jobs = str(max(1, min(os.cpu_count() or 1, 4)))
    completed = subprocess.run(["cmake", "--build", str(build), "--target", "sfizz_shared", "--parallel", jobs], capture_output=True, text=True, errors="replace")
    if completed.returncode != 0:
        raise LibraryError("Building the sfizz player failed. Last lines of the build:\n" + "\n".join(completed.stdout.splitlines()[-8:]))
    suffix = ".dylib" if sys.platform == "darwin" else ".so"
    built = sorted((path for path in build.rglob(f"libsfizz*{suffix}*") if path.is_file() and not path.is_symlink()), key=lambda path: len(path.name))
    if not built:
        raise LibraryError("The sfizz build finished without the sfizz library.")
    shutil.copyfile(built[0], target / SFIZZ_LIBRARY_NAME)


def prepare_at_setup(progress=print) -> str:
    """run.py's setup step on an Apple Silicon Mac: builds the sfizz player once, so realistic sounds (the built-in
    ones too) play from the first track instead of stopping the first render for two minutes. Uses the saved
    settings, so a player already in the library folder is found. Returns what happened, in plain words."""
    settings = _saved_settings()
    if sfizz_path(settings):
        return "The sfizz player is ready."
    install_sfizz(settings, progress)
    return "The sfizz player is built and ready."


def ready_at_setup() -> bool:
    """run.py asks this before offering to build: is a sfizz player already there (library folder, Tidewell's
    folder or the system)?"""
    return sfizz_path(_saved_settings()) is not None


def _saved_settings() -> dict:
    from .database import Database

    return Database().load_settings() if paths.database_path().exists() else {}


def install_sfizz(settings: dict, progress=lambda text: None) -> Path:
    """Gets the sfizz library into <library folder>/sfizz: from the official Windows or Intel Mac download (checked
    against its SHA-256), or built from the official source on Linux and Apple Silicon."""
    existing = sfizz_path(settings)
    if existing:
        return existing
    # into the library folder when one is picked, else into Tidewell's own folder (the built-in sounds need no folder)
    root = folder(settings) or paths.tidewell_home()
    target = root / "sfizz"
    target.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temporary:
        temporary = Path(temporary)
        if sys.platform == "win32":
            archive = temporary / "sfizz.zip"
            progress("Downloading the sfizz player (8 MB)")
            _download_checked("windows", archive)
            with zipfile.ZipFile(archive) as bundle:
                member = next(name for name in bundle.namelist() if name.endswith("bin/Release/sfizz.dll"))
                (target / SFIZZ_LIBRARY_NAME).write_bytes(bundle.read(member))
        elif sys.platform == "darwin" and platform.machine() == "x86_64":
            archive = temporary / "sfizz.tar.gz"
            progress("Downloading the sfizz player (2 MB)")
            _download_checked("macos", archive)
            with tarfile.open(archive) as bundle:
                member = next(item for item in bundle.getmembers() if item.name.endswith(f"lib/libsfizz.{SFIZZ_VERSION}.dylib"))
                (target / SFIZZ_LIBRARY_NAME).write_bytes(bundle.extractfile(member).read())
        else:
            _build_from_source(temporary, target, progress)
    # earlier Tidewell versions used the sfizz_render program instead of the library
    for old in ("sfizz_render.exe", "sfizz_render"):
        (target / old).unlink(missing_ok=True)
    return sfizz_path(settings)
