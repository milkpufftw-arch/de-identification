import base64
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from vault import Vault, VaultError


class VaultTests(unittest.TestCase):
    password = "synthetic-test-only"
    person = "虛構測試人物甲"

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "aliases.vault"

    def test_create_use_and_reopen(self):
        vault = Vault.create(self.path, self.password)
        self.assertTrue(self.path.is_file())
        self.assertEqual(vault.code(self.person), "P001")
        self.assertEqual(vault.code(self.person), "P001")
        contents = self.path.read_bytes()
        self.assertNotIn(self.person.encode(), contents)
        self.assertNotIn(self.password.encode(), contents)
        self.assertNotIn(b"P001", contents)
        self.assertEqual(Vault.open_existing(self.path, self.password).code(self.person), "P001")

    def test_wrong_password_and_duplicate_create_leave_bytes_unchanged(self):
        vault = Vault.create(self.path, self.password)
        vault.code(self.person)
        original = self.path.read_bytes()
        with self.assertRaises(VaultError):
            Vault.open_existing(self.path, "wrong-password-for-test")
        with self.assertRaises(VaultError):
            Vault.create(self.path, self.password)
        self.assertEqual(self.path.read_bytes(), original)

    def test_stale_reader_cannot_replace_active_vault(self):
        first = Vault.create(self.path, self.password)
        second = Vault.open_existing(self.path, self.password)
        self.assertEqual(first.code(self.person), "P001")
        with self.assertRaisesRegex(VaultError, "重新開啟"):
            second.code("虛構測試人物乙")
        fresh = Vault.open_existing(self.path, self.password)
        self.assertEqual(fresh.code(self.person), "P001")
        self.assertEqual(fresh.code("虛構測試人物乙"), "P002")

    def test_failed_replace_does_not_consume_alias_or_leave_temporary_file(self):
        vault = Vault.create(self.path, self.password)
        original = self.path.read_bytes()
        with patch("vault.os.replace", side_effect=OSError):
            with self.assertRaises(VaultError):
                vault.code(self.person)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.path.parent.glob(".vault-*.tmp")), [])
        self.assertEqual(vault.code(self.person), "P001")

    def test_malformed_payload_is_rejected(self):
        self.path.write_text('{"salt":"invalid","nonce":"invalid","data":"invalid"}')
        with self.assertRaisesRegex(VaultError, "無法解鎖"):
            Vault.open_existing(self.path, self.password)

    def test_legacy_format_is_still_readable(self):
        salt, nonce = os.urandom(16), os.urandom(12)
        key = Scrypt(salt=salt, length=32, n=2**15, r=8, p=1).derive(self.password.encode())
        values = json.dumps({self.person: "P001"}).encode()
        payload = AESGCM(key).encrypt(nonce, values, b"local-pdf-vault-v1")
        self.path.write_text(json.dumps({
            key: base64.b64encode(data).decode()
            for key, data in {"salt": salt, "nonce": nonce, "data": payload}.items()
        }))
        vault = Vault.open_existing(self.path, self.password)
        self.assertEqual(vault.code(self.person), "P001")
        self.assertEqual(vault.code("虛構測試人物乙"), "P002")
