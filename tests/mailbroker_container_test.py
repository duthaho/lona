"""C1-C3: disposable real Docker networks and mounts; no live credentials.

Uses the checked Compose topology with inert Python processes in caller services,
so no bot, model, shared service or Google account is contacted.
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ContainerBoundaryTests(unittest.TestCase):
    @unittest.skipUnless(
        os.environ.get("MAIL_CONTAINER_TEST") == "1", "set MAIL_CONTAINER_TEST=1"
    )
    def test_C1_C2_C3_network_mounts_hardening_export(self):
        with tempfile.TemporaryDirectory(dir=ROOT.parent) as tmp:
            work = Path(tmp)
            for name in ("docker-compose.yml", "docker-compose.hermes.yml"):
                shutil.copy(ROOT / name, work / name)
            (work / ".env").write_text(
                "HERMES_DASHBOARD_PASSWORD=test\nHERMES_API_SERVER_KEY=test\nCOHUB_API_TOKEN=test\n"
            )
            base = [
                "docker",
                "compose",
                "-p",
                "duth303-" + uuid.uuid4().hex[:10],
                "-f",
                str(work / "docker-compose.yml"),
                "-f",
                str(work / "docker-compose.hermes.yml"),
                "--profile",
                "*",
            ]
            config = json.loads(
                subprocess.check_output([*base, "config", "--format", "json"], cwd=work)
            )
            keep = {"hermes", "cohub", "brain", "mailbroker", "hermes-mail"}
            config["services"] = {
                key: val for key, val in config["services"].items() if key in keep
            }
            for name, service in config["services"].items():
                service.pop("container_name", None)
                service.pop("build", None)
                service.pop("ports", None)
                service.pop("depends_on", None)
                service.pop("healthcheck", None)
                service["profiles"] = []
                service["restart"] = "no"
                service["environment"] = {}
                if name != "mailbroker":
                    service["user"] = f"{os.getuid()}:{os.getgid()}"
                    service["image"] = (
                        "nousresearch/hermes-agent:v1.1.0"
                        if name in {"hermes", "hermes-mail"}
                        else "lona-mailbroker:duth303"
                    )
                    service["entrypoint"] = ["python", "-c"]
                    service["command"] = ["import time; time.sleep(120)"]
                else:
                    service["image"] = "lona-mailbroker:duth303"
                for volume in service.get("volumes", []):
                    source = Path(volume["source"])
                    source.parent.mkdir(parents=True, exist_ok=True)
                    if source.name.endswith(".yaml"):
                        source.write_text("{}")
                    else:
                        source.mkdir(exist_ok=True)
            data = work / "data/mailbroker"
            # chown only the private fixture, never host/shared runtime data.
            subprocess.run(
                [
                    "docker",
                    "run",
                    "--rm",
                    "--network",
                    "none",
                    "--user",
                    "0:0",
                    "--entrypoint",
                    "python",
                    "-v",
                    f"{data}:/fixture",
                    "lona-mailbroker:duth303",
                    "-c",
                    'import os; os.chown("/fixture",10701,10701); os.chmod("/fixture",0o700)',
                ],
                check=True,
                stdout=subprocess.DEVNULL,
            )
            model = work / "test.json"
            model.write_text(json.dumps(config))
            command = ["docker", "compose", "-p", base[3], "-f", str(model)]
            try:
                subprocess.run(
                    [*command, "up", "-d", "--wait"],
                    check=True,
                    stdout=subprocess.DEVNULL,
                )
                broker_id = subprocess.check_output(
                    [*command, "ps", "-q", "mailbroker"], text=True
                ).strip()
                info = json.loads(
                    subprocess.check_output(["docker", "inspect", broker_id])
                )[0]
                ip = next(
                    val["IPAddress"]
                    for name, val in info["NetworkSettings"]["Networks"].items()
                    if name.endswith("_mail_internal")
                )
                self.assertTrue(info["HostConfig"]["ReadonlyRootfs"])
                self.assertIn("ALL", info["HostConfig"]["CapDrop"])
                self.assertFalse(info["HostConfig"]["PortBindings"])
                self.assertNotEqual(info["Config"]["User"].split(":")[0], "0")
                for service in ("hermes", "cohub", "brain"):
                    probe = """import socket,sys
try: socket.getaddrinfo('mailbroker',8772)
except socket.gaierror: pass
else: raise SystemExit('DNS boundary failed')
try: socket.create_connection((sys.argv[1],8772),timeout=2).close()
except OSError: pass
else: raise SystemExit('TCP boundary failed')
"""
                    subprocess.run(
                        [*command, "exec", "-T", service, "python", "-c", probe, ip],
                        check=True,
                    )
                subprocess.run(
                    [
                        *command,
                        "exec",
                        "-T",
                        "hermes-mail",
                        "python",
                        "-c",
                        "import socket; socket.create_connection(('mailbroker',8772),timeout=3).close()",
                    ],
                    check=True,
                )
                for service in keep:
                    cid = subprocess.check_output(
                        [*command, "ps", "-q", service], text=True
                    ).strip()
                    inspected = json.loads(
                        subprocess.check_output(["docker", "inspect", cid])
                    )[0]
                    for mount in inspected["Mounts"]:
                        if mount["Source"] == str(data):
                            self.assertEqual(service, "mailbroker")
                # Export is executed as broker UID, not host tar over an unreadable tree.
                archive = subprocess.check_output(
                    [
                        *command,
                        "exec",
                        "-T",
                        "mailbroker",
                        "python",
                        "-m",
                        "mailbroker",
                        "export",
                    ]
                )
                import io
                import tarfile

                with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
                    self.assertTrue(
                        set(tar.getnames())
                        <= {"data/mailbroker/state.db", "data/mailbroker/audit.log"}
                    )
                    self.assertIn("data/mailbroker/state.db", tar.getnames())
                print(
                    "C1/C2/C3: main DNS+TCP blocked; mail connected; mounts/UID/hardening and export pass"
                )
            finally:
                subprocess.run(
                    [*command, "down", "-v", "--remove-orphans"],
                    check=True,
                    stdout=subprocess.DEVNULL,
                )
                subprocess.run(
                    [
                        "docker",
                        "run",
                        "--rm",
                        "--network",
                        "none",
                        "--user",
                        "0:0",
                        "--entrypoint",
                        "python",
                        "-v",
                        f"{data}:/fixture",
                        "lona-mailbroker:duth303",
                        "-c",
                        f'import os; [(os.chown(os.path.join(p,n),{os.getuid()},{os.getgid()})) for p,d,fs in os.walk("/fixture") for n in d+fs]; os.chown("/fixture",{os.getuid()},{os.getgid()})',
                    ],
                    check=True,
                )


if __name__ == "__main__":
    unittest.main()
