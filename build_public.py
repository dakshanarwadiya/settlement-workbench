"""Publish a read-only view of the recorded Jenkins rehearsal using standard Python."""
import hashlib
import json
from pathlib import Path

from payload import build_files
from release_core import encode_candidate
from releasectl import history_page


ROOT = Path(__file__).resolve().parent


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
        "active-release.zip": archive,
    })
    output.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (output / name).write_bytes(data)
    print(f"Published {len(files)} static files for {version}. SHA-256 {status['active']['sha256']}")


if __name__ == "__main__":
    build_public(ROOT / "public")
