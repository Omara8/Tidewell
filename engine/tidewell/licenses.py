"""Licence records and the rights sheet.

Every sound source Tidewell offers carries a licence record: its tier (Free, Free with credit, Paid), the licence's
name and link, where the licence was read (the file inside the repository at the pinned commit, or the maker's
page), the exact clause the tier rests on, and the date it was checked. A finished track gets the strictest tier
among the sounds it used, and a rights sheet listing every sound with its record, so the listener can see why.

Records for the listener's own plugins and libraries come from what they set in Settings (their tier and credit
line); Tidewell can't read a licence it was never shown.
"""

from __future__ import annotations

from . import libraries

CHECKED = "2026-11-27"

# The standard clause each licence's tier rests on (exact words from the licence text).
STANDARD = {
    "CC0 1.0": ("https://creativecommons.org/publicdomain/zero/1.0/",
                "for any purpose whatsoever, including without limitation commercial, advertising or promotional purposes"),
    "Public domain": ("", ""),
    "Unlicense (public domain)": ("https://unlicense.org", "for any purpose, commercial or non-commercial"),
    "CC BY 3.0": ("https://creativecommons.org/licenses/by/3.0/", "to Reproduce the Work, to incorporate the Work into one or more Collections"),
    "CC BY 4.0": ("https://creativecommons.org/licenses/by/4.0/", "reproduce and Share the Licensed Material, in whole or in part"),
    "CC Sampling Plus 1.0": ("https://creativecommons.org/licenses/sampling+/1.0/", ""),
    "Samples CC BY 4.0; music made with it CC0": ("https://creativecommons.org/publicdomain/zero/1.0/", ""),
}

RECORDINGS_CHECKED = "2026-11-29"  # the built-in rain and ocean recordings' Freesound pages

TIER_MEANING = {
    "free": "You may sell and publish music made with it; no credit needed.",
    "credit": "You may sell and publish music made with it, as long as you credit it with the line below.",
    "license": "You need your own licence for it; music made with it follows that licence's terms.",
    "noncommercial": "Retired tag from before 0.6.0: music made with it can't be sold.",
}

# Sounds that aren't downloaded libraries.
BUILT_IN = {
    "soundfont": {
        "source": "GeneralUser GS v2.0.3 by S. Christian Collins (Tidewell's standard sounds)", "tier": "free",
        "license": "GeneralUser GS License v2.0", "url": "https://www.schristiancollins.com/generaluser.php",
        "where": "assets/soundfonts/GeneralUser-GS-LICENSE.txt",
        "clause": "You may use GeneralUser GS without restriction for your own music creation, private or commercial.",
    },
    "martin": {
        "source": "Martin HD28 samples by Jeff Learman (from the Discord SFZ GM bank), built into Tidewell", "tier": "free",
        "license": "CC0 1.0", "url": "https://creativecommons.org/publicdomain/zero/1.0/",
        "where": "assets/sfz/martin-hd28/LICENSE.txt",
        "clause": "Music made with these samples may be sold, with no credit needed.",
    },
    "tidewell": {
        "source": "Made by Tidewell itself in code (no recordings)", "tier": "free",
        "license": "Part of Tidewell", "url": "", "where": "Tidewell's own code",
        "clause": "Tidewell's own sounds carry no conditions on the music you make.",
    },
    "rain": {
        "source": "\"Rain.wav\" by idomusics (Freesound), a real recording built into Tidewell", "tier": "free",
        "license": "CC0 1.0", "url": "https://freesound.org/people/idomusics/sounds/518863/",
        "where": "assets/recordings/LICENSE.txt",
        "clause": "You can copy, modify, distribute and perform the sound, even for commercial purposes, all without the need of asking permission to the author.",
    },
    "ocean_waves": {
        "source": "\"Waves from the sea on the beach in Punta Allen\" by Félix Blume (Freesound), a real recording built into Tidewell", "tier": "free",
        "license": "CC0 1.0", "url": "https://freesound.org/people/felix.blume/sounds/328313/",
        "where": "assets/recordings/LICENSE.txt",
        "clause": "You can copy, modify, distribute and perform the sound, even for commercial purposes, all without the need of asking permission to the author.",
    },
    "rooms": {
        "source": "IM Reverbs room recordings by Aleksey Vaneev (Voxengo)", "tier": "free",
        "license": "Voxengo free impulse responses licence", "url": "https://www.voxengo.com/impulses/",
        "where": "https://www.voxengo.com/impulses/",
        "clause": "Permission is granted to anyone to use these impulse files royalty-free for any purpose, including commercial usage.",
    },
}


def library_record(library: libraries.Library) -> dict:
    """The licence record of a downloadable library."""
    url, clause = STANDARD.get(library.license_name, ("", ""))
    commit = library.raw_base.rstrip("/").rsplit("/", 1)[-1]
    return {
        "source": f"{library.name} by {library.by}", "tier": library.tag, "license": library.license_name, "url": url,
        "where": f"{library.source}/blob/{commit}/{library.license_file}", "clause": library.clause or clause,
        "checked": CHECKED, "credit": library.credit,
    }


def own_record(name: str, tag: str, credit: str = "", what: str = "library") -> dict:
    """The record of a plugin or library the listener added: only what they told Tidewell."""
    return {
        "source": f"{name} (your {what})", "tier": libraries.tier(tag), "license": "Set by you in Settings", "url": "",
        "where": "Settings > Sound libraries", "clause": f"You tagged this {what} {libraries.TAGS[libraries.tier(tag)]}.",
        "checked": "", "credit": credit,
    }


def record_for_sound(entry: dict, settings: dict) -> dict:
    """The record for one entry of a track's sound report (see render.pipeline.choose_sounds)."""
    kind = entry.get("kind", "")
    library_id = entry.get("library") or ""
    if kind == "plugin":
        return own_record(entry.get("display", "Plugin"), entry.get("tag", "license"), what="plugin")
    if library_id == "builtin":
        return {**BUILT_IN["martin"], "checked": CHECKED, "credit": ""}
    if library_id.startswith("own_"):
        own = next((item for item in settings.get("own_libraries") or [] if _own_id(item) == library_id), {})
        return own_record(own.get("name", entry.get("display", "Library")), own.get("tag", entry.get("tag", "license")), own.get("credit", ""))
    library = libraries.library(library_id) if library_id else None
    if library:
        return library_record(library)
    if kind == "texture" and entry.get("instrument") in ("rain", "ocean_waves"):
        return {**BUILT_IN[entry["instrument"]], "checked": RECORDINGS_CHECKED, "credit": ""}
    if kind in ("texture", "synth"):
        return {**BUILT_IN["tidewell"], "checked": CHECKED, "credit": ""}
    return {**BUILT_IN["soundfont"], "checked": CHECKED, "credit": ""}


def _own_id(own: dict) -> str:
    from . import sound_libraries

    return sound_libraries.own_library_id(own)


def rights_text(title: str, version: int, sounds: list[dict], settings: dict, room: bool = False) -> str:
    """The rights sheet written next to a track's files: its tier, what that means, and every sound's record."""
    tag = libraries.strictest([entry.get("tag", "free") for entry in sounds])
    label = libraries.TAGS.get(tag) or libraries.RETIRED_TAGS.get(tag, tag)
    lines = [f"Rights for \"{title}\" (version {version})", "", f"Tier: {label}", TIER_MEANING.get(tag, ""), "",
             "A track's tier is the strictest tier among the sounds it used. Every sound is listed below with the licence",
             "it rests on, so you can check it yourself.", ""]
    credits = []
    for entry in sounds:
        record = record_for_sound(entry, settings)
        lines.append(f"- {entry.get('part', '')}: {entry.get('display', '')}")
        lines.append(f"    Source: {record['source']}")
        lines.append(f"    Tier: {libraries.TAGS.get(record['tier'], record['tier'])} · Licence: {record['license']}" + (f" ({record['url']})" if record["url"] else ""))
        if record["clause"]:
            lines.append(f"    It rests on: \"{record['clause']}\"")
        lines.append(f"    Read from: {record['where']}" + (f" · checked {record['checked']}" if record.get("checked") else ""))
        if record.get("credit") and record["credit"] not in credits:
            credits.append(record["credit"])
    if room:
        record = BUILT_IN["rooms"]
        lines += ["- Room (reverb): a real room recording", f"    Source: {record['source']}",
                  f"    Tier: Free · Licence: {record['license']} ({record['url']})", f"    It rests on: \"{record['clause']}\"",
                  f"    Read from: {record['where']} · checked {CHECKED}"]
    if credits:
        lines += ["", "Credit lines (put these wherever you publish the track):", *credits]
    return "\n".join(lines) + "\n"


def rights_summary(sounds: list[dict], settings: dict) -> list[dict]:
    """The same records for the track page: one per sound."""
    return [{"part": entry.get("part", ""), "display": entry.get("display", ""), **record_for_sound(entry, settings)} for entry in sounds]
