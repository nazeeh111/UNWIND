"""Optional per-folder history protection via Apple CryptoKit and CommonCrypto."""

from __future__ import annotations

import ctypes
import os
from pathlib import Path

from . import Stop, require


class Locked(Stop):
    pass


def library_path():
    source = Path(__file__).resolve()
    if source.parents[1].name == "core" and source.parents[2].name == "Resources":
        return source.parents[3] / "Frameworks" / "UNWINDVault.dylib"
    return source.parents[1] / ".work" / "UNWINDVault.dylib"


class Vault:
    def __init__(self, secret, salt):
        require(
            type(secret) is str and 0 < len(secret) <= 2048 and type(salt) is bytes and len(salt) == 16,
            "Check the password and history format.",
        )
        path = library_path()
        require(
            path.is_file() and not path.is_symlink(),
            "Encrypted history requires the Mac build of UNWIND.",
        )
        api = ctypes.CDLL(str(path))
        pointer, integer, size = ctypes.c_void_p, ctypes.c_int32, ctypes.c_ssize_t
        api.uw_derive.argtypes = [pointer, size, pointer, pointer]
        api.uw_derive.restype = integer
        api.uw_box.argtypes = [integer, pointer, pointer, size, pointer, size, pointer, size]
        api.uw_box.restype = integer
        api.uw_index.argtypes = [pointer, pointer, size, pointer]
        api.uw_index.restype = integer
        key = ctypes.create_string_buffer(32)
        password = secret.encode("utf-8")
        require(
            api.uw_derive(password, len(password), salt, key) == 0,
            "Unable to initialize encrypted history.",
        )
        self.api = api
        self.key = key

    def close(self):
        ctypes.memset(self.key, 0, 32)

    def tag(self, identifier):
        label = identifier.encode("ascii")
        output = ctypes.create_string_buffer(32)
        require(
            self.api.uw_index(self.key, label, len(label), output) == 0,
            "Cannot address history record.",
        )
        return output.raw.hex()

    def box(self, body, context, *, open_box=False):
        tag = context.encode("ascii")
        length = len(body) + (-28 if open_box else 28)
        require(length >= 0, "Incomplete history record.")
        output = ctypes.create_string_buffer(length)
        require(
            self.api.uw_box(int(not open_box), self.key, body, len(body), tag, len(tag), output, length)
            == 0,
            "Unable to unlock this history. Check the password and saved data.",
        )
        return output.raw


def configure(db, fresh, secret):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    require(version in (1, 2), "This history needs a different version of UNWIND.")
    if fresh and secret is not None:
        require(len(secret) >= 12, "Use at least 12 characters for the history password.")
        salt = os.urandom(16)
        vault = Vault(secret, salt)
        db.execute("CREATE TABLE protection (salt BLOB NOT NULL, marker BLOB NOT NULL)")
        db.execute("INSERT INTO protection VALUES (?,?)", (salt, vault.box(b"UNWIND", "vault/1")))
        db.execute("PRAGMA user_version=2")
        return vault
    if version == 1:
        require(
            secret is None, "This is a readable history. Create a new history to enable encryption."
        )
        return None
    if secret is None:
        raise Locked("Unlock this protected history first.")
    salt, marker = db.execute("SELECT salt,marker FROM protection").fetchone()
    vault = Vault(secret, salt)
    try:
        require(vault.box(marker, "vault/1", open_box=True) == b"UNWIND", "Invalid protected history.")
        return vault
    except BaseException:
        vault.close()
        raise
