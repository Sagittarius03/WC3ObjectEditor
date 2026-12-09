"""Build a separate, verified map release without changing the open source map."""
from __future__ import annotations

import os
import math
import logging
import shutil
import sqlite3
import stat
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from .mpq import MPQ

logger = logging.getLogger(__name__)


def _apply_release_info(archive_path: Path, db_path: Path,
                       values: dict[str, str], work: Path) -> None:
    """Write the quick-edit strings into a private w3i for this output only."""
    release_db_path = work / "release-info.sqlite"
    source_db = sqlite3.connect(str(db_path))
    release_db = sqlite3.connect(str(release_db_path))
    try:
        source_db.backup(release_db)
        release_db.execute(
            "UPDATE map_info SET name=?, author=?, description=?, "
            "recommended_players=?, loading_screen_background=?, "
            "loading_screen_path=?, loading_screen_title=?, "
            "loading_screen_subtitle=?, loading_screen_text=? WHERE pk=1",
            (values["name"], values["author"], values["description"],
             values["recommended_players"],
             (0xFFFFFFFF if values.get("loading_screen_background") == -1
              else values.get("loading_screen_background", 0)),
             values.get("loading_screen_path", ""),
             values.get("loading_screen_title", ""),
             values.get("loading_screen_subtitle", ""),
             values.get("loading_screen_text", "")))
        release_db.commit()
        from .db_to_map import build_w3i
        w3i = build_w3i(release_db)
    finally:
        release_db.close()
        source_db.close()
    if not w3i:
        raise RuntimeError("Не удалось сформировать war3map.w3i для релиза.")
    w3i_file = work / "war3map.w3i"
    w3i_file.write_bytes(w3i)
    if not MPQ(archive_path).add(w3i_file, "war3map.w3i", verbose=False):
        raise RuntimeError("Не удалось записать обновлённый w3i в релизную карту.")
    verify_dir = work / "verify_w3i"
    extracted = MPQ(archive_path).extract("war3map.w3i", verify_dir, verbose=False)
    if not extracted or extracted.read_bytes() != w3i:
        raise RuntimeError("Проверка w3i в релизной карте не прошла.")


def _run_optimizer(executable: Path, source: Path, output: Path,
                   options: dict, wine: str) -> None:
    command = [str(executable)]
    if sys.platform.startswith("linux"):
        if not wine:
            raise RuntimeError("Для запуска VXJWTSOPT.exe в Linux укажите Wine в настройках.")
        command = [wine, str(executable)]
    command.append(str(source))
    command.extend(["--do", str(output)])
    if options.get("optimize_map"):
        command.append("--checkmapstuff")
    if options.get("optimize_scripts"):
        command.append("--checkscriptstuff")
    if options.get("protect_map"):
        command.append("--checkcrash")
    command.append("--exit")
    logger.info("Optimizer start: %s (cwd=%s)", executable, executable.parent)
    logger.debug("Optimizer command: %r", command)
    try:
        result = subprocess.run(command, capture_output=True, text=True,
                                errors="replace", timeout=1800, check=False,
                                cwd=str(executable.parent))
    except subprocess.TimeoutExpired as exc:
        logger.exception("Optimizer timed out after 30 minutes")
        raise RuntimeError("Оптимизатор не завершился за 30 минут.") from exc
    logger.info("Optimizer finished: exit_code=%d output_exists=%s",
                result.returncode, output.is_file())
    if result.stdout:
        logger.debug("Optimizer stdout:\n%s", result.stdout[-24000:])
    if result.stderr:
        logger.debug("Optimizer stderr:\n%s", result.stderr[-24000:])
    if result.returncode != 0 or not output.is_file() or output.stat().st_size == 0:
        details = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(details or f"VXJWTSOPT.exe завершился с кодом {result.returncode}.")


def _add_preserved_w3i(archive_path: Path, w3i_path: Path) -> None:
    """Restore the release metadata after optimizers that strip map headers."""
    with archive_path.open("rb") as stream:
        prefix = stream.read(4 * 1024 * 1024)
    mpq_offset = prefix.find(b"MPQ\x1a")
    if mpq_offset >= 0 and len(prefix) >= mpq_offset + 12:
        header_size, archive_size = struct.unpack_from("<II", prefix, mpq_offset + 4)
        logger.info("Optimized MPQ header: offset=%d header_size=%d archive_size=%d",
                    mpq_offset, header_size, archive_size)
        if not 32 <= header_size <= 208:
            logger.warning("Optimizer produced a nonstandard MPQ header (size=%d)",
                           header_size)
    before_mode = stat.S_IMODE(archive_path.stat().st_mode)
    logger.info("Optimized MPQ permissions before restore: %s", oct(before_mode))
    try:
        os.chmod(archive_path, before_mode | stat.S_IWUSR)
    except OSError:
        logger.exception("Could not clear read-only attribute on optimized MPQ")
        raise
    after_mode = stat.S_IMODE(archive_path.stat().st_mode)
    logger.info("Optimized MPQ permissions after restore prep: %s", oct(after_mode))
    archive = MPQ(archive_path)
    current = archive.extract("war3map.w3i", w3i_path.parent / "optimized_w3i",
                              verbose=False)
    if current and current.is_file() and current.read_bytes() == w3i_path.read_bytes():
        logger.info("Optimizer kept release war3map.w3i unchanged")
        return
    logger.warning("Restoring pre-optimizer war3map.w3i to %s", archive_path)
    if archive.add(w3i_path, "war3map.w3i", verbose=False):
        logger.info("Restored war3map.w3i successfully")
        return
    # Optimizers may rewrite the archive with a small hash table. Make room
    # and retry while preserving the edited W3I from our pre-optimizer stage.
    entries = archive.listfile(verbose=False)
    start_size = max(1024, 1 << math.ceil(math.log2(max(2, len(entries) + 16))))
    for size in (start_size, start_size * 2, start_size * 4, start_size * 8):
        rc, stdout, stderr = archive._run(["htsize", str(archive_path), str(size)])
        logger.debug("MPQ htsize retry size=%d rc=%d stdout=%r stderr=%r",
                     size, rc, stdout[-4000:], stderr[-4000:])
        if rc == 0:
            if archive.add(w3i_path, "war3map.w3i", verbose=False):
                logger.info("Restored war3map.w3i after resizing hash table to %d", size)
                return
    raise RuntimeError("Оптимизатор удалил war3map.w3i, а восстановить файл в MPQ не удалось.")


def build_map_release(session, output_map: Path | str, options: dict, *,
                      mix_template: Path | str | None = None,
                      output_mix: Path | str | None = None,
                      wine: str = "") -> tuple[Path, Path | None]:
    """Save, optionally optimize/protect, and optionally split imports to MIX.

    Both output files are new paths; the source map and open session remain intact.
    """
    source_map = Path(session.map_path).resolve()
    map_out = Path(output_map).resolve()
    mix_out = Path(output_mix).resolve() if output_mix else None
    if map_out == source_map:
        raise ValueError("Релизную карту нужно сохранить в отдельный файл.")
    if map_out.exists() or (mix_out and mix_out.exists()):
        raise FileExistsError("Файл назначения уже существует; выберите новые имена.")
    if mix_out and (mix_out == source_map or mix_out == map_out):
        raise ValueError("Пути карты и MIX должны быть разными и не совпадать с исходником.")

    optimizer_path = Path(options.get("optimizer_path") or "").expanduser()
    should_optimize = any(options.get(key) for key in
                          ("optimize_map", "optimize_scripts", "protect_map"))
    if should_optimize and not optimizer_path.is_file():
        raise FileNotFoundError("Не найден VXJWTSOPT.exe. Выберите файл оптимизатора.")
    if bool(options.get("pack_mix")) != bool(mix_out):
        raise ValueError("Для упаковки MIX нужно задать отдельный путь .mix.")
    if options.get("pack_mix") and not mix_template:
        raise FileNotFoundError("Не найден шаблон samples/new.mix для создания MIX.")

    logger.info("Map release started: source=%s output=%s mix=%s",
                source_map, map_out, mix_out)
    logger.info("Release options: optimize_map=%s optimize_scripts=%s protect=%s "
                "pack_mix=%s custom_loading_image=%s",
                options.get("optimize_map"), options.get("optimize_scripts"),
                options.get("protect_map"), options.get("pack_mix"),
                bool(options.get("loading_screen_image")))

    map_out.parent.mkdir(parents=True, exist_ok=True)
    release_warnings: list[str] = []
    with tempfile.TemporaryDirectory(prefix="map_release_", dir=map_out.parent) as name:
        work = Path(name)
        snapshot = work / source_map.name
        edited = work / f"edited{source_map.suffix}"
        only = {"w3i", "w3u", "w3t", "w3b", "w3d", "w3a", "w3h", "w3q"}
        session.save(in_place=False, out_path=snapshot, only=only)
        logger.info("Created release snapshot: %s (%d bytes)", snapshot, snapshot.stat().st_size)

        info = options.get("info", {})
        needs_custom_loading_path = (
            info.get("loading_screen_background") == -1
            or bool(options.get("loading_screen_image")))
        if needs_custom_loading_path:
            with sqlite3.connect(str(session.db_path)) as source_info_db:
                row = source_info_db.execute(
                    "SELECT format_version FROM map_info WHERE pk=1").fetchone()
            if not row or int(row[0] or 0) < 20 or int(row[0]) in (18, 19):
                raise ValueError(
                    "Формат этой карты не поддерживает путь импортированной модели экрана загрузки. "
                    "Сначала сохраните карту в формате W3I 20 или новее.")
        if any(value is not None for value in info.values()):
            _apply_release_info(snapshot, Path(session.db_path), info, work)

        w3i_snapshot = MPQ(snapshot).extract(
            "war3map.w3i", work / "pre_optimizer_w3i", verbose=False)
        if not w3i_snapshot or not w3i_snapshot.is_file() or not w3i_snapshot.stat().st_size:
            raise RuntimeError(
                "В подготовленном снимке карты отсутствует war3map.w3i до запуска оптимизатора.")
        logger.info("Verified pre-optimizer war3map.w3i (%d bytes)",
                    w3i_snapshot.stat().st_size)

        image_path = options.get("loading_screen_image")
        if image_path:
            if info.get("loading_screen_background") != -1:
                raise ValueError("Для изображения выберите режим «Файл импорта».")
            from .loading_screen import create_loading_screen_assets
            model_path = info.get("loading_screen_path", "").strip()
            assets = create_loading_screen_assets(
                image_path, options.get("loading_screen_preset", "1024"), model_path)
            release_mpq = MPQ(snapshot)
            existing_entries = release_mpq.listfile(verbose=False)
            table_size = max(1024, 1 << math.ceil(math.log2(
                max(2, len(existing_entries) + len(assets) + 16))))
            # Imported images add several files at once. Expand the MPQ hash
            # table before inserting them; otherwise MPQEditor can reject a
            # later slice while earlier slices appear to succeed.
            resize_rc, resize_out, resize_err = release_mpq._run(
                ["htsize", str(snapshot), str(table_size)])
            logger.info("Pre-sized MPQ hash table to %d entries (rc=%d, files=%d)",
                        table_size, resize_rc, len(existing_entries))
            if resize_rc != 0:
                logger.warning("MPQ pre-size failed: stdout=%r stderr=%r",
                               resize_out[-4000:], resize_err[-4000:])
            for index, (internal_path, payload) in enumerate(assets.items()):
                staged_asset = work / f"loading_asset_{index}{Path(internal_path).suffix}"
                staged_asset.parent.mkdir(parents=True, exist_ok=True)
                staged_asset.write_bytes(payload)
                added = release_mpq.add(staged_asset, internal_path, verbose=False)
                if not added:
                    # Some existing archives use a smaller or damaged hash
                    # table. Grow it and retry before reporting a real failure.
                    for retry_size in (table_size * 2, table_size * 4, table_size * 8):
                        if release_mpq._run([
                                "htsize", str(snapshot), str(retry_size)])[0] == 0:
                            if release_mpq.add(staged_asset, internal_path,
                                               verbose=False):
                                added = True
                                break
                if not added:
                    raise RuntimeError(
                        f"Не удалось добавить ресурс экрана загрузки: {internal_path}. "
                        "Возможно, MPQEditor не смог увеличить таблицу архива.")

        final_stage = edited if should_optimize else snapshot
        if should_optimize:
            _run_optimizer(optimizer_path.resolve(), snapshot, edited, options, wine)
            try:
                _add_preserved_w3i(edited, w3i_snapshot)
            except RuntimeError as first_error:
                # VXJWTSOPT's script-optimization group can emit a protected
                # MPQ that MPQEditor can read but cannot edit. Retry without
                # that group so the release still contains the exact W3I we
                # prepared, and tell the user that script optimization was
                # skipped rather than silently losing it.
                if not options.get("optimize_scripts") or options.get("protect_map"):
                    raise
                logger.warning(
                    "Could not restore W3I after script optimization; retrying "
                    "without --checkscriptstuff: %s", first_error)
                edited.unlink(missing_ok=True)
                Path(str(edited) + ".j").unlink(missing_ok=True)
                retry_options = dict(options)
                retry_options["optimize_scripts"] = False
                _run_optimizer(optimizer_path.resolve(), snapshot, edited,
                               retry_options, wine)
                try:
                    _add_preserved_w3i(edited, w3i_snapshot)
                except RuntimeError as retry_error:
                    raise RuntimeError(
                        "Оптимизатор сформировал недоступный для записи MPQ "
                        "даже без оптимизации скриптов. Исходная карта не изменена. "
                        f"Повторная ошибка: {retry_error}") from retry_error
                release_warnings.append(
                    "Оптимизация скриптов пропущена: VXJWTSOPT создал архив, "
                    "который MPQEditor не смог изменить. Остальные выбранные "
                    "параметры применены.")

        with MPQ(final_stage) as archive:
            for required in ("war3map.w3i", "war3map.w3e"):
                extracted = archive.extract(required, work / "verify_required", verbose=False)
                if not extracted or not extracted.is_file():
                    stage = "после оптимизатора" if should_optimize else "в снимке карты"
                    raise RuntimeError(f"{stage.capitalize()} отсутствует обязательный файл {required}.")
                logger.info("Verified %s in release stage %s", required, final_stage)

        if options.get("pack_mix"):
            extracted_dir = work / "optimized_contents"
            if not MPQ(final_stage).extract_all(extracted_dir, verbose=False):
                raise RuntimeError("Не удалось прочитать содержимое карты перед упаковкой MIX.")
            from .map_split import create_system_only_map
            create_system_only_map(final_stage, extracted_dir, map_out, mix_out,
                                   mix_template)
        else:
            shutil.copy2(final_stage, map_out)
            with MPQ(map_out) as archive:
                if not archive.listfile(verbose=False):
                    map_out.unlink(missing_ok=True)
                    raise RuntimeError("Не прошла проверка MPQ релизной карты.")
    return map_out, mix_out, release_warnings
