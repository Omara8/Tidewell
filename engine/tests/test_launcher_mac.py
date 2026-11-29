"""run.py on an Apple Silicon Mac: the processor checks and the one-time sfizz build, with the Mac simulated."""
import importlib.util
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPOSITORY = Path(__file__).resolve().parents[2]


def load_launcher(monkeypatch, machine="arm64", arm_mac=True):
    specification = importlib.util.spec_from_file_location("tidewell_launcher", REPOSITORY / "run.py")
    launcher = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(launcher)
    monkeypatch.setattr(launcher, "IS_MAC", True)
    monkeypatch.setattr(launcher, "IS_WINDOWS", False)  # pretend to be a Mac completely, also when the tests run on Windows
    monkeypatch.setattr(launcher.platform, "machine", lambda: machine)
    real_run = subprocess.run

    def fake_run(command, *arguments, **options):
        if command[:2] == ["sysctl", "-n"]:
            return SimpleNamespace(returncode=0, stdout="1\n" if arm_mac else "0\n")
        return real_run(command, *arguments, **options)

    monkeypatch.setattr(launcher.subprocess, "run", fake_run)
    return launcher


def test_an_intel_python_on_an_apple_silicon_mac_stops_with_the_fix(monkeypatch, capsys):
    launcher = load_launcher(monkeypatch, machine="x86_64")
    with pytest.raises(SystemExit):
        launcher.check_mac_processor()
    said = capsys.readouterr().out
    assert "Intel build running through Rosetta" in said and "brew install python@3.13" in said


def test_intel_homebrew_on_an_apple_silicon_mac_stops_with_the_fix(monkeypatch, capsys, tmp_path):
    launcher = load_launcher(monkeypatch)
    monkeypatch.setattr(launcher.shutil, "which", lambda name: "/usr/local/bin/brew" if name == "brew" else None)
    monkeypatch.setattr(launcher.Path, "resolve", lambda self: self)
    real_exists = launcher.Path.exists
    monkeypatch.setattr(launcher.Path, "exists", lambda self: False if str(self) == "/opt/homebrew/bin/brew" else real_exists(self))
    with pytest.raises(SystemExit):
        launcher.check_mac_processor()
    assert "Intel one (in /usr/local)" in capsys.readouterr().out


def test_an_arm_python_with_arm_homebrew_passes_and_an_intel_mac_is_left_alone(monkeypatch):
    launcher = load_launcher(monkeypatch)
    monkeypatch.setattr(launcher.shutil, "which", lambda name: "/opt/homebrew/bin/brew" if name == "brew" else None)
    launcher.check_mac_processor()
    intel = load_launcher(monkeypatch, machine="x86_64", arm_mac=False)
    intel.check_mac_processor()
    assert not intel.apple_silicon()


def test_on_apple_silicon_only_apple_silicon_homebrews_fluidsynth_counts(monkeypatch):
    launcher = load_launcher(monkeypatch)
    seen = []
    real_exists = launcher.Path.exists
    monkeypatch.setattr(launcher.Path, "exists", lambda self: seen.append(str(self)) or (str(self).startswith("/usr/local") or real_exists(self)))
    assert launcher.mac_fluidsynth_present() is False
    assert all(not path.startswith("/usr/local") for path in seen)


def test_sfizz_is_built_once_at_setup_only_on_apple_silicon(monkeypatch, capsys):
    launcher = load_launcher(monkeypatch)
    calls = []

    def fake_run(command, *arguments, **options):
        calls.append(command)
        if command[:2] == ["sysctl", "-n"]:
            return SimpleNamespace(returncode=0, stdout="1\n")
        if "ready_at_setup" in " ".join(map(str, command)):
            return SimpleNamespace(returncode=0, stdout="False\n")
        return SimpleNamespace(returncode=0, stdout="")

    monkeypatch.setattr(launcher.subprocess, "run", fake_run)
    monkeypatch.setattr(launcher.shutil, "which", lambda name: f"/opt/homebrew/bin/{name}" if name in ("cmake", "clang++", "brew") else None)
    launcher.prepare_sfizz(assume_yes=True)
    assert any("prepare_at_setup" in " ".join(map(str, command)) for command in calls)
    assert "Building the sfizz player" in capsys.readouterr().out
    # without cmake and without permission to install it, Tidewell still opens
    calls.clear()
    monkeypatch.setattr(launcher.shutil, "which", lambda name: "/opt/homebrew/bin/brew" if name == "brew" else None)
    monkeypatch.setattr(launcher, "ask", lambda question, assume_yes: False)
    launcher.prepare_sfizz(assume_yes=False)
    assert not any("prepare_at_setup" in " ".join(map(str, command)) for command in calls)
    assert "standard sounds work" in capsys.readouterr().out
    # not an Apple Silicon Mac: nothing to do
    intel = load_launcher(monkeypatch, machine="x86_64", arm_mac=False)
    monkeypatch.setattr(intel.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no setup step expected")))
    intel.prepare_sfizz(assume_yes=True)


def test_an_environment_made_by_an_intel_python_is_made_again(monkeypatch, tmp_path, capsys):
    launcher = load_launcher(monkeypatch)
    environment = tmp_path / ".venv"
    (environment / "bin").mkdir(parents=True)
    (environment / "bin" / "python").write_text("")
    monkeypatch.setattr(launcher, "VIRTUAL_ENVIRONMENT", environment)
    monkeypatch.setattr(launcher, "REQUIREMENTS", tmp_path / "requirements.txt")
    (tmp_path / "requirements.txt").write_text("numpy\n")
    made = []

    def fake_run(command, *arguments, **options):
        if command[:2] == ["sysctl", "-n"]:
            return SimpleNamespace(returncode=0, stdout="1\n")
        if command[-1] == "import platform; print(platform.machine())":
            return SimpleNamespace(returncode=0, stdout="x86_64\n")
        return SimpleNamespace(returncode=0, stdout="")

    monkeypatch.setattr(launcher.subprocess, "run", fake_run)
    def fake_launcher_run(command, **options):
        made.append(command)
        if command[1:3] == ["-m", "venv"]:
            (environment / "bin").mkdir(parents=True)
            (environment / "bin" / "python").write_text("arm64")

    monkeypatch.setattr(launcher, "run", fake_launcher_run)
    launcher.prepare_python_environment()
    assert (environment / "bin" / "python").read_text() == "arm64"
    assert made and made[0][1:3] == ["-m", "venv"]
    assert "made by an Intel Python" in capsys.readouterr().out


# ---------------- plugins on Apple Silicon ----------------
def make_bundle(folder, name, processors, universal):
    import struct

    program = folder / f"{name}.vst3" / "Contents" / "MacOS" / name
    program.parent.mkdir(parents=True)
    if universal:
        header = struct.pack(">II", 0xCAFEBABE, len(processors)) + b"".join(struct.pack(">IIIII", processor, 0, 0, 0, 0) for processor in processors)
    else:
        header = struct.pack("<II", 0xFEEDFACF, processors[0]) + bytes(24)
    program.write_bytes(header + bytes(64))
    return program.parents[2]


def test_mac_plugin_architectures_are_read_from_the_program_header(tmp_path):
    from tidewell.render import instruments

    assert instruments.mac_architectures(make_bundle(tmp_path, "Universal", [0x01000007, 0x0100000C], True)) == {"x86_64", "arm64"}
    assert instruments.mac_architectures(make_bundle(tmp_path, "Intel", [0x01000007], False)) == {"x86_64"}
    assert instruments.mac_architectures(make_bundle(tmp_path, "Arm", [0x0100000C], False)) == {"arm64"}
    assert instruments.mac_architectures(tmp_path / "Missing.vst3") == set()


def test_intel_only_plugins_are_kept_out_on_apple_silicon_and_listed_with_why(tmp_path, monkeypatch):
    import platform

    # Modules the catalog loads on first use are loaded now, before the platform is faked below: on Linux and Windows
    # some of their imports (scipy, urllib's Mac proxy lookup) fail while sys.platform says "darwin".
    from tidewell import engine as engine_module, sound_libraries  # noqa: F401
    from tidewell.database import Database
    from tidewell.render import instruments, synths  # noqa: F401

    make_bundle(tmp_path, "OldSynth", [0x01000007], False)
    make_bundle(tmp_path, "NewSynth", [0x01000007, 0x0100000C], True)
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(platform, "machine", lambda: "arm64")
    found = {plugin.identifier: plugin for plugin in instruments.find_plugin_instruments(str(tmp_path))}
    assert "Intel-only" in found["plugin_oldsynth"].unusable and found["plugin_newsynth"].unusable == ""
    settings = {"instrument_sounds": "plugins", "plugin_folder": str(tmp_path)}
    catalog = instruments.catalog(settings)
    assert "plugin_newsynth" in catalog and "plugin_oldsynth" not in catalog
    engine = engine_module.Engine(Database(tmp_path / "tidewell.db"))
    engine.save_settings(settings)
    listed = {item["id"]: item for item in engine.list_instruments("any")}
    assert listed["plugin_oldsynth"]["unusable"] and listed["plugin_newsynth"]["unusable"] == ""
    # an Intel Mac (or Windows, Linux) loads every plugin as before
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")
    assert instruments.plugin_problem(tmp_path / "OldSynth.vst3") == ""
