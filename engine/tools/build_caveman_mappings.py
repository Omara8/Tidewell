"""Builds Tidewell's Caveman Cosmonaut programs (library_mappings/Programs/tidewell-caveman-*.sfz) from the
library's own presets.

Caveman Cosmonaut (Karoryfer Samples, CC0) is one synth program (Programs/main.sfz) whose sound is set by MIDI
controllers; its presets (Presets/com.plogue.Aria/*.ariax) are lists of controller values for the Sforzando player.
sfizz doesn't read those presets, so each Tidewell program is main.sfz with its <control> defaults replaced by one
preset's values. Run it from a checkout of the library at the pinned commit:

    python tools/build_caveman_mappings.py /path/to/karoryfer.caveman-cosmonaut
"""

from __future__ import annotations

import re
import sys
import xml.etree.ElementTree as ElementTree
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tidewell import libraries  # noqa: E402


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def main() -> None:
    checkout = Path(sys.argv[1])
    program = (checkout / "Programs" / "main.sfz").read_text(encoding="utf-8")
    control_end = program.index("<global>")
    head = program[:control_end].splitlines()
    labels = [line for line in head if line.strip().startswith("label_cc")]
    # The program's own defaults; a preset only lists the controllers it changes.
    defaults = {int(match.group(1)): int(match.group(2)) for match in (re.match(r"\s*set_cc(\d+)=(\d+)", line) for line in head) if match}
    out = libraries.MAPPINGS / "Programs"
    out.mkdir(parents=True, exist_ok=True)
    for preset in sorted((checkout / "Presets" / "com.plogue.Aria").glob("*.ariax")):
        name = preset.stem.replace("Caveman Cosmonaut ", "")
        values = {int(item.get("id")): round(float(item.get("value")) * 127) for item in ElementTree.parse(preset).getroot().iter("Param")}
        merged = {**defaults, **values}
        control = "\n".join(labels + [f"set_cc{cc}={value}" for cc, value in sorted(merged.items())])
        text = (f"// Tidewell's program for Caveman Cosmonaut by Karoryfer Samples (CC0 1.0): the library's own main.sfz with\n"
                f"// the controller values of its \"{name}\" preset ({preset.name}).\n\n<control>\n{control}\n\n" + program[control_end:])
        (out / f"tidewell-caveman-{slug(name)}.sfz").write_text(text, encoding="utf-8")
        print(f"tidewell-caveman-{slug(name)}.sfz: {len(values)} controller values")


if __name__ == "__main__":
    main()
