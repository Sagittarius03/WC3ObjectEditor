#!/usr/bin/env python3
"""
launcher.py — единая точка входа для работы с картой WarCraft III.

Подкоманды:
    init             — создать/пересоздать БД (схема + справочники)
    meta             — залить metadata из meta/*.slk
    objects          — залить SLK+text+text2 в объектные таблицы
    localize         — применить WorldEditStrings к display_name
    choices          — заполнить field_choice + editor_spec (v5)
    import-map       — карта → SQLite
    export-map       — SQLite → карта
    full             — init + meta + objects + localize + choices + import-map

Примеры:
    python launcher.py full     --map map.w3x --db wc3_metadata.db
    python launcher.py import-map --map map.w3x --db wc3_metadata.db
    python launcher.py export-map --map map.w3x --db wc3_metadata.db
    python launcher.py export-map --map map.w3x --db wc3_metadata.db --in-place
    python launcher.py choices --db wc3_metadata.db
"""
from __future__ import annotations
import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _find_data_dir(name: str) -> Path:
    for cand in (HERE / "data" / name, HERE / name):
        if cand.exists():
            return cand
    return HERE / "data" / name


def _run_init(args):
    from init_db import init_db
    init_db(args.db, reset=args.reset)


def _run_meta(args):
    from parse_all import main as parse_all
    parse_all(Path(args.folder), args.db)


def _run_objects(args):
    from parse_object_data import main as parse_objects
    parse_objects(args.db, args.slk, args.text, args.text2)


def _run_localize(args):
    from parse_worldedit_strings import main as localize
    localize(args.db)


def _run_choices(args):
    from fill_choices import main as fill
    fill(args.db)


def _run_import_map(args):
    from map_to_db import import_map
    import_map(args.map, args.db, args.work, args.verbose)


def _run_export_map(args):
    from db_to_map import export_map
    only = None
    if args.only:
        only = {x.strip().lower() for x in args.only.split(",") if x.strip()}
    if args.in_place:
        export_map(args.map, args.db, out_path=args.map,
                   only=only, verbose=args.verbose)
    else:
        export_map(args.map, args.db, out_path=args.out,
                   only=only, verbose=args.verbose)


def _run_full(args):
    db = Path(args.db)
    fresh = not db.exists() or args.reset
    print(f"\n=== 1/5 init_db  (reset={fresh}) ===")
    from init_db import init_db
    init_db(str(db), reset=fresh)

    if not args.skip_meta:
        print("\n=== 2/5 parse_all (metadata SLK) ===")
        from parse_all import main as parse_all
        parse_all(Path(args.meta_folder), str(db))

        print("\n=== 3/5 parse_object_data (SLK/TXT) ===")
        from parse_object_data import main as parse_objects
        parse_objects(str(db), args.slk_folder,
                      args.text_folder, args.text2_folder)

        print("\n=== 4/5 localize (WES) ===")
        from parse_worldedit_strings import main as localize
        localize(str(db))
    else:
        print("\n=== 2-4/5 (пропущено) ===")

    print("\n=== 5/5 fill_choices (field_choice + editor_spec) ===")
    from fill_choices import main as fill
    fill(str(db))

    print("\n=== import-map ===")
    from map_to_db import import_map
    import_map(args.map, str(db), args.work, args.verbose)


def build_parser():
    ap = argparse.ArgumentParser(
        prog="launcher.py",
        description="Единая точка входа для работы с картой WC3.",
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init", help="Создать/пересоздать БД")
    p.add_argument("--db", default=str(HERE.parent / "wc3_metadata.db"))
    g = p.add_mutually_exclusive_group()
    g.add_argument("--reset", action="store_true")
    g.add_argument("--no-reset", action="store_true")
    p.set_defaults(func=_run_init, reset=True)

    p = sub.add_parser("meta", help="Залить metadata из meta/*.slk")
    p.add_argument("--db", default=str(HERE.parent / "wc3_metadata.db"))
    p.add_argument("--folder", default=str(HERE / "meta"))
    p.set_defaults(func=_run_meta)

    p = sub.add_parser("objects", help="Залить SLK/TXT в объектные таблицы")
    p.add_argument("--db", default=None)
    p.add_argument("--slk", default=None)
    p.add_argument("--text", default=None)
    p.add_argument("--text2", default=None)
    p.set_defaults(func=_run_objects)

    p = sub.add_parser("localize", help="WES → display_name")
    p.add_argument("--db", default=str(HERE.parent / "wc3_metadata.db"))
    p.set_defaults(func=_run_localize)

    p = sub.add_parser("choices", help="field_choice + editor_spec (v5)")
    p.add_argument("--db", default=str(HERE.parent / "wc3_metadata.db"))
    p.set_defaults(func=_run_choices)

    p = sub.add_parser("import-map", help="Карта → SQLite")
    p.add_argument("--map", required=True)
    p.add_argument("--db", required=True)
    p.add_argument("--work", default=None)
    p.add_argument("-v", "--verbose", action="store_true")
    p.set_defaults(func=_run_import_map)

    p = sub.add_parser("export-map", help="SQLite → карта")
    p.add_argument("--map", required=True)
    p.add_argument("--db", required=True)
    p.add_argument("--out", default=None)
    p.add_argument("--in-place", action="store_true")
    p.add_argument("--only", default=None)
    p.add_argument("-v", "--verbose", action="store_true")
    p.set_defaults(func=_run_export_map)

    p = sub.add_parser("full",
                       help="init + meta + objects + localize + choices + import-map")
    p.add_argument("--map", required=True)
    p.add_argument("--db", required=True)
    p.add_argument("--work", default=None)
    p.add_argument("--reset", action="store_true")
    p.add_argument("--skip-meta", action="store_true")
    p.add_argument("--meta-folder", default=str(_find_data_dir("meta")))
    p.add_argument("--slk-folder", default=str(_find_data_dir("slk")))
    p.add_argument("--text-folder", default=str(_find_data_dir("text")))
    p.add_argument("--text2-folder", default=str(_find_data_dir("text2")))
    p.add_argument("-v", "--verbose", action="store_true")
    p.set_defaults(func=_run_full)

    return ap


def main(argv=None):
    ap = build_parser()
    args = ap.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()