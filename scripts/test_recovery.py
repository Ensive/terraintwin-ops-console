"""Small host-only recovery checks. Run with python3 scripts/test_recovery.py."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

if __package__:
    from . import recovery
else:
    import recovery


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.site = self.root / recovery.SITE
        self.site.mkdir(parents=True)
        (self.site / "site.json").write_text("{}")
        self.deploy = self.root / "deploy"
        self.deploy.mkdir()
        (self.deploy / "s3.json").write_text(
            json.dumps(
                {
                    "identities": [
                        {
                            "credentials": [
                                {"accessKey": "terrain", "secretKey": "fake-object"}
                            ]
                        }
                    ]
                }
            )
        )
        self.stack = {}
        for service, destination in (
            ("init", "/site"),
            ("api", "/site"),
            ("worker", "/site"),
            ("edge", "/app/site"),
            ("objects", "/config/s3.json"),
        ):
            source = self.deploy / "s3.json" if service == "objects" else self.site
            self.stack[service] = {
                "Mounts": [
                    dict(
                        Source=str(source),
                        Destination=destination,
                        Type="bind",
                        RW=False,
                    )
                ]
            }
        self.environment = {name: [] for name in recovery.SERVICES}
        self.environment["db"] = ["POSTGRES_PASSWORD=fake-db"]
        self.environment["edge"] = ["EDGE_TOKEN=fake-edge"]
        for name in ("api", "init", "worker"):
            self.environment[name] = [
                "DATABASE_URL=postgresql+psycopg://user:fake-db@db:5432/terrain",
                "EDGE_TOKEN=fake-edge",
                "SESSION_SECRET=fake-session",
                "S3_ACCESS_KEY=terrain",
                "S3_SECRET_KEY=fake-object",
                "DEMO_MODE=local",
            ]

    def test_require_matching_read_only_mounts_and_no_shadowed_pack(self):
        recovery.check_sources(self.stack, self.root, False)
        for service, data in self.stack.items():
            mount = data["Mounts"][0]
            for bad in (
                dict(RW=True),
                dict(Source=str(self.root)),
                dict(Type="volume"),
            ):
                with (
                    self.subTest(service=service, change=bad),
                    patch.dict(mount, bad),
                    self.assertRaises(SystemExit),
                ):
                    recovery.check_sources(self.stack, self.root, False)
        self.stack["edge"]["Mounts"].append(dict(Destination="/app/site/trail"))
        with self.assertRaises(SystemExit):
            recovery.check_sources(self.stack, self.root, False)

    def test_mac_aliases_and_release_symlinks(self):
        alias = self.root / "alias"
        alias.symlink_to(self.site, target_is_directory=True)
        self.assertTrue(recovery.same_source(str(alias), self.site))
        for prefix in ("/mnt/mac", "/host_mnt", "/run/desktop/mnt/host"):
            with patch.object(recovery.sys, "platform", "darwin"):
                self.assertTrue(recovery.same_source(prefix + str(alias), self.site))
                self.assertFalse(
                    recovery.same_source(prefix + str(self.deploy), self.site)
                )

    def test_saved_settings_have_to_belong_to_this_vm(self):
        state = self.root / "state"
        vm = state / "vm"
        vm.mkdir(parents=True)
        (self.root / ".local").symlink_to(state, target_is_directory=True)
        (vm / "s3.json").write_bytes((self.deploy / "s3.json").read_bytes())
        self.stack["objects"]["Mounts"][0]["Source"] = str(vm / "s3.json")
        with self.assertRaises(SystemExit):
            recovery.check_sources(self.stack, self.root, False)
        recovery.check_sources(self.stack, self.root, True)
        (vm / "settings.env").write_text(
            "VM_DB_PASSWORD=fake-db\nVM_OBJECT_SECRET=fake-object\n"
            "SESSION_SECRET=fake-session\nEDGE_TOKEN=fake-edge\n"
        )
        recovery.check_settings(self.root, self.environment, True)
        (vm / "settings.env").write_text("EDGE_TOKEN=another-fake\n")
        with self.assertRaises(SystemExit) as failure:
            recovery.check_settings(self.root, self.environment, True)
        self.assertNotIn("fake", str(failure.exception))

    def test_services_must_share_snapshot_settings(self):
        recovery.check_settings(self.root, self.environment, False)
        for name, env in (
            ("worker", "S3_BUCKET=elsewhere"),
            ("edge", "EDGE_TOKEN=another-fake"),
            ("api", "S3_SECRET_KEY=another-fake"),
            ("db", "POSTGRES_PASSWORD=another-fake"),
        ):
            broken = {**self.environment, name: [*self.environment[name], env]}
            with self.subTest(name=name), self.assertRaises(SystemExit) as failure:
                recovery.check_settings(self.root, broken, False)
            self.assertNotIn("fake", str(failure.exception))

    def test_static_only_permissions_under_private_release(self):
        pack = self.site / "trail/v2"
        pack.mkdir(parents=True)
        tile = pack / "terrain.jpg"
        tile.touch(mode=0o600)
        private = self.root / "snapshot.json"
        private.touch(mode=0o600)
        for directory in (self.site, pack.parent, pack):
            directory.chmod(0o700)
        recovery.prepare_site(self.root)
        for directory in (self.site, pack.parent, pack):
            self.assertEqual(directory.stat().st_mode & 0o777, 0o755)
        self.assertEqual(tile.stat().st_mode & 0o777, 0o644)
        self.assertEqual(private.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.root.stat().st_mode & 0o777, 0o700)


if __name__ == "__main__":
    unittest.main()
