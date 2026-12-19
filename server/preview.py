"""Serve the built mobile site and the API from one Uvicorn worker."""
import argparse
import socket
from contextlib import ExitStack

import uvicorn
from fastapi.responses import FileResponse
from starlette.staticfiles import StaticFiles

from .app import ROOT, app
from .linkcheck import install_linkcheck


def install_site(application, dist):
    index = dist / "index.html"
    if not index.is_file():
        raise RuntimeError("Build the mobile site first with npm run build --prefix web")
    install_linkcheck(application)

    @application.get("/", include_in_schema=False)
    @application.get("/library", include_in_schema=False)
    @application.get("/jobs/{job_id}", include_in_schema=False)
    @application.get("/jobs/{job_id}/view", include_in_schema=False)
    def entry():
        return FileResponse(index, headers={"Cache-Control": "no-store"})

    # Only built assets are public. API and job data stay behind the API routes.
    application.mount("/", StaticFiles(directory=dist), name="site")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1", help="Use 0.0.0.0 for a trusted LAN")
    parser.add_argument("--port", type=int, default=4173)
    parser.add_argument("--api-port", type=int, default=8016,
                        help="Additional loopback listener for Vite development. Set 0 to disable.")
    args = parser.parse_args()
    install_site(app, ROOT / "web" / "dist")
    config = uvicorn.Config(app, access_log=False, proxy_headers=False, timeout_keep_alive=25)
    endpoints = [(args.host, args.port)]
    if args.api_port:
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
            print("Serving http://%s:%d" % address, flush=True)
        uvicorn.Server(config).run(sockets=listeners)


if __name__ == "__main__":
    main()
