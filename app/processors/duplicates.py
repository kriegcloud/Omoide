from fastapi import HTTPException
from sqlmodel import Session, select, delete, update
import app.database as db
from app.logger import logger
from app.models import (
    Media,
    ProcessingTask,
    DuplicateGroup,
    DuplicateMedia,
    Blacklist,
    DuplicateIgnore,
)
from sqlalchemy import func
from datetime import datetime, timezone
from app.config import settings
from app.config.schema import DuplicateHandlingRule, DuplicateKeepRule
from app.records import delete_file, delete_record
import imagehash
import numpy as np


def image_hash_pairs(hashes: np.ndarray, threshold: int):
    """Yield all index pairs within radius using exact pigeonhole bands.

    Store O(N * (radius + 1)) band entries, never an N-by-N distance matrix.
    Candidates are verified in bounded vector batches. A radius >= 64 matches
    everything; practical pHash radii are 0--8.
    """
    if threshold < 0:
        return
    hashes = np.asarray(hashes, dtype=np.uint64)
    bands = min(threshold + 1, 64)
    widths = [64 // bands + (i < 64 % bands) for i in range(bands)]
    indexes = [{} for _ in widths]
    for i, value in enumerate(hashes):
        keys = []
        offset = 0
        candidates = set()
        for index, width in zip(indexes, widths):
            key = (int(value) >> offset) & ((1 << width) - 1)
            candidates.update(index.get(key, ()))
            keys.append(key)
            offset += width
        if threshold >= 64:
            candidates = range(i)
        candidates = list(candidates)
        for start in range(0, len(candidates), 8192):
            batch = np.asarray(candidates[start:start + 8192], dtype=np.intp)
            xor = np.bitwise_xor(hashes[batch], value)
            if hasattr(np, "bitwise_count"):
                distances = np.bitwise_count(xor)
            else:
                distances = np.unpackbits(xor.view(np.uint8).reshape(-1, 8), axis=1).sum(axis=1)
            for j in batch[distances <= threshold]:
                yield int(j), i
        for index, key in zip(indexes, keys):
            index.setdefault(key, []).append(i)


class UnionFind:
    def __init__(self, elements, ignored_pairs=()):
        self.parent = {el: el for el in elements}
        self.members = {el: {el} for el in self.parent}
        self.forbidden = {el: set() for el in self.parent}
        for a, b in ignored_pairs:
            if a in self.forbidden and b in self.forbidden:
                self.forbidden[a].add(b)
                self.forbidden[b].add(a)

    def find(self, i):
        if self.parent[i] == i:
            return i
        self.parent[i] = self.find(self.parent[i])
        return self.parent[i]

    def union(self, i, j):
        root_i = self.find(i)
        root_j = self.find(j)
        if root_i != root_j:
            # Check whole components: skipping only the A/B edge still joins
            # an ignored pair transitively through a third item C.
            if self.forbidden[root_i] & self.members[root_j]:
                return
            if len(self.members[root_i]) < len(self.members[root_j]):
                root_i, root_j = root_j, root_i
            self.parent[root_j] = root_i
            self.members[root_i].update(self.members.pop(root_j))
            self.forbidden[root_i].update(self.forbidden.pop(root_j))


class DuplicateProcessor:
    name = "duplicate_processor"
    def __init__(
        self, task_id: str, threshold: int = 4
    ):  # Note: threshold is now an integer Hamming distance
        self.task_id = task_id
        self.threshold = threshold  # A threshold of 0-5 is common for pHash

    def _update_task_progress_and_check_status(
        self, session: Session, processed: int, total: int
    ) -> bool | None:
        task = session.get(ProcessingTask, self.task_id)
        if task:
            task.processed = processed
            task.total = total
            session.add(task)
            session.commit()
            session.refresh(task)
            if task.status in {"cancelled", "interrupted"}:
                return True

    def _update_task_status(self, session: Session, status: str):
        # Import lazily because task registration imports this processor.
        from app.tasks.common import _finish_task, _start_task

        task = session.get(ProcessingTask, self.task_id)
        if not task:
            return False
        if status == "running":
            return _start_task(session, task)
        return _finish_task(session, task, status)

    def _media_resolution(self, media: Media) -> int:
        width = media.width or 0
        height = media.height or 0
        return int(width) * int(height)

    def _media_timestamp(self, media: Media) -> datetime:
        for candidate in (media.created_at, media.inserted_at):
            if isinstance(candidate, datetime):
                if candidate.tzinfo is not None:
                    return candidate.replace(tzinfo=None)
                return candidate
        return datetime.min

    def _select_master_media(self, media_items: list[Media]) -> Media | None:
        if not media_items:
            return None
        rule = settings.duplicates.duplicate_auto_keep_rule
        if rule == DuplicateKeepRule.BIGGEST:
            return max(
                media_items,
                key=lambda m: ((m.size or 0), m.id),
            )
        if rule == DuplicateKeepRule.SMALLEST:
            return min(
                media_items,
                key=lambda m: ((m.size or 0), m.id),
            )
        if rule == DuplicateKeepRule.HIGHEST_RES:
            return max(
                media_items,
                key=lambda m: (self._media_resolution(m), m.id),
            )
        if rule == DuplicateKeepRule.LOWEST_RES:
            return min(
                media_items,
                key=lambda m: (self._media_resolution(m), m.id),
            )
        if rule == DuplicateKeepRule.NEWEST:
            return max(
                media_items,
                key=lambda m: (self._media_timestamp(m), m.id),
            )
        # Default to OLDEST
        return min(
            media_items,
            key=lambda m: (self._media_timestamp(m), m.id),
        )

    def _apply_duplicate_action(self, session: Session, media: Media) -> None:
        rule = settings.duplicates.duplicate_auto_handling
        if rule is DuplicateHandlingRule.REMOVE:
            logger.info("Auto-removing duplicate record id=%s path=%s", media.id, media.path)
            delete_record(media.id, session)
            return
        if rule is DuplicateHandlingRule.BLACKLIST:
            if media.path:
                existing = session.exec(
                    select(Blacklist).where(Blacklist.path == media.path)
                ).first()
                if not existing:
                    session.add(Blacklist(path=media.path))
            logger.info("Auto-blacklisting duplicate record id=%s path=%s", media.id, media.path)
            delete_record(media.id, session)
            return
        if rule is DuplicateHandlingRule.DELETE:
            logger.info("Auto-deleting duplicate file id=%s path=%s", media.id, media.path)
            try:
                delete_file(session, media.id)
            except HTTPException as exc:
                if exc.status_code == 403:
                    logger.warning(
                        "Skip deleting duplicate id=%s because path is read-only: %s",
                        media.id,
                        exc.detail,
                    )
                    return
                raise
            return

    def _auto_resolve_media_items(
        self, session: Session, media_items: list[Media]
    ) -> None:
        if (
            settings.duplicates.duplicate_auto_handling
            is DuplicateHandlingRule.KEEP
        ):
            return
        unique_media = {media.id: media for media in media_items if media is not None}
        if len(unique_media) <= 1:
            return
        master = self._select_master_media(list(unique_media.values()))
        if master is None:
            return
        processed = 0
        for media_id, media in unique_media.items():
            if media_id == master.id:
                continue
            task = session.get(ProcessingTask, self.task_id)
            if task:
                session.refresh(task)
                if task.status in {"cancelled", "interrupted"}:
                    return
            # Decisions may have changed since inference/grouping. Protect
            # every pair in this group immediately before destructive work.
            ignored = self._load_ignored_pairs(session)
            if any(a in unique_media and b in unique_media for a, b in ignored):
                return
            self._apply_duplicate_action(session, media)
            processed += 1
        logger.info(
            "Duplicate auto-handling applied rule=%s (kept id=%s, processed=%s others)",
            settings.duplicates.duplicate_auto_handling.value,
            master.id if master else None,
            processed,
        )

    def _auto_resolve_duplicates_by_ids(
        self, session: Session, media_ids: list[int]
    ) -> None:
        if len(media_ids) <= 1:
            return
        media_items = session.exec(
            select(Media).where(Media.id.in_(media_ids))
        ).all()
        if len(media_items) <= 1:
            return
        self._auto_resolve_media_items(session, media_items)

    def _pair_key(self, media_id_a: int, media_id_b: int) -> tuple[int, int]:
        if media_id_a <= media_id_b:
            return media_id_a, media_id_b
        return media_id_b, media_id_a

    def _load_ignored_pairs(self, session: Session) -> set[tuple[int, int]]:
        rows = session.exec(
            select(DuplicateIgnore.media_id_a, DuplicateIgnore.media_id_b)
        ).all()
        return {self._pair_key(row[0], row[1]) for row in rows}

    def _partition_non_ignored_groups(
        self, media_ids: list[int], ignored_pairs: set[tuple[int, int]]
    ) -> list[list[int]]:
        if len(media_ids) < 2:
            return []

        media_id_set = set(media_ids)
        if not any(a in media_id_set and b in media_id_set for a, b in ignored_pairs):
            return [list(media_ids)]
        uf = UnionFind(media_ids, ignored_pairs)
        ordered_ids = list(media_ids)
        for idx in range(len(ordered_ids)):
            media_a = ordered_ids[idx]
            for jdx in range(idx + 1, len(ordered_ids)):
                media_b = ordered_ids[jdx]
                if self._pair_key(media_a, media_b) in ignored_pairs:
                    continue
                uf.union(media_a, media_b)

        cluster_map: dict[int, list[int]] = {}
        for media_id in ordered_ids:
            root = uf.find(media_id)
            cluster_map.setdefault(root, []).append(media_id)

        return [
            members for members in cluster_map.values() if len(members) > 1
        ]

    def process(self):
        with Session(db.engine) as session:
            if not self._update_task_status(session, "running"):
                return
            logger.info(
                f"Starting pHash duplicate detection task {self.task_id}"
            )

            try:
                ignored_pairs = self._load_ignored_pairs(session)
                progress_total = 0
                progress_processed = 0

                # --- Phase 1: Group by IDENTICAL Hashes ---

                # Find all hashes that appear more than once
                stmt = (
                    select(Media.phash, func.count(Media.id).label("count"))
                    .where(
                        Media.phash.is_not(None),
                        Media.derived_from_id.is_(None),
                        func.length(Media.phash) > 0,
                    )
                    .group_by(Media.phash)
                    .having(func.count(Media.id) > 1)
                )
                duplicate_hashes = session.exec(stmt).all()
                progress_total += len(duplicate_hashes)

                if progress_total:
                    if self._update_task_progress_and_check_status(
                        session, progress_processed, progress_total
                    ):
                        logger.info(
                            "Duplicate detection task %s cancelled before processing identical hashes",
                            self.task_id,
                        )
                        return

                # For each duplicate hash, find all associated media
                for phash, count in duplicate_hashes:
                    media_with_same_hash_stmt = select(Media).where(
                        Media.phash == phash, Media.derived_from_id.is_(None)
                    )
                    media_items = session.exec(media_with_same_hash_stmt).all()
                    media_by_id = {m.id: m for m in media_items}
                    video_ids = [
                        m.id for m in media_items if m.duration is not None
                    ]

                    # Handle images once below, across exact AND near matches,
                    # so auto-resolution selects the master of the full group.
                    image_groups = []
                    video_groups = self._partition_non_ignored_groups(
                        video_ids, ignored_pairs
                    )

                    if settings.duplicates.duplicate_auto_handling is DuplicateHandlingRule.KEEP:
                        for group_ids in image_groups:
                            self._create_or_update_group(session, group_ids)
                        for group_ids in video_groups:
                            self._create_or_update_group(session, group_ids)
                    else:
                        for group_ids in image_groups:
                            image_media = [
                                media_by_id[mid] for mid in group_ids
                            ]
                            self._auto_resolve_media_items(
                                session, image_media
                            )
                        for group_ids in video_groups:
                            video_media = [
                                media_by_id[mid] for mid in group_ids
                            ]
                            self._auto_resolve_media_items(
                                session, video_media
                            )

                    progress_processed += 1
                    if self._update_task_progress_and_check_status(
                        session, progress_processed, progress_total
                    ):
                        logger.info(
                            "Duplicate detection task %s cancelled while processing identical hash %s",
                            self.task_id,
                            phash,
                        )
                        return

                logger.info(
                    f"Completed grouping {len(duplicate_hashes)} sets of identical media hashes."
                )

                # Images use the same Hamming radius as videos. Collapse exact
                # hashes first so repeated copies do not inflate the band index.
                image_rows = session.exec(select(Media.id, Media.phash).where(
                    Media.duration.is_(None), Media.phash.is_not(None)
                ).order_by(Media.id)).all()
                by_hash = {}
                for media_id, phash in image_rows:
                    try:
                        if len(phash) != 16:
                            continue
                        value = int(phash, 16)
                        if not 0 <= value < 2**64:
                            continue
                    except (ValueError, TypeError):
                        continue
                    by_hash.setdefault(value, []).append(media_id)
                uf_images = UnionFind([mid for ids in by_hash.values() for mid in ids], ignored_pairs)
                for ids in by_hash.values():
                    for group in self._partition_non_ignored_groups(ids, ignored_pairs):
                        for mid in group[1:]:
                            uf_images.union(group[0], mid)
                values = list(by_hash)
                progress_total += len(values)
                for pair_no, (a, b) in enumerate(image_hash_pairs(np.array(values, dtype=np.uint64), self.threshold)):
                    if not ignored_pairs:
                        uf_images.union(by_hash[values[a]][0], by_hash[values[b]][0])
                    else:
                        # Exact copies already form safe components. Compare
                        # component representatives, not every pair of copies.
                        left_roots = {uf_images.find(mid) for mid in by_hash[values[a]]}
                        right_roots = {uf_images.find(mid) for mid in by_hash[values[b]]}
                        for left in sorted(left_roots):
                            for right in sorted(right_roots):
                                uf_images.union(left, right)
                    if pair_no % 1000 == 0 and self._update_task_progress_and_check_status(
                        session, progress_processed, progress_total
                    ):
                        return
                image_groups = {}
                for ids in by_hash.values():
                    for mid in ids:
                        image_groups.setdefault(uf_images.find(mid), []).append(mid)
                for ids in image_groups.values():
                    if len(ids) > 1:
                        if settings.duplicates.duplicate_auto_handling is DuplicateHandlingRule.KEEP:
                            self._create_or_update_group(session, ids)
                        else:
                            self._auto_resolve_duplicates_by_ids(session, ids)
                progress_processed += len(values)

                near_duplicate_groups = 0
                if self.threshold and self.threshold > 0:
                    video_stmt = (
                        select(Media.id, Media.phash)
                        .where(
                            Media.duration.is_not(None),
                            Media.phash.is_not(None),
                            func.length(Media.phash) > 0,
                        )
                    )
                    video_candidates = session.exec(video_stmt).all()
                    valid_video_hashes: list[tuple[int, imagehash.ImageHash]] = []
                    for media_id, phash in video_candidates:
                        try:
                            hash_obj = imagehash.hex_to_hash(phash)
                        except (ValueError, TypeError) as exc:
                            logger.debug(
                                "Skipping video %s due to invalid pHash %s: %s",
                                media_id,
                                phash,
                                exc,
                            )
                            continue
                        valid_video_hashes.append((media_id, hash_obj))

                    if len(valid_video_hashes) > 1:
                        processed_before_video = progress_processed
                        progress_total += len(valid_video_hashes)
                        if self._update_task_progress_and_check_status(
                            session, progress_processed, progress_total
                        ):
                            logger.info(
                                "Duplicate detection task %s cancelled before near-duplicate video analysis",
                                self.task_id,
                            )
                            return

                        uf = UnionFind(
                            [media_id for media_id, _ in valid_video_hashes], ignored_pairs
                        )
                        for idx, (media_a, hash_a) in enumerate(valid_video_hashes):
                            for jdx in range(idx + 1, len(valid_video_hashes)):
                                media_b, hash_b = valid_video_hashes[jdx]
                                try:
                                    distance = hash_a - hash_b
                                except Exception as exc:
                                    logger.debug(
                                        "Failed to compare hashes for %s and %s: %s",
                                        media_a,
                                        media_b,
                                        exc,
                                    )
                                    continue
                                if distance <= self.threshold:
                                    if (
                                        self._pair_key(media_a, media_b)
                                        in ignored_pairs
                                    ):
                                        continue
                                    uf.union(media_a, media_b)

                            progress_processed = processed_before_video + idx + 1
                            if self._update_task_progress_and_check_status(
                                session, progress_processed, progress_total
                            ):
                                logger.info(
                                    "Duplicate detection task %s cancelled while analysing near-duplicate video %s",
                                    self.task_id,
                                    media_a,
                                )
                                return

                        cluster_map: dict[int, list[int]] = {}
                        for media_id, _ in valid_video_hashes:
                            root = uf.find(media_id)
                            cluster_map.setdefault(root, []).append(media_id)

                        for group_media_ids in cluster_map.values():
                            if len(group_media_ids) < 2:
                                continue
                            if (
                                settings.duplicates.duplicate_auto_handling
                                is DuplicateHandlingRule.KEEP
                            ):
                                self._create_or_update_group(
                                    session, group_media_ids
                                )
                            else:
                                self._auto_resolve_duplicates_by_ids(
                                    session, group_media_ids
                                )
                            near_duplicate_groups += 1

                logger.info(
                    "Identified %d near-duplicate video groups using threshold %d",
                    near_duplicate_groups,
                    self.threshold,
                )
                if progress_total:
                    self._update_task_progress_and_check_status(
                        session, progress_processed, progress_total
                    )

                duplicate_group_count = session.exec(
                    select(func.count(DuplicateGroup.id))
                ).one()
                task = session.get(ProcessingTask, self.task_id)
                if task:
                    task.result = {
                        **(task.result or {}),
                        "groups": int(duplicate_group_count),
                    }
                    session.add(task)
                    session.commit()
                self._update_task_status(session, "completed")
                logger.info("pHash duplicate detection task finished.")

            except Exception as e:
                logger.error(
                    f"Duplicate detection task {self.task_id} failed: {e}",
                    exc_info=True,
                )
                self._update_task_status(session, "failed")

    def _create_or_update_group(self, session: Session, media_ids: list[int]):
        """
        Takes a list of media IDs that are duplicates and puts them in the same group.
        Handles merging if some items are already in different groups.
        This is a transactional unit of work that COMMITS at the end.
        """
        if not media_ids:
            return

        # Find all existing groups these media belong to
        existing_groups_stmt = select(DuplicateMedia).where(
            DuplicateMedia.media_id.in_(media_ids)
        )
        existing_dms = session.exec(existing_groups_stmt).all()

        connected_group_ids = {dm.group_id for dm in existing_dms}

        # Existing groups can create a second transitive bridge, even when
        # this run's freshly computed candidate group was safe.
        connected_ids = set(media_ids)
        if connected_group_ids:
            connected_ids.update(session.exec(
                select(DuplicateMedia.media_id).where(
                    DuplicateMedia.group_id.in_(connected_group_ids)
                )
            ).all())
        if any(a in connected_ids and b in connected_ids
               for a, b in self._load_ignored_pairs(session)):
            return

        if not connected_group_ids:
            # No existing groups, create a new one
            new_group = DuplicateGroup()
            session.add(new_group)
            session.flush()  # Assigns an ID to new_group
            target_group_id = new_group.id
        else:
            # Items belong to existing groups, merge them all into the smallest group ID
            target_group_id = min(connected_group_ids)

        unique_media_ids: list[int] = []
        seen_media_ids: set[int] = set()
        for media_id in media_ids:
            if media_id in seen_media_ids:
                continue
            seen_media_ids.add(media_id)
            unique_media_ids.append(media_id)

        if not unique_media_ids:
            return

        # Remove existing mappings for these media so we can rebuild them cleanly
        session.exec(
            delete(DuplicateMedia).where(
                DuplicateMedia.media_id.in_(unique_media_ids)
            )
        )

        session.bulk_insert_mappings(
            DuplicateMedia,
            [
                {"group_id": target_group_id, "media_id": media_id}
                for media_id in unique_media_ids
            ],
        )

        # Merge other groups into the target group if necessary
        if len(connected_group_ids) > 1:
            other_group_ids = [
                gid for gid in connected_group_ids if gid != target_group_id
            ]
            session.exec(
                update(DuplicateMedia)
                .where(DuplicateMedia.group_id.in_(other_group_ids))
                .values(group_id=target_group_id)
            )
            # You might also want to delete the now-empty DuplicateGroup rows

        session.commit()  # Commit this unit of work
