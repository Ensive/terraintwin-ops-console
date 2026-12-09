"""Start the complete HTTPS demo on its dedicated persistent Docker host."""
import json
import argparse
import os
from pathlib import Path
import secrets
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / ".local" / "vm"


def initialize():
    CONFIG.parent.mkdir(exist_ok=True, mode=0o700)
    if not CONFIG.exists():
        # Publish both matching credential files together. Existing volumes must
        # always receive the same passwords when the stack starts again.
        with tempfile.TemporaryDirectory(dir=CONFIG.parent) as temp:
            ready = Path(temp, "vm")
            ready.mkdir(mode=0o700)
            settings = {
                name: secrets.token_hex(32)
                for name in (
                    "VM_DB_PASSWORD", "VM_OBJECT_SECRET", "SESSION_SECRET",
                    "EDGE_TOKEN", "ROS2_EDGE_TOKEN", "GAZEBO_EDGE_TOKEN",
                )
            }
            (ready / "settings.env").write_text("".join(f"{key}={value}\n" for key, value in settings.items()))
            identity = {
                "name": "terrain-service",
                "credentials": [{"accessKey": "terrain", "secretKey": settings["VM_OBJECT_SECRET"]}],
                "actions": ["Admin", "Read", "Write", "List", "Tagging"],
            }
            (ready / "s3.json").write_text(json.dumps({"identities": [identity]}))
            for path in ready.iterdir():
                path.chmod(0o600)
            try:
                ready.rename(CONFIG)
            except OSError:
                if not CONFIG.is_dir():
                    raise
    if not all((CONFIG / name).is_file() for name in ("settings.env", "s3.json")):
        raise SystemExit("Incomplete VM settings. Restore .local/vm from the matching backup.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-build", action="store_true", help="use preloaded release images")
    args = parser.parse_args()
    project = os.environ.get("VM_COMPOSE_PROJECT", "terraintwin-vm")
    if not CONFIG.exists() and subprocess.check_output(
        ["docker", "volume", "ls", "-q", "--filter", f"label=com.docker.compose.project={project}"],
        text=True,
    ).strip():
        raise SystemExit("VM volumes already exist. Restore their matching .local/vm configuration.")
    initialize()
    # Exported shell variables normally override --env-file. Load the saved
    # project-specific values explicitly so they match the S3 identity file.
    config = dict(line.split("=", 1) for line in (CONFIG / "settings.env").read_text().splitlines())
    env = {**os.environ, **config}
    compose = [
        "docker", "compose", "-p", project,
        "--env-file", str(CONFIG / "settings.env"),
        "-f", "compose.yaml", "-f", "deploy/vm.compose.yaml",
    ]
    build = "--no-build" if args.no_build else "--build"
    subprocess.run([*compose, "up", build, "--wait", "--wait-timeout", "240"], cwd=ROOT, env=env, check=True)
    subprocess.run([*compose, "ps"], cwd=ROOT, env=env, check=True)
    print(f"Public origin: {env.get('VM_PUBLIC_ORIGIN', 'https://terrain.ensive.dev')}")
    print("Verify /api/ready, a new anonymous mission, live telemetry, upload and replay through HTTPS.")


if __name__ == "__main__":
    main()
