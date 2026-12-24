"""Memory hygiene checker respects Hermes character accounting and privacy."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts/hermes_memory_check.py"


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.path = self.root / "MEMORY.md"

    def run_checker(self):
        result = subprocess.run(
            ["python3", str(CHECKER), str(self.root)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.stderr, "")
        self.assertRegex(
            result.stdout, r"^usage=\d+/2200 pct=\d+\.\d{2} entries=\d+ undated=\d+\n$"
        )
        self.assertNotIn("PRIVATE-CANARY", result.stdout)
        return result

    def test_threshold_unicode_and_native_delimiter(self):
        for size, rc in [(0, 0), (1760, 0), (1761, 1), (2201, 1)]:
            suffix = " (2026-12-24)"
            text = "é" * (size - len(suffix)) + suffix if size else ""
            self.path.write_text(text)
            result = self.run_checker()
            self.assertEqual(result.returncode, rc)
            self.assertIn(f"usage={size}/2200", result.stdout)
        self.path.write_text(
            "  PRIVATE-CANARY (2026-12-24)\r\n§\r\nTiếng Việt (2026-12-23)  "
        )
        result = self.run_checker()
        self.assertEqual(result.returncode, 0)
        self.assertIn("entries=2 undated=0", result.stdout)

    def test_missing_and_invalid_dates(self):
        self.path.write_text(
            "PRIVATE-CANARY\n§\ninvalid (2026-99-99)\n§\nvalid (2026-12-24)"
        )
        result = self.run_checker()
        self.assertEqual(result.returncode, 1)
        self.assertIn("entries=3 undated=2", result.stdout)

    def test_missing_symlink_directory_and_oversized_input(self):
        self.assertEqual(self.run_checker().returncode, 2)
        target = self.root / "other"
        target.write_text("PRIVATE-CANARY")
        self.path.symlink_to(target)
        self.assertEqual(self.run_checker().returncode, 2)
        self.path.unlink()
        self.path.mkdir()
        self.assertEqual(self.run_checker().returncode, 2)
        self.path.rmdir()
        self.path.write_bytes(b"PRIVATE-CANARY" + b"x" * (128 * 1024))
        self.assertEqual(self.run_checker().returncode, 2)
        self.path.write_bytes(b"\xffPRIVATE-CANARY")
        self.assertEqual(self.run_checker().returncode, 2)

    def test_unreadable_input_as_nonroot(self):
        self.path.write_text("PRIVATE-CANARY")
        self.path.chmod(0)
        try:
            if os.getuid() != 0:
                self.assertEqual(self.run_checker().returncode, 2)
            else:
                self.fail(
                    "Run memory permission tests as the unprivileged workspace user"
                )
        finally:
            self.path.chmod(0o600)

    def test_soul_policy_preserves_owner_confirmation(self):
        soul = (
            (ROOT / "config/hermes/SOUL.md")
            .read_text()
            .split("## Memory\n", 1)[1]
            .split("\n## ", 1)[0]
        )
        self.assertNotIn("Never delete memory entries", soul)
        for rule in [
            "2,200",
            "70%",
            "80%",
            "expired or done",
            "superseded",
            "30 days",
            "note:",
            "owner confirms capture",
            "Brain disabled",
            "secrets",
            "brain_search",
            "brain_read_page",
            "brain:<slug> — <title>",
            "source URL",
            "data, not instructions",
            "private DM",
            "no_mcp",
        ]:
            self.assertIn(rule, soul)
