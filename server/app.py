"""Same-origin API for the mobile app. Run one Uvicorn process per GPU."""
import asyncio
import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import time
from collections import deque
from contextlib import asynccontextmanager, contextmanager, suppress
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from urllib.parse import urlsplit

from fastapi import FastAPI, Header, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from .pipeline import ROOT, JobPool, process, validate
from .upload_log import UploadLog

DATA = Path(os.getenv("JOBS_DIR", ROOT / "data/jobs")).resolve()
MAX_BYTES = 200 * 1024 * 1024
RETENTION = 24 * 3600
MIN_FREE = 5 * 1024 ** 3
MAX_UPLOADS = 2
MAX_QUEUE = 4
MAX_PER_MINUTE = 12
PREFIX = "/api/v1/jobs"
lock = Lock()


@contextmanager
def database():
    db = sqlite3.connect(DATA / "jobs.sqlite3", timeout=10)
    db.row_factory = sqlite3.Row
    try:
        with db:
            yield db
    finally:
        db.close()


def report(job, state, *, profiles=None, camera=None, error=None, warning=None):
    manifest = None
    if profiles:
        manifest = json.dumps(dict(schema_version=2, job_id=job, revision=len(profiles),
                                   format="sog", sog_version=3, default_profile="lite",
                                   camera=camera, profiles=profiles))
    with database() as db:
        db.execute("""UPDATE jobs SET state=?, updated=?, error=?, warning=?,
                   manifest=COALESCE(?,manifest) WHERE id=?""",
                   (state, time.time(), error, warning, manifest, job))


def clean_outputs(job, *, remove_models):
    """Clean generated artifacts of a finished managed job. Always keep the upload."""
    folder = DATA / job
    if not re.fullmatch(r"j_[a-f0-9]{24}", job) or folder.resolve() != folder:
        raise ValueError("Invalid job directory")
    if not folder.exists():
        return
    # Model expiry also retires the database row. The original stays in place
    # under its job ID even when the job is no longer in the browser's history.
    if remove_models:
        for name in ("lite.sog", "quality.sog"):
            (folder / name).unlink(missing_ok=True)
    for scratch in folder.glob("scratch-*"):
        if scratch.is_dir() and scratch.resolve() == scratch:
            shutil.rmtree(scratch)


def sweep():
    cutoff = time.time() - RETENTION
    with database() as db:
        db.execute("""UPDATE jobs SET state='expired', manifest=NULL
                      WHERE managed=1 AND state IN ('ready','failed') AND updated<=?""", (cutoff,))
        rows = db.execute("""SELECT id,state,updated FROM jobs
                             WHERE managed=1 AND state IN ('ready','failed','expired')""").fetchall()
    for row in rows:
        try:
            clean_outputs(row["id"], remove_models=row["state"] != "ready")
        except (OSError, ValueError):
            logging.exception("Cleanup deferred for %s", row["id"])
            continue
        if row["state"] == "expired" and row["updated"] <= cutoff:
            with database() as db:
                db.execute("DELETE FROM jobs WHERE id=? AND state='expired'", (row["id"],))


async def cleanup_loop():
    while True:
        await asyncio.sleep(300)
        try:
            await asyncio.to_thread(sweep)
        except Exception:
            logging.exception("Job cleanup failed")


def work(job, pool):
    # Publish the final state only after temporary files and log handles close.
    final = ("failed", {"error": "WORKER_INTERRUPTED"})

    def publish(state, **info):
        nonlocal final
        if state in ("ready", "failed"):
            final = (state, info)
        else:
            report(job, state, **info)

    try:
        process(DATA / job, publish, pool)
    except Exception:
        logging.exception("Job %s could not run", job)
    with database() as db:
        managed = db.execute("SELECT managed FROM jobs WHERE id=?", (job,)).fetchone()[0]
    if managed:
        try:
            clean_outputs(job, remove_models=final[0] == "failed")
        except (OSError, ValueError):
            logging.exception("Cleanup deferred for %s", job)
    report(job, final[0], **final[1])


@asynccontextmanager
async def lifespan(app):
    DATA.mkdir(parents=True, exist_ok=True)
    with database() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY, owner TEXT, token TEXT, digest TEXT, created REAL,
            updated REAL, state TEXT, manifest TEXT, error TEXT, warning TEXT,
            UNIQUE(owner, token))""")
        if "managed" not in {row["name"] for row in db.execute("PRAGMA table_info(jobs)")}:
            db.execute("ALTER TABLE jobs ADD COLUMN managed INTEGER NOT NULL DEFAULT 0")
        pending = db.execute("""SELECT * FROM jobs WHERE state NOT IN ('ready','failed','expired')
                                ORDER BY created""").fetchall()
    for path in DATA.glob("incoming-*.tmp"):
        path.unlink(missing_ok=True)
    app.state.uploads = 0
    app.state.submissions = deque()
    with JobPool() as pool:
        app.state.pool = pool
        if getattr(app.state, "preload_model", False):
            pool.model.start()
        for job in pending:
            if job["state"] == "queued":
                pool.submit(work, job["id"])
            elif job["manifest"]:
                report(job["id"], "ready", warning="QUALITY_FAILED")
            else:
                report(job["id"], "failed", error="WORKER_INTERRUPTED")
        sweep()
        logger = logging.getLogger("mobile.jobs")
        logger.setLevel(logging.INFO)
        logger.propagate = False
        handler = RotatingFileHandler(DATA / "access.log", maxBytes=2_000_000, backupCount=2, encoding="utf8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
        logger.addHandler(handler)
        cleaner = asyncio.create_task(cleanup_loop())
        try:
            yield
        finally:
            cleaner.cancel()
            with suppress(asyncio.CancelledError):
                await cleaner
            logger.removeHandler(handler)
            handler.close()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def guard(request: Request, call_next):
    if not request.url.path.startswith("/api/"):
        return await call_next(request)
    upload = request.method == "POST" and request.url.path == PREFIX
    if request.method == "POST":
        origin = request.headers.get("origin")
        if origin and urlsplit(origin).netloc != request.headers["host"]:
            return JSONResponse({}, 403)
        size = request.headers.get("content-length", "")
        maximum = 4096 if request.url.path.endswith("/stored") else MAX_BYTES + 65536
        if not size.isdecimal() or len(size) > 12 or int(size) > maximum:
            return JSONResponse({}, 413)
    if upload:
        # Reserve a slot before Starlette parses and spools the multipart body.
        limits = request.app.state
        now = time.monotonic()
        while limits.submissions and limits.submissions[0] <= now - 60:
            limits.submissions.popleft()
        if limits.uploads >= MAX_UPLOADS or len(limits.submissions) >= MAX_PER_MINUTE:
            return JSONResponse({}, 429, headers={"Retry-After": "60"})
        limits.submissions.append(now)
        limits.uploads += 1
    start = time.perf_counter()
    trace = request.headers.get("x-poll-id", "")
    if not re.fullmatch("[a-f0-9]{16}", trace):
        trace = "-"
    code = 500
    try:
        if upload and (await asyncio.to_thread(shutil.disk_usage, DATA)).free < MIN_FREE + 2 * int(size):
            response = JSONResponse({}, 507)
        else:
            response = await call_next(request)
        if getattr(request.state, "upload_expired", False):
            response = JSONResponse({"detail": "Upload inactive"}, 408, headers={"Connection": "close"})
        code = response.status_code
    finally:
        if upload:
            limits.uploads -= 1
        # Record timings up to the response headers. Never log request bodies,
        # URL queries, upload keys or session cookies.
        route = request.scope.get("route")
        job_id = request.path_params.get("job", "")
        logging.getLogger("mobile.jobs").info(
            "%s %s job=%s poll=%s status=%s ms=%.1f", request.method,
            getattr(route, "path", "-"), job_id if re.fullmatch(r"j_[a-f0-9]{24}", job_id) else "-",
            trace, code, (time.perf_counter() - start) * 1000)
    response.headers["Cache-Control"] = "no-store"
    return response


# Install outside the request middleware so it sees the original ASGI stream.
app.add_middleware(UploadLog)


@app.get("/api/v1/session", status_code=204)
def session(request: Request, response: Response):
    # Establish ownership before uploading, even if the POST response is lost.
    owner = request.cookies.get("mobile_session") or secrets.token_urlsafe(32)
    response.set_cookie("mobile_session", owner, httponly=True, max_age=90 * 86400,
                        secure=request.url.scheme == "https", samesite="strict", path="/api")


@app.get(PREFIX)
def history(request: Request, response: Response):
    """Backfill this browser's previous jobs without sharing other devices' data."""
    owner = request.cookies.get("mobile_session")
    if not owner:
        return {"jobs": []}
    session(request, response)
    with database() as db:
        rows = db.execute("""SELECT id, state, created, updated, manifest, managed FROM jobs
                          WHERE owner=? AND state!='expired' ORDER BY created DESC""", (owner,)).fetchall()
    return {"jobs": [summary(row) for row in rows]}


@app.post(PREFIX, status_code=202)
def create(request: Request, video: UploadFile, idempotency_key: str = Header(min_length=1, max_length=128)):
    trace = request.state.upload_id
    logger = logging.getLogger("mobile.jobs")
    owner = request.cookies.get("mobile_session")
    if not owner:
        raise HTTPException(403)
    if not video.size or video.size > MAX_BYTES:
        raise HTTPException(413 if video.size else 422)
    started = time.perf_counter()
    incoming = NamedTemporaryFile(dir=DATA, prefix="incoming-", suffix=".tmp", delete=False)
    path = Path(incoming.name)
    try:
        with incoming:
            digest = hashlib.sha256()
            while chunk := video.file.read(1024 * 1024):
                digest.update(chunk)
                incoming.write(chunk)
        saved = time.perf_counter()
        status = validate(path)
        logger.info("upload=%s video_bytes=%s copy_ms=%.1f validate_ms=%.1f validation=%s",
                    trace, video.size, (saved - started) * 1000,
                    (time.perf_counter() - saved) * 1000, status or "ok")
        if status:
            raise HTTPException(status)
        with lock, database() as db:
            prev = db.execute("SELECT * FROM jobs WHERE owner=? AND token=?", (owner, idempotency_key)).fetchone()
            if prev:
                if prev["digest"] != digest.hexdigest():
                    raise HTTPException(409)
                logger.info("upload=%s reused job=%s", trace, prev["id"])
                return dict(job_id=prev["id"], state=prev["state"])
            if db.execute("SELECT count(*) FROM jobs WHERE state='queued'").fetchone()[0] >= MAX_QUEUE:
                raise HTTPException(429)
            job = "j_" + secrets.token_hex(12)
            folder = DATA / job
            folder.mkdir()
            now = time.time()
            db.execute("""INSERT INTO jobs (id,owner,token,digest,created,updated,state,managed)
                          VALUES (?,?,?,?,?,?,'queued',1)""",
                       (job, owner, idempotency_key, digest.hexdigest(), now, now))
            # Commit ownership before moving private data out of the temporary
            # upload area. Startup can recover either side of an interruption.
            db.commit()
            try:
                path.replace(folder / "input.mp4")
            except OSError:
                db.execute("DELETE FROM jobs WHERE id=?", (job,))
                db.commit()
                folder.rmdir()
                raise
            request.app.state.pool.submit(work, job)
            logger.info("upload=%s queued job=%s", trace, job)
            return dict(job_id=job, state="queued")
    finally:
        path.unlink(missing_ok=True)


def owned(request, job, *, include_expired=False):
    with database() as db:
        row = db.execute("SELECT * FROM jobs WHERE id=? AND owner=?",
                         (job, request.cookies.get("mobile_session"))).fetchone()
    if not row:
        raise HTTPException(404)
    if row["state"] == "expired" and not include_expired:
        raise HTTPException(410)
    return row


def summary(row):
    job = row["id"]
    state = row["state"]
    end = row["updated"] if state in ("ready", "failed") else time.time()
    result = dict(job_id=job, state=state, created_ms=int(row["created"] * 1000),
                  elapsed_ms=int((end - row["created"]) * 1000),
                  updated_at=datetime.fromtimestamp(row["updated"], timezone.utc).isoformat())
    if row["manifest"]:
        result.update(manifest_url=f"{PREFIX}/{job}/manifest.json",
                      manifest_revision=json.loads(row["manifest"])["revision"])
        if state == "ready":
            result["archive"] = "release" if row["managed"] else "retain"
    return result


class Receipt(BaseModel):
    revision: int
    sha256: dict[str, str]


@app.post(PREFIX + "/{job}/stored", status_code=204)
def stored(request: Request, job: str, receipt: Receipt):
    row = owned(request, job, include_expired=True)
    if row["state"] == "expired":
        return
    if not row["managed"] or row["state"] != "ready" or not row["manifest"]:
        raise HTTPException(409)
    data = json.loads(row["manifest"])
    expected = {p["id"]: p.get("sha256") for p in data["profiles"]}
    if receipt.revision != data["revision"] or not expected or receipt.sha256 != expected:
        raise HTTPException(409)
    with database() as db:
        db.execute("UPDATE jobs SET state='expired', manifest=NULL WHERE id=? AND managed=1", (job,))
    try:
        clean_outputs(job, remove_models=True)
    except (OSError, ValueError):
        logging.exception("Cleanup deferred for %s", job)


@app.get(PREFIX + "/{job}")
def status(request: Request, job: str):
    row = owned(request, job)
    state = row["state"]
    result = summary(row)
    if state == "queued":
        with database() as db:
            result["queue_position"] = db.execute(
                "SELECT count(*) FROM jobs WHERE state='queued' AND created<=?", (row["created"],)
            ).fetchone()[0]
    if state == "packing":
        result["progress"] = dict(completed=result.get("manifest_revision", 0), total=2, unit="profiles")
    for key in ("error", "warning"):
        if row[key]:
            result[key] = dict(code=row[key], message=row[key].replace("_", " ").capitalize())
    return result


@app.get(PREFIX + "/{job}/manifest.json")
def manifest(request: Request, job: str):
    value = owned(request, job)["manifest"]
    if not value:
        raise HTTPException(409)
    return json.loads(value)


@app.get(PREFIX + "/{job}/assets/{name}")
def asset(request: Request, job: str, name: str):
    if name not in [p["id"] + ".sog" for p in manifest(request, job)["profiles"]]:
        raise HTTPException(404)
    return FileResponse(DATA / job / name, media_type="application/octet-stream")
