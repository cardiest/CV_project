"""Exercise the HTTP contract and upload validation without queueing GPU work."""
import asyncio
import sqlite3
import unittest
from collections import deque
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient

from . import app as api
from .linkcheck import BLOCK
from .preview import install_site
from .upload_log import UploadLog


class UploadTimeoutTest(unittest.IsolatedAsyncioTestCase):
    async def test_idle_request_is_closed_before_submission(self):
        site = FastAPI()
        site.state.uploads = 0
        site.state.submissions = deque()
        site.middleware("http")(api.guard)
        site.add_middleware(UploadLog, idle_seconds=0.05)
        site.post(api.PREFIX)(api.create)

        async def incomplete_body():
            yield b'--clip\r\nContent-Disposition: form-data; name="video"; filename="test.mp4"\r\n\r\n'
            await asyncio.sleep(1)

        headers = {"Content-Type": "multipart/form-data; boundary=clip", "Content-Length": "1000000",
                   "Idempotency-Key": "stalled"}
        async with AsyncClient(transport=ASGITransport(app=site), base_url="http://test") as client:
            with patch.object(api, "DATA", api.ROOT):
                result = await client.post(api.PREFIX, headers=headers, content=incomplete_body())
            self.assertEqual(result.status_code, 408)
            self.assertEqual(result.headers["connection"], "close")
            self.assertEqual(site.state.uploads, 0)


class JobTest(unittest.TestCase):
    def test_https_disables_diagnostics(self):
        with TemporaryDirectory() as folder:
            dist = Path(folder)
            (dist / "index.html").write_text("mobile")
            (dist / "network.html").write_text("diagnostics")
            (dist / "assets").mkdir()
            (dist / "assets/viewer.js").write_text("viewer")
            (dist / "assets/old.log").write_text("private")
            (dist / "sw.js").write_text("worker")
            site = FastAPI()
            install_site(site, dist, diagnostics=False)
            with TestClient(site) as client:
                self.assertEqual(client.get("/sw.js").text, "worker")
                self.assertEqual(client.get("/assets/viewer.js").text, "viewer")
                self.assertEqual(client.get("/assets/old.log").status_code, 404)
                self.assertEqual(client.get("/:pathMatch(.*)*").status_code, 404)
                self.assertEqual(client.get("/network.html").status_code, 404)
                self.assertEqual(client.get("/api/v1/link-test").status_code, 404)

    def test_limits_before_upload(self):
        with TemporaryDirectory() as folder, patch.object(api, "DATA", Path(folder)), TestClient(api.app) as client:
            def send():
                return client.post(api.PREFIX, content=b"unused")

            api.app.state.uploads = api.MAX_UPLOADS
            self.assertEqual(send().status_code, 429)
            api.app.state.uploads = 0
            with patch.object(api, "MIN_FREE", 2**60), patch.object(api, "MAX_PER_MINUTE", 1):
                self.assertEqual(send().status_code, 507)
                self.assertEqual(api.app.state.uploads, 0)
                self.assertEqual(send().status_code, 429)
                self.assertEqual(client.get(api.PREFIX).status_code, 200)

    def test_verified_receipt_and_cleanup(self):
        with TemporaryDirectory() as folder, patch.object(api, "DATA", Path(folder)), \
                TestClient(api.app, base_url="https://testserver") as client:
            response = client.get("/api/v1/session")
            self.assertIn("Secure", response.headers["set-cookie"])
            with patch.object(api.app.state.pool, "submit"), patch.object(api, "validate", return_value=None):
                result = client.post(api.PREFIX, files={"video": ("x.mp4", b"video")},
                                     headers={"Idempotency-Key": "1"})
            job = result.json()["job_id"]
            url = api.PREFIX + "/" + job
            root = Path(folder) / job
            digests = {"lite": "a"*64, "quality": "b"*64}
            receipt = dict(revision=2, sha256=digests)

            def process(path, report):
                self.assertTrue((path / "input.mp4").exists())
                for name in digests:
                    (path / (name + ".sog")).write_bytes(b"scene")
                report("ready", profiles=[dict(id=k, sha256=v) for k, v in digests.items()])

            with patch.object(api, "process", process):
                api.work(job)
            self.assertFalse((root / "input.mp4").exists())
            self.assertEqual(client.get(url).json()["archive"], "release")
            self.assertEqual(client.get(api.PREFIX).json()["jobs"][0]["archive"], "release")
            ack = url + "/stored"
            self.assertEqual(client.post(ack, content=bytes(4097)).status_code, 413)
            for invalid in (dict(revision=1, sha256=digests), dict(revision=2, sha256={"lite": "a"*64}),
                            dict(revision=2, sha256={**digests, "quality": "c"*64})):
                self.assertEqual(client.post(ack, json=invalid).status_code, 409)
            cookies = dict(client.cookies)
            client.cookies.clear()
            self.assertEqual(client.post(ack, json=receipt).status_code, 404)
            client.cookies.update(cookies)
            self.assertEqual(client.get(url + "/assets/quality.sog").status_code, 200)
            for _ in range(2):
                self.assertEqual(client.post(ack, json=receipt).status_code, 204)
            self.assertFalse(root.exists())
            self.assertEqual(client.get(api.PREFIX).json(), {"jobs": []})
            self.assertEqual(client.get(url + "/assets/quality.sog").status_code, 410)

    def test_retention_preserves_legacy_and_active_jobs(self):
        with TemporaryDirectory() as folder, patch.object(api, "DATA", Path(folder)):
            old, current, active, failed = ["j_" + c * 24 for c in "abcd"]
            for job in (old, current, active, failed):
                path = Path(folder) / job
                path.mkdir()
                (path / "input.mp4").touch()
            with sqlite3.connect(api.DATA / "jobs.sqlite3") as db:
                db.execute("""CREATE TABLE jobs (id TEXT PRIMARY KEY, owner TEXT, token TEXT,
                              digest TEXT, created REAL, updated REAL, state TEXT, manifest TEXT,
                              error TEXT, warning TEXT, UNIQUE(owner,token))""")
                db.execute("INSERT INTO jobs(id,state,updated) VALUES (?,'ready',0)", (old,))
            db.close()
            with TestClient(api.app):
                with api.database() as db:
                    db.executemany("INSERT INTO jobs(id,state,updated,managed) VALUES (?,?,0,1)",
                                   [(current, "ready"), (active, "extracting"), (failed, "queued")])
                with patch.object(api, "process", lambda path, report: report("failed")):
                    api.work(failed)
                self.assertFalse((api.DATA / failed).exists())
                api.sweep()
                self.assertTrue((api.DATA / old / "input.mp4").exists())
                self.assertTrue((api.DATA / active / "input.mp4").exists())
                self.assertFalse((api.DATA / current).exists())
                with api.database() as db:
                    self.assertIsNone(db.execute("SELECT id FROM jobs WHERE id=?", (current,)).fetchone())

    def test_mobile_routes_only_serve_the_build(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            dist = root / "dist"
            dist.mkdir()
            (dist / "index.html").write_text("mobile")
            (dist / "mark.svg").write_text("logo")
            (root / "worker.log").write_text("private")
            site = FastAPI()
            site.middleware("http")(api.guard)
            install_site(site, dist)
            with TestClient(site) as client:
                for url in ("/", "/library", "/jobs/j_old", "/jobs/classroom/view"):
                    self.assertEqual(client.get(url).text, "mobile")
                self.assertEqual(client.get("/mark.svg").text, "logo")
                self.assertEqual(client.get("/worker.log").status_code, 404)
                self.assertEqual(client.get("/api/unknown").status_code, 404)
                check = "/api/v1/link-test"
                self.assertEqual(client.get(check).status_code, 204)
                sample = client.get(check + "?download=true").content
                self.assertEqual(len(sample), BLOCK)
                self.assertEqual(client.post(check, content=sample).json()["bytes"], BLOCK)
                report = client.post(check, files={"video": ("probe.mp4", sample)})
                self.assertGreater(report.json()["bytes"], BLOCK)
                self.assertEqual(client.post(check, content=bytes(BLOCK + 1025)).status_code, 413)

    def test_upload_replay_and_ownership(self):
        with TemporaryDirectory() as folder, patch.object(api, "DATA", Path(folder)), TestClient(api.app) as client:
            self.assertEqual(client.get("/api/v1/session").status_code, 204)
            key = {"Idempotency-Key": "same-recording", "X-Upload-Id": "fedcba9876543210"}
            def send(data):
                return client.post(api.PREFIX, files={"video": ("video.mp4", data)}, headers=key)

            with patch.object(api.app.state.pool, "submit") as enqueue:
                self.assertEqual(send(b"wrong format").status_code, 415)
                clip = (api.ROOT / "samples/classroom_rgb.mp4").read_bytes()
                result = send(clip)
                self.assertEqual(result.status_code, 202)
                job = result.json()["job_id"]
                self.assertEqual(send(clip).json()["job_id"], job)
                self.assertEqual(send(clip + b"extra").status_code, 409)
                enqueue.assert_called_once_with(api.work, job)

            url = api.PREFIX + "/" + job
            self.assertEqual(client.get(url).json()["queue_position"], 1)
            listing = client.get(api.PREFIX)
            self.assertEqual([r["job_id"] for r in listing.json()["jobs"]], [job])
            self.assertIn("Max-Age=", listing.headers["set-cookie"])
            client.get(url, headers={"X-Poll-Id": "0123456789abcdef"})
            record = (api.DATA / "access.log").read_text(encoding="utf8")
            self.assertIn("poll=0123456789abcdef status=200", record)
            for stage in ("start", "first_bytes", "body_complete", "video_bytes=", "queued job=" + job,
                          "reused job=" + job, "end status=202", "end status=415"):
                self.assertIn("upload=fedcba9876543210 " + stage, record)
            self.assertNotIn("same-recording", record)
            self.assertNotIn("video.mp4", record)
            self.assertNotIn(client.cookies.get("mobile_session"), record)
            self.assertEqual(client.get(url + "/manifest.json").status_code, 409)
            (Path(folder) / job / "lite.sog").write_bytes(b"model")
            api.report(job, "packing", profiles=[{"id": "lite"}], camera={})
            self.assertEqual(client.get(url).json()["manifest_revision"], 1)
            self.assertEqual(client.get(url + "/assets/lite.sog").content, b"model")
            self.assertEqual(client.get(url + "/assets/input.mp4").status_code, 404)
            api.report(job, "ready", warning="QUALITY_FAILED")
            self.assertEqual(client.get(url).json()["warning"]["code"], "QUALITY_FAILED")
            self.assertEqual(client.get(url + "/manifest.json").json()["revision"], 1)
            client.cookies.clear()
            client.get("/api/v1/session")
            self.assertEqual(client.get(api.PREFIX).json(), {"jobs": []})
            for suffix in ("", "/manifest.json", "/assets/lite.sog"):
                self.assertEqual(client.get(url + suffix).status_code, 404)
