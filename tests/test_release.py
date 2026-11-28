import hashlib
import io
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zipfile import ZipFile

from release_core import ReleaseError, Target, active_content, deploy, encode_candidate, promote, rollback, status
from releasectl import page, smoke


class ReleaseFlowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        folder = Path(self.temp.name)
        for name, port in (("staging", 8764), ("production", 8765)):
            path = folder / name
            path.mkdir()
            (path / "target.json").write_text(json.dumps({"schema": 1, "environment": name, "port": port, "bind": "127.0.0.1"}))
            setattr(self, name, Target.load(path))
        self.one = encode_candidate("demo-1")
        self.two = encode_candidate("demo-2")

    def test_reproducible_build_same_bytes_across_two_builds(self):
        self.assertEqual(self.one, encode_candidate("demo-1"))
        self.assertNotEqual(self.one, self.two)

    def test_new_environment_returns_empty_history_and_clear_operator_view(self):
        self.assertIsNone(status(self.production)["active"])
        self.assertIn(b"No active release", page(self.production))
        with self.assertRaises(ReleaseError):
            rollback(self.production)

    def test_promote_uses_same_bytes_and_stable_http_smoke(self):
        deploy(self.staging, self.one)
        digest = hashlib.sha256(self.one).hexdigest()
        self.assertEqual(smoke(self.staging, digest)["sha256"], digest)
        promote(self.staging, self.production, self.one)
        self.assertEqual(active_content(self.production), (digest, self.one))
        self.assertEqual(smoke(self.production)["version"], "demo-1")

    def test_stale_candidate_or_wrong_direction_preserves_production(self):
        deploy(self.staging, self.one)
        promote(self.staging, self.production, self.one)
        deploy(self.staging, self.two)
        for act in (lambda: promote(self.staging, self.production, self.one), lambda: deploy(self.production, self.two),
                    lambda: promote(self.production, self.staging, self.one)):
            with self.assertRaises(ReleaseError):
                act()
        self.assertEqual(len(status(self.production)["history"]), 1)
        self.assertEqual(active_content(self.production)[1], self.one)

    def test_rollback_and_retry_are_idempotent_and_survive_reopen(self):
        for item in (self.one, self.two, self.two):
            deploy(self.staging, item)
            promote(self.staging, self.production, item)
        self.assertEqual(rollback(self.production)["outcome"], "rollback")
        self.assertEqual(rollback(self.production)["outcome"], "already-rolled-back")
        new_handle = Target.load(self.production.directory)
        self.assertEqual(active_content(new_handle)[1], self.one)
        self.assertEqual([e["action"] for e in status(new_handle)["history"]], ["rollback", "promote", "promote"])

    def test_accounting_gate_rejects_inconsistent_totals_and_never_publishes(self):
        deploy(self.staging, self.one)
        broken = io.BytesIO()
        with ZipFile(io.BytesIO(self.two)) as source, ZipFile(broken, "w") as edited:
            for name in source.namelist():
                value = source.read(name)
                if name == "snapshot.json":
                    snapshot = json.loads(value)
                    snapshot["totals"]["difference_paise"] += 1
                    value = json.dumps(snapshot).encode()
                edited.writestr(name, value)
        with self.assertRaisesRegex(ReleaseError, "control totals"):
            deploy(self.staging, broken.getvalue())
        self.assertEqual(active_content(self.staging)[1], self.one)

    def test_reused_version_with_different_asset_is_rejected(self):
        deploy(self.staging, self.one)
        changed = io.BytesIO()
        with ZipFile(io.BytesIO(self.one)) as source, ZipFile(changed, "w") as output:
            for name in source.namelist():
                output.writestr(name, source.read(name) + (b"\n" if name == "style.css" else b""))
        with self.assertRaisesRegex(ReleaseError, "different artifact"):
            deploy(self.staging, changed.getvalue())
        self.assertEqual(len(status(self.staging)["history"]), 1)

    def test_concurrent_duplicate_release_creates_one_event(self):
        with ThreadPoolExecutor(max_workers=4) as executor:
            outcomes = list(executor.map(lambda _: deploy(self.staging, self.one)["outcome"], range(6)))
        self.assertEqual(outcomes.count("deploy"), 1)
        self.assertEqual(len(status(self.staging)["history"]), 1)

    def test_targets_must_have_real_loopback_contract(self):
        with self.assertRaisesRegex(ReleaseError, "Terraform"):
            Target.load(Path(self.temp.name))
        config = self.staging.directory / "target.json"
        data = json.loads(config.read_text())
        data["bind"] = "0.0.0.0"
        config.write_text(json.dumps(data))
        with self.assertRaisesRegex(ReleaseError, "target configuration"):
            Target.load(self.staging.directory)
