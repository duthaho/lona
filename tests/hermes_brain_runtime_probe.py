"""Run INSIDE the pinned image, offline; output only non-secret evidence."""

import copy
import json
import os
import subprocess
import tempfile
from pathlib import Path

import yaml


def main():
    with tempfile.TemporaryDirectory(prefix="brain-probe-") as temporary:
        root = Path(temporary)
        os.environ["HERMES_HOME"] = str(root)
        # Private fixture created in the container; never a live token.
        token = "fixture-" + os.urandom(24).hex()
        secret = root / "brain_mcp.env"
        secret.write_text("BRAIN_MCP_TOKEN=" + token + "\n")
        secret.chmod(0o600)
        cfg = yaml.safe_load(Path("/fixture/config/hermes/config.yaml").read_text())
        cfg["secrets"] = {
            "command": {
                "enabled": True,
                "command": f"cat {secret}",
                "helper_timeout_seconds": 3,
            }
        }
        cfg["mcp_servers"] = {
            "brain": {
                "url": "http://brain:8771/mcp",
                "enabled": True,
                "headers": {"Authorization": "Bearer ${BRAIN_MCP_TOKEN}"},
                "tools": {
                    "include": ["brain_search", "brain_read_page", "brain_list_skills"]
                },
            }
        }
        (root / "config.yaml").write_text(yaml.safe_dump(cfg))
        from hermes_cli.env_loader import load_hermes_dotenv

        load_hermes_dotenv(hermes_home=root)
        from tools.mcp.transport import _interpolate_env_vars

        assert (
            _interpolate_env_vars(cfg["mcp_servers"]["brain"]["headers"])[
                "Authorization"
            ]
            == "Bearer " + token
        )
        from terminal_backends.local import _sanitize_subprocess_env
        from tools.code_execution_env import _scrub_child_env

        for name, env in [
            ("terminal", _sanitize_subprocess_env(dict(os.environ))),
            ("execute_code", _scrub_child_env(dict(os.environ))),
        ]:
            assert "BRAIN_MCP_TOKEN" not in env
            result = subprocess.run(
                ["python", "-c", 'import os; print("BRAIN_MCP_TOKEN" in os.environ)'],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            assert result.stdout.strip() == "False"
            print(f"Q1 {name}: child_token_present=false")
        print("Q2 root: helper_before_header=true")
        from agent.secret_scope import (
            build_profile_secret_scope,
            get_secret,
            reset_secret_scope,
            set_multiplex_active,
            set_secret_scope,
        )
        from hermes_cli.config import load_config
        from hermes_constants import (
            reset_hermes_home_override,
            set_hermes_home_override,
        )
        from tools.toolsets import _get_platform_tools

        set_multiplex_active(True)
        for profile in sorted(Path("/fixture/config/hermes/profiles").iterdir()):
            if not (profile / "config.yaml").exists():
                continue
            home = root / "profiles" / profile.name
            home.mkdir(parents=True)
            (home / "config.yaml").write_bytes((profile / "config.yaml").read_bytes())
            override = set_hermes_home_override(home)
            scope = set_secret_scope(
                build_profile_secret_scope(home), profile_home=str(home)
            )
            try:
                config = load_config()
                assert "brain" not in config.get("mcp_servers", {})
                assert not config.get("secrets", {}).get("command", {}).get("enabled")
                assert get_secret("BRAIN_MCP_TOKEN") is None
                assert "brain" not in _get_platform_tools(config, "telegram")
                print(
                    f"Q2 {profile.name}: inherited_mcp=false inherited_helper=false inherited_token=false"
                )
            finally:
                reset_secret_scope(scope)
                reset_hermes_home_override(override)
        set_multiplex_active(False)
        assert "brain" in _get_platform_tools(cfg, "telegram")
        cron = _get_platform_tools(cfg, "cron")
        from cron.scheduler import _resolve_cron_enabled_toolsets

        default_job = _resolve_cron_enabled_toolsets({}, cfg)
        explicit_job = _resolve_cron_enabled_toolsets(
            {"enabled_toolsets": ["memory"]}, cfg
        )
        print(
            "AC3 current="
            + json.dumps(
                {
                    "root_telegram_brain": True,
                    "cron_platform_brain": "brain" in cron,
                    "cron_default_job_brain": "brain" in default_job,
                    "cron_explicit_job_brain": "brain" in explicit_job,
                },
                sort_keys=True,
            )
        )
        assert "brain" in cron and "brain" in default_job and "brain" in explicit_job
        proposed = copy.deepcopy(cfg)
        proposed.setdefault("platform_toolsets", {})["cron"] = ["memory", "no_mcp"]
        assert "brain" not in _get_platform_tools(proposed, "cron")
        assert "brain" not in _resolve_cron_enabled_toolsets({}, proposed)
        # Per-job overrides bypass the platform gate; demonstrate this instead of claiming isolation.
        assert "brain" in _resolve_cron_enabled_toolsets(
            {"enabled_toolsets": ["memory"]}, proposed
        )
        assert "brain" not in _resolve_cron_enabled_toolsets(
            {"enabled_toolsets": ["memory", "no_mcp"]}, proposed
        )
        print(
            "AC3 proposed: platform_no_mcp_blocks_default=true blocks_explicit_jobs=false per_job_no_mcp_required=true"
        )


if __name__ == "__main__":
    main()
