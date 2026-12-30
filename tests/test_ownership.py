import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import call, patch

from deploy import ownership as owner


class RemovalTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        for key, path in {
            "STATE": root / "state.json",
            "BACKUPS": root,
            "RENEWALS": root / "renewal",
        }.items():
            self.enterContext(patch.object(owner, key, path))
        self.run = self.enterContext(patch.object(owner, "run", return_value=""))
        self.installed = self.enterContext(patch.object(owner, "installed", return_value=set()))
        self.enterContext(patch.object(owner.shutil, "which", return_value=True))
        self.execute = self.enterContext(patch.object(owner.subprocess, "run"))

    def test_fresh_install_update_and_removal(self):
        names = ["certbot", "nginx", "nginx-common", "postgresql", "postgresql-18"]
        self.installed.side_effect = [{"curl"}, set(names + ["curl"]), set(names + ["curl"])]

        def simulate(*args, **kwargs):
            if args[:2] == ("apt-get", "-s"):
                action = "Inst" if args[2] == "install" else "Purg"
                return "\n".join(f"{action} {name} (1)" for name in names)
            if args[0] == "apt-mark":
                return "postgresql-18\nnginx-common"
            return ""

        self.run.side_effect = simulate
        with (
            patch.object(owner, "cluster_fingerprint", return_value="same"),
            patch.object(Path, "glob", return_value=[]),
        ):
            owner.initialize()
            owner.install_packages(["postgresql", "nginx", "certbot", "curl"])
            owner.initialize()
            self.assertEqual(owner.load()["packages"], names)
            owner.cleanup(True)
        self.run.assert_any_call("apt-get", "-y", "purge", *names)
        self.assertFalse(owner.STATE.exists())

    def test_extra_database_protects_cluster(self):
        self.run.return_value = "18 main 5432 online postgres"
        with patch.object(owner, "sql", return_value="1"):
            self.assertIsNone(owner.cluster_fingerprint())

    def test_shared_and_manually_adopted_packages(self):
        self.installed.return_value = {"nginx", "postgresql-18", "libpq5", "openvpn"}
        state = {"packages": list(self.installed.return_value), "automatic": ["libpq5"]}
        self.assertEqual(owner.removal_plan(state, {"postgresql": False, "nginx": False}), ["openvpn"])

    def test_unrelated_removal_blocked(self):
        self.installed.return_value = {"libpq5"}
        self.run.return_value = "Remv other-app [1]"
        self.assertEqual(owner.removal_plan({"packages": ["libpq5"]}, {}), [])

    def test_shared_library_does_not_block_nginx_removal(self):
        self.installed.return_value = {"libpq5", "nginx"}
        self.run.side_effect = lambda *args: "Remv other-app [1]" if "libpq5" in args else ""
        self.assertEqual(owner.removal_plan({"packages": ["libpq5", "nginx"]}, {}), ["nginx"])

    def test_no_records(self):
        owner.cleanup(True)
        self.run.assert_not_called()

    def test_snapshots_and_firewall(self):
        for name in ("OpenVPN-123", "panel-manual"):
            (owner.BACKUPS / name).mkdir()
        owner.save({"snapshots": ["OpenVPN-123"], "ports": [8443]})
        self.run.return_value = "ufw allow 8443/tcp comment 'FusionPanel HTTPS'"
        owner.cleanup(True)
        self.assertFalse((owner.BACKUPS / "OpenVPN-123").exists())
        self.assertTrue((owner.BACKUPS / "panel-manual").exists())
        self.run.assert_has_calls(
            [call("ufw", "--force", "delete", "allow", "8443/tcp", "comment", "FusionPanel HTTPS")]
        )
