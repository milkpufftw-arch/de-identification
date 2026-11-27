"""Local encrypted aliases, retaining compatibility with the v0.2.3 vault format."""
from __future__ import annotations

import base64
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from storage import local_path

_MAX_SIZE = 5_000_000
_ASSOCIATED_DATA = b"local-pdf-vault-v1"
_ALIAS_PATTERN = re.compile(r"P[0-9]{3,9}\Z")


class VaultError(ValueError):
    """Safe message for a vault operation, with no file paths or original text."""


class Vault:
    def __init__(self, path, password: str, *, create: bool | None = None):
        self.path = local_path(path)
        if self.path.suffix.lower() != ".vault":
            raise VaultError("請選擇 .vault 格式的加密代碼庫。")
        if len(password) < 12:
            raise VaultError("代碼庫密碼至少 12 個字元。遺失後無法復原。")

        with self._locked():
            if create is None:
                create = not self.path.exists()
            if create:
                if self.path.exists():
                    raise VaultError("新代碼庫不能覆寫既有檔案。")
                self._values: dict[str, str] = {}
                self._salt = os.urandom(16)
                self._key = self._derive_key(password)
                self._fingerprint = self._write(self._values, create=True)
            else:
                body = self._read()
                self._values = self._open_payload(body, password)
                self._fingerprint = hashlib.sha256(body).digest()

    @classmethod
    def create(cls, path, password: str) -> Vault:
        return cls(path, password, create=True)

    @classmethod
    def open_existing(cls, path, password: str) -> Vault:
        return cls(path, password, create=False)

    def code(self, name: str) -> str:
        if not name.strip() or len(name) > 500:
            raise VaultError("請選擇明確的人物姓名文字，最多 500 字。")

        with self._locked():
            if hashlib.sha256(self._read()).digest() != self._fingerprint:
                raise VaultError("代碼庫已變更，請重新開啟再取用代碼。")
            if name in self._values:
                return self._values[name]
            next_number = max((int(code[1:]) for code in self._values.values()), default=0) + 1
            alias = f"P{next_number:03d}"
            if not _ALIAS_PATTERN.fullmatch(alias):
                raise VaultError("代碼庫已達容量上限。")
            updated = {**self._values, name: alias}
            self._fingerprint = self._write(updated)
            self._values = updated
            return alias

    def _derive_key(self, password: str) -> bytes:
        return Scrypt(salt=self._salt, length=32, n=2**15, r=8, p=1).derive(
            password.encode("utf-8")
        )

    def _read(self) -> bytes:
        if not self.path.is_file():
            raise VaultError("找不到代碼庫檔案。")
        with self.path.open("rb") as file:
            data = file.read(_MAX_SIZE + 1)
        if len(data) > _MAX_SIZE:
            raise VaultError("代碼庫超過容量上限。")
        return data

    def _open_payload(self, body: bytes, password: str) -> dict[str, str]:
        try:
            encoded = json.loads(body)
            if not isinstance(encoded, dict) or set(encoded) != {"salt", "nonce", "data"}:
                raise ValueError
            self._salt = base64.b64decode(encoded["salt"], validate=True)
            nonce = base64.b64decode(encoded["nonce"], validate=True)
            ciphertext = base64.b64decode(encoded["data"], validate=True)
            if len(self._salt) != 16 or len(nonce) != 12:
                raise ValueError
            self._key = self._derive_key(password)
            values = json.loads(AESGCM(self._key).decrypt(nonce, ciphertext, _ASSOCIATED_DATA))
            if not isinstance(values, dict) or any(
                not name or not isinstance(code, str) or not _ALIAS_PATTERN.fullmatch(code)
                for name, code in values.items()
            ) or len(set(values.values())) != len(values):
                raise ValueError
        except (InvalidTag, ValueError, TypeError, RecursionError):
            raise VaultError("無法解鎖代碼庫。請確認密碼及檔案格式。") from None
        return values

    @contextmanager
    def _locked(self):
        lock_path = local_path(self.path.with_suffix(".vault.lock"))
        flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
        try:
            with os.fdopen(os.open(lock_path, flags, 0o600), "r+b") as lock:
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                yield
        except OSError:
            raise VaultError("無法存取代碼庫。請檢查權限或稍後重試。") from None

    def _write(self, values: dict[str, str], *, create: bool = False) -> bytes:
        nonce = os.urandom(12)
        raw = json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ciphertext = AESGCM(self._key).encrypt(nonce, raw, _ASSOCIATED_DATA)
        body = json.dumps({
            "salt": base64.b64encode(self._salt).decode("ascii"),
            "nonce": base64.b64encode(nonce).decode("ascii"),
            "data": base64.b64encode(ciphertext).decode("ascii"),
        }).encode("ascii")
        if len(body) > _MAX_SIZE:
            raise VaultError("代碼庫已達容量上限。")
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=self.path.parent, prefix=".vault-", suffix=".tmp", delete=False
            ) as file:
                temporary = Path(file.name)
                file.write(body)
                file.flush()
                os.fsync(file.fileno())
            if not create:
                os.replace(temporary, self.path)
            elif os.name == "nt":
                os.rename(temporary, self.path)
            else:
                os.link(temporary, self.path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return hashlib.sha256(body).digest()
