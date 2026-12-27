"""Serve the built mobile site and the API from one Uvicorn worker."""
import argparse
import socket
from contextlib import ExitStack
from pathlib import Path

import uvicorn
from fastapi.responses import FileResponse
from starlette.exceptions import HTTPException
from starlette.staticfiles import StaticFiles

from .app import ROOT, app
from .linkcheck import install_linkcheck


class PublicFiles(StaticFiles):
    """Only look up known build outputs, even for paths invalid on Windows."""

    def __init__(self, dist):
        super().__init__(directory=dist)
        self.paths = {"index.html", "mark.svg", "sw.js", "licenses.md"}
        self.paths.update(
            str(asset.relative_to(dist)) for asset in (dist / "assets").glob("*")
            if asset.suffix in {".js", ".css", ".woff2", ".jpg", ".wasm", ".sog"} and asset.is_file()
        )

    async def get_response(self, path, scope):
        if path not in self.paths:
            raise HTTPException(404)
        return await super().get_response(path, scope)


def install_site(application, dist, *, diagnostics=True):
    index = dist / "index.html"
    if not index.is_file():
        raise RuntimeError("Build the mobile site first with npm run build --prefix web")
    if diagnostics:
        install_linkcheck(application)

    @application.get("/", include_in_schema=False)
    @application.get("/library", include_in_schema=False)
    @application.get("/jobs/{job_id}", include_in_schema=False)
    @application.get("/jobs/{job_id}/view", include_in_schema=False)
    def entry():
        return FileResponse(index, headers={"Cache-Control": "no-store"})

    # Only built assets are public. API and job data stay behind the API routes.
    files = StaticFiles(directory=dist) if diagnostics else PublicFiles(dist)
    application.mount("/", files, name="site")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1", help="Use 0.0.0.0 for a trusted LAN")
    parser.add_argument("--port", type=int, default=4173)
    parser.add_argument("--api-port", type=int, default=8016,
                        help="Additional loopback listener for Vite development. Set 0 to disable.")
    parser.add_argument("--certfile", help="HTTPS certificate including the intermediate chain (PEM)")
    parser.add_argument("--keyfile", help="Private key (PEM), stored outside the web build")
    args = parser.parse_args()
    if bool(args.certfile) != bool(args.keyfile):
        parser.error("--certfile and --keyfile must be supplied together")
    tls = bool(args.certfile)
    dist = ROOT / "web" / "dist"
    if tls:
        for path in (args.certfile, args.keyfile):
            if any(Path(path).resolve().is_relative_to(root.resolve()) for root in (dist, dist.parent / "public")):
                parser.error("Keep certificates and keys outside web/dist and web/public")
        if args.host != "127.0.0.1":
            parser.error("Use the loopback listener with the frp TCP tunnel for HTTPS")
    install_site(app, dist, diagnostics=not tls)
    app.state.preload_model = True
    config = uvicorn.Config(app, access_log=False, proxy_headers=False, timeout_keep_alive=25,
                            ssl_certfile=args.certfile, ssl_keyfile=args.keyfile)
    endpoints = [(args.host, args.port)]
    if args.api_port and not tls:
        endpoints.append(("127.0.0.1", args.api_port))
    # One process, lifespan and GPU queue for both listeners. Neither the
    # upload nor subsequent polls need a TCP connection to an upstream.
    with ExitStack() as stack:
        listeners = []
        for address in endpoints:
            listener = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(address)
            listeners.append(listener)
            scheme = "https" if tls else "http"
            print(f"Serving {scheme}://{address[0]}:{address[1]}", flush=True)
        uvicorn.Server(config).run(sockets=listeners)


if __name__ == "__main__":
    main()
