"""Build the read-only Release Desk pages served by Settlement Workbench."""
import argparse
import hashlib
import json
from pathlib import Path
import re

from payload import build_files
from release_core import encode_candidate
from releasectl import history_page


ROOT = Path(__file__).resolve().parent


def hosted_page(page: bytes) -> bytes:
    # Keep the archived candidate's HTML intact. Only the hosted copy uses file URLs.
    routes = {"": "./", "releases": "releases.html", "api/releases": "release-history.json"}

    def relative_link(match):
        path = match[1]
        return f'href="{routes.get(path, path)}"'

    html = re.sub(r'href="/([^"]*)"', relative_link, page.decode("utf-8"))
    return html.replace("</nav>", '<a href="/">Workbench</a></nav>').encode("utf-8")


def build_public(output: Path):
    evidence = ROOT / "evidence"
    run_data = (evidence / "jenkins-runs.json").read_bytes()
    status_data = (evidence / "recorded-release.json").read_bytes()
    runs = json.loads(run_data)
    status = json.loads(status_data)
    events = list(reversed(status["history"]))
    if not events or status["active"] != events[-1] or len(runs) != len(events):
        raise ValueError("The archived production journal and Jenkins build records disagree.")
    for run, event in zip(runs, events, strict=True):
        action = {"DEPLOY": "promote", "ROLLBACK": "rollback"}[run["action"]]
        archive = encode_candidate(run["production_version"])
        digest = hashlib.sha256(archive).hexdigest()
        if (run["result"] != "SUCCESS" or event["action"] != action or event["version"] != run["production_version"]
                or digest != run["sha256"] or digest != event["sha256"]):
            raise ValueError(f"Source and recorded outcome disagree for Jenkins build {run['build']}.")

    version = status["active"]["version"]
    files = build_files(version, description=(
        f"Recorded Jenkins demo. The final rollback restored {version}. Open release history to trace both deployments."
    ))
    files.update({
        "releases.html": history_page(status, recorded=True),
        "operator.css": (ROOT / "operator.css").read_bytes(),
        "release-history.json": status_data,
        "jenkins-runs.json": run_data,
        "terraform-plans.json": (evidence / "terraform-plans.json").read_bytes(),
        "active-release.zip": archive,
    })
    for name in ("index.html", "releases.html"):
        files[name] = hosted_page(files[name])
    output.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (output / name).write_bytes(data)
    print(f"Published {len(files)} static files for {version}. SHA-256 {status['active']['sha256']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, nargs="?", default=ROOT / "public")
    build_public(parser.parse_args().output)
