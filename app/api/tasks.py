from __future__ import annotations

import time
from datetime import UTC, datetime
from pathlib import Path
from app.tasks import reset_clustering as reset_clustering_task, reset_processing as reset_processing_task

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import case, func
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, select

from app.config import settings
from app.database import get_session, safe_commit
from app.logger import logger
from app.models import Media, ProcessingTask, ProcessingTaskRead
from app.services.task_summary import summarize_task, task_duration_seconds
from app.tasks import (
    clean_missing_files,
    compute_blur_scores,
    create_and_run_task,
    run_backfill_demographics,
    run_backfill_face_quality,
    run_backfill_face_timestamps,
    run_build_events,
    run_duplicate_detection,
    run_geocode_places,
    run_media_processing,
    run_person_clustering,
    run_processors_for_media,
    run_scan,
    run_single_processor,
)
from app.tasks import (
    state as task_state,
)
from app.utils import get_image_taken_date, get_video_taken_date
from app.tasks.resume import is_resumable, resume_task
from app.tasks.conversion import run_convert_unplayable_videos

router = APIRouter()


def _to_read(
    task: ProcessingTask,
    progress_map: dict[str, dict] | None = None,
) -> ProcessingTaskRead:
    base = task.model_dump()
    if isinstance(base.get("result"), dict):
        # Detailed paths are fetched only when opening the failures dialog.
        base["result"] = {
            key: value for key, value in base["result"].items()
            if key not in {"failure_samples", "unreadable_dirs"}
        }
    base.update((progress_map or {}).get(task.id, {}))
    persisted_failures = (task.result or {}).get("failure_count", 0)
    if type(persisted_failures) is not int or persisted_failures < 0:
        persisted_failures = 0
    base["failure_count"] = max(persisted_failures, task_state.get_failure_count(task.id))
    base["summary"] = summarize_task(task)
    base["duration_seconds"] = task_duration_seconds(task)
    base["resumable"] = is_resumable(task)
    base["resumed_by"] = (task.result or {}).get("resumed_by")
    return ProcessingTaskRead(**base)


@router.post(
    "/process_media",
    response_model=ProcessingTask,
    summary="Detect faces and compute embeddings for all unprocessed media",
)
async def start_media_processing(
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
):
    logger.info("Starting processing!")
    return create_and_run_task(
        session=session,
        background_tasks=background_tasks,
        task_type="process_media",
        callable_task=run_media_processing,
        params={},
    )


@router.post(
    "/cluster_persons",
    response_model=ProcessingTask,
    summary="Cluster face embeddings into Person identities",
)
def start_person_clustering(
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
):
    task = create_and_run_task(
        session,
        background_tasks,
        "cluster_persons",
        callable_task=run_person_clustering,
        params={},
    )
    return task


@router.post(
    "/scan", response_model=ProcessingTask, summary="Enqueue a media-scan task"
)
def start_scan(
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
):
    if not settings.general.media_dirs:
        raise HTTPException(
            status_code=400, detail="No media directories configured."
        )
    task = create_and_run_task(
        session=session,
        background_tasks=background_tasks,
        task_type="scan",
        callable_task=run_scan,
        params={},
    )
    return task


@router.post(
    "/find_duplicates",
    response_model=ProcessingTask,
    summary="Find and group duplicate images",
)
def start_duplicate_detection(
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
    threshold: int = 2,
):
    task = create_and_run_task(
        session=session,
        background_tasks=background_tasks,
        task_type="find_duplicates",
        callable_task=lambda task_id: run_duplicate_detection(task_id, threshold),
        params={} if threshold == 2 else {"threshold": threshold},
    )
    return task


@router.post(
    "/clean_missing_files",
    summary="Scan for and delete records of files that no longer exist",
    response_model=ProcessingTask,
)
async def start_missing_files_cleanup(
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
):
    return create_and_run_task(
        session=session,
        background_tasks=background_tasks,
        task_type="clean_missing_files",
        callable_task=clean_missing_files,
        params={},
    )


@router.post(
    "/compute_blur_scores",
    summary="Compute Laplacian blur scores for all unscored media",
    response_model=ProcessingTask,
)
async def start_blur_scoring(
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
):
    return create_and_run_task(
        session=session,
        background_tasks=background_tasks,
        task_type="compute_blur_scores",
        callable_task=compute_blur_scores,
        params={},
    )


@router.post(
    "/build_events",
    response_model=ProcessingTask,
    summary="Cluster the library into time-based events",
)
async def start_build_events(
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
):
    return create_and_run_task(
        session=session,
        background_tasks=background_tasks,
        task_type="build_events",
        callable_task=run_build_events,
        params={},
    )


@router.post(
    "/geocode_places",
    response_model=ProcessingTask,
    summary="Reverse-geocode media GPS data into places (offline)",
)
async def start_geocode_places(
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
):
    return create_and_run_task(
        session=session,
        background_tasks=background_tasks,
        task_type="geocode_places",
        callable_task=run_geocode_places,
        params={},
    )


@router.post(
    "/run_processor/{processor_name}",
    response_model=ProcessingTask,
    summary="Run a single processor over all media",
)
async def start_single_processor(
    processor_name: str,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
    force: bool = False,
):
    """Run one processor by name.

    force=false (default) – only processes media not yet handled by this processor.
    force=true – resets existing results and reprocesses all media.
    """
    return create_and_run_task(
        session=session,
        background_tasks=background_tasks,
        task_type="run_processor",
        callable_task=lambda task_id: run_single_processor(
            task_id, processor_name, force=force
        ),
        params={"processor_name": processor_name, "force": force},
    )


class RunProcessorsForMediaRequest(BaseModel):
    media_ids: list[int]
    processor_names: list[str]


@router.post(
    "/run_processors_for_media",
    response_model=ProcessingTask,
    summary="Run selected processors on a specific set of media items",
)
async def start_processors_for_media(
    body: RunProcessorsForMediaRequest,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
):
    """Run one or more processors over a specific list of media IDs.

    Always resets and reprocesses the given items regardless of their current state.
    """
    return create_and_run_task(
        session=session,
        background_tasks=background_tasks,
        task_type="run_processor_for_media",
        callable_task=lambda task_id: run_processors_for_media(
            task_id, body.processor_names, body.media_ids
        ),
        params={"processor_names": body.processor_names, "media_ids": body.media_ids},
    )


@router.post(
    "/backfill_demographics",
    response_model=ProcessingTask,
    summary="Backfill gender and age for existing faces",
)
async def start_backfill_demographics(
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
):
    return create_and_run_task(
        session=session,
        background_tasks=background_tasks,
        task_type="backfill_demographics",
        callable_task=run_backfill_demographics,
        params={},
    )


@router.post(
    "/convert_videos",
    response_model=ProcessingTask,
    summary="Convert every video the browser cannot play (configured mode)",
)
def start_convert_videos(
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
):
    if settings.video.auto_convert == "off":
        raise HTTPException(
            status_code=400,
            detail="Choose a video conversion mode in the settings first.",
        )
    return create_and_run_task(
        session=session,
        background_tasks=background_tasks,
        task_type="convert_videos",
        callable_task=run_convert_unplayable_videos,
    )


@router.post(
    "/backfill_face_timestamps",
    response_model=ProcessingTask,
    summary="Backfill missing face timestamps for existing video faces",
)
async def start_backfill_face_timestamps(
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
):
    return create_and_run_task(
        session=session,
        background_tasks=background_tasks,
        task_type="backfill_face_timestamps",
        callable_task=run_backfill_face_timestamps,
        params={},
    )


@router.post(
    "/backfill_face_quality",
    response_model=ProcessingTask,
    summary="Rate existing faces (det_score/frontality) by re-detecting on their thumbnails",
)
async def start_backfill_face_quality(
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
):
    return create_and_run_task(
        session=session,
        background_tasks=background_tasks,
        task_type="backfill_face_quality",
        callable_task=run_backfill_face_quality,
        params={},
    )


@router.post("/{task_id}/cancel", summary="Cancel a running task")
def cancel_task(
    task_id: str,
    session: Session = Depends(get_session),
):
    task = session.get(ProcessingTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    if task.status not in ("pending", "running"):
        raise HTTPException(
            status_code=400,
            detail=f"Cannot cancel task in status {task.status}",
        )
    task.status = "cancelled"
    task.finished_at = datetime.now(UTC)
    session.add(task)
    safe_commit(session)
    # A cancelled curation job also cancels its admitted operation, unless that
    # operation already published: published export bytes are never withdrawn.
    from app.services.curation_jobs import on_task_cancelled

    on_task_cancelled(session, task)
    return task


@router.post(
    "/{task_id}/resume",
    response_model=ProcessingTaskRead,
    status_code=201,
    summary="Resume an interrupted, cancelled, or failed task",
)
def resume_task_endpoint(task_id: str, session: Session = Depends(get_session)):
    task = session.get(ProcessingTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return _to_read(resume_task(session, task))


@router.get("/", response_model=list[ProcessingTaskRead], summary="List all tasks")
def list_tasks(session: Session = Depends(get_session)):
    progress_map = task_state.get_task_progress()
    return [_to_read(task, progress_map) for task in session.exec(select(ProcessingTask)).all()]


@router.get(
    "/active",
    response_model=list[ProcessingTaskRead],
    summary="List all active tasks with transient details",
)
def list_active_tasks(session: Session = Depends(get_session)):
    query = (
        select(ProcessingTask)
        .where(ProcessingTask.status.in_(("running", "pending")))
        .order_by(
            case((ProcessingTask.status == "running", 0), else_=1),
            ProcessingTask.created_at.asc(),
        )
    )
    for attempt in range(3):
        try:
            # Each failed attempt releases its connection and transaction.
            with Session(session.get_bind()) as fresh_session:
                active = fresh_session.exec(query).all()
                progress_map = task_state.get_task_progress()
                return [_to_read(task, progress_map) for task in active]
        except OperationalError as exc:
            if attempt == 2:
                raise HTTPException(
                    status_code=503, detail="Database is busy; try again shortly."
                ) from exc
            time.sleep(0.1 * (2 ** attempt))


@router.get(
    "/recent",
    response_model=list[ProcessingTaskRead],
    summary="List recently finished tasks",
)
def list_recent_tasks(
    limit: int = 10,
    task_type: str | None = None,
    session: Session = Depends(get_session),
):
    clamped_limit = min(50, max(1, limit))
    query = select(ProcessingTask).where(
        ProcessingTask.status.in_(("completed", "failed", "cancelled", "interrupted"))
    )
    if task_type is not None:
        query = query.where(ProcessingTask.task_type == task_type)
    tasks = session.exec(
        query
        .order_by(
            func.coalesce(
                ProcessingTask.finished_at,
                ProcessingTask.started_at,
                ProcessingTask.created_at,
            ).desc()
        )
        .limit(clamped_limit)
    ).all()
    progress_map = task_state.get_task_progress()
    return [_to_read(task, progress_map) for task in tasks]


@router.get(
    "/completed",
    response_model=list[ProcessingTask],
    summary="Latest completed task of each type, including jobs between polls",
)
def list_completed_tasks(session: Session = Depends(get_session)):
    ranked = (
        select(
            ProcessingTask.id,
            func.row_number().over(
                partition_by=ProcessingTask.task_type,
                order_by=(ProcessingTask.finished_at.desc(), ProcessingTask.id.desc()),
            ).label("rank"),
        )
        .where(ProcessingTask.status == "completed")
        .subquery()
    )
    return session.exec(
        select(ProcessingTask)
        .join(ranked, ProcessingTask.id == ranked.c.id)
        .where(ranked.c.rank == 1)
    ).all()


@router.get(
    "/{task_id}/failures",
    response_model=list[task_state.TaskFailure],
    summary="List captured errors for a task",
)
def get_task_failures_endpoint(
    task_id: str, session: Session = Depends(get_session)
):
    task = session.get(ProcessingTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    failures = task_state.get_task_failures(task_id)
    persisted_samples = (task.result or {}).get("failure_samples", [])
    if persisted_samples and (task.status not in {"running", "pending"} or len(persisted_samples) > len(failures)):
        return [task_state.TaskFailure.model_validate(entry) for entry in persisted_samples]
    return failures


@router.get(
    "/{task_id}",
    response_model=ProcessingTaskRead,
    summary="Get task status",
)
def get_task(task_id: str, session: Session = Depends(get_session)):
    task = session.get(ProcessingTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return _to_read(task, task_state.get_task_progress())


@router.post(
    "/refresh_creation_date",
    summary="Refresh creation timestamps for media without EXIF info",
)
async def start_creation_refresh(
    session: Session = Depends(get_session),
):
    logger.info("Starting creation_date refresh!")
    batch_size = 100
    batch_count = 0
    offset = 0
    while True:
        media_batch = session.exec(select(Media).offset(offset).limit(batch_size)).all()

        if not media_batch:
            break

        for media in media_batch:
            media_path_obj = Path(media.path)
            if not media_path_obj.exists():
                continue
            if media.duration is not None:
                # Keep the existing date when the container has no usable
                # creation_time instead of resetting it to file ctime.
                video_date = get_video_taken_date(media_path_obj)
                if video_date is not None:
                    media.created_at = video_date
            else:
                media.created_at = get_image_taken_date(media_path_obj)

        offset += batch_size
        session.commit()
        batch_count += 1
        logger.info("Finished batch: %s", batch_count)
    return {"status": "ok"}



@router.post("/reset/processing", summary="Resets media processing status")
def reset_processing(session: Session = Depends(get_session)):
    if settings.general.presentation_mode:
        raise HTTPException(
            status_code=403,
            detail="Not allowed in settings.general.presentation_mode mode.",
        )
    return reset_processing_task(session)



@router.post("/reset/clustering", summary="Resets person clustering")
def reset_clustering(session: Session = Depends(get_session)):
    if settings.general.presentation_mode:
        raise HTTPException(
            status_code=403,
            detail="Not allowed in settings.general.presentation_mode mode.",
        )
    return reset_clustering_task(session)
