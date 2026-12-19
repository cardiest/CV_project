"""Exercise the HTTP contract and upload validation without queueing GPU work."""
import asyncio
import unittest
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
        site.middleware("http")(api.guard)
        site.add_middleware(UploadLog, idle_seconds=0.05)
        site.post(api.PREFIX)(api.create)

        async def incomplete_body():
            yield b'--clip\r\nContent-Disposition: form-data; name="video"; filename="test.mp4"\r\n\r\n'
            await asyncio.sleep(1)

        headers = {"Content-Type": "multipart/form-data; boundary=clip", "Content-Length": "1000000",
                   "Idempotency-Key": "stalled"}
        async with AsyncClient(transport=ASGITransport(app=site), base_url="http://test") as client:
            result = await client.post(api.PREFIX, headers=headers, content=incomplete_body())
            self.assertEqual(result.status_code, 408)
            self.assertEqual(result.headers["connection"], "close")


class JobTest(unittest.TestCase):
    def test_mobile_routes_only_serve_the_build(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            dist = root / "dist"
            dist.mkdir()
            (dist / "index.html").write_text("mobile")
            (dist / "mark.svg").write_text("logo")
            (root / "worker.log").write_text("private")
            site = FastAPI()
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
