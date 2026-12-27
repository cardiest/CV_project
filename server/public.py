"""Run the Windows GPU host, local HTTPS and frpc together."""
import argparse
import asyncio
import os
import re
import socket
import subprocess
from contextlib import ExitStack
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
DEPLOY = ROOT / "deploy"
LOGS = DATA / "relay"
STOP = LOGS / "stop"


def relay_configs():
    configs = []
    for suffix, variable in (("", "FRP_SERVER"), ("-secondary", "FRP_SECONDARY_SERVER")):
        path = DATA / f"frp{suffix}.server"
        if not path.is_file():
            continue
        host = path.read_text(encoding="ascii").strip()
        if not re.fullmatch(r"[A-Za-z0-9.-]+", host):
            raise ValueError(f"Invalid relay host in {path}")
        os.environ[variable] = host
        configs.append(DEPLOY / f"frpc{suffix}.toml")
    if not configs:
        raise ValueError("Configure data/frp.server or data/frp-secondary.server")
    return configs


def launch(stack, command, log):
    stream = stack.enter_context(log.open("wb"))
    child = subprocess.Popen(command, cwd=ROOT, stdout=stream, stderr=subprocess.STDOUT,
                             creationflags=subprocess.CREATE_NO_WINDOW)

    def stop():
        if child.poll() is None:
            child.terminate()
            child.wait(timeout=10)

    stack.callback(stop)
    return child


async def start_tunnels(stack, client, configs):
    tunnels = {}
    for config in configs:
        log = LOGS / f"{config.stem}.log"
        tunnels[log] = launch(stack, [client, "-c", config], log)

    # One reachable relay is enough to start the shared local HTTPS service.
    for _ in range(120):
        active = [log for log, child in tunnels.items() if child.poll() is None]
        if not active:
            raise RuntimeError("frpc exited during startup. Check data/relay/frpc*.log")
        if any(b"start proxy success" in log.read_bytes() for log in active):
            return list(tunnels.values())
        await asyncio.sleep(0.25)
    raise RuntimeError("Timed out waiting for a public listener. Check data/relay/frpc*.log")


async def serve():
    from .preview import app, install_site

    site = DATA / "public-web"
    if any(p.suffix.lower() in {".mp4", ".mov", ".ply", ".sog", ".pem", ".key", ".token"}
           for p in site.rglob("*")):
        raise RuntimeError("Rebuild the public site without local media or secrets")
    install_site(app, site, diagnostics=False)
    app.state.preload_model = True
    programs = Path(os.environ["LOCALAPPDATA"]) / "Programs"
    client = programs / "frp/frpc.exe"
    caddy = programs / "Caddy/caddy.exe"
    configs = relay_configs()
    caddyfile = DEPLOY / "Caddyfile"
    for config in configs:
        subprocess.run([client, "verify", "-c", config], cwd=ROOT, check=True)
    subprocess.run([caddy, "validate", "--config", caddyfile], cwd=ROOT, check=True)

    with ExitStack() as stack:
        # Reserve the private upstream before connecting the tunnel.
        listener = stack.enter_context(socket.socket())
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.bind(("127.0.0.1", 8417))
        with socket.socket() as check:
            check.bind(("127.0.0.1", 8443))
        STOP.unlink(missing_ok=True)
        tunnels = await start_tunnels(stack, client, configs)

        # TLS-ALPN-01 validation needs the relay to be listening on 443 first.
        proxy = launch(stack, [caddy, "run", "--config", caddyfile], LOGS / "caddy.log")
        server = uvicorn.Server(uvicorn.Config(
            app, access_log=False, timeout_keep_alive=25,
            proxy_headers=True, forwarded_allow_ips="127.0.0.1",
        ))
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            while not task.done() and not STOP.exists():
                if proxy.poll() is not None or all(t.poll() is not None for t in tunnels):
                    raise RuntimeError("Relay stopped. Check data/relay logs")
                await asyncio.sleep(1)
        finally:
            server.should_exit = True
            await task
            STOP.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stop", action="store_true", help="Drain the current worker and exit")
    args = parser.parse_args()
    LOGS.mkdir(parents=True, exist_ok=True)
    if args.stop:
        STOP.touch()
        return
    domain = (DATA / "public.domain").read_text(encoding="ascii").strip().lower()
    if not re.fullmatch(r"[a-z0-9.-]+", domain):
        parser.error("Invalid public domain")
    os.environ.update(SPLAT_DOMAIN=domain, JOBS_DIR=str(DATA / "public-jobs"))
    asyncio.run(serve())


if __name__ == "__main__":
    main()
