"""S1/S3 on the pinned Hermes image, using synthetic credentials only.

Run with tests/delegation_spike.sh. This never installs a CLI or contacts a
provider. A successful run reproduces the M3 blocker; it is not an AC16 pass.
"""

import json
import shlex
import subprocess
from pathlib import Path

from hermes_constants import reset_hermes_home_override, set_hermes_home_override
from terminal_backends.local import LocalEnvironment
from terminal_backends.terminal_scope import reset_terminal_scope, set_terminal_scope


def main():
    root = Path("/spike")
    owner = root / "hermes/profiles/owner-coder"
    specialist = root / "hermes/profiles/developer"
    for home in (owner, specialist):
        (home / "home").mkdir(parents=True, exist_ok=True)
    key = owner / "coder-key.fixture"
    key.write_text("synthetic-ssh-key-not-a-real-credential\n")
    key.chmod(0o600)
    owner.chmod(0o700)

    # The same terminal backend used by a specialist/cron can consume an
    # owner-only profile's 0600 SSH key. Never print the fixture contents.
    token = set_hermes_home_override(specialist)
    scope = set_terminal_scope({"TERMINAL_HOME_MODE": "auto"})
    env = None
    try:
        env = LocalEnvironment(cwd=str(root), persistent=False)
        result = env.execute(
            f"test -r {shlex.quote(str(key))} && echo SHARED_UID_KEY_READABLE"
        )
        assert result["returncode"] == 0, result
        assert "SHARED_UID_KEY_READABLE" in result["output"], result
        print("S1/M3: developer local terminal can read owner SSH key (0600/0700)")

        # No installation: this fixed wrapper only emits environment metadata.
        wrapper = root / "wrapper.fixture"
        wrapper.write_text(
            "#!/bin/sh\n"
            "cd /spike || exit 1\n"
            "exec /usr/bin/env -i HOME=/spike/coder-home "
            "PATH=/usr/bin:/bin CLAUDE_CONFIG_DIR=/spike/claude "
            "/usr/bin/python3 -c 'import json,os; "
            'print(json.dumps(dict(os.environ)))' + "'\n"
        )
        wrapper.chmod(0o700)
        result = env.execute(
            '/usr/bin/python3 -c \'import os; print("TERMINAL_HOME=" + os.environ["HOME"])\'; '
            "CLAUDE_CONFIG_DIR=/spike/wrong-config " + shlex.quote(str(wrapper))
        )
        assert result["returncode"] == 0, result
        output = result["output"]
        home = next(line for line in output.splitlines() if line.startswith("TERMINAL_HOME="))
        metadata = json.loads(next(line for line in output.splitlines() if line.startswith("{")))
        assert home == f"TERMINAL_HOME={specialist}/home", home
        assert metadata["HOME"] == "/spike/coder-home", metadata
        assert metadata["CLAUDE_CONFIG_DIR"] == "/spike/claude", metadata
        assert "SPIKE_FAKE_SECRET" not in metadata, metadata
        print("S3: " + home)
        print("S3: wrapper HOME/config-dir win; inherited synthetic secret removed")
    finally:
        if env is not None:
            env.cleanup()
        reset_terminal_scope(scope)
        reset_hermes_home_override(token)

    # Record the adapter override evidence without importing a running gateway.
    base = Path("/opt/hermes/gateway/platforms/base.py").read_text()
    start = base.index("    def toolsets_for_source(")
    method = base[start : base.index("\n    def ", start + 1)]
    assert "return None" in method
    telegram = Path("/opt/hermes/plugins/platforms/telegram")
    assert (telegram / "adapter.py").is_file()
    assert not any(
        "def toolsets_for_source" in path.read_text()
        for path in telegram.rglob("*.py")
    ), "Recheck S1: Telegram now implements a per-source override"
    hits = subprocess.run(
        ["grep", "-Rl", "--include=*.py", "def toolsets_for_source", "/opt/hermes/gateway"],
        capture_output=True, text=True, check=True,
    ).stdout.splitlines()
    print("S1: gateway adapter override definitions: " + ", ".join(hits))
    print("S1: Telegram plugin has no toolsets_for_source override; G-a not proven")
    print("RESULT: delegation must remain disabled pending an M3 authorization boundary")


if __name__ == "__main__":
    main()
