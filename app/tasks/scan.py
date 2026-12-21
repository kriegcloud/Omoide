from __future__ import annotations

import codecs
import os
import re
import time
import unicodedata
from collections import deque
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

import app.database as db
from app.concurrency import heavy_writer
from app.config import settings
from app.image_limits import apply_pillow_limits
from app.database import safe_commit
from app.logger import logger
from app.models import Blacklist, Media, ProcessingTask
from app.scan_scope import (
    INTERNAL_SKIPPED_DIR_NAMES,
    ScanScope,
    is_internal_skipped_dir,
    resolve_start_dir,
)
from app.utils import generate_thumbnail, process_file, save_thumbnail_image
from .common import _finish_task, _start_task
from .state import (
    clear_task_progress,
    record_task_failure,
    set_task_progress,
)
from app.xmp import import_sidecar, link_derivatives, sidecar_path, sync_sidecar

__all__ = ["run_scan"]

# Per-file work (metadata probes, image decodes, ffmpeg subprocesses) releases
# the GIL, so a small thread pool scales well; DB writes stay single-threaded.
_PROCESS_WORKERS = max(2, min(8, os.cpu_count() or 4))
_PROCESS_BATCH_SIZE = _PROCESS_WORKERS * 4

THUMBNAIL_DIR_NAMES = {
    ".thumbs",
    ".thumbnails",
    "thumb",
    "thumbs",
    "thumbnail",
    "thumbnails",
}
THUMBNAIL_NAME_TOKENS = {"thumb", "thumbs", "thumbnail", "thumbnails"}


def _looks_like_thumbnail(path: Path) -> bool:
    try:
        parts = [part.lower() for part in path.parts]
    except Exception:
        parts = [os.fspath(path).lower()]
    for part in parts[:-1]:
        if part in THUMBNAIL_DIR_NAMES:
            return True

    name = path.stem.lower()
    if not name:
        return False
    tokens = [t for t in re.split(r"[^a-z0-9]+", name) if t]
    if any(token in THUMBNAIL_NAME_TOKENS for token in tokens):
        return True

    def has_affix(value: str, affix: str, is_prefix: bool) -> bool:
        if is_prefix:
            if not value.startswith(affix):
                return False
            if len(value) == len(affix):
                return True
            return not value[len(affix)].isalpha()
        if not value.endswith(affix):
            return False
        if len(value) == len(affix):
            return True
        return not value[-len(affix) - 1].isalpha()

    for affix in ("thumb", "thumbnail"):
        if has_affix(name, affix, True) or has_affix(name, affix, False):
            return True

    return False


# Directories a library scan must never descend into: Omoide's own data
# folder, the freedesktop trash on removable media (.Trash-<uid>, .Trash/<uid>)
# and Windows recycle/system folders. Files a user moved to the trash were
# being re-indexed as "new" and then flagged missing at their old path.
_SKIPPED_DIR_NAMES = INTERNAL_SKIPPED_DIR_NAMES
_is_skipped_dir = is_internal_skipped_dir


def _scan_path_key(value: str | Path) -> str:
    try:
        return os.path.normcase(os.path.abspath(os.fspath(value)))
    except Exception:
        return os.fspath(value)


def _is_text_transport_stream_path(path: Path) -> bool:
    """Recognize text using the ambiguous .ts extension with a bounded read.

    TypeScript sources and declarations share their extension with MPEG
    transport streams. Reject only confidently textual content; unreadable,
    empty and binary files still reach normal processing and issue reporting.
    Names (including .d.ts) alone do not establish the content type.
    """
    if path.suffix.lower() != ".ts":
        return False
    try:
        # Avoid opening special files such as FIFOs during discovery.
        if not path.is_file():
            return False
        with path.open("rb") as stream:
            data = stream.read(8193)
    except OSError:
        return False
    if not data:
        return False
    sample = data[:8192]
    # Preserve recognizable TS (188), M2TS (192) and RS-coded TS (204)
    # packet framing even if a stream happens to have printable payloads.
    for packet_size in (188, 192, 204):
        for offset in range(min(packet_size, len(sample))):
            if offset + 2 * packet_size < len(sample) and all(
                sample[offset + n * packet_size] == 0x47 for n in range(3)
            ):
                return False
    try:
        # An incomplete UTF-8 character at the sample boundary is not evidence
        # of binary content. A BOM is common in source files and is stripped.
        text = codecs.getincrementaldecoder("utf-8-sig")().decode(
            sample, final=len(data) <= 8192
        )
    except UnicodeDecodeError:
        return False
    return bool(text) and all(
        char.isprintable()
        or char in "\t\r\n\f"
        or unicodedata.category(char) in {"Cf", "Zl", "Zp"}
        for char in text
    )


def _walk_media_candidates(
    media_dirs: Iterable[Path],
    allowed_suffixes: frozenset[str],
    *,
    skip_thumbnails: bool,
    on_error: Callable[[OSError], None] | None = None,
    scope: ScanScope | None = None,
    settled_before: float | None = None,
) -> Iterator[Path]:
    """Yield media files under ``media_dirs`` that the scan scope admits.

    Symlinks are never followed. With a scope, the walk starts at its include
    folders (or the root) and prunes excluded folders and name patterns.

    Hidden directories are skipped: they hold app metadata (``.omoide``) or
    sync-tool internals like Syncthing's ``.stversions``, whose old file
    versions would otherwise be imported as duplicates. With
    ``settled_before``, files modified after that time are skipped too, as
    they may still be mid-transfer; the next scan picks them up.
    """
    scope = scope or ScanScope()

    def on_walk_error(err: OSError) -> None:
        logger.warning(
            "Scan walk error in %s: %s", err.filename or "unknown", err
        )
        if on_error is not None:
            on_error(err)

    start_folders = scope.start_folders()
    for media_dir in media_dirs:
        for start_parts in start_folders:
            start_dir = resolve_start_dir(Path(media_dir), start_parts)
            if start_dir is None:
                continue
            if '.beep-originals' in start_dir.parts:
                continue
            for root, dirs, files in os.walk(
                start_dir,
                topdown=True,
                followlinks=False,
                onerror=on_walk_error,
            ):
                root_path = Path(root)
                try:
                    root_parts = root_path.relative_to(Path(media_dir)).parts
                except ValueError:
                    root_parts = ()
                safe_dirs: list[str] = []
                for dirname in dirs:
                    if dirname.startswith('.'):
                        continue
                    if scope.is_excluded((*root_parts, dirname)):
                        continue
                    try:
                        if (root_path / dirname).is_symlink():
                            logger.debug(
                                "Skipping symlinked media directory: %s",
                                root_path / dirname,
                            )
                            continue
                    except OSError as exc:
                        if exc.filename is None:
                            exc.filename = os.fspath(root_path / dirname)
                        on_walk_error(exc)
                        continue
                    safe_dirs.append(dirname)
                dirs[:] = safe_dirs

                for fname in files:
                    suffix = os.path.splitext(fname)[1].lower()
                    if suffix not in allowed_suffixes:
                        continue
                    try:
                        candidate = root_path / fname
                        if candidate.is_symlink():
                            logger.debug(
                                "Skipping symlinked media file: %s", candidate
                            )
                            continue
                    except (OSError, ValueError) as exc:
                        logger.warning(
                            "Skipping %s in %s due to path error: %s",
                            fname,
                            root,
                            exc,
                        )
                        continue
                    if skip_thumbnails and _looks_like_thumbnail(candidate):
                        continue
                    if _is_text_transport_stream_path(candidate):
                        continue
                    if settled_before is not None:
                        try:
                            if candidate.stat().st_mtime > settled_before:
                                logger.debug(
                                    "Skipping %s: still being written.", candidate
                                )
                                continue
                        except OSError as exc:
                            logger.warning(
                                "Skipping %s: unable to stat: %s", candidate, exc
                            )
                            continue
                    yield candidate


def run_scan(task_id: str) -> None:
    apply_pillow_limits(settings.scan.max_image_pixels)
    discovery_update_batch = 200
    discovery_update_interval = 2.0
    media_dirs = [base for base, _ in settings.general.resolved_media_dirs()]
    allowed_suffixes = frozenset(
        settings.scan.VIDEO_SUFFIXES + settings.scan.IMAGE_SUFFIXES
    )

    with Session(db.engine) as sess:
        task = sess.get(ProcessingTask, task_id)
        if not task:
            logger.error("Task %s not found.", task_id)
            return
        if not _start_task(sess, task):
            return
        set_task_progress(task_id, current_step="indexing", current_item=None)

    counts = {
        "discovered": 0, "indexed": 0, "skipped": 0,
        "metadata_failures": 0, "thumbnail_failures": 0,
        "blacklisted": 0, "already_indexed": 0, "insertion_failures": 0,
        "missing_before_indexing": 0, "missing_during_thumbnail": 0,
        "unreadable_directory_count": 0, "failure_count": 0,
    }
    failure_samples: deque[dict[str, str]] = deque(maxlen=500)
    unreadable_dirs: deque[str] = deque(maxlen=500)

    def record_failure(path: str, reason: str) -> None:
        counts["failure_count"] += 1
        failure_samples.append({"path": path, "reason": reason})
        record_task_failure(task_id, path, reason)

    def persist_counts(task: ProcessingTask) -> None:
        task.result = {
            **(task.result or {}), **counts,
            # Legacy consumers used new_files for the discovery candidate count.
            "new_files": counts["discovered"],
            "attempted": counts["indexed"] + counts["skipped"],
            "remaining": counts["discovered"] - counts["indexed"] - counts["skipped"],
            "unreadable_dirs": list(unreadable_dirs),
            "failure_samples": list(failure_samples),
        }

    def file_is_missing(path: str | Path) -> bool:
        try:
            Path(path).stat()
        except FileNotFoundError:
            return True
        except OSError:
            pass
        return False

    new_files: list[Path] = []
    existing_paths: set[str] = set()
    missing_candidates: dict[str, int] = {}

    with Session(db.engine) as sess:
        blacklisted_paths = {
            _scan_path_key(path) for path in sess.exec(select(Blacklist.path)).all()
        }
        try:
            for d in media_dirs:
                try:
                    prefix = os.fspath(Path(d).resolve())
                except Exception:
                    prefix = os.fspath(Path(d))
                lo = prefix
                hi = prefix + "\uffff"
                try:
                    rows = sess.exec(
                        select(
                            Media.id,
                            Media.path,
                            Media.missing_since,
                            Media.missing_confirmed,
                            Media.xmp_state,
                        ).where(Media.path >= lo, Media.path < hi)
                    ).all()
                    for media_id, p, missing_since, missing_confirmed, xmp_state in rows:
                        path_key = _scan_path_key(p)
                        existing_paths.add(path_key)
                        if missing_since is not None or missing_confirmed:
                            missing_candidates[path_key] = media_id
                        if not settings.general.write_xmp_sidecars:
                            try:
                                sidecar = sidecar_path(p)
                                state = xmp_state or {}
                                if not sidecar.is_file() or (
                                    state.get("stamp") == str(sidecar.stat().st_mtime_ns)
                                    and state.get("path") == str(sidecar)
                                ):
                                    continue
                            except OSError as exc:
                                logger.warning("Cannot stat XMP for %s: %s", p, exc)
                                continue
                        media = sess.get(Media, media_id)
                        import_ok = True
                        try:
                            with sess.begin_nested():
                                import_sidecar(sess, media)
                        except Exception as exc:
                            import_ok = False
                            logger.warning("Cannot import XMP for %s: %s", p, exc)
                        try:
                            with sess.begin_nested():
                                if import_ok and Path(media.path).is_file():
                                    sync_sidecar(sess, media)
                        except Exception as exc:
                            logger.warning("Cannot export XMP for %s: %s", p, exc)
                except Exception:
                    pass
        except Exception:
            pass

        task = sess.get(ProcessingTask, task_id)
        since_update = 0
        next_total_update = time.monotonic() + discovery_update_interval
        recovered_ids: set[int] = set()

        def on_unreadable_dir(err: OSError) -> None:
            # A media root that answers EIO (stale mount) or EACCES walks as
            # empty; without this the scan reports a clean "0 new files".
            directory = err.filename or "unknown"
            unreadable_dirs.append(os.fspath(directory))
            counts["unreadable_directory_count"] += 1
            record_failure(os.fspath(directory), "Unreadable directory: " + str(err))

        for path in _walk_media_candidates(
            media_dirs,
            allowed_suffixes,
            skip_thumbnails=settings.scan.skip_thumbnails_on_scan,
            on_error=on_unreadable_dir,
            scope=ScanScope.from_settings(settings.scan),
            settled_before=time.time() - settings.scan.file_settle_seconds,
        ):
            spath = os.fspath(path)
            path_key = _scan_path_key(spath)
            if path_key in blacklisted_paths:
                continue
            candidate_id = missing_candidates.pop(path_key, None)
            if candidate_id is not None:
                recovered_ids.add(candidate_id)
            if path_key in existing_paths:
                continue
            new_files.append(path)
            counts["discovered"] = len(new_files)
            existing_paths.add(path_key)
            since_update += 1
            if (
                since_update >= discovery_update_batch
                or time.monotonic() >= next_total_update
            ):
                task.total = len(new_files)
                persist_counts(task)
                sess.add(task)
                safe_commit(sess)
                sess.refresh(task, attribute_names=["status"])
                if task.status in {"cancelled", "interrupted"}:
                    clear_task_progress(task_id)
                    return
                since_update = 0
                next_total_update = time.monotonic() + discovery_update_interval
        if recovered_ids:
            sess.exec(
                update(Media)
                .where(Media.id.in_(tuple(recovered_ids)))
                .values(missing_since=None, missing_confirmed=False)
            )

        task.total = len(new_files)
        persist_counts(task)
        logger.info("Found %s new files!", len(new_files))
        sess.add(task)
        safe_commit(sess)

    if not new_files:
        with Session(db.engine) as sess:
            link_derivatives(sess)
            task = sess.get(ProcessingTask, task_id)
            persist_counts(task)
            safe_commit(sess)
            _finish_task(sess, task, "completed")
        clear_task_progress(task_id)
        logger.info("No new files to process. Scan finished.")
        return

    def is_cancelled() -> bool:
        with Session(db.engine) as s:
            t = s.get(ProcessingTask, task_id)
            return not t or t.status in {"cancelled", "interrupted"}

    def process_candidate(filepath: Path):
        logger.debug("Parsing: %s", filepath)
        set_task_progress(
            task_id,
            current_item=os.fspath(filepath),
            current_step="processing",
        )
        try:
            return process_file(filepath)
        except Exception as exc:
            logger.exception("Metadata extraction failed for %s", filepath)
            return None, None, str(exc)

    def create_thumbnail(item) -> tuple[str | None, str | None]:
        media_obj, thumb_img = item
        try:
            if thumb_img is not None:
                thumb, thumb_error = save_thumbnail_image(media_obj, thumb_img)
                thumb_img.close()
                if thumb:
                    return thumb, thumb_error
            # Videos, plus images whose in-memory thumbnail failed: use the
            # full pipeline (ffmpeg / re-decode with HEIC fallbacks).
            return generate_thumbnail(media_obj)
        except Exception as exc:  # pragma: no cover - defensive safeguard
            logger.exception(
                "Unexpected error thumbnailing %s: %s", media_obj.path, exc
            )
            return None, f"Unexpected error generating thumbnail: {exc}"

    with heavy_writer(name="scan", cancelled=is_cancelled) as acquired:
        if not acquired:
            clear_task_progress(task_id)
            return
        with Session(db.engine) as sess:
            task = sess.get(ProcessingTask, task_id)
            processed = task.processed or 0

            set_task_progress(
                task_id, current_step="processing", current_item=None
            )

            with ThreadPoolExecutor(max_workers=_PROCESS_WORKERS) as pool:
                for start in range(0, len(new_files), _PROCESS_BATCH_SIZE):
                    sess.refresh(task, attribute_names=["status"])
                    if task.status in {"cancelled", "interrupted"}:
                        logger.info("Scan stopped.")
                        break

                    batch = new_files[start : start + _PROCESS_BATCH_SIZE]

                    # Metadata, phash and thumbnail decoding run in parallel;
                    # all DB access stays on this thread.
                    results = list(pool.map(process_candidate, batch))

                    # Reserve this write transaction and check admission
                    # again after slow I/O. Blacklist writers are serialized
                    # with the following check and inserts.
                    admitted = sess.exec(
                        update(ProcessingTask)
                        .where(ProcessingTask.id == task_id, ProcessingTask.status == "running")
                        .values(processed=processed)
                    ).rowcount
                    if not admitted:
                        sess.rollback()
                        for _, thumb_img, _ in results:
                            if thumb_img is not None:
                                thumb_img.close()
                        break
                    blacklisted_paths = {
                        _scan_path_key(path)
                        for path in sess.exec(select(Blacklist.path)).all()
                    }

                    pending = []
                    for filepath, (media_obj, thumb_img, process_error) in zip(
                        batch, results
                    ):
                        processed += 1
                        if _scan_path_key(filepath) in blacklisted_paths:
                            counts["skipped"] += 1
                            counts["blacklisted"] += 1
                            if thumb_img is not None:
                                thumb_img.close()
                            continue
                        if not media_obj:
                            if thumb_img is not None:
                                thumb_img.close()
                            counts["skipped"] += 1
                            counts["metadata_failures"] += 1
                            missing = file_is_missing(filepath)
                            counts["missing_before_indexing"] += int(missing)
                            reason = (
                                process_error
                                or "Failed to extract media metadata."
                            )
                            logger.warning(
                                "Skipping %s due to processing error: %s",
                                filepath,
                                reason,
                            )
                            label = "Missing before indexing" if missing else "Metadata extraction failed"
                            record_failure(os.fspath(filepath), f"{label}: {reason}")
                            continue
                        try:
                            with sess.begin_nested():
                                sess.add(media_obj)
                                sess.flush()
                                try:
                                    with sess.begin_nested():
                                        import_sidecar(sess, media_obj)
                                except Exception as exc:
                                    logger.warning("Cannot import XMP for %s: %s", filepath, exc)
                        except IntegrityError as exc:
                            if thumb_img is not None:
                                thumb_img.close()
                            counts["skipped"] += 1
                            existing_id = sess.exec(select(Media.id).where(Media.path == media_obj.path)).first()
                            if existing_id is not None:
                                counts["already_indexed"] += 1
                            else:
                                counts["insertion_failures"] += 1
                                record_failure(os.fspath(filepath), f"Database insertion failed: {exc.orig}")
                            continue
                        counts["indexed"] += 1
                        pending.append((media_obj, thumb_img))

                    # Thumbnails need the flushed media id; saving prepared
                    # images and running ffmpeg parallelize safely.
                    thumb_results = list(pool.map(create_thumbnail, pending))

                    for (media_obj, _), (thumb, thumb_error) in zip(
                        pending, thumb_results
                    ):
                        if not thumb:
                            reason = (
                                thumb_error or "Failed to generate thumbnail."
                            )
                            logger.warning(
                                "Thumbnail generation failed for %s: %s",
                                media_obj.path,
                                reason,
                            )
                            counts["thumbnail_failures"] += 1
                            missing = file_is_missing(media_obj.path)
                            counts["missing_during_thumbnail"] += int(missing)
                            label = "Missing during thumbnail generation" if missing else "Thumbnail generation failed"
                            record_failure(media_obj.path, f"{label}: {reason}")
                            media_obj.processing_error = reason
                            sess.add(media_obj)
                            continue
                        media_obj.thumbnail_path = thumb
                        sess.add(media_obj)

                    task.processed = processed
                    persist_counts(task)
                    sess.add(task)
                    safe_commit(sess)

            sess.refresh(task)
            link_derivatives(sess)
            task.processed = processed
            persist_counts(task)
            sess.add(task)
            safe_commit(sess)
            _finish_task(sess, task, "completed")
            set_task_progress(task_id, current_step="finalizing", current_item=None)

    clear_task_progress(task_id)
