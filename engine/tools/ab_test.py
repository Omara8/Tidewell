"""Plays the same three requests on two Tidewell versions (e.g. 0.5.0 and 0.6.0) so you can listen side by side.

Each version runs from its own folder with its own engine/.venv, in a fresh data folder (your real library and
tracks are never touched). Your Claude command, sound library folder, plugin folders and plugin settings are copied
from your normal Tidewell data folder, so both versions use the same sounds.

    python engine/tools/ab_test.py --old <0.5.0 folder> --new <0.6.0 folder> --out <folder for the results>

The results folder gets one subfolder per request, holding "<version> - <title>.wav" for each version (plus the
rights sheet 0.6.0 writes). Each track takes as long as a normal production; the three requests run one after
another on each version.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REQUESTS = [
    {"name": "1 chill acoustic", "genres": ["Coffeehouse"], "vibe": "chill acoustic guitar for a rainy afternoon"},
    {"name": "2 lo-fi with a beat", "genres": ["Lo-fi"], "vibe": "lo-fi beat for studying, warm and dusty"},
    {"name": "3 orchestral", "genres": ["Cinematic"], "vibe": "orchestral, sweeping and hopeful"},
]
# Settings carried over from your own Tidewell, so both versions play with the same sounds and the same Claude.
CARRIED = ["claude_command", "models", "library_folder", "own_libraries", "plugin_folder", "plugin_folders", "plugin_tags",
           "plugin_real", "plugin_presets", "plugin_descriptions"]

# Runs inside one version's engine: copies the settings in, produces one request, prints where the files went.
PRODUCE = r"""
import json, sys
from tidewell.database import Database
from tidewell.engine import Engine
from tidewell import paths
request = json.loads(sys.argv[1])
engine = Engine(Database(paths.database_path()))
engine.save_settings(request["settings"])
engine.produce(2, 3, request["genres"], request["vibe"], background=False, license_filter="any", quality="realistic")
track = engine.list_tracks()[0]
print("RESULT " + json.dumps({"title": track["title"], "files": engine.get_track(track["id"])["versions"][-1]["files"]}))
"""

READ_SETTINGS = r"""
import json
from tidewell.database import Database
from tidewell.engine import Engine
from tidewell import paths
print("SETTINGS " + json.dumps(Engine(Database(paths.database_path())).settings()))
"""


def engine_python(folder: Path) -> Path:
    python = folder / "engine" / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.exists():
        sys.exit(f"No engine environment in {folder} (run Tidewell from that folder once first, so it sets itself up)")
    return python


def run(folder: Path, script: str, argument: str = "", home: Path | None = None) -> str:
    environment = dict(os.environ)
    if home:
        environment["TIDEWELL_HOME"] = str(home)
    result = subprocess.run([str(engine_python(folder)), "-X", "utf8", "-c", script] + ([argument] if argument else []),
                            cwd=folder / "engine", env=environment, capture_output=True, text=True, encoding="utf-8")
    if result.returncode:
        raise RuntimeError(f"{folder.name}: {result.stderr.strip()[-2000:]}")
    return result.stdout


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--old", required=True, type=Path, help="the earlier Tidewell folder (e.g. 0.5.0)")
    parser.add_argument("--new", required=True, type=Path, help="the newer Tidewell folder (e.g. 0.6.0)")
    parser.add_argument("--out", required=True, type=Path, help="where the results go")
    arguments = parser.parse_args()
    output = arguments.out
    output.mkdir(parents=True, exist_ok=True)
    yours = json.loads(next(line for line in run(arguments.new, READ_SETTINGS).splitlines() if line.startswith("SETTINGS "))[9:])
    settings = {key: yours[key] for key in CARRIED if key in yours}
    for label, folder in (("old", arguments.old), ("new", arguments.new)):
        version = next(line for line in (folder / "engine" / "tidewell" / "__init__.py").read_text(encoding="utf-8").splitlines()
                       if line.startswith("__version__")).split("=")[1].strip().strip('"')
        for request in REQUESTS:
            home = Path(tempfile.mkdtemp(prefix=f"tidewell-ab-{version}-"))
            print(f"{version} · {request['name']} …", flush=True)
            try:
                stdout = run(folder, PRODUCE, json.dumps({**request, "settings": settings}), home)
                result = json.loads(next(line for line in stdout.splitlines() if line.startswith("RESULT "))[7:])
                target = output / request["name"]
                target.mkdir(exist_ok=True)
                shutil.copy2(result["files"]["wav"], target / f"{version} - {result['title']}.wav")
                if result["files"].get("rights_file"):
                    shutil.copy2(result["files"]["rights_file"], target / f"{version} - {result['title']} - rights.txt")
                print(f"  done: {result['title']}", flush=True)
            except Exception as error:  # noqa: BLE001 - one failed request shouldn't stop the others
                print(f"  failed: {error}", flush=True)
            finally:
                shutil.rmtree(home, ignore_errors=True)
    print(f"Results in {output}")


if __name__ == "__main__":
    main()
