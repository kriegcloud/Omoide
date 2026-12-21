import asyncio
import hashlib
import io
import json
import logging
import math
import mimetypes
import multiprocessing
import os
import re
import sys
import threading
import time
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

# Establish native-library defaults before processor imports (no eager Torch import).
for _thread_env in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
    os.environ.setdefault(_thread_env, "8")

# Keep the alternate PyInstaller entry point safe as well. On Windows a
# multiprocessing worker re-executes the frozen application; this must happen
# before importing Torch/OpenCLIP or creating a webview window.
multiprocessing.freeze_support()

from app.version import get_app_version


def _env_truthy(value: str | None) -> bool:
    if value is None:
        return False
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _resolve_webview2_runtime_dir() -> Path | None:
    candidates = []
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        candidates.append(Path(sys._MEIPASS) / "webview2runtime")
    try:
        candidates.append(
            Path(sys.executable).resolve().parent / "webview2runtime"
        )
    except Exception:
        pass
    try:
        candidates.append(
            Path(__file__).resolve().parent.parent / "webview2runtime"
        )
    except Exception:
        pass
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


os.environ["QT_API"] = "pyside6"
_webview_gui_override = os.environ.get("OMOIDE_WEBVIEW_GUI")
_webview2_runtime_path: str | None = None
if sys.platform.startswith("win"):
    gui_choice = (_webview_gui_override or "edgechromium").strip().lower()
    if gui_choice == "edgechromium" and _env_truthy(
        os.environ.get("OMOIDE_USE_BUNDLED_WEBVIEW2")
    ):
        runtime_dir = _resolve_webview2_runtime_dir()
        if runtime_dir:
            # pywebview reads this through webview.settings after import;
            # only use a fixed runtime when explicitly requested.
            _webview2_runtime_path = str(runtime_dir)
    disable_gpu_raw = os.environ.get("OMOIDE_WEBVIEW_DISABLE_GPU")
    disable_gpu = disable_gpu_raw is None or _env_truthy(disable_gpu_raw)
    if gui_choice == "qt" and disable_gpu:
        flags = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
        extra_flags = "--disable-gpu --disable-gpu-compositing --disable-gpu-rasterization"
        if extra_flags not in flags:
            os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = (
                f"{flags} {extra_flags}".strip()
            )
import socket

import pillow_heif
import uvicorn
import webview

if _webview2_runtime_path:
    webview.settings["WEBVIEW2_RUNTIME_PATH"] = _webview2_runtime_path

from anyio import to_thread
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.gzip import GZipMiddleware, GZipResponder
from starlette.staticfiles import NotModifiedResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from PIL import Image, ImageOps
from sqlalchemy import and_, or_
from sqlmodel import Session, select

import app.database as db
from app.api import (
    albums,
    annotations,
    blur,
    broken,
    config,
    duplicates,
    datasets,
    events,
    exports,
    face,
    lowresolution,
    media,
    memories,
    missing,
    noexifdate,
    nopersons,
    nofaces,
    person,
    places,
    repairs,
    search,
    shortvideos,
    stats,
    tags,
    tasks,
    untagged,
)
from app.api import curation as curation_api
from app.services.curation_policy import install_curation_guard
from app.api.person import merge_queue_router
from app.api.processors import router as proc_router
from app.config import require_mutation_allowed, get_os_app_config_dir, settings
from app.image_limits import apply_pillow_limits
from app.database import ensure_vec_tables
from app.ffmpeg import ensure_ffmpeg_available
from app.logger import configure_file_logging, logger
from app.models import Media, ProcessingTask
from app.processor_registry import load_processors
from app.services.releases import get_latest_release_info
from app.tasks.resume import is_resumable, resume_task
from app.tasks.resume import accept_resumed_tasks, join_resumed_workers, stop_resumed_tasks

# Configure uvicorn loggers' verbosity
logging.getLogger("uvicorn.error").setLevel(logging.INFO)
logging.getLogger("uvicorn.access").setLevel(logging.INFO)

scheduler = AsyncIOScheduler()
SCAN_JOB_ID = "scan_job"
TRAINING_RECONCILE_JOB_ID = "training_run_reconcile"
APP_VERSION = get_app_version()
server: uvicorn.Server | None = None
_migrations_lock = threading.Lock()
_migrations_applied = False

_UNSAFE_BROWSER_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_DEFAULT_HTTP_PORTS: dict[str, int] = {"http": 80, "https": 443}
_WORKSTATION_BROWSER_HARDENING_ENV = (
    "OMOIDE_WORKSTATION_BROWSER_HARDENING"
)
_ALLOWED_WORKSTATION_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_INVALID_HOST_ERROR: dict[str, dict[str, str]] = {
    "detail": {
        "code": "invalid_host",
        "message": "The request Host must be a loopback address.",
    }
}
_SAME_ORIGIN_ERROR: dict[str, dict[str, str]] = {
    "detail": {
        "code": "same_origin_required",
        "message": "Unsafe browser requests must use the application's origin.",
    }
}


def _with_workstation_security_headers(response: Response) -> Response:
    response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    response.headers["X-Frame-Options"] = "DENY"
    return response


def _workstation_browser_hardening_enabled() -> bool:
    return _env_truthy(os.environ.get(_WORKSTATION_BROWSER_HARDENING_ENV))


def _is_allowed_workstation_host(value: str) -> bool:
    if not value or value != value.strip():
        return False
    if any(ord(character) < 0x20 or character == "\\" for character in value):
        return False
    if value.endswith(":"):
        return False

    try:
        parsed = urlsplit(f"http://{value}")
        hostname = parsed.hostname
        port = parsed.port
    except (TypeError, ValueError):
        return False

    if parsed.netloc != value:
        return False
    if not hostname or parsed.username is not None or parsed.password is not None:
        return False
    if port is not None and port == 0:
        return False

    return hostname.lower().rstrip(".") in _ALLOWED_WORKSTATION_HOSTS


def _normalize_http_origin(
    value: str,
    *,
    allow_resource_path: bool,
) -> tuple[str, str, int] | None:
    """Return a comparable HTTP origin, or ``None`` for malformed input."""
    if not value or value != value.strip():
        return None
    if any(ord(character) < 0x20 or character == "\\" for character in value):
        return None

    try:
        parsed = urlsplit(value)
        scheme = parsed.scheme.lower()
        hostname = parsed.hostname
        port = parsed.port
    except (TypeError, ValueError):
        return None

    if scheme not in _DEFAULT_HTTP_PORTS or not hostname:
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    if not allow_resource_path and (
        parsed.path or parsed.query or parsed.fragment
    ):
        return None
    if allow_resource_path and parsed.fragment:
        return None

    normalized_host = hostname.lower().rstrip(".")
    if not normalized_host or any(
        character.isspace() or character in {",", "%"}
        for character in normalized_host
    ):
        return None

    return (
        scheme,
        normalized_host,
        port if port is not None else _DEFAULT_HTTP_PORTS[scheme],
    )


def _request_origin(request: Request) -> tuple[str, str, int] | None:
    # Uvicorn/ASGI owns any configured trusted-proxy normalization. Reading
    # Forwarded or X-Forwarded-* here would let an untrusted client spoof the
    # comparison origin, so use only the request URL exposed by the server.
    return _normalize_http_origin(
        str(request.url),
        allow_resource_path=True,
    )


def _same_origin_for_all(
    values: list[str],
    expected: tuple[str, str, int] | None,
    *,
    allow_resource_path: bool,
) -> bool:
    if expected is None:
        return False
    return all(
        _normalize_http_origin(
            value,
            allow_resource_path=allow_resource_path,
        )
        == expected
        for value in values
    )


async def enforce_same_origin_browser_requests(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """Reject cross-origin browser mutations while retaining CLI API access."""
    host_values = request.headers.getlist("host")
    if len(host_values) != 1 or not _is_allowed_workstation_host(
        host_values[0]
    ):
        return _with_workstation_security_headers(
            JSONResponse(status_code=400, content=_INVALID_HOST_ERROR)
        )

    if request.method.upper() not in _UNSAFE_BROWSER_METHODS:
        return _with_workstation_security_headers(await call_next(request))

    fetch_sites = request.headers.getlist("sec-fetch-site")
    if any(
        site.strip().lower() == "cross-site"
        for value in fetch_sites
        for site in value.split(",")
    ):
        return _with_workstation_security_headers(
            JSONResponse(status_code=403, content=_SAME_ORIGIN_ERROR)
        )

    origin_values = request.headers.getlist("origin")
    referer_values = request.headers.getlist("referer")
    expected = _request_origin(request)

    if origin_values and not _same_origin_for_all(
        origin_values,
        expected,
        allow_resource_path=False,
    ):
        return _with_workstation_security_headers(
            JSONResponse(status_code=403, content=_SAME_ORIGIN_ERROR)
        )

    if referer_values and not _same_origin_for_all(
        referer_values,
        expected,
        allow_resource_path=True,
    ):
        return _with_workstation_security_headers(
            JSONResponse(status_code=403, content=_SAME_ORIGIN_ERROR)
        )

    return _with_workstation_security_headers(await call_next(request))


def _preferred_webview_gui() -> str | None:
    override = os.environ.get("OMOIDE_WEBVIEW_GUI")
    if override:
        return override.strip().lower()
    if sys.platform.startswith("win"):
        return "edgechromium"
    return None


def scheduled_scan_job():
    if not settings.scan.auto_scan:
        logger.info("Auto scan disabled; skipping scheduled callback.")
        return
    logger.info("Running scheduled cleanup and process chain...")
    with Session(db.engine) as session:
        # Check if any part of the chain is already running
        running_task = session.exec(
            select(ProcessingTask).where(
                and_(
                    or_(
                        ProcessingTask.status == "running",
                        ProcessingTask.status == "pending",
                    ),
                    ProcessingTask.created_at
                    > datetime.now() - timedelta(hours=6),
                )
            )
        ).first()
        if running_task:
            logger.info(
                "A processing task is already running. Skipping scheduled run."
            )
            return

        # Create the first task in the chain
        task = ProcessingTask(
            task_type="clean_missing_files", total=0, processed=0,
            params={"chain": True},
        )
        session.add(task)
        session.commit()
        session.refresh(task)

        # Start the chain
        from app.tasks.pipeline import run_cleanup_and_chain

        run_cleanup_and_chain(task.id)


def configure_auto_scan_job() -> None:
    """Ensure the scheduler matches the current auto-scan settings."""
    job = scheduler.get_job(SCAN_JOB_ID)
    interval = settings.scan.scan_interval_minutes

    if not settings.scan.auto_scan:
        if job:
            scheduler.remove_job(SCAN_JOB_ID)
            logger.info("Auto scan disabled; removed scheduled job.")
        else:
            logger.info("Auto scan disabled; no scheduled job active.")
        return

    if job:
        scheduler.reschedule_job(
            SCAN_JOB_ID,
            trigger="interval",
            minutes=interval,
        )
        logger.info(
            "Auto scan interval updated. Scan job now runs every %s minutes.",
            interval,
        )
    else:
        scheduler.add_job(
            scheduled_scan_job,
            "interval",
            minutes=interval,
            id=SCAN_JOB_ID,
            misfire_grace_time=60,
            replace_existing=True,
        )
        logger.info(
            "Auto scan enabled. Scan job scheduled every %s minutes.", interval
        )

    if not scheduler.running:
        scheduler.start()
        logger.info("Scheduler started for auto scan job management.")


def reconcile_training_runs_job() -> None:
    from app.models import TrainingRun, TrainingRunStatus, TrainingSample
    from app.services.likeness import score_pending_samples
    from app.services.training_runs import reconcile_runs

    try:
        with Session(db.engine) as session:
            active = session.exec(
                select(TrainingRun.id).where(
                    TrainingRun.status.notin_(
                        (
                            TrainingRunStatus.COMPLETED,
                            TrainingRunStatus.FAILED,
                            TrainingRunStatus.CANCELLED,
                        )
                    )
                )
            ).first()
            pending = session.exec(
                select(TrainingSample.id).where(TrainingSample.scored_at.is_(None))
            ).first()
            if active is not None:
                reconcile_runs(session)
            if active is not None or pending is not None:
                score_pending_samples(session, limit=16)
    except Exception:
        logger.exception("Training run reconciliation tick failed")


def configure_training_reconcile_job() -> None:
    scheduler.add_job(
        reconcile_training_runs_job,
        "interval",
        seconds=20,
        id=TRAINING_RECONCILE_JOB_ID,
        misfire_grace_time=10,
        coalesce=True,
        replace_existing=True,
    )
    if not scheduler.running:
        scheduler.start()
        logger.info("Scheduler started for training run reconciliation.")


def _cleanup_tasks_on_startup():
    """Interrupt resumable work, cancel other running work, and drop pending jobs."""
    with Session(db.engine) as session:
        tasks = session.exec(select(ProcessingTask)).all()
        changed = False
        for t in tasks:
            if t.status == "running":
                t.status = "interrupted" if is_resumable(t) else "cancelled"
                t.finished_at = datetime.now()
                session.add(t)
                changed = True
            elif t.status == "pending":
                session.delete(t)
                changed = True
        if changed:
            session.commit()

        _clear_deleted_resume_links(session, tasks)
        if settings.scan.auto_resume_interrupted_tasks:
            for task in tasks:
                if (
                    task.status == "interrupted"
                    and is_resumable(task)
                    and not (task.result or {}).get("resumed_by")
                ):
                    try:
                        resume_task(session, task)
                    except HTTPException as exc:
                        # An active successor/type or presentation mode must not
                        # stop other eligible types from being considered.
                        logger.info("Auto-resume skipped task %s: %s", task.id, exc.detail)


def _clear_deleted_resume_links(session: Session, tasks: list[ProcessingTask]) -> None:
    """Allow retry if shutdown/startup removed a successor before it could start."""
    deleted_ids = {task.id for task in tasks if task.status == "pending"}
    changed = False
    for task in tasks:
        if task.status != "pending" and (task.result or {}).get("resumed_by") in deleted_ids:
            task.result = {key: value for key, value in task.result.items() if key != "resumed_by"}
            session.add(task)
            changed = True
    if changed:
        session.commit()


def _cleanup_tasks_on_shutdown():
    """Delete pending jobs and interrupt resumable work before shutdown."""
    try:
        with Session(db.engine) as session:
            tasks = session.exec(select(ProcessingTask)).all()
            changed = False
            for t in tasks:
                if t.status == "running":
                    t.status = "interrupted" if is_resumable(t) else "cancelled"
                    t.finished_at = datetime.now()
                    session.add(t)
                    changed = True
                elif t.status == "pending":
                    session.delete(t)
                    changed = True
            if changed:
                session.commit()
            _clear_deleted_resume_links(session, tasks)
    except Exception as e:
        logger.warning("Task cleanup on shutdown failed: %s", e)


def _prewarm_clip() -> None:
    """Load the CLIP bundle in a background thread at startup.

    Torch's first import on Windows takes 10+ seconds due to DLL scanning.
    Starting this early means the bundle is ready before the user triggers a task.
    """
    try:
        from app.clip_onnx import get_clip_encoder

        get_clip_encoder()
        logger.info("OpenCLIP bundle pre-loaded")
    except Exception as exc:
        logger.warning(
            "OpenCLIP pre-warm failed (will retry on first use): %s", exc
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.ready = False
    # Each stage logs before it runs (not just on failure) so a hang shows up
    # in omoide.log as "Starting X..." with no matching completion line,
    # instead of leaving no trace at all — this is on the critical path that
    # gates uvicorn's socket bind, which is what the frozen binary's loading
    # screen polls for.
    logger.info("lifespan: loading processors...")
    import cv2
    cv2.setNumThreads(4)
    load_processors()
    if "torch" in sys.modules:
        sys.modules["torch"].set_num_threads(8)
    logger.info("lifespan: processors loaded")
    if settings.processors.image_embedding_processor_active:
        threading.Thread(
            target=_prewarm_clip, daemon=True, name="clip-prewarm"
        ).start()
    # Pillow's decoder limit is process-wide; derive it from settings before
    # any scan or processing thread opens an image.
    apply_pillow_limits(settings.scan.max_image_pixels)
    if settings.tagging.auto_tagging and settings.tagging.backend == "hybrid":
        from app.ram_models import prepare_ram_model_in_background
        prepare_ram_model_in_background(settings.general.models_dir, settings.tagging.ram_model_path)
    # Apply database migrations on startup (idempotent)
    logger.info("lifespan: applying migrations...")
    _apply_migrations_once()
    logger.info("lifespan: migrations applied")
    # Ensure vec0 tables exist even if Alembic couldn't create them (binary mode).
    logger.info("lifespan: ensuring vec0 tables...")
    try:
        ensure_vec_tables()
        logger.info("lifespan: vec0 tables ensured")
    except Exception as e:
        logger.warning("Could not ensure vec0 tables: %s", e)

    if db.get_migration_state() == db.MigrationState.FAILED:
        logger.warning(
            "lifespan: annotation reconciliation skipped because database "
            "migration is unavailable"
        )
    else:
        logger.info("lifespan: reconciling annotation attempts...")
        try:
            from app.annotation_tasks import start_annotation_reconciliation

            start_annotation_reconciliation()
            logger.info("lifespan: annotation reconciliation started")
        except Exception as e:
            logger.warning("Annotation reconciliation failed to start: %s", e)

    logger.info("lifespan: checking ffmpeg availability...")
    try:
        ensure_ffmpeg_available()
        logger.info("lifespan: ffmpeg availability check done")
    except Exception as e:
        logger.warning("ffmpeg availability check failed: %s", e)

    # Clean up stale tasks from previous runs to avoid blocking actions.
    # Wrapped in try/except: an unhandled exception here would propagate out
    # of the lifespan, causing uvicorn to set should_exit=True immediately
    # after binding the port — the server shuts down before serving any
    # requests and the webview window stays stuck on the loading screen.
    logger.info("lifespan: reconciling curation operations...")
    try:
        # Runs before the generic cleanup so an uncertain export is resolved (or
        # made resumable) before pending rows are pruned. It never starts a
        # worker itself; the ordinary resume path is the single execution.
        from app.services.curation_jobs import reconcile_curation_operations

        with Session(db.engine) as session:
            reconcile_curation_operations(session)
        logger.info("lifespan: curation operation reconciliation done")
    except Exception as e:
        logger.warning("Curation operation reconciliation failed: %s", e)
    logger.info("lifespan: cleaning up stale tasks...")
    accept_resumed_tasks()
    try:
        _cleanup_tasks_on_startup()
        logger.info("lifespan: stale task cleanup done")
    except Exception as e:
        logger.warning("Task cleanup on startup failed: %s", e)
    logger.info("lifespan: configuring auto-scan job...")
    try:
        configure_auto_scan_job()
        logger.info("lifespan: auto-scan job configured")
    except Exception as e:
        logger.warning("Auto-scan job setup failed: %s", e)
    logger.info("lifespan: configuring training run reconciliation...")
    try:
        configure_training_reconcile_job()
        logger.info("lifespan: training run reconciliation configured")
    except Exception as e:
        logger.warning("Training run reconciliation setup failed: %s", e)
    logger.info("lifespan: startup complete, serving requests")
    app.state.ready = True
    try:
        yield
    finally:
        app.state.ready = False
        # Stop new work before interrupting existing tasks. AsyncIOScheduler's
        # shutdown callback runs on the next event-loop turn.
        stop_resumed_tasks()
        if scheduler.running:
            scheduler.pause()
            scheduler.shutdown(wait=False)
            await asyncio.sleep(0)
        # Stop the bounded history outbox before database shutdown. This wake
        # interrupts its idle wait; its cleanup-only socket deadline bounds a
        # currently active acknowledgement.
        try:
            from app.annotation_tasks import stop_annotation_reconciliation

            stop_annotation_reconciliation()
        except Exception as e:
            logger.warning("Annotation reconciliation shutdown failed: %s", e)
        # On shutdown, clean up tasks so next run starts cleanly.
        _cleanup_tasks_on_shutdown()
        await to_thread.run_sync(join_resumed_workers)


logger.debug(settings)

# Enable persistent file logging inside the active data_dir
try:
    configure_file_logging(settings.general.data_dir / "logs")
except Exception:
    # Non-fatal if file logging cannot be initialized
    pass

app = FastAPI(lifespan=lifespan, redoc_url=None, dependencies=[Depends(require_mutation_allowed)])


def _json_safe_validation_input(value):
    """Keep rejected nonfinite input representable in a JSON error response."""
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {key: _json_safe_validation_input(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe_validation_input(item) for item in value]
    return value


@app.exception_handler(RequestValidationError)
async def request_validation_exception_handler(request: Request, exc: RequestValidationError):
    # Preserve FastAPI's normal error shape. Never log the request body or its
    # validation inputs; only sanitize values that JSONResponse cannot encode.
    return JSONResponse(status_code=422, content={
        "detail": jsonable_encoder(_json_safe_validation_input(exc.errors())),
    })


install_curation_guard(app)
origins = [os.environ.get("DOMAIN", ""), "http://localhost:5173"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
if _workstation_browser_hardening_enabled():
    app.middleware("http")(enforce_same_origin_browser_requests)


# @app.middleware("http")
# async def add_accept_ranges_header(request: Request, call_next):
#     # First, get the response from the actual endpoint (e.g., StaticFiles)
#     response = await call_next(request)

#     # Check if the request path was for the /originals mount point
#     if request.url.path.startswith("/originals"):
#         # If so, add the header to the response
#         response.headers["Accept-Ranges"] = "bytes"

#     return response


app.include_router(curation_api.router, prefix="/api/curation", tags=["curation-fixtures"])
app.include_router(proc_router, prefix="/api", tags=["processors"])
app.include_router(media, prefix="/api/media", tags=["media"])
app.include_router(merge_queue_router, prefix="/api/persons", tags=["person"])
app.include_router(person, prefix="/api/person", tags=["person"])
from app.api.social_brands import router as social_brands_router
app.include_router(social_brands_router, prefix="/api/social-brands", tags=["social-brands"])
app.include_router(tasks, prefix="/api/tasks", tags=["tasks"])
from app.api.face_frames import router as face_frames

app.include_router(face, prefix="/api/faces", tags=["faces"])
app.include_router(face_frames, prefix="/api/faces", tags=["faces"])
app.include_router(tags, prefix="/api/tags", tags=["tags"])
app.include_router(search, prefix="/api/search", tags=["search"])
app.include_router(blur.router, prefix="/api/blur", tags=["blur"])
app.include_router(duplicates, prefix="/api/duplicates", tags=["duplicates"])
app.include_router(config, prefix="/api/config", tags=["config"])
app.include_router(missing, prefix="/api/missing", tags=["missing"])
app.include_router(nopersons, prefix="/api/nopersons", tags=["nopersons"])
from app.api.watermarks import router as watermarks_router
app.include_router(watermarks_router, prefix="/api/watermarks", tags=["watermarks"])
app.include_router(nofaces, prefix="/api/nofaces", tags=["nofaces"])
app.include_router(untagged, prefix="/api/untagged", tags=["untagged"])
app.include_router(
    shortvideos, prefix="/api/shortvideos", tags=["shortvideos"]
)
app.include_router(
    lowresolution, prefix="/api/lowresolution", tags=["lowresolution"]
)
app.include_router(noexifdate, prefix="/api/noexifdate", tags=["noexifdate"])
app.include_router(broken.router, prefix="/api/broken", tags=["broken"])
app.include_router(memories, prefix="/api/memories", tags=["memories"])
app.include_router(stats, prefix="/api/stats", tags=["stats"])
app.include_router(albums, prefix="/api/albums", tags=["albums"])
app.include_router(
    annotations.router, prefix="/api/annotations", tags=["annotations"]
)
app.include_router(events, prefix="/api/events", tags=["events"])
app.include_router(places, prefix="/api/places", tags=["places"])
app.include_router(exports.router, prefix="/api/export", tags=["export"])
app.include_router(datasets.router, prefix="/api/datasets", tags=["datasets"])
app.include_router(repairs.router, prefix="/api/repairs", tags=["repairs"])


def _accepts_encoding(value: str, encoding: str) -> bool:
    """Respect explicit exclusions, including gzip;q=0 with a wildcard."""
    qualities = {}
    for part in value.lower().split(","):
        token, *parameters = part.strip().split(";")
        quality = 1.0
        for parameter in parameters:
            key, _, raw = parameter.strip().partition("=")
            if key == "q":
                try:
                    quality = float(raw)
                except ValueError:
                    quality = 0.0
        qualities[token] = quality if 0 <= quality <= 1 else 0.0
    return qualities.get(encoding, qualities.get("*", 0.0)) > 0


def _is_compressible_text(content_type: str) -> bool:
    content_type = content_type.split(";")[0]
    return content_type != "text/event-stream" and (
        content_type.startswith("text/")
        or content_type in {"application/json", "application/javascript", "application/xml"}
        or content_type.endswith("+json")
    )


class TextGZipResponder(GZipResponder):
    async def send_with_compression(self, message):
        await super().send_with_compression(message)
        if message["type"] == "http.response.start":
            # Do not recompress images, video, archives or SSE.
            content_type = Headers(raw=message["headers"]).get("content-type", "")
            self.content_type_is_excluded = not _is_compressible_text(content_type)


class TextGZipMiddleware(GZipMiddleware):
    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_with_vary(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(raw=message["headers"])
                if (_is_compressible_text(headers.get("content-type", ""))
                        and "accept-encoding" not in headers.get("vary", "").lower()):
                    headers.add_vary_header("Accept-Encoding")
            await send(message)

        headers = Headers(scope=scope)
        if ("range" not in headers
                and _accepts_encoding(headers.get("accept-encoding", ""), "gzip")):
            responder = TextGZipResponder(self.app, self.minimum_size, compresslevel=self.compresslevel)
            await responder(scope, receive, send_with_vary)
        else:
            await self.app(scope, receive, send_with_vary)


class TransportStaticFiles(StaticFiles):
    """Serve build sidecars without changing logical URLs or old chunk retention."""
    async def get_response(self, path, scope):
        headers = Headers(scope=scope)
        response = None
        encoded = False
        if (path.endswith((".js", ".css", ".json", ".svg", ".html", ".txt"))
                and "range" not in headers
                and _accepts_encoding(headers.get("accept-encoding", ""), "gzip")):
            try:
                response = await super().get_response(path + ".gz", scope)
                encoded = response.status_code in {200, 304}
            except StarletteHTTPException as exc:
                if exc.status_code != 404:
                    raise
        if not encoded:
            response = await super().get_response(path, scope)
        if response.status_code in {200, 206, 304}:
            hashed = re.fullmatch(r"assets/.+-[A-Za-z0-9_-]{8,}\.[^.]+", path)
            response.headers["Cache-Control"] = (
                "private, max-age=31536000, immutable" if hashed else "private, no-cache"
            )
            response.headers["Vary"] = "Accept-Encoding"
            if encoded:
                response.headers["Content-Encoding"] = "gzip"
                if response.status_code != 304:
                    response.headers["Content-Type"] = mimetypes.guess_type(path)[0] or "application/octet-stream"
        return response


app.add_middleware(TextGZipMiddleware, minimum_size=1000, compresslevel=6)


@app.get("/thumbnails/{file_path:path}", include_in_schema=False)
async def serve_thumbnail(file_path: str, request: Request):
    def _response():
        base = settings.general.thumb_dir.resolve()
        try:
            full_path = (base / file_path).resolve()
            full_path.relative_to(base)
            stat_result = full_path.stat()
            if not full_path.is_file():
                raise ValueError("not a file")
        except (OSError, RuntimeError, ValueError):
            raise HTTPException(status_code=404, detail="File not found")
        # Nanosecond timestamps + inode distinguish in-place edits and atomic
        # replacement, including equal-size rewrites with a preserved mtime.
        version = f"{stat_result.st_dev}:{stat_result.st_ino}:{stat_result.st_size}:{stat_result.st_mtime_ns}:{stat_result.st_ctime_ns}"
        etag = '"' + hashlib.sha256(version.encode()).hexdigest() + '"'
        response = FileResponse(
            full_path, stat_result=stat_result,
            media_type=mimetypes.guess_type(full_path)[0] or "application/octet-stream",
            headers={"Cache-Control": "private, no-cache", "ETag": etag, "Accept-Ranges": "bytes"},
        )
        # If-None-Match takes precedence over dates; '*' also matches an existing file.
        matches = request.headers.get("if-none-match")
        not_modified = (
            any(tag.strip().removeprefix("W/") in {etag, "*"} for tag in matches.split(","))
            if matches is not None else StaticFiles.is_not_modified(None, response.headers, request.headers)
        )
        if not_modified:
            return NotModifiedResponse(response.headers)
        return response

    return await to_thread.run_sync(_response)


@app.get("/originals/{file_path:path}", include_in_schema=False)
async def serve_original_media(file_path: str):
    requested_path = Path(file_path)

    media_dirs = [base for base, _ in settings.general.resolved_media_dirs()]
    candidates: list[Path] = []

    if requested_path.is_absolute():
        candidates.append(requested_path)
    else:
        candidates.append(Path("/") / requested_path)

    for media_dir in media_dirs:
        candidates.append(media_dir / requested_path)

    def _is_within(path: Path, base: Path) -> bool:
        try:
            path.relative_to(base)
            return True
        except ValueError:
            return False

    resolved_target: Path | None = None
    seen: set[Path] = set()

    for candidate in candidates:
        try:
            normalized = candidate.resolve(strict=False)
        except RuntimeError:
            continue

        if normalized in seen:
            continue
        seen.add(normalized)

        if not any(
            _is_within(normalized, media_dir) for media_dir in media_dirs
        ):
            # A person-media move can deliberately relocate an existing item
            # outside the configured scan roots. Allow only paths that are
            # already recorded in the local library; never expose arbitrary
            # filesystem paths from this endpoint.
            with Session(db.engine) as session:
                known_media = session.exec(
                    select(Media.id).where(Media.path == str(normalized))
                ).first()
            if not known_media:
                continue

        if not normalized.is_file():
            continue

        resolved_target = normalized
        break

    if resolved_target is None:
        raise HTTPException(status_code=404, detail="File not found")

    from app.raw import RAW_SUFFIXES, open_image
    if resolved_target.suffix.lower() in {".heic", ".heif"} | RAW_SUFFIXES:

        def _to_jpeg() -> bytes:
            pillow_heif.register_heif_opener()
            with open_image(resolved_target) as source:
                img = ImageOps.exif_transpose(source).convert("RGB")
            buf = io.BytesIO()
            img.convert("RGB").save(buf, format="JPEG", quality=92)
            return buf.getvalue()

        jpeg_bytes = await to_thread.run_sync(_to_jpeg)
        return Response(content=jpeg_bytes, media_type="image/jpeg")

    mime_type, _ = mimetypes.guess_type(resolved_target)
    if mime_type is None:
        mime_type = "application/octet-stream"

    response = FileResponse(resolved_target, media_type=mime_type)
    response.headers["Accept-Ranges"] = "bytes"

    return response


app.mount(
    "/static",
    TransportStaticFiles(directory=str(settings.general.static_dir), html=True),
    name="static",
)
# app.mount(
#     "/media",
#     StaticFiles(directory=settings.general.media_dirs),
#     name="media",
# )


def resolve_path(path):
    """Get absolute path to resource, works for dev and for PyInstaller"""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        # Running in a PyInstaller bundle
        base_path = Path(sys._MEIPASS)
    else:
        # Running in a normal Python environment
        base_path = Path(".")

    return base_path / path


@app.get("/api/version", tags=["meta"])
async def get_version():
    return {"version": APP_VERSION}


@app.get("/api/health", tags=["meta"])
async def get_health():
    head = getattr(app.state, "migration_head", None)
    if (
        not getattr(app.state, "ready", False)
        or db.get_migration_state() != db.MigrationState.APPLIED
        or not head
    ):
        return JSONResponse(status_code=503, content={"status": "unavailable"})
    return {"status": "ok", "migrations": head}


@app.get("/api/version/update", tags=["meta"])
async def get_version_update():
    repo = settings.general.update_check_repo
    if not repo:
        return {
            "update_check_enabled": False,
            "current_version": APP_VERSION,
        }
    info = await to_thread.run_sync(
        get_latest_release_info,
        repo,
        APP_VERSION,
        settings.general.update_check_cache_minutes,
        settings.general.update_check_timeout_seconds,
    )
    return info


@app.api_route(
    "/api/{path:path}",
    methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    include_in_schema=False,
)
async def unknown_api_route(path: str):
    return JSONResponse(status_code=404, content={"detail": "Not Found"})


@app.get("/{full_path:path}", include_in_schema=False)
async def spa_catch_all(full_path: str):
    index_html_path = settings.general.static_dir / "index.html"

    try:
        # 1. Read the static index.html file content
        with open(index_html_path, "r") as f:
            html_content = f.read()
    except FileNotFoundError:
        return Response(content="Frontend not found", status_code=404)

    def _bool_to_js(value: bool) -> str:
        return "true" if value else "false"

    config = {
        "VITE_API_PRESENTATION_MODE": _bool_to_js(
            bool(settings.general.presentation_mode)
        ),
        "VITE_API_ENABLE_PEOPLE": _bool_to_js(
            bool(settings.general.enable_people)
        ),
        "VITE_API_MEME_MODE": _bool_to_js(bool(settings.general.meme_mode)),
        "VITE_API_IS_DOCKER": _bool_to_js(bool(settings.general.is_docker)),
        "VITE_API_REPAIRS_ENABLED": _bool_to_js(bool(settings.repairs.enabled)),
        "VITE_API_EVENTS_ENABLED": _bool_to_js(
            bool(settings.events.events_enabled)
        ),
        "PERSON_RELATIONSHIP_MAX_NODES": str(
            settings.general.person_relationship_max_nodes
        ),
        "APP_VERSION": APP_VERSION,
    }
    config_script = (
        f"<script>window.runtimeConfig = {json.dumps(config)};</script>"
    )
    modified_html = html_content.replace(
        "</head>", f"{config_script}</head>", 1
    )

    return HTMLResponse(
        content=modified_html,
        headers={"Cache-Control": "private, no-cache, max-age=0, must-revalidate"},
    )


def run_server():
    """Runs the Uvicorn server."""
    global server
    logger.info(
        "run_server: starting uvicorn on 127.0.0.1:8123... (pid=%s)",
        os.getpid(),
    )
    config = uvicorn.Config(app, host="127.0.0.1", port=8123)
    server = uvicorn.Server(config)
    server.run()


def shutdown():
    """Signals the Uvicorn server to shut down."""
    if server is None:
        return
    if server:
        print("Shutting down Uvicorn server...")
        server.should_exit = True
        # Give the server a moment to close its connections
        time.sleep(1)


def run_migrations():
    """Runs Alembic migrations programmatically.

    Locates `alembic.ini` and the `alembic/` scripts whether running
    from source or from a PyInstaller bundle (sys._MEIPASS).
    """
    logger.info("Running database migrations...")
    try:
        _apply_migrations_once()
        logger.info("Migrations applied successfully.")
    except Exception as e:
        logger.error("Error applying migrations: %s", e)
        raise


def _apply_migrations_once() -> None:
    """Run migrations at most once per process."""
    global _migrations_applied
    if (
        _migrations_applied
        and db.get_migration_state() == db.MigrationState.APPLIED
    ):
        return
    with _migrations_lock:
        if (
            _migrations_applied
            and db.get_migration_state() == db.MigrationState.APPLIED
        ):
            return
        # The configured engine may have changed since a prior successful run.
        # Never retain the old database's success flag across a fresh attempt.
        _migrations_applied = False
        app.state.ready = False
        app.state.migration_head = None
        db.run_migrations()
        from alembic.migration import MigrationContext

        with db.engine.connect() as connection:
            heads = MigrationContext.configure(connection).get_current_heads()
        if len(heads) != 1:
            raise RuntimeError("Database must have exactly one applied migration head")
        app.state.migration_head = heads[0]
        _migrations_applied = True


if __name__ == "__main__":
    # 1. Run database migrations before starting the app
    # Ensure SQLITE_VEC_PATH is set to the correct bundled library name
    try:
        if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
            # Prefer the actual bundled filename if present
            base = Path(sys._MEIPASS)
            candidates = []
            try:
                for pat in ("vec0*.dll", "vec0*.so", "vec0*.dylib"):
                    candidates += list(base.glob(pat))
            except Exception:
                candidates = []

            if candidates:
                os.environ["SQLITE_VEC_PATH"] = str(candidates[0])
            else:
                # Fallback to conventional name; env.py/database will also try stripping suffix
                if sys.platform in ("win32", "cygwin"):
                    vec_name = "vec0.dll"
                elif sys.platform == "darwin":
                    vec_name = "vec0.dylib"
                else:
                    vec_name = "vec0.so"
                os.environ["SQLITE_VEC_PATH"] = str(base / vec_name)
    except Exception:
        # Non-fatal: alembic/env.py and database hooks will also attempt to set this
        pass
    # Show the window immediately with a lightweight loading page
    loading_html = """
    <html>
      <head>
        <meta charset='utf-8' />
        <title>omoide</title>
        <style>
          body { margin:0; font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; background:#0b0b0c; color:#e6e6e6; }
          .wrap { height:100vh; display:flex; align-items:center; justify-content:center; flex-direction:column; gap:16px; }
          .spinner { width:48px; height:48px; border:4px solid #2d2f36; border-top-color:#6aa3ff; border-radius:50%; animation:spin 1s linear infinite; }
          @keyframes spin { to { transform: rotate(360deg); } }
          .sub { color:#9aa0a6; font-size:14px; }
        </style>
      </head>
      <body>
        <div class='wrap'>
          <div class='spinner'></div>
          <div>Starting omoide…</div>
          <div class='sub'>Preparing database and services</div>
        </div>
      </body>
    </html>
    """

    def _resolve_window_icon() -> str | None:
        if sys.platform.startswith("win"):
            candidates = [
                "dist/brand/favicon.ico",
                "frontend/public/brand/favicon.ico",
            ]
        elif sys.platform == "darwin":
            candidates = [
                "dist/brand/favicon.icns",
                "frontend/public/brand/favicon.icns",
                "dist/brand/favicon.ico",
                "frontend/public/brand/favicon.ico",
            ]
        else:
            candidates = [
                "dist/brand/app-icon.png",
                "frontend/public/brand/app-icon.png",
                "dist/brand/favicon.ico",
                "frontend/public/brand/favicon.ico",
            ]
        for rel in candidates:
            candidate = resolve_path(rel)
            if candidate.exists():
                return os.fspath(candidate)
        return None

    window_icon = _resolve_window_icon()

    window = webview.create_window(
        "omoide",
        html=loading_html,
        width=1280,
        height=720,
    )

    def _boot_and_switch():
        logger.info("Boot: running migrations…")
        # Run migrations first (may take time on first launch)
        try:
            run_migrations()
        except Exception as e:
            logger.error("Migrations failed: %s", e)
        logger.info("Boot: starting server thread…")
        # Start the Uvicorn server in background
        server_thread = threading.Thread(target=run_server, daemon=True)
        server_thread.start()
        logger.info("Boot: waiting for server to become reachable…")
        # Wait until server is reachable, then switch the window to the app URL
        host, port = "127.0.0.1", 8123
        deadline = time.time() + 120
        while time.time() < deadline:
            try:
                with socket.create_connection((host, port), timeout=0.5):
                    break
            except OSError:
                time.sleep(0.25)
        logger.info("Boot: server reachable, loading app UI")
        try:
            window.load_url(f"http://{host}:{port}")
        except Exception:
            pass

    # Register shutdown and enter UI loop immediately
    window.events.closed += shutdown
    preferred_gui = _preferred_webview_gui()
    webview_storage_dir = get_os_app_config_dir() / "webview"
    webview_storage_dir.mkdir(parents=True, exist_ok=True)
    try:
        if preferred_gui:
            webview.start(
                _boot_and_switch,
                gui=preferred_gui,
                icon=window_icon,
                private_mode=False,
                storage_path=os.fspath(webview_storage_dir),
            )
        else:
            webview.start(
                _boot_and_switch,
                icon=window_icon,
                private_mode=False,
                storage_path=os.fspath(webview_storage_dir),
            )
    except RuntimeError as exc:
        # pywebview's import_winforms() only catches ImportError, so a
        # RuntimeError from pythonnet/clr_loader (e.g. "Failed to resolve
        # Python.Runtime.Loader.Initialize") propagates uncaught.  Show a
        # human-readable message box instead of a raw traceback.
        logger.exception("Failed to start webview window: %s", exc)
        if sys.platform.startswith("win"):
            import ctypes

            ctypes.windll.user32.MessageBoxW(
                0,
                (
                    f"Failed to initialize the application window.\n\n"
                    f"Error: {exc}\n\n"
                    "A likely cause is that Windows blocked the DLLs when "
                    "the archive was extracted.  Try the following:\n\n"
                    "  1. Open PowerShell in the application folder and run:\n"
                    "       Get-ChildItem -Recurse | Unblock-File\n"
                    "  2. Then launch the application again.\n\n"
                    "If the problem persists, please report it at:\n"
                    "https://github.com/einaeffchen/omoide/issues"
                ),
                "Omoide \u2013 Startup Error",
                0x10,  # MB_ICONERROR
            )
        sys.exit(1)
