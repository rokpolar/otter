"""A single replaceable credential record. Never persist an unprotected fallback."""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

from . import contract as c


def native(action, data=None):
    startup = None
    if sys.platform == "win32":
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= getattr(subprocess, "STARTF_FORCEOFFFEEDBACK", 0x80)
    result = subprocess.run(
        [os.environ["OTTER_WIFI_HELPER"], "--wifi-vault", action],
        startupinfo=startup,
        input=json.dumps(data).encode(),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=15,
        check=True,
    )
    return json.loads(result.stdout)


class MemoryVault:
    persistent = False

    def __init__(self):
        self.data = {}

    def load(self):
        return self.data

    def save(self, data):
        self.data = data


class WindowsVault:
    persistent = True

    def snapshot(self):
        # The native load command also creates, repairs and rotates identities.
        import ctypes as ct

        class Blob(ct.Structure):
            _fields_ = [("size", ct.c_uint32), ("data", ct.c_void_p)]

        directory = os.environ.get("OTTER_CONFIG_DIR") or Path(os.environ["LOCALAPPDATA"]) / "Otter"
        raw = (Path(directory) / "wifi.dpapi").read_bytes()
        buffer = ct.create_string_buffer(raw)
        encrypted = Blob(len(raw), ct.addressof(buffer))
        plain = Blob()
        # CRYPTPROTECT_UI_FORBIDDEN
        if not ct.windll.crypt32.CryptUnprotectData(
            ct.byref(encrypted), None, None, None, None, 1, ct.byref(plain)
        ):
            raise ct.WinError()
        try:
            return json.loads(ct.string_at(plain.data, plain.size))
        finally:
            ct.windll.kernel32.LocalFree(ct.c_void_p(plain.data))

    def load(self):
        return native("load")

    def save(self, data):
        native("save", data)


class SecretVault:
    persistent = True

    def __init__(self):
        import gi

        gi.require_version("Secret", "1")
        from gi.repository import Secret

        self.api = Secret
        self.schema = Secret.Schema.new(
            "com.rokpolar.Otter.Wifi",
            Secret.SchemaFlags.NONE,
            {"account": Secret.SchemaAttributeType.STRING},
        )
        self.attrs = {"account": "host-v1"}

    def _collection(self):
        secret = self.api
        service = secret.Service.get_sync(secret.ServiceFlags.OPEN_SESSION, None)
        collection = secret.Collection.for_alias_sync(
            service, secret.COLLECTION_DEFAULT, secret.CollectionFlags.NONE, None
        )
        if not collection:
            raise OSError("Secret Service unavailable")
        return service, collection

    def snapshot(self):
        # password_lookup_sync may prompt even if the collection just appeared unlocked.
        _, collection = self._collection()
        if collection.get_locked():
            return {}
        items = collection.search_sync(
            self.schema, self.attrs, self.api.SearchFlags.LOAD_SECRETS, None
        )
        for item in items:
            value = item.get_secret()
            if value:
                return json.loads(value.get_text())
        return {}

    def load(self):
        service, collection = self._collection()
        if collection.get_locked():
            # Dismissing the prompt is not an error: it just unlocks nothing.
            count, _unlocked = service.unlock_sync([collection], None)
            if not count:
                raise OSError("Keyring locked")

        value = self.api.password_lookup_sync(self.schema, self.attrs, None)
        return json.loads(value) if value else {}

    def save(self, data):
        if not self.api.password_store_sync(
            self.schema,
            self.attrs,
            self.api.COLLECTION_DEFAULT,
            "Otter Wi-Fi",
            json.dumps(data),
            None,
        ):
            raise OSError("Secret Service")


class PeerStore:
    def __init__(self, vault, *, read_only=False):
        self.vault = vault
        self.lock = threading.RLock()
        self.data = vault.snapshot() if read_only else vault.load()
        self.quarantine = {k for k, v in self.data.get("peers", {}).items() if v.get("pending")}

    def _replace(self, **fields):
        updated = {**self.data, **fields}
        self.vault.save(updated)
        self.data = updated

    def identity(self, create):
        with self.lock:
            old = self.data.get("identity")
            identity = create(old)
            if identity != old:
                self._replace(identity=identity)
            return identity

    def peers(self):
        # Writers publish a new immutable snapshot only after the vault save succeeds.
        return [
            {"id": k, "label": v["label"]}
            for k, v in self.data.get("peers", {}).items()
            if not v.get("pending")
        ]

    def secret(self, peer):
        item = self.data.get("peers", {}).get(peer)
        return c.b64decode(item["secret"], 32) if item and not item.get("pending") else None

    def put(self, peer, secret, label, *, pending=False):
        c.b64decode(peer, 16)
        c.check_label(label)
        if len(secret) != 32:
            raise ValueError()
        with self.lock:
            self.cleanup()
            peers = dict(self.data.get("peers", {}))
            if peer in peers or len(peers) >= 64:
                raise ValueError()
            peers[peer] = {"label": label, "secret": c.b64encode(secret)}
            if pending:
                peers[peer]["pending"] = True
            self._replace(peers=peers)

    def confirm(self, peer):
        with self.lock:
            peers = dict(self.data["peers"])
            item = peers[peer].copy()
            del item["pending"]
            peers[peer] = item
            self._replace(peers=peers)

    def discard_pending(self, peer):
        with self.lock:
            self.quarantine.add(peer)
            self.cleanup()

    def cleanup(self):
        with self.lock:
            for peer in tuple(self.quarantine):
                try:
                    self.revoke(peer)
                except Exception:
                    # Remain quarantined across retries and process restarts.
                    continue

    def revoke(self, peer):
        with self.lock:
            peers = dict(self.data.get("peers", {}))
            if peers.pop(peer, None) is not None:
                self._replace(peers=peers)
            self.quarantine.discard(peer)


def platform_store(*, read_only=False):
    if read_only:
        try:
            vault = WindowsVault() if sys.platform == "win32" else SecretVault()
            return PeerStore(vault, read_only=True)
        except Exception:
            return None
    if sys.platform == "win32":
        return PeerStore(WindowsVault())
    try:
        store = PeerStore(SecretVault())
        if not store.data:
            # The keyring is unlocked and has no entry: find out now whether it takes one.
            store.vault.save({"peers": {}})
        return store
    except Exception:
        # A missing/locked desktop keyring must never turn into a plaintext file.
        return PeerStore(MemoryVault())
