"""Same-origin API for the mobile app. Run one Uvicorn process per GPU."""
import hashlib
import json
import logging
import os
import re
import secrets
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from urllib.parse import urlsplit

from fastapi import FastAPI, Header, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from .pipeline import ROOT, process, validate
from .upload_log import UploadLog

DATA = Path(os.getenv("JOBS_DIR", ROOT / "data/jobs")).resolve()
MAX_BYTES = 200 * 1024 * 1024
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


def work(job):
    try:
        process(DATA / job, lambda state, **info: report(job, state, **info))
    except Exception:
        logging.exception("Job %s could not run", job)
        report(job, "failed", error="WORKER_INTERRUPTED")


@asynccontextmanager
async def lifespan(app):
    DATA.mkdir(parents=True, exist_ok=True)
    with database() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY, owner TEXT, token TEXT, digest TEXT, created REAL,
            updated REAL, state TEXT, manifest TEXT, error TEXT, warning TEXT,
            UNIQUE(owner, token))""")
        pending = db.execute("SELECT * FROM jobs WHERE state NOT IN ('ready','failed') ORDER BY created").fetchall()
    with ThreadPoolExecutor(max_workers=1) as pool:
        app.state.pool = pool
        for job in pending:
            if job["state"] == "queued":
                pool.submit(work, job["id"])
            elif job["manifest"]:
                report(job["id"], "ready", warning="QUALITY_FAILED")
            else:
                report(job["id"], "failed", error="WORKER_INTERRUPTED")
        logger = logging.getLogger("mobile.jobs")
        logger.setLevel(logging.INFO)
        logger.propagate = False
        handler = RotatingFileHandler(DATA / "access.log", maxBytes=2_000_000, backupCount=2, encoding="utf8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
        logger.addHandler(handler)
        try:
            yield
        finally:
            logger.removeHandler(handler)
            handler.close()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None)


@app.middleware("http")
async def guard(request: Request, call_next):
    if not request.url.path.startswith("/api/"):
        return await call_next(request)
    if request.method == "POST":
        origin = request.headers.get("origin")
        if origin and urlsplit(origin).netloc != request.headers["host"]:
            return JSONResponse({}, 403)
        size = request.headers.get("content-length", "")
        if not size.isdecimal() or int(size) > MAX_BYTES + 65536:
            return JSONResponse({}, 413)
    start = time.perf_counter()
    trace = request.headers.get("x-poll-id", "")
    if not re.fullmatch("[a-f0-9]{16}", trace):
        trace = "-"
    code = 500
    try:
        response = await call_next(request)
        if getattr(request.state, "upload_expired", False):
            response = JSONResponse({"detail": "Upload inactive"}, 408, headers={"Connection": "close"})
        code = response.status_code
    finally:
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
        rows = db.execute("""SELECT id, state, created, updated, manifest FROM jobs
                          WHERE owner=? ORDER BY created DESC""", (owner,)).fetchall()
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
    with NamedTemporaryFile(dir=DATA, delete=False) as incoming:
        digest = hashlib.sha256()
        while chunk := video.file.read(1024 * 1024):
            digest.update(chunk)
            incoming.write(chunk)
    path = Path(incoming.name)
    try:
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
            if db.execute("SELECT count(*) FROM jobs WHERE state='queued'").fetchone()[0] >= 4:
                raise HTTPException(429)
            job = "j_" + secrets.token_hex(12)
            folder = DATA / job
            folder.mkdir()
            path.replace(folder / "input.mp4")
            now = time.time()
            db.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?,'queued',NULL,NULL,NULL)",
                       (job, owner, idempotency_key, digest.hexdigest(), now, now))
            db.commit()
            request.app.state.pool.submit(work, job)
            logger.info("upload=%s queued job=%s", trace, job)
            return dict(job_id=job, state="queued")
    finally:
        path.unlink(missing_ok=True)


def owned(request, job):
    with database() as db:
        row = db.execute("SELECT * FROM jobs WHERE id=? AND owner=?",
                         (job, request.cookies.get("mobile_session"))).fetchone()
    if not row:
        raise HTTPException(404)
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
    return result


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
