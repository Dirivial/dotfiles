"""Exercise credential isolation using temporary keys and real SSH agents.

SSH requests and systemctl are recorded rather than executed. Remote removal
scripts run locally against fixture files. No test connects to a device or
changes the logged-in user's agent or key files.
Run with: python3 -m unittest discover -s tests -p test_codex_ssh.py
"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "codex-ssh"


class CodexSshTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="codex-ssh-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.key = self.make_key("dedicated")
        self.personal_key = self.make_key("personal")
        self.extra_key = self.make_key("extra")
        self.agents = {}
        self.personal_socket = self.root / "personal.sock"
        self.dedicated_socket = self.root / "run" / "codex-ssh-agent" / "agent.sock"
        self.start_agent(self.personal_socket)
        self.start_agent(self.dedicated_socket)
        self.add_key(self.personal_socket, self.personal_key)
        self.log = self.root / "commands.jsonl"
        fake_bin = self.root / "bin"
        fake_bin.mkdir()
        recorder = (
            f"#!{sys.executable}\n"
            + """
import json, os, pathlib, subprocess, sys
entry = {"command": pathlib.Path(sys.argv[0]).name,
         "args": sys.argv[1:], "agent": os.environ.get("SSH_AUTH_SOCK")}
if entry["command"] == "ssh-copy-id":
    entry["key"] = pathlib.Path(sys.argv[sys.argv.index("-i") + 1]).read_text()
if entry["command"] == "ssh":
    entry["stdin"] = sys.stdin.read()
with open(os.environ["CODEX_SSH_TEST_LOG"], "a") as log:
    log.write(json.dumps(entry) + "\\n")
if entry["command"] == "ssh" and os.environ.get("CODEX_SSH_TEST_REMOTE"):
    script = entry["stdin"]
    # Substitute only the remote filesystem paths; exercise the actual shell
    # logic and OpenSSH fingerprint parsing without changing this user's HOME.
    for original, fixture in (
        ('authorized_keys="$HOME/.ssh/authorized_keys"',
         'authorized_keys="$CODEX_SSH_TEST_AUTHORIZED_KEYS"'),
        ('managed_keys="/etc/ssh/authorized_keys.d/$(id -un)"',
         'managed_keys="$CODEX_SSH_TEST_MANAGED_KEYS"'),
    ):
        assert script.count(original) == 1
        script = script.replace(original, fixture)
    result = subprocess.run(["sh", "-s", "--", sys.argv[-1]], input=script, text=True)
    sys.exit(result.returncode)
"""
        )
        for command in ("ssh", "ssh-copy-id", "systemctl"):
            executable = fake_bin / command
            executable.write_text(recorder)
            executable.chmod(0o755)
        self.env = {
            **os.environ,
            "PATH": f"{fake_bin}:{os.environ['PATH']}",
            "CODEX_SSH_KEY": str(self.key),
            "CODEX_SSH_TEST_LOG": str(self.log),
            "XDG_RUNTIME_DIR": str(self.root / "run"),
            "SSH_AUTH_SOCK": str(self.personal_socket),
            "SSH_ASKPASS_REQUIRE": "never",
        }

    def make_key(self, name, passphrase=""):
        key = self.root / name
        subprocess.run(
            ["ssh-keygen", "-q", "-t", "ed25519", "-N", passphrase, "-f", str(key)],
            check=True,
            capture_output=True,
        )
        return key

    def start_agent(self, socket):
        socket.parent.mkdir(parents=True, exist_ok=True)
        agent = subprocess.Popen(
            ["ssh-agent", "-D", "-a", str(socket)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.agents[socket] = agent

        def stop():
            if agent.poll() is None:
                agent.terminate()
            agent.wait(timeout=5)

        self.addCleanup(stop)
        for _ in range(100):
            if socket.exists():
                return
            if agent.poll() is not None:
                self.fail("Temporary SSH agent failed to start")
            time.sleep(0.01)
        self.fail("Temporary SSH agent did not create its socket")

    def agent(self, socket, *args):
        return subprocess.run(
            ["ssh-add", *map(str, args)],
            env={**os.environ, "SSH_AUTH_SOCK": str(socket)},
            capture_output=True,
            text=True,
        )

    def add_key(self, socket, key):
        result = self.agent(socket, key)
        self.assertEqual(result.returncode, 0, result.stderr)

    def run_helper(self, *args, check=True):
        result = subprocess.run(
            ["bash", str(SCRIPT), *args],
            env=self.env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if check:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def recorded(self, command):
        if not self.log.exists():
            return []
        return [
            entry
            for line in self.log.read_text().splitlines()
            if (entry := json.loads(line))["command"] == command
        ]

    def assert_personal_agent_unchanged(self):
        result = self.agent(self.personal_socket, "-L")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.strip(),
            self.personal_key.with_suffix(".pub").read_text().strip(),
        )

    def test_unlock_replaces_other_dedicated_keys_and_preserves_personal_agent(self):
        self.add_key(self.dedicated_socket, self.extra_key)
        self.run_helper("unlock")
        result = self.agent(self.dedicated_socket, "-L")
        self.assertEqual(
            result.stdout.strip(), self.key.with_suffix(".pub").read_text().strip()
        )
        self.assert_personal_agent_unchanged()

    def test_unlock_waits_for_the_new_agent_socket(self):
        old_agent = self.agents[self.dedicated_socket]
        old_agent.terminate()
        old_agent.wait(timeout=5)

        def delayed_start():
            time.sleep(0.15)
            self.start_agent(self.dedicated_socket)

        thread = threading.Thread(target=delayed_start)
        thread.start()
        try:
            self.run_helper("unlock")
        finally:
            thread.join(timeout=5)
        self.assertEqual(self.agent(self.dedicated_socket, "-L").returncode, 0)
        self.assert_personal_agent_unchanged()

    def test_connect_forwards_dedicated_socket_but_authenticates_with_normal_agent(
        self,
    ):
        self.run_helper("unlock")
        self.run_helper("connect", "printf", "hello")
        (connection,) = self.recorded("ssh")
        self.assertEqual(connection["agent"], str(self.personal_socket))
        self.assertIn(f"ForwardAgent={self.dedicated_socket}", connection["args"])
        self.assertIn("ControlPath=none", connection["args"])
        self.assertEqual(connection["args"][-3:], ["codex.microvm", "printf", "hello"])
        self.assert_personal_agent_unchanged()

    def test_connect_rejects_empty_agent_instead_of_falling_back_to_personal_agent(
        self,
    ):
        result = self.run_helper("connect", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.recorded("ssh"), [])
        self.assert_personal_agent_unchanged()

    def test_ssh_accepts_a_stable_link_to_the_dedicated_socket(self):
        socket_link = self.root / "codex-agent.sock"
        socket_link.symlink_to(self.dedicated_socket)
        config = self.root / "ssh_config"
        config.write_text(
            f"Host codex.microvm\n  ForwardAgent {socket_link}\n  ControlPath none\n"
        )
        result = subprocess.run(
            [shutil.which("ssh"), "-F", str(config), "-G", "codex.microvm"],
            env=self.env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("Cannot forward", result.stderr)
        self.assertIn(f"forwardagent {socket_link}", result.stdout)
        self.assert_personal_agent_unchanged()

    def test_connect_rejects_extra_or_unexpected_keys(self):
        self.add_key(self.dedicated_socket, self.extra_key)
        self.assertNotEqual(self.run_helper("connect", check=False).returncode, 0)
        self.add_key(self.dedicated_socket, self.key)
        self.assertNotEqual(self.run_helper("connect", check=False).returncode, 0)
        self.assertEqual(self.recorded("ssh"), [])
        self.assert_personal_agent_unchanged()

    def test_upload_copies_only_dedicated_public_key_with_forwarding_disabled(self):
        self.run_helper("add", "device.tailnet.ts.net")
        (upload,) = self.recorded("ssh-copy-id")
        self.assertEqual(upload["agent"], str(self.personal_socket))
        self.assertEqual(
            upload["args"],
            [
                "-i",
                str(self.key) + ".pub",
                "-o",
                "ForwardAgent=no",
                "-o",
                "AddKeysToAgent=no",
                "--",
                "admin@device.tailnet.ts.net",
            ],
        )
        self.assertEqual(upload["key"], self.key.with_suffix(".pub").read_text())
        self.assert_personal_agent_unchanged()

    def test_upload_rejects_options_and_multiple_public_keys(self):
        for target in ("-oProxyCommand=bad", "-admin@device", "device\nother"):
            self.assertNotEqual(
                self.run_helper("add", target, check=False).returncode, 0
            )
        with self.key.with_suffix(".pub").open("a") as public:
            public.write(self.personal_key.with_suffix(".pub").read_text())
        self.assertNotEqual(self.run_helper("add", "device", check=False).returncode, 0)
        self.assertEqual(self.recorded("ssh-copy-id"), [])

    def test_init_never_overwrites_an_existing_private_key(self):
        before = self.key.read_bytes()
        self.assertNotEqual(self.run_helper("init", check=False).returncode, 0)
        self.assertEqual(self.key.read_bytes(), before)

    def test_failed_unlock_leaves_dedicated_agent_empty_and_personal_agent_unchanged(
        self,
    ):
        encrypted = self.make_key("encrypted", "test-only-passphrase")
        self.env["CODEX_SSH_KEY"] = str(encrypted)
        self.add_key(self.dedicated_socket, self.extra_key)
        self.assertNotEqual(self.run_helper("unlock", check=False).returncode, 0)
        self.assertNotEqual(self.agent(self.dedicated_socket, "-L").returncode, 0)
        self.assert_personal_agent_unchanged()

    def test_nixos_configuration_contains_only_the_dedicated_public_key(self):
        result = self.run_helper("nixos")
        self.assertIn("users.users.admin.openssh.authorizedKeys.keys", result.stdout)
        self.assertIn(
            self.key.with_suffix(".pub").read_text().split()[1], result.stdout
        )
        self.assertNotIn(
            self.personal_key.with_suffix(".pub").read_text().split()[1], result.stdout
        )
        self.assertNotIn("PRIVATE KEY", result.stdout)

    def removal_fixture(self):
        authorized = self.root / "authorized_keys"
        managed = self.root / "nixos_authorized_keys"
        self.env.update(
            {
                "CODEX_SSH_TEST_REMOTE": "1",
                "CODEX_SSH_TEST_AUTHORIZED_KEYS": str(authorized),
                "CODEX_SSH_TEST_MANAGED_KEYS": str(managed),
            }
        )
        return authorized, managed

    def test_remove_preserves_other_keys_comments_and_permissions_and_is_repeatable(
        self,
    ):
        authorized, _ = self.removal_fixture()
        dedicated = self.key.with_suffix(".pub").read_text().strip()
        personal = self.personal_key.with_suffix(".pub").read_text().strip()
        preserved = f"# Key notes\n{personal} refers to {dedicated}\n\n"
        authorized.write_text(
            preserved
            + dedicated
            + ' changed comment\ncommand="echo hello world",no-pty '
            + dedicated
            + "\n"
        )
        authorized.chmod(0o640)
        self.run_helper("remove", "100.64.0.10")
        self.assertEqual(authorized.read_text(), preserved)
        self.assertEqual(authorized.stat().st_mode & 0o777, 0o640)
        self.run_helper("remove", "100.64.0.10")
        self.assertEqual(authorized.read_text(), preserved)
        for request in self.recorded("ssh"):
            self.assertIn("ForwardAgent=no", request["args"])
            self.assertIn("AddKeysToAgent=no", request["args"])
            self.assertIn("admin@100.64.0.10", request["args"])
            self.assertEqual(request["agent"], str(self.personal_socket))
        self.assert_personal_agent_unchanged()

    def test_remove_reports_nixos_managed_authorization_that_still_needs_revoking(self):
        authorized, managed = self.removal_fixture()
        dedicated = self.key.with_suffix(".pub").read_text()
        personal = self.personal_key.with_suffix(".pub").read_text()
        authorized.write_text(dedicated + personal)
        managed.write_text(dedicated)
        result = self.run_helper("remove", "admin@device", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("also authorized by NixOS", result.stderr)
        self.assertEqual(authorized.read_text(), personal)
        self.assertEqual(managed.read_text(), dedicated)

    def test_remove_refuses_to_replace_a_symlink(self):
        authorized, _ = self.removal_fixture()
        target = self.root / "managed_symlink_target"
        content = self.key.with_suffix(".pub").read_text()
        target.write_text(content)
        authorized.symlink_to(target)
        self.assertNotEqual(
            self.run_helper("remove", "device", check=False).returncode, 0
        )
        self.assertTrue(authorized.is_symlink())
        self.assertEqual(target.read_text(), content)

    def test_remove_succeeds_when_there_is_no_homedir_key_file(self):
        authorized, _ = self.removal_fixture()
        self.run_helper("remove", "device")
        self.assertFalse(authorized.exists())


if __name__ == "__main__":
    unittest.main()
