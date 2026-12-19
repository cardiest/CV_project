"""Small, opt-in LAN tests. No media, disk writes or job submission."""
import asyncio
import logging
import secrets
from time import perf_counter

from fastapi import HTTPException, Request, Response
from starlette.requests import ClientDisconnect

log = logging.getLogger("mobile.jobs")
BLOCK = 512 * 1024
DOWNLOAD = secrets.token_bytes(BLOCK)


def install_linkcheck(application):
    @application.get("/api/v1/link-test", include_in_schema=False)
    def probe(download: bool = False):
        if not download:
            return Response(status_code=204)
        return Response(DOWNLOAD, media_type="application/octet-stream")

    @application.post("/api/v1/link-test", include_in_schema=False)
    async def measure(request: Request, ping_ms: int = -1, download_ms: int = -1):
        # Accept a raw block or a multipart request built from the same block.
        # Count bytes directly from ASGI so no file parsing or storage is involved.
        length = request.headers.get("content-length", "")
        if not length.isdecimal() or len(length) > 7 or not 0 < int(length) <= BLOCK + 1024:
            raise HTTPException(413)
        if not (-1 <= ping_ms <= 60000 and -1 <= download_ms <= 60000):
            raise HTTPException(422)
        kind = "form" if request.headers.get("content-type", "").startswith("multipart/") else "raw"
        start = perf_counter()
        received = 0
        async def consume():
            nonlocal received
            async for chunk in request.stream():
                received += len(chunk)
                if received > BLOCK + 1024:
                    raise HTTPException(413)
        try:
            await asyncio.wait_for(consume(), timeout=15)
        except (asyncio.TimeoutError, ClientDisconnect):
            raise HTTPException(408, headers={"Connection": "close"})
        finally:
            elapsed = (perf_counter() - start) * 1000
            log.info("link_test kind=%s bytes=%d/%s ms=%.1f ping_ms=%s download_ms=%s",
                     kind, received, length, elapsed, ping_ms, download_ms)
        return {"bytes": received, "ms": round(elapsed, 1)}
