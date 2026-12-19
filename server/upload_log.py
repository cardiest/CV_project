"""Observe the incoming multipart stream without consuming or copying it."""
import asyncio
import logging
import re
import secrets
from time import perf_counter

from starlette.datastructures import Headers
from starlette.formparsers import MultiPartException

log = logging.getLogger("mobile.jobs")


class UploadLog:
    def __init__(self, app, idle_seconds=75, total_seconds=900):
        self.app = app
        self.idle_seconds = idle_seconds
        self.total_seconds = total_seconds

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST" or scope["path"] != "/api/v1/jobs":
            return await self.app(scope, receive, send)

        headers = Headers(scope=scope)
        trace = headers.get("x-upload-id", "")
        if not re.fullmatch(r"[a-f0-9]{16}", trace):
            trace = secrets.token_hex(8)
        state = scope.setdefault("state", {})
        state["upload_id"] = trace
        length = headers.get("content-length", "")
        expected = int(length) if length.isdecimal() and len(length) <= 12 else -1
        local = (scope.get("server") or ("",))[0]
        peer = (scope.get("client") or ("",))[0]
        route = "loopback" if peer in ("::1", "127.0.0.1") else "same-address" if peer == local else "lan"
        start = last = perf_counter()
        received = 0
        code = 500
        complete = disconnected = False
        log.info("upload=%s start path=%s port=%s expected=%s", trace, route,
                 (scope.get("server") or ("", "-"))[1], expected)

        def report(event):
            now = perf_counter()
            log.info("upload=%s %s bytes=%d/%d ms=%.1f idle_ms=%.1f avg_KiB_s=%.1f",
                     trace, event, received, expected, (now - start) * 1000, (now - last) * 1000,
                     received / 1024 / max(now - start, 0.001))

        async def progress():
            while True:
                await asyncio.sleep(5)
                if complete or disconnected:
                    return
                report("receiving")

        async def observe():
            nonlocal last, received, complete, disconnected
            if complete or disconnected:
                return await receive()
            try:
                remaining = self.total_seconds - (perf_counter() - start)
                message = await asyncio.wait_for(receive(), min(self.idle_seconds, remaining))
            except asyncio.TimeoutError:
                report("total_timeout" if perf_counter() - start >= self.total_seconds else "idle_timeout")
                state["upload_expired"] = True
                # The multipart parser closes partial temporary files for
                # this exception. The guard maps the parse error to HTTP 408.
                raise MultiPartException("Upload inactive")
            if message["type"] == "http.disconnect":
                disconnected = True
                if not complete:
                    report("disconnected")
            elif message["type"] == "http.request" and not complete:
                size = len(message.get("body", b""))
                if size:
                    last = perf_counter()
                    received += size
                    if received == size:
                        report("first_bytes")
                if not message.get("more_body", False):
                    complete = True
                    report("body_complete")
            return message

        async def response(message):
            nonlocal code
            if message["type"] == "http.response.start":
                code = message["status"]
            await send(message)

        timer = asyncio.create_task(progress())
        try:
            await self.app(scope, observe, response)
        finally:
            timer.cancel()
            log.info("upload=%s end status=%s bytes=%d/%d complete=%s disconnected=%s ms=%.1f",
                     trace, code, received, expected, complete, disconnected and not complete,
                     (perf_counter() - start) * 1000)
