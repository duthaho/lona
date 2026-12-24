"""Public deploy CLI: no credential disclosure, isolated rotation, usage and permissions."""

import hashlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TOKEN_CLI = REPO / "apps/brain/brain/mcp_token.py"


class TokenCLITests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.root = self.directory / "brain"
        self.home = self.directory / "hermes"

    def run_cli(self, *args):
        return subprocess.run(
            [
                "python3",
                str(TOKEN_CLI),
                str(self.root),
                "--hermes-home",
                str(self.home),
                *args,
            ],
            capture_output=True,
            check=False,
            text=True,
            cwd=self.directory,
        )

    def test_legacy_and_named_contract(self):
        legacy = self.run_cli()
        self.assertEqual(legacy.returncode, 0)
        other = self.run_cli("--client", "editor")
        self.assertEqual(other.returncode, 0)
        result = self.run_cli("--client", "hermes")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "Hermes MCP credential provisioned\n")
        token = (
            (self.home / "secrets/brain_mcp.env").read_text().strip().split("=", 1)[1]
        )
        self.assertNotIn(token, result.stdout + result.stderr)
        digest = self.root / "secrets/mcp_tokens/hermes.sha256"
        self.assertEqual(
            digest.read_text().strip(), hashlib.sha256(token.encode()).hexdigest()
        )
        self.assertEqual(digest.stat().st_mode & 0o777, 0o600)
        self.assertEqual(digest.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.home / "secrets").stat().st_uid, os.getuid())
        listing = self.run_cli("--list")
        self.assertEqual(listing.stdout, "default\neditor\nhermes\n")
        self.assertEqual(self.run_cli("--revoke", "hermes").returncode, 0)
        self.assertFalse(digest.exists())
        self.assertEqual(
            (self.root / "secrets/mcp_token.sha256").read_text().strip(),
            hashlib.sha256(legacy.stdout.strip().encode()).hexdigest(),
        )
        self.assertEqual(
            (digest.parent / "editor.sha256").read_text().strip(),
            hashlib.sha256(other.stdout.strip().encode()).hexdigest(),
        )

    def test_usage_rejects_before_storage_and_symlink_refused(self):
        for option in ["--client", "--revoke"]:
            for name in ["default", "../escape", "UPPER", "", "a" * 33]:
                self.assertEqual(self.run_cli(option, name).returncode, 2)
                self.assertFalse(self.root.exists())
        self.assertEqual(self.run_cli("--client", "hermes").returncode, 0)
        path = self.home / "secrets/brain_mcp.env"
        digest = self.root / "secrets/mcp_tokens/hermes.sha256"
        previous_digest = digest.read_bytes()
        path.unlink()
        target = self.home / "untouched"
        target.write_text("same")
        path.symlink_to(target)
        result = self.run_cli("--client", "hermes")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertEqual(target.read_text(), "same")
        self.assertTrue(
            digest.read_bytes() == previous_digest,
            "Failed secret write invalidated the old credential",
        )


if __name__ == "__main__":
    unittest.main()
