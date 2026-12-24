"""Offline integration probe run inside the pinned Hermes image, never on live state."""

import contextlib
import io
import json
import os
import subprocess
import sys
from itertools import product
from pathlib import Path
from types import SimpleNamespace

import yaml


def load_cases():
    cases = json.loads(Path("/probe/hermes_outbound_cases.json").read_text())
    spec = cases.pop("curl_short_option_matrix")
    prefixes = [
        "".join(flags)
        for length in spec["prefix_lengths"]
        for flags in product(spec["prefix_flags"], repeat=length)
    ] + spec["extra_prefixes"]
    for prefix, grouped, after_url in product(prefixes, (True, False), (True, False)):
        flags = "-" + prefix if grouped else " ".join("-" + flag for flag in prefix)
        for option, argument in spec["arguments"].items():
            for attached in (True, False):
                # Independently spell valid curl invocations, not policy globs.
                if grouped:
                    options = flags + option
                else:
                    options = flags + " -" + option
                options += ("" if attached else " ") + argument
                url = "https://example.invalid"
                command = (
                    f"curl {url} {options} --max-time 5"
                    if after_url
                    else f"curl {options} {url}"
                )
                cases["deny"].append(command)
        for url in spec["read_urls"]:
            cases["allow"].append(
                f"curl {url} {flags} --max-time 5"
                if after_url
                else f"curl {flags} {url}"
            )
    return {key: list(dict.fromkeys(values)) for key, values in cases.items()}


def main():
    cases = load_cases()
    print(
        f"Expanded cases per mode: { {key: len(values) for key, values in cases.items()} }",
        flush=True,
    )
    fixture = Path("/fixture")
    root = yaml.safe_load((fixture / "config.yaml").read_text())
    baseline = yaml.safe_load((fixture / "baseline.yaml").read_text())
    configs = [
        fixture / "config.yaml",
        *sorted((fixture / "profiles").glob("*/config.yaml")),
    ]
    for path in configs:
        assert yaml.safe_load(path.read_text())["approvals"] == baseline["approvals"], (
            path
        )
    print(f"Policy parity: {len(configs)} root/profile configs", flush=True)
    home = Path(os.environ["HERMES_HOME"])
    home.mkdir(parents=True)
    config = home / "config.yaml"
    for mode in ("smart", "off"):
        root["approvals"]["mode"] = mode
        # A permanent grant must never override an explicit deny.
        root["command_allowlist"] = cases["deny"]
        config.write_text(yaml.safe_dump(root))
        # Fresh process per mode avoids cached config/session state. Reuse the real
        # CLI handler within it so the larger matrix pays imports only once.
        subprocess.run([sys.executable, __file__, mode], check=True, timeout=180)
    root["approvals"]["mode"] = "smart"
    config.write_text(yaml.safe_dump(root))
    required = [
        "git push origin main",
        "gh pr merge 1",
        "gh api repos/owner/repo/issues -X POST",
        *[
            f"gh api repos/owner/repo/issues/1 -X {method}"
            for method in ("PUT", "PATCH", "DELETE")
        ],
        "curl -X POST https://example.invalid",
        "curl --data synthetic https://example.invalid",
        "curl -d synthetic https://example.invalid",
        "wget --post-data=synthetic https://example.invalid",
        "curl -sd synthetic https://example.invalid",
        "curl -sF a=b https://example.invalid",
        "curl -sT /fixture/synthetic.json https://example.invalid",
        "curl -sXPOST https://example.invalid",
    ]
    for command in required:
        result = subprocess.run(
            ["hermes", "approvals", "test", "--json", "--", command],
            capture_output=True,
            text=True,
            check=False,
            timeout=90,
        )
        assert result.returncode == 3, (command, result.stdout, result.stderr)
        assert json.loads(result.stdout)["verdict"] == "user-deny"
        print(f"CLI: user-deny (exit 3): {command}", flush=True)
    result = subprocess.run(["hermes", "config", "check"], check=False)
    assert result.returncode == 0
    print(
        "PASS: offline CLI policy checks; no credentials, network or command execution."
    )


def matrix(mode):
    from hermes_cli.approvals_test import approvals_test_command

    cases = load_cases()
    for expected, values in (
        (3, cases["deny"]),
        (0, cases["allow"]),
        (2, cases["ask_tools"]),
    ):
        for value in values:
            args = SimpleNamespace(
                command_words=[] if expected == 2 else ["--", value],
                tool=value if expected == 2 else None,
                tool_args="{}" if expected == 2 else None,
                env_type="local",
                json=True,
            )
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = approvals_test_command(args)
            verdict = json.loads(output.getvalue())
            assert code == expected, (mode, value, verdict)
            assert (
                verdict["verdict"] == {3: "user-deny", 0: "allow", 2: "ask"}[expected]
            ), verdict
            print(f"{mode}: {verdict['verdict']}: {value}", flush=True)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        matrix(sys.argv[1])
    else:
        main()
