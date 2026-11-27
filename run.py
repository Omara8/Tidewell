#!/usr/bin/env python3
"""Tidewell in one command.

    Windows:  py run.py       (or: python run.py)
    macOS:    python3 run.py   (or: python run.py)
    Linux:    python3 run.py   (or: python run.py)

Use whichever command starts Python 3.11 or newer on your machine; run.py works the same with either.

The first run sets everything up (Python environment, packages, FluidSynth, a check for Rust and Claude Code),
builds the desktop app and opens it. Later runs skip what is already done and open the app straight away.

Options:
    --setup      set up and build, but do not open the app
    --release    build and run the optimised app (slower first build)
    --yes        answer yes to every install question (for scripts)
"""

from __future__ import annotations

import argparse
import hashlib
import io
import os
import platform
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parent
ENGINE = REPOSITORY / "engine"
APP = REPOSITORY / "app" / "src-tauri"
VIRTUAL_ENVIRONMENT = ENGINE / ".venv"
REQUIREMENTS = ENGINE / "requirements.txt"
FLUIDSYNTH_VERSION = "2.6.1"
FLUIDSYNTH_WINDOWS_ZIP = (
    f"https://github.com/FluidSynth/fluidsynth/releases/download/v{FLUIDSYNTH_VERSION}/"
    f"fluidsynth-v{FLUIDSYNTH_VERSION}-win10-x64-cpp11.zip"
)
WINDOWS_FLUIDSYNTH_FOLDER = ENGINE / "vendor" / "fluidsynth"
MINIMUM_PYTHON = (3, 11)

IS_WINDOWS = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"


def say(text: str) -> None:
    print(f"[tidewell] {text}", flush=True)


def stop(text: str) -> None:
    print(f"\n[tidewell] {text}\n", flush=True)
    sys.exit(1)


def ask(question: str, assume_yes: bool) -> bool:
    if assume_yes:
        return True
    try:
        answer = input(f"[tidewell] {question} [Y/n] ").strip().lower()
    except EOFError:
        return False
    return answer in ("", "y", "yes")


def run(command: list[str], **options) -> None:
    say("$ " + " ".join(command))
    completed = subprocess.run(command, **options)
    if completed.returncode != 0:
        stop(f"This step failed (exit code {completed.returncode}): {' '.join(command)}")


# ---------------- Python ----------------
def environment_python() -> Path:
    return VIRTUAL_ENVIRONMENT / ("Scripts/python.exe" if IS_WINDOWS else "bin/python")


def check_python() -> None:
    if sys.version_info < MINIMUM_PYTHON:
        stop(
            f"Python {MINIMUM_PYTHON[0]}.{MINIMUM_PYTHON[1]} or newer is needed (this is {platform.python_version()}). "
            "Install Python 3.13 from https://www.python.org/downloads/ and run this again with it."
        )


# ---------------- Apple Silicon ----------------
def apple_silicon() -> bool:
    """True on an Apple Silicon Mac, even when this Python is an Intel one running through Rosetta."""
    if not IS_MAC:
        return False
    answer = subprocess.run(["sysctl", "-n", "hw.optional.arm64"], capture_output=True, text=True)
    return answer.returncode == 0 and answer.stdout.strip() == "1"


def check_mac_processor() -> None:
    """On an Apple Silicon Mac every part (Python, its packages, FluidSynth, sfizz) must be built for ARM: an Intel
    piece running through Rosetta can't load the others. Stops with the exact fix when Python or Homebrew is Intel."""
    if not apple_silicon():
        return
    if platform.machine() != "arm64":
        stop("This Python is an Intel build running through Rosetta, so it can't load Tidewell's Apple Silicon parts.\n"
             "Use an Apple Silicon Python: install it with `brew install python@3.13` (Apple Silicon Homebrew, in /opt/homebrew)\n"
             "or the macOS installer from https://www.python.org/downloads/, then run: python3 run.py\n"
             f"(This one is {sys.executable}.)")
    brew = shutil.which("brew")
    if brew and Path(brew).resolve().is_relative_to(Path("/usr/local")) and not Path("/opt/homebrew/bin/brew").exists():
        stop("The Homebrew found is the Intel one (in /usr/local), so the FluidSynth it installs can't load on this Apple Silicon Mac.\n"
             "Install Apple Silicon Homebrew from https://brew.sh (it goes in /opt/homebrew), run the two lines it prints at the end,\n"
             "then run this again.")


def prepare_python_environment() -> None:
    if environment_python().exists() and apple_silicon():
        # an environment made earlier by an Intel Python (through Rosetta) holds Intel packages: make it again
        machine = subprocess.run([str(environment_python()), "-c", "import platform; print(platform.machine())"], capture_output=True, text=True)
        if machine.stdout.strip() != "arm64":
            say("The Python environment in engine/.venv was made by an Intel Python; making it again for Apple Silicon …")
            shutil.rmtree(VIRTUAL_ENVIRONMENT)
    if not environment_python().exists():
        say("Creating the Python environment in engine/.venv …")
        run([sys.executable, "-m", "venv", str(VIRTUAL_ENVIRONMENT)])
    fingerprint = hashlib.sha256(REQUIREMENTS.read_bytes()).hexdigest()
    marker = VIRTUAL_ENVIRONMENT / ".tidewell-requirements"
    if marker.exists() and marker.read_text().strip() == fingerprint:
        say("Python packages are up to date.")
        return
    say("Installing the Python packages (first time only) …")
    run([str(environment_python()), "-m", "pip", "install", "--upgrade", "pip"])
    run([str(environment_python()), "-m", "pip", "install", "-r", str(REQUIREMENTS)])
    marker.write_text(fingerprint)


# ---------------- FluidSynth ----------------
def windows_fluidsynth_bin() -> Path | None:
    # FluidSynth 2.4.5 and later name the DLL fluidsynth-3.dll; earlier builds libfluidsynth-3.dll.
    for library in WINDOWS_FLUIDSYNTH_FOLDER.rglob("*fluidsynth*.dll"):
        return library.parent
    return None


def install_windows_fluidsynth() -> Path:
    found = windows_fluidsynth_bin()
    if found:
        return found
    say(f"Downloading FluidSynth {FLUIDSYNTH_VERSION} for Windows into engine/vendor/fluidsynth …")
    with urllib.request.urlopen(FLUIDSYNTH_WINDOWS_ZIP, timeout=120) as response:
        archive = zipfile.ZipFile(io.BytesIO(response.read()))
    WINDOWS_FLUIDSYNTH_FOLDER.mkdir(parents=True, exist_ok=True)
    archive.extractall(WINDOWS_FLUIDSYNTH_FOLDER)
    found = windows_fluidsynth_bin()
    if not found:
        stop("The FluidSynth download did not contain libfluidsynth. Download it by hand from "
             "https://github.com/FluidSynth/fluidsynth/releases and extract it into engine/vendor/fluidsynth.")
    return found


def mac_fluidsynth_present() -> bool:
    # Apple Silicon Homebrew lives in /opt/homebrew; /usr/local is Intel Homebrew, whose FluidSynth only an Intel Mac can load.
    prefixes = ("/opt/homebrew",) if apple_silicon() else ("/opt/homebrew", "/usr/local")
    return any(Path(prefix, "lib", "libfluidsynth.dylib").exists() for prefix in prefixes)


def prepare_fluidsynth(assume_yes: bool) -> dict[str, str]:
    """Makes sure FluidSynth's library is present; returns environment variables the engine needs."""
    extra: dict[str, str] = {}
    if IS_WINDOWS:
        extra["TIDEWELL_FLUIDSYNTH_BIN"] = str(install_windows_fluidsynth())
    elif IS_MAC:
        if not mac_fluidsynth_present():
            if not shutil.which("brew"):
                stop("FluidSynth is missing and Homebrew is not installed. Install Homebrew from https://brew.sh, "
                     "then run: brew install fluid-synth")
            if not ask("FluidSynth is missing. Install it now with `brew install fluid-synth`?", assume_yes):
                stop("Install it with: brew install fluid-synth")
            run(["brew", "install", "fluid-synth"])
    else:
        from ctypes.util import find_library

        if not find_library("fluidsynth"):
            stop("FluidSynth is missing. Install it with your package manager, for example:\n"
                 "  Debian/Ubuntu: sudo apt install libfluidsynth3\n"
                 "  Fedora:        sudo dnf install fluidsynth-libs\n"
                 "  Arch:          sudo pacman -S fluidsynth")
    check = subprocess.run(
        [str(environment_python()), "-c", "import sys; sys.path.insert(0, '.'); "
         "from tidewell.render.synthesis import _prepare_fluidsynth_library as prepare; prepare(); import fluidsynth"],
        cwd=ENGINE, env={**os.environ, **extra}, capture_output=True, text=True,
    )
    if check.returncode != 0:
        stop("FluidSynth is installed but Python cannot load it:\n" + (check.stderr or check.stdout).strip())
    say("FluidSynth is ready.")
    return extra


# ---------------- sfizz on Apple Silicon ----------------
def prepare_sfizz(assume_yes: bool) -> None:
    """Apple Silicon Macs: sfizz (the player for realistic sounds) has no official ARM build, so it is built from
    source once here, rather than in the middle of the first realistic track. Needs cmake and Xcode's command line
    tools; without them Tidewell still opens and its standard sounds work."""
    if not (IS_MAC and platform.machine() == "arm64"):
        return
    ready = subprocess.run([str(environment_python()), "-c", "import sys; sys.path.insert(0, '.'); "
                            "from tidewell import sound_libraries; print(sound_libraries.ready_at_setup())"],
                           cwd=ENGINE, capture_output=True, text=True)
    if ready.returncode == 0 and ready.stdout.strip() == "True":
        say("The sfizz player is ready.")
        return
    if not shutil.which("cmake"):
        if not shutil.which("brew"):
            say("Realistic sounds need cmake to build the sfizz player. Install Homebrew (https://brew.sh), then run: "
                "brew install cmake. Tidewell opens anyway; standard sounds work without it.")
            return
        if not ask("Realistic sounds need cmake to build the sfizz player once (about 2 minutes). Install it now with `brew install cmake`?", assume_yes):
            say("Skipped. Realistic sounds will ask again; standard sounds work without them.")
            return
        run(["brew", "install", "cmake"])
    if not (shutil.which("clang++") or shutil.which("c++")):
        say("Realistic sounds need Xcode's command line tools to build the sfizz player. Run: xcode-select --install, "
            "then run this again. Tidewell opens anyway; standard sounds work without it.")
        return
    say("Building the sfizz player for realistic sounds (once, about 2 minutes) …")
    built = subprocess.run([str(environment_python()), "-c", "import sys; sys.path.insert(0, '.'); "
                            "from tidewell import sound_libraries; print(sound_libraries.prepare_at_setup(lambda text: print('[tidewell] ' + text, flush=True)))"],
                           cwd=ENGINE)
    if built.returncode != 0:
        say("Building the sfizz player failed (the lines above say why). Tidewell opens anyway: standard sounds work, "
            "and realistic sounds try again when a track needs them.")


# ---------------- Rust, WebView, Claude Code ----------------
def check_rust() -> None:
    if shutil.which("cargo"):
        return
    if IS_WINDOWS:
        stop("Rust is missing. Install it from https://rustup.rs (choose the default MSVC toolchain; it offers to "
             "install the Visual Studio C++ Build Tools), then open a new terminal and run this again.")
    stop("Rust is missing. Install it with:\n  curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh\n"
         "then open a new terminal and run this again." + ("\nOn macOS also run: xcode-select --install" if IS_MAC else ""))


def check_linux_webview() -> None:
    if IS_WINDOWS or IS_MAC:
        return
    if shutil.which("pkg-config") and subprocess.run(["pkg-config", "--exists", "webkit2gtk-4.1"]).returncode == 0:
        return
    stop("The desktop app needs WebKitGTK. On Debian/Ubuntu install it with:\n"
         "  sudo apt install libwebkit2gtk-4.1-dev librsvg2-dev libayatana-appindicator3-dev build-essential pkg-config\n"
         "Other systems: https://v2.tauri.app/start/prerequisites/")


def check_claude_code() -> None:
    if shutil.which("claude"):
        say("Claude Code found. If you never signed in, run `claude` once in a terminal.")
    else:
        say("Claude Code was not found. The app opens, but cannot produce tracks until you install it "
            "(https://claude.com/claude-code) and sign in, or set its path in Settings.")


# ---------------- build and launch ----------------
def cargo_command(action: str, release: bool) -> list[str]:
    return ["cargo", action] + (["--release"] if release else [])


def main() -> None:
    parser = argparse.ArgumentParser(description="Set up and open Tidewell.")
    parser.add_argument("--setup", action="store_true", help="set up and build, but do not open the app")
    parser.add_argument("--release", action="store_true", help="build the optimised app")
    parser.add_argument("--yes", action="store_true", help="answer yes to install questions")
    arguments = parser.parse_args()

    check_python()
    check_mac_processor()
    prepare_python_environment()
    extra_environment = prepare_fluidsynth(arguments.yes)
    prepare_sfizz(arguments.yes)
    check_rust()
    check_linux_webview()
    check_claude_code()

    environment = {**os.environ, **extra_environment, "TIDEWELL_PYTHON": str(environment_python()), "TIDEWELL_ENGINE_DIR": str(ENGINE)}
    if arguments.setup:
        say("Building the desktop app (the first build takes a few minutes) …")
        run(cargo_command("build", arguments.release), cwd=APP, env=environment)
        say("Setup finished. Open Tidewell with the same command you just used, without --setup: "
            + ("py run.py or python run.py" if IS_WINDOWS else "python3 run.py or python run.py"))
        return
    say("Opening Tidewell (the first build takes a few minutes) …")
    completed = subprocess.run(cargo_command("run", arguments.release), cwd=APP, env=environment)
    sys.exit(completed.returncode)


if __name__ == "__main__":
    main()
