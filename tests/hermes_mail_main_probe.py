"""H6: compare every pinned built-in's real approval verdict with pre-PR main."""

import contextlib
import io
import json
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace

from hermes_cli.approvals_test import approvals_test_command
from hermes_constants import reset_hermes_home_override, set_hermes_home_override
from tools.toolsets import TOOLSETS


def verdict(home, name):
    scope = set_hermes_home_override(home)
    try:
        args = SimpleNamespace(
            command_words=[], tool=name, tool_args="{}", env_type="local", json=True
        )
        with contextlib.redirect_stdout(io.StringIO()) as output:
            code = approvals_test_command(args)
        return code, json.loads(output.getvalue())["verdict"]
    finally:
        reset_hermes_home_override(scope)


def main():
    builtins = sorted(
        {tool for entry in TOOLSETS.values() for tool in entry.get("tools", [])}
    )
    assert "patch" in builtins
    reference = json.loads(Path("/reference/main.json").read_text())
    with tempfile.TemporaryDirectory(prefix="mail-main-approvals-") as temporary:
        root = Path(temporary)
        os.environ["HERMES_HOME"] = str(root)
        for index, (relative, text) in enumerate(reference.items()):
            old, current = root / f"old-{index}", root / f"new-{index}"
            for home, config in (
                (old, text),
                (current, Path("/fixture", relative).read_text()),
            ):
                home.mkdir()
                (home / "config.yaml").write_text(config)
            for name in builtins:
                before, after = verdict(old, name), verdict(current, name)
                assert before == after, (relative, name, before, after)
            for name in (
                "mcp__mailbroker__patch",
                "mcp_mailbroker_patch",
                "mcp__mailbroker__delete_event",
                "mcp_mailbroker_forward",
            ):
                assert verdict(current, name)[0] == 3, (relative, name)
        print(
            f"H6: {len(builtins)} built-ins x {len(reference)} configs unchanged from main; MCP writes denied"
        )


if __name__ == "__main__":
    main()
