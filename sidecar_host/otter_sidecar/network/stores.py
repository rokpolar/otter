"""A single replaceable credential record. Never persist an unprotected fallback."""

import json
import os
import subprocess
import sys
import threading

from . import contract as c


def native(action, data=None):
    result = subprocess.run(
        [os.environ["OTTER_WIFI_HELPER"], "--wifi-vault", action],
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

    def _unlock(self):
        """A lookup in a locked keyring reads as "no entry", so settle the lock first."""
        secret = self.api
        service = secret.Service.get_sync(secret.ServiceFlags.OPEN_SESSION, None)
        collection = secret.Collection.for_alias_sync(
            service, secret.COLLECTION_DEFAULT, secret.CollectionFlags.NONE, None
        )
        if not collection:
            raise OSError("Secret Service unavailable")
        if collection.get_locked():
            # Dismissing the prompt is not an error: it just unlocks nothing.
            count, _unlocked = service.unlock_sync([collection], None)
            if not count:
                raise OSError("Keyring locked")

    def load(self):
        self._unlock()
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
    def __init__(self, vault):
        self.vault = vault
        self.lock = threading.RLock()
        self.data = vault.load()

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
        with self.lock:
            return [{"id": k, "label": v["label"]} for k, v in self.data.get("peers", {}).items()]

    def secret(self, peer):
        with self.lock:
            item = self.data.get("peers", {}).get(peer)
            return c.b64decode(item["secret"], 32) if item else None

    def put(self, peer, secret, label):
        c.b64decode(peer, 16)
        c.check_label(label)
        if len(secret) != 32:
            raise ValueError()
        with self.lock:
            peers = dict(self.data.get("peers", {}))
            if peer in peers or len(peers) >= 64:
                raise ValueError()
            peers[peer] = {"label": label, "secret": c.b64encode(secret)}
            self._replace(peers=peers)

    def revoke(self, peer):
        with self.lock:
            peers = dict(self.data.get("peers", {}))
            if peers.pop(peer, None) is not None:
                self._replace(peers=peers)


def platform_store():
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
