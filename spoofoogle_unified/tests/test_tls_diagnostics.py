import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tls_diagnostics import _allowlisted, _read_json, build_diagnostics


class ReadOnlyTLSDiagnosticsTests(unittest.TestCase):
    def test_allowlist_drops_secrets_and_bounds_strings(self):
        value = _allowlisted(
            {"state": "x" * 300, "token": "secret", "network_changed": False},
            ("state", "network_changed"),
        )
        self.assertEqual(value, {"state": "x" * 160, "network_changed": False})
        self.assertNotIn("token", value)

    def test_json_reader_rejects_symlink(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            target = root / "target.json"
            target.write_text(json.dumps({"state": "active"}))
            link = root / "link.json"
            link.symlink_to(target)
            self.assertEqual(_read_json(link, root), {})

    def test_diagnostics_are_read_only_when_native_runtime_is_off(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "spoofoogle"
            (root / "app").mkdir(parents=True)
            root.mkdir(exist_ok=True)
            (root / "native_status.json").write_text(json.dumps({
                "state": "disabled", "network_changed": False, "token": "secret"
            }))
            result = build_diagnostics(root)
            self.assertEqual(result["mode"], "read-only-tls-diagnostics")
            self.assertFalse(result["safety"]["private_keys_read"])
            self.assertFalse(result["safety"]["network_probes_run"])
            self.assertFalse(result["safety"]["native_interception_started"])
            self.assertNotIn("token", json.dumps(result["native_status"]))


if __name__ == "__main__":
    unittest.main()
