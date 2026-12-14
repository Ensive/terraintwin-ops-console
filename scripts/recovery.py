"""Encrypted, cold TerrainTwin snapshots and isolated restores. See docs/recovery.md."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import sys
import tarfile
import tempfile
import time
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
VOLUMES = {"db": "database", "objects": "objects", "edge": "edge"}
SERVICES = ("db", "objects", "edge", "worker", "api", "init", "web")
SITE = Path("apps/operator-ui/public/site")


def docker(*args):
    return sp.check_output(["docker", *args], text=True).strip()


def digest(file):
    with file.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def containers(project):
    ids = docker(
        "ps", "-aq", "--filter", f"label=com.docker.compose.project={project}"
    ).split()
    if not ids:
        return {}
    result = {}
    for item in json.loads(docker("inspect", *ids)):
        labels = item["Config"]["Labels"]
        if item["State"]["Running"]:
            raise SystemExit(
                "Cold backup requires every service stopped. Use compose stop, retaining containers."
            )
        if labels.get("com.docker.compose.oneoff", "").lower() == "true":
            continue
        service = labels["com.docker.compose.service"]
        if service in result:
            raise SystemExit(f"Duplicate {service} containers. Check project.")
        result[service] = item
    return result


def mounts(project, readonly):
    args = []
    for volume in VOLUMES.values():
        args.extend(
            [
                "--mount",
                f"type=volume,src={project}_{volume},dst=/cold/{volume}"
                + (",readonly" if readonly else ""),
            ]
        )
    return args


def assert_cold(project, stack):
    if set(SERVICES) - stack.keys():
        raise SystemExit("Incomplete Compose project. Retain all containers.")
    for svc, volume in VOLUMES.items():
        name = f"{project}_{volume}"
        if not any(m.get("Name") == name for m in stack[svc]["Mounts"]) or docker(
            "ps", "-q", "--filter", f"volume={name}"
        ):
            raise SystemExit(f"Unexpected or busy {volume} volume")


def same_source(source, expected):
    """Resolve release symlinks and the Docker VM's macOS bind path aliases."""
    path = Path(source)
    if not path.is_absolute():
        return False
    if sys.platform == "darwin" and not path.exists():
        for prefix in ("/mnt/mac", "/host_mnt", "/run/desktop/mnt/host"):
            if path.is_relative_to(prefix):
                path = Path("/") / path.relative_to(prefix)
                break
    return path.exists() and expected.exists() and path.samefile(expected)


def check_sources(stack, root, vm):
    for service, target in (
        ("api", "/site"),
        ("worker", "/site"),
        ("init", "/site"),
        ("edge", "/app/site"),
        ("objects", "/config/s3.json"),
    ):
        expected = root / SITE
        if service == "objects":
            expected = root / (".local/vm/s3.json" if vm else "deploy/s3.json")
        mounts = [
            m
            for m in stack[service]["Mounts"]
            if m["Destination"] == target or m["Destination"].startswith(target + "/")
        ]
        if (
            len(mounts) != 1
            or mounts[0]["Destination"] != target
            or mounts[0]["Type"] != "bind"
            or mounts[0]["RW"]
            or not same_source(mounts[0]["Source"], expected)
        ):
            raise SystemExit(
                f"Unexpected {service} bind at {target}. Check the deployed release and --vm."
            )


def check_settings(release, environment, vm):
    """Check the actual captured credentials without printing them on failure."""
    env = {
        svc: dict(pair.split("=", 1) for pair in environment[svc]) for svc in SERVICES
    }
    api = env["api"]
    try:
        config = release / (".local/vm" if vm else "deploy")
        identities = json.loads((config / "s3.json").read_text())["identities"]
        if not any(
            credential.get("accessKey") == api["S3_ACCESS_KEY"]
            and credential.get("secretKey") == api["S3_SECRET_KEY"]
            for identity in identities
            for credential in identity["credentials"]
        ):
            raise ValueError
        db_password = env["db"]["POSTGRES_PASSWORD"]
        if unquote(urlsplit(api["DATABASE_URL"]).password or "") != db_password:
            raise ValueError
        if api["EDGE_TOKEN"] != env["edge"]["EDGE_TOKEN"]:
            raise ValueError
        for name in ("init", "worker"):
            for key in (
                "DATABASE_URL",
                "DEMO_MODE",
                "S3_ENDPOINT",
                "S3_ACCESS_KEY",
                "S3_SECRET_KEY",
                "S3_BUCKET",
                "SESSION_SECRET",
                "TEAM_KEY",
            ):
                if api.get(key) != env[name].get(key):
                    raise ValueError
        if vm:
            saved = dict(
                line.split("=", 1)
                for line in (config / "settings.env").read_text().splitlines()
                if line.strip() and not line.startswith("#")
            )
            expected = dict(
                VM_DB_PASSWORD=db_password,
                VM_OBJECT_SECRET=api["S3_SECRET_KEY"],
                SESSION_SECRET=api["SESSION_SECRET"],
                EDGE_TOKEN=api["EDGE_TOKEN"],
            )
            if api["DEMO_MODE"] == "team":
                expected["TEAM_KEY"] = api["TEAM_KEY"]
            if any(saved.get(key) != value for key, value in expected.items()):
                raise ValueError
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise SystemExit(
            "Snapshot configuration does not match the service credentials. Check the release and --vm."
        ) from None


def prepare_site(release):
    # tarfile's data filter creates directories under the process umask (077).
    # Only the public site tree is bind-mounted into services running as UID 10001.
    site = release / SITE
    if not site.is_dir() or not (site / "site.json").is_file():
        raise SystemExit("Incomplete site in snapshot")
    for path in (site, *site.rglob("*")):
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise SystemExit("Unexpected site entry in snapshot")
        path.chmod(0o755 if path.is_dir() else 0o644)


def backup(args):
    stack = containers(args.project)
    assert_cold(args.project, stack)
    check_sources(stack, ROOT, args.vm)
    with tempfile.TemporaryDirectory() as temp:
        release = Path(temp, "release")
        release.mkdir()
        shutil.copy(ROOT / "compose.yaml", release)
        shutil.copytree(ROOT / "deploy", release / "deploy")
        shutil.copytree(ROOT / SITE, release / SITE)
        if args.vm:
            (release / ".local/vm").mkdir(parents=True)
            for name in ("s3.json", "settings.env"):
                shutil.copy(ROOT / ".local/vm" / name, release / ".local/vm" / name)
        manifest = {
            "captured_at": datetime.now(timezone.utc).isoformat(),
            "release": ROOT.name
            if args.vm
            else sp.check_output(
                ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
            ).strip(),
            "images": {name: stack[name]["Image"] for name in SERVICES},
            "environment": {name: stack[name]["Config"]["Env"] for name in SERVICES},
        }
        check_settings(release, manifest["environment"], args.vm)
        (release / "snapshot.json").write_text(json.dumps(manifest))
        # Never pass the Docker socket or decryption key to the archive helper.
        if args.with_images:
            sp.run(
                [
                    "docker",
                    "image",
                    "save",
                    "-o",
                    str(release / "images.tar"),
                    *set(manifest["images"].values()),
                ],
                check=True,
            )
        helper = [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--read-only",
            "--user",
            "0",
            *mounts(args.project, True),
            "-v",
            f"{release}:/cold/release:ro",
            "--entrypoint",
            "tar",
            manifest["images"]["api"],
            "--numeric-owner",
            "-C",
            "/cold",
            "-czf",
            "-",
            "release",
            *VOLUMES.values(),
        ]
        with (
            args.output.open("xb") as output,
            sp.Popen(helper, stdout=sp.PIPE) as archive,
        ):
            sp.run(
                [
                    "openssl",
                    "cms",
                    "-encrypt",
                    "-binary",
                    "-stream",
                    "-outform",
                    "DER",
                    "-aes-256-gcm",
                    str(args.certificate),
                ],
                stdin=archive.stdout,
                stdout=output,
                check=True,
            )
            if archive.wait():
                raise SystemExit("Archive failed. Discard partial file.")
        assert_cold(args.project, containers(args.project))
    checksum = digest(args.output)
    print(
        f"Snapshot {manifest['release']} at {manifest['captured_at']} · {args.output.stat().st_size} bytes · SHA256 {checksum}"
    )
    if args.off_host:
        if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*:/[a-zA-Z0-9_./-]+", args.off_host):
            raise SystemExit("Use a trusted SSH alias and an absolute remote filename.")
        host, path = args.off_host.split(":")
        # No shell interpolation of arbitrary user input. Refuse an existing file.
        ssh = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", host]
        with args.output.open("rb") as encrypted:
            sp.run(
                [*ssh, f"umask 077; set -C; cat > {path}"], stdin=encrypted, check=True
            )
        if (
            sp.check_output([*ssh, f"sha256sum {path}"], text=True).split()[0]
            != checksum
        ):
            raise SystemExit("Remote digest mismatch")
        print("Remote digest verified.")


def restore(args):
    project = args.project
    if not re.fullmatch("terrain-restore-[a-z0-9-]+", project):
        raise SystemExit("Restore requires a new terrain-restore-* project.")
    if containers(project) or docker(
        "volume", "ls", "-q", "--filter", f"name=^{project}_"
    ):
        raise SystemExit("Existing containers or volumes. Choose a fresh project.")
    if digest(args.input) != args.sha256:
        raise SystemExit("Untrusted snapshot digest")
    dest = args.directory.resolve()
    dest.mkdir(mode=0o700)
    # Check the authentication tag before extracting any files.
    with tempfile.TemporaryDirectory(dir=dest) as temp:
        raw = Path(temp, "snapshot.tar.gz")
        sp.run(
            [
                "openssl",
                "cms",
                "-decrypt",
                "-binary",
                "-inform",
                "DER",
                "-in",
                str(args.input),
                "-inkey",
                str(args.key),
                "-recip",
                str(args.certificate),
                "-out",
                str(raw),
            ],
            check=True,
        )
        with tarfile.open(raw, "r|gz") as archive:
            for entry in archive:
                if not entry.name.startswith("release/") and entry.name != "release":
                    break
                if not entry.isdir() and not entry.isfile():
                    raise SystemExit("Unexpected release entry in snapshot")
                archive.extract(entry, path=dest, filter="data")
        release = dest / "release"
        manifest = json.loads((release / "snapshot.json").read_text())
        prepare_site(release)
        check_settings(
            release, manifest["environment"], (release / ".local/vm").exists()
        )
        images = manifest["images"]
        if (release / "images.tar").exists():
            sp.run(
                ["docker", "image", "load", "-i", str(release / "images.tar")],
                check=True,
            )
        services = {}
        for name, image in images.items():
            tag = f"{project}-{name}:snapshot"
            docker("image", "tag", image, tag)
            services[name] = dict(
                image=tag,
                environment=[
                    v.replace("$", "$$") for v in manifest["environment"][name]
                ],
            )
        if "DEMO_MODE=local" in manifest["environment"]["api"]:
            services["api"]["environment"] = [
                f"ALLOWED_ORIGINS=http://localhost:{args.port},http://127.0.0.1:{args.port}"
                if entry.startswith("ALLOWED_ORIGINS=")
                else entry
                for entry in services["api"]["environment"]
            ]
        if (release / ".local/vm").exists():
            services["objects"]["volumes"] = ["./.local/vm/s3.json:/config/s3.json:ro"]
        (release / "recovery.json").write_text(json.dumps({"services": services}))
        # Restore only to loopback. A hosted workspace also needs an isolated TLS gateway.
        compose = [
            "docker",
            "compose",
            "-p",
            project,
            "-f",
            "compose.yaml",
            "-f",
            "recovery.json",
        ]
        env = dict(os.environ, DEMO_PORT=str(args.port))
        sp.run(
            [*compose, "create", "--no-build", "--pull", "never"],
            cwd=release,
            env=env,
            check=True,
        )
        with raw.open("rb") as source:
            sp.run(
                [
                    "docker",
                    "run",
                    "--rm",
                    "-i",
                    "--network",
                    "none",
                    "--read-only",
                    "--user",
                    "0",
                    *mounts(project, False),
                    "--entrypoint",
                    "tar",
                    images["api"],
                    "--numeric-owner",
                    "-C",
                    "/cold",
                    "-xzf",
                    "-",
                    *VOLUMES.values(),
                ],
                stdin=source,
                check=True,
            )
    sp.run(
        [
            *compose,
            "up",
            "--wait",
            "--wait-timeout",
            "240",
            "--no-build",
            "--pull",
            "never",
        ],
        cwd=release,
        env=env,
        check=True,
    )
    print(
        f"Restored {manifest['release']} on 127.0.0.1:{args.port}. Verify media, replay and receipts."
    )


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="action", required=True)
    save = modes.add_parser("backup")
    save.add_argument("--output", type=Path, required=True)
    save.add_argument("--off-host", help="SSH_ALIAS:/absolute/file.cms")
    save.add_argument("--vm", action="store_true")
    save.add_argument("--with-images", action="store_true")
    load = modes.add_parser("restore")
    load.add_argument("--input", type=Path, required=True)
    load.add_argument("--directory", type=Path, required=True)
    load.add_argument("--key", type=Path, required=True)
    load.add_argument("--sha256", required=True)
    load.add_argument("--port", type=int, default=4184)
    for mode in (save, load):
        mode.add_argument("--project", required=True)
        mode.add_argument("--certificate", type=Path, required=True)
    start = time.monotonic()
    options = parser.parse_args()
    (backup if options.action == "backup" else restore)(options)
    print(f"{options.action} elapsed {time.monotonic() - start:.2f} s")
