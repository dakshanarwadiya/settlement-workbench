"""Start the local Settlement Release Desk with an isolated Terraform workspace."""

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

from release_core import ReleaseError, Target, active_content, deploy, encode_candidate, promote, status
from releasectl import main as release_command
from releasectl import smoke


ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / ".runtime"


def prepare_targets():
    bundled = ROOT / ".tools" / ("terraform.exe" if os.name == "nt" else "terraform")
    tool = os.environ.get("TERRAFORM") or (bundled if bundled.is_file() else shutil.which("terraform"))
    if not tool:
        raise ReleaseError("Install Terraform or set TERRAFORM to the path of its executable.")
    RUNTIME.mkdir(exist_ok=True)
    env = dict(os.environ, TF_DATA_DIR=str(RUNTIME / "terraform-data"), TF_WORKSPACE="default",
               TF_IN_AUTOMATION="1", CHECKPOINT_DISABLE="1")
    mirror = ROOT / ".tools" / "provider-mirror"
    if os.name == "nt" and mirror.is_dir() and not env.get("TF_CLI_CONFIG_FILE"):
        config = RUNTIME / "terraform.tfrc"
        config.write_text("provider_installation {\n  filesystem_mirror {\n    path = "
                          + json.dumps(mirror.as_posix()) + "\n  }\n}\n", encoding="utf-8")
        env["TF_CLI_CONFIG_FILE"] = str(config)
    targets = RUNTIME / "targets"
    state = RUNTIME / "terraform.tfstate"
    plan = RUNTIME / "demo.tfplan"
    base = [str(tool), "-chdir=" + str(ROOT / "infra")]
    for args in (
        ["init", "-input=false", "-no-color", "-lockfile=readonly", "-reconfigure", "-backend-config=path=" + state.as_posix()],
        ["plan", "-input=false", "-no-color", "-lock-timeout=20s", "-var=target_dir=" + targets.as_posix(), "-out=" + plan.as_posix()],
        ["apply", "-input=false", "-no-color", "-lock-timeout=20s", plan.as_posix()],
    ):
        subprocess.run(base + args, cwd=ROOT, env=env, check=True)
    return Target.load(targets / "staging"), Target.load(targets / "production")


def prepare_release(staging, production):
    if not status(production)["active"]:
        current = status(staging)["active"]
        if current:
            if current["version"] != "demo-1":
                raise ReleaseError("Production is empty and staging contains an operator release. Promote that release with releasectl.py.")
            # Resume a first run interrupted after its initial staging deployment.
            _, data = active_content(staging)
        else:
            data = encode_candidate("demo-1")
            deploy(staging, data)
        smoke(staging)
        promote(staging, production, data)
    return smoke(production)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare-only", action="store_true", help="Prepare and verify the demo, then exit.")
    args = parser.parse_args()
    try:
        staging, production = prepare_targets()
        verified = prepare_release(staging, production)
        print(f"Production {verified['version']} verified. Open http://127.0.0.1:{production.port}/releases for release history.", flush=True)
        if not args.prepare_only:
            return release_command(["serve", "--target", str(production.directory)])
        return 0
    except KeyboardInterrupt:
        return 130
    except (ValueError, OSError, sqlite3.Error, subprocess.CalledProcessError) as exc:
        print(f"Demo setup failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
