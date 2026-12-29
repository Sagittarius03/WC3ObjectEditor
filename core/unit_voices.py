"""Resolve object-editor unitSound sets to the installed game's acknowledgement lines."""

import re
import sqlite3
from collections import defaultdict
from contextlib import ExitStack, closing
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

from core.map_db import find_template_db
from core.mpq import MPQ, open_mpyq_archive
from core.object_db import GROUP_LABELS
from core.voice_reference import PRIORITY, game_clips
from importers.assemble_slk import parse_slk
from utils.metadata_labels import object_name

RACES = {
    "human": "Alliance",
    "orc": "Horde",
    "undead": "Undead",
    "nightelf": "Night Elves",
    "naga": "Naga",
    "demon": "Demons",
    "creeps": "Creeps",
    "commoner": "Civilians",
    "critters": "Critters",
    "other": "Other",
}
ACK = re.compile(
    r"(What|YesAttack|Yes|Ready|Pissed|Warcry|Death|Attack|Move)$", re.IGNORECASE
)


@dataclass(frozen=True)
class UnitVoice:
    rawcode: str
    race: str
    label: str
    art: str
    sound: str
    clips: tuple


def race_label(race, lang):
    if lang == "en":
        return RACES.get(race, "Other")
    if race == "commoner":
        return "Мирные жители"
    return GROUP_LABELS.get(race, "Другое")


def name_for_unit(name, proper, campaign, comment, sound, lang):
    localized = object_name(name)
    if str(campaign) == "1" and object_name(proper):
        localized = object_name(proper).split(",")[0]
    if lang == "en" and re.search("[а-яё]", localized, re.IGNORECASE):
        label = object_name(comment) or sound
        label = re.sub(r"^Hero(?=[A-Z])", "", label)
        localized = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", label)
        localized = localized[:1].upper() + localized[1:]
    return re.sub(r"\|c[0-9a-f]{8}|\|r", "", localized or sound, flags=re.IGNORECASE)


def unit_rows(db, sets, lang):
    rows = []
    with closing(
        sqlite3.connect(Path(db).resolve().as_uri() + "?mode=ro", uri=True)
    ) as con:
        for oid, name, proper, campaign, comment, art, race, sound in con.execute(
            'SELECT object_id,name,Propernames,campaign,"comment(s)",Art,race,unitSound FROM unit WHERE _level=1'
        ):
            clips = sets.get(str(sound).casefold())
            if not clips:
                continue
            label = name_for_unit(name, proper, campaign, comment, sound, lang)
            rows.append(
                UnitVoice(
                    oid,
                    race if race in RACES else "other",
                    label,
                    object_name(art).split(",")[0],
                    sound,
                    tuple(clips),
                )
            )
    return sorted(
        rows, key=lambda u: (list(RACES).index(u.race), u.label.casefold(), u.rawcode)
    )


def sound_sets(rows, locate):
    sets = defaultdict(dict)
    for row in rows:
        name = row.get("SoundName", "")
        action = ACK.search(name)
        if not action:
            continue
        key = name[: action.start()].casefold()
        base = row.get("DirectoryBase", "").replace("/", "\\").rstrip("\\")
        for filename in row.get("FileNames", "").split(","):
            path = base + "\\" + filename.strip()
            parts = path.split("\\")
            if not path.lower().endswith((".wav", ".mp3")) or any(
                not p.isprintable()
                or p in ("", ".", "..")
                or any(c in p for c in ':/*?"<>|[]')
                for p in parts
            ):
                continue
            if archive := locate(path):
                sets[key][path.casefold()] = (action[0], path, archive)
    return {key: tuple(group.values()) for key, group in sets.items()}


@lru_cache(maxsize=1)
def load_sets(files):
    paths = sorted(
        [Path(path) for path, _ in files],
        key=lambda p: (
            PRIORITY.index(p.name.lower())
            if p.name.lower() in PRIORITY
            else len(PRIORITY)
        ),
    )
    with ExitStack() as stack, TemporaryDirectory() as directory:
        archives = []
        for p in paths:
            try:
                archives.append((p, stack.enter_context(open_mpyq_archive(p))))
            except (OSError, ValueError, RuntimeError):
                continue

        def locate(name):
            return next(
                (p for p, a in archives if a.get_hash_table_entry(name) is not None),
                None,
            )

        table = r"UI\SoundInfo\UnitAckSounds.slk"
        for p, a in archives:
            if a.get_hash_table_entry(table) is None:
                continue
            file = MPQ(p).extract(table, directory, verbose=False)
            if file:
                rows, _ = parse_slk(file)
                sets = sound_sets(rows, locate)
                if sets:
                    return sets
    # Some classic distributions expose a listfile but no acknowledgement table.
    sets = defaultdict(list)
    for unit, path, archive in game_clips(paths):
        sets[unit.casefold()].append((unit, path, archive))
    return sets


def unit_catalogue(paths, lang, db=None):
    if not paths:
        return []
    db = db or find_template_db()
    if not db:
        raise ValueError("Не найдена база стандартных объектов WC3.")
    sets = load_sets(tuple((str(p), Path(p).stat().st_mtime_ns) for p in paths))
    return unit_rows(db, sets, lang)


def map_units(units, db):
    if db is None:
        return units
    sets = {u.sound.casefold(): u.clips for u in units}
    indexed = {u.rawcode: u for u in units}
    for row in db.list_modified_standard("unit") + db.list_custom("unit"):
        oid = row.object_id
        indexed.pop(oid, None)
        sound = str(db.effective_value("unit", oid, "usnd") or "")
        clips = sets.get(sound.casefold())
        if clips:
            race = db.effective_value("unit", oid, "urac")
            indexed[oid] = UnitVoice(
                oid,
                race if race in RACES else "other",
                row.display_name,
                row.icon_path,
                sound,
                clips,
            )
    return sorted(
        indexed.values(),
        key=lambda u: (list(RACES).index(u.race), u.label.casefold(), u.rawcode),
    )
