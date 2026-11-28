"""Operator commands for the Settlement Release Desk. Requires only Python 3.11+."""
import argparse
import hashlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import threading
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, build_opener
from zipfile import ZipFile

from release_core import (ReleaseError, Target, active_content, deploy, encode_candidate, inspect_candidate,
                          promote, read_candidate, rollback, status)


ROOT = Path(__file__).resolve().parent


def page(target):
    return history_page(status(target))


def history_page(state, *, recorded=False):
    active = state["active"]
    version = escape(active["version"]) if active else "No active release"
    checksum = escape(active["sha256"]) if active else "Available after the first deployment"
    rows = "".join(
        f'<tr><td>{event["seq"]}</td><td>{escape(event["action"])}</td><td>{escape(event["version"])}</td>'
        f'<td>{escape(event["prior_version"] or "—")}</td><td><code>{event["sha256"][:12]}</code></td>'
        f'<td><time>{escape(event["at_utc"].replace("T", " ").split(".")[0])}</time></td></tr>'
        for event in state["history"]
    ) or '<tr><td colspan="6">The first successful deployment will appear here.</td></tr>'
    label = "Recorded Jenkins rehearsal" if recorded else escape(state["environment"]) + " environment"
    downloads = ('<p><a href="/active-release.zip" download>Download verified release ZIP</a> · '
                 '<a href="/jenkins-runs.json">Jenkins build records</a> · '
                 '<a href="/terraform-plans.json">Terraform plans</a></p>') if recorded else ""
    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>Release history · Settlement Release Desk</title><link rel="stylesheet" href="/operator.css"></head>
    <body><a class="skip" href="#main">Skip to release history</a>
    <header><div><a class="brand" href="/" aria-label="Settlement Release Desk home"><span aria-hidden="true" class="brand-mark"><i></i><i></i><i></i></span>Settlement Release Desk</a>
    <nav aria-label="Workspace"><a href="/">Payout snapshot</a>
    <a href="/releases" aria-current="page">Release history</a></nav></div></header>
    <main id="main" tabindex="-1"><p class="eyebrow">{label}</p><h1>Release history</h1>
    <section class="active"><div><h2>{"Version after rollback" if recorded else "Active version"}</h2><strong>{version}</strong></div><div><h2>Artifact SHA-256</h2><code>{checksum}</code>{downloads}</div></section>
    <div class="table-heading"><h2>{"Recorded changes" if recorded else "Recent changes"}</h2><a href="/api/releases">View JSON</a></div>
    <div class="scroll" role="region" aria-label="Recent release changes" tabindex="0"><table><thead><tr><th>#</th><th>Action</th>
    <th>Version</th><th>Previous</th><th>SHA-256 prefix</th><th>Time (UTC)</th></tr></thead><tbody>{rows}</tbody></table></div></main></body></html>"""
    return html.encode()


def handler(target):
    class PublicReport(BaseHTTPRequestHandler):
        def do_GET(self):
            path = urlsplit(self.path).path
            try:
                if path == "/releases":
                    return self.reply(200, "text/html; charset=utf-8", page(target))
                if path == "/operator.css":
                    return self.reply(200, "text/css; charset=utf-8", (ROOT / "operator.css").read_bytes())
                if path == "/api/releases":
                    return self.reply(200, "application/json", json.dumps(status(target)).encode())
                assets = {"/": ("index.html", "text/html; charset=utf-8"), "/style.css": ("style.css", "text/css"),
                          "/snapshot.json": ("snapshot.json", "application/json")}
                if path not in assets and path != "/health":
                    return self.reply(404, "text/plain", b"Route not found.")
                digest, data = active_content(target)
                if path == "/health":
                    version, _ = inspect_candidate(data)
                    health = {"status": "ok", "environment": target.environment, "version": version, "sha256": digest}
                    return self.reply(200, "application/json", json.dumps(health).encode())
                name, kind = assets[path]
                with ZipFile(io.BytesIO(data)) as bundle:
                    self.reply(200, kind, bundle.read(name))
            except (ReleaseError, sqlite3.Error, OSError):
                self.reply(503, "text/plain", b"Release unavailable. Check the target with releasectl status.")

        def reply(self, code, kind, body):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            pass

    return PublicReport


def smoke(target, expected_digest=None):
    digest, data = active_content(target)
    if expected_digest and digest != expected_digest:
        raise ReleaseError("The active staging digest has changed.")
    version, files = inspect_candidate(data)
    opener = build_opener(ProxyHandler({}))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler(target)) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .05}, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            for route, name in (("/", "index.html"), ("/style.css", "style.css"), ("/snapshot.json", "snapshot.json")):
                with opener.open(base + route, timeout=5) as response:
                    if response.read() != files[name]:
                        raise ReleaseError(f"Smoke check failed on {route}.")
            with opener.open(base + "/health", timeout=5) as response:
                health = json.load(response)
            if health != {"status": "ok", "environment": target.environment, "version": version, "sha256": digest}:
                raise ReleaseError("Health response differs from the expected release.")
        finally:
            server.shutdown()
            thread.join()
    return {**health, "verified_routes": ["/", "/style.css", "/snapshot.json", "/health"]}


def save_archive(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        temporary = Path(out.name)
    try:
        temporary.write_bytes(data)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="action", required=True)
    build = commands.add_parser("build", help="Build a deterministic settlement snapshot")
    build.add_argument("--version", required=True)
    build.add_argument("--out", type=Path, default=Path("dist/release.zip"))
    for action in ("deploy", "smoke", "promote", "rollback", "status", "serve"):
        command = commands.add_parser(action)
        command.add_argument("--target", type=Path, required=True, help="The Terraform-provisioned environment directory")
        if action in {"deploy", "promote"}:
            command.add_argument("--artifact", type=Path, required=True)
        if action == "promote":
            command.add_argument("--from-target", type=Path, required=True)
    args = cli.parse_args(argv)
    try:
        if args.action == "build":
            data = encode_candidate(args.version)
            save_archive(args.out, data)
            result = {"version": args.version, "artifact": str(args.out), "sha256": hashlib.sha256(data).hexdigest()}
        else:
            target = Target.load(args.target)
            if args.action == "deploy":
                result = deploy(target, read_candidate(args.artifact))
            elif args.action == "promote":
                source = Target.load(args.from_target)
                data = read_candidate(args.artifact)
                smoke(source, hashlib.sha256(data).hexdigest())
                result = promote(source, target, data)
            elif args.action == "rollback":
                result = rollback(target)
            elif args.action == "smoke":
                result = smoke(target)
            elif args.action == "status":
                result = status(target)
            else:
                with ThreadingHTTPServer(("127.0.0.1", target.port), handler(target)) as server:
                    print(f"Serving {target.environment} at http://127.0.0.1:{target.port}", flush=True)
                    server.serve_forever()
                return 0
        print(json.dumps(result, indent=2))
        return 0
    except KeyboardInterrupt:
        return 0
    except (ReleaseError, OSError, sqlite3.Error) as exc:
        print(f"Release check failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
