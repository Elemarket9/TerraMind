import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from terramind.private_node import require_local_command


class PrivateNodeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name) / "private"

    def invoke(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "terramind.private_node", "--vault", str(self.root), *args],
            capture_output=True,
            text=True,
        )

    def test_local_capabilities(self):
        result = self.invoke("world-capabilities")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.root.is_dir())
        if os.name == "posix":
            self.assertEqual(self.root.stat().st_mode & 0o777, 0o700)

    def test_exact_math_campaign_and_independent_replay(self):
        from terramind.math_world import MODEL

        generated = self.invoke("world-generate", MODEL, "--seed", "42")
        self.assertEqual(generated.returncode, 0, generated.stderr)
        challenged = self.invoke("world-challenge", generated.stdout.strip())
        self.assertEqual(challenged.returncode, 0, challenged.stderr)
        address = challenged.stdout.strip()
        replayed = self.invoke("world-replay", address)
        self.assertEqual(replayed.returncode, 0, replayed.stderr)
        self.assertIn(address, replayed.stdout)
        manifest = self.invoke("manifest", address)
        self.assertEqual(manifest.returncode, 0, manifest.stderr)
        self.assertEqual(
            json.loads(manifest.stdout)["counts"],
            {
                "FORMALLY_ESTABLISHED": 6,
                "CONTRADICTED_IN_SCOPE": 6,
                "INCONCLUSIVE": 1,
            },
        )
        if os.name == "posix":
            for path in self.root.rglob("*"):
                self.assertEqual(path.stat().st_mode & 0o077, 0, str(path))

    def test_network_commands_and_export_denied_before_vault_creation(self):
        for args in (
            ("fetch-ghcn", "USW00023183"),
            ("queue-run",),
            ("peer-serve", "bundle.zip"),
            ("peer-export", "bundle.zip", "0" * 64, "--key", "key"),
        ):
            with self.subTest(command=args[0]):
                result = self.invoke(*args)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("not enabled for private offline research", result.stderr)
                self.assertFalse(self.root.exists())

    def test_unclassified_command_denied(self):
        with self.assertRaises(ValueError):
            require_local_command("new-unreviewed-command")

    @unittest.skipUnless(os.name == "posix", "POSIX ownership and modes")
    def test_existing_public_root_rejected(self):
        self.root.mkdir(mode=0o755)
        self.root.chmod(0o755)
        result = self.invoke("world-capabilities")
        self.assertEqual(result.returncode, 1)
        self.assertIn("mode 0700", result.stderr)
        self.assertEqual(self.root.stat().st_mode & 0o777, 0o755)

    @unittest.skipUnless(os.name == "posix", "POSIX symlinks")
    def test_symlink_root_rejected(self):
        target = self.root.parent / "target"
        target.mkdir(mode=0o700)
        self.root.symlink_to(target, target_is_directory=True)
        result = self.invoke("world-capabilities")
        self.assertEqual(result.returncode, 1)
        self.assertIn("symbolic link", result.stderr)

    def test_audit_hook_blocks_network_and_child_processes(self):
        code = """
import socket, subprocess, sys
from terramind.private_node import deny_external
sys.addaudithook(deny_external)
for action in (lambda: socket.socket(),
               lambda: socket.getaddrinfo('localhost', 80),
               lambda: subprocess.run([sys.executable, '-V'])):
    try:
        action()
    except PermissionError:
        continue
    raise AssertionError('External operation allowed')
"""
        result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
