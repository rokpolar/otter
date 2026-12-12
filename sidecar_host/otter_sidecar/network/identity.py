"""P-256 host identity. Only encrypted PKCS#8 passes through the filesystem."""

import datetime as dt
import os
import secrets
import ssl
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from .contract import spki_pin


def openssl(*args, data=b""):
    return subprocess.run(
        ["openssl", *args],
        input=data,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=True,
        timeout=10,
    ).stdout


def issue(old):
    if old and old["expires"] - time.time() >= 365 * 86400:
        return old
    password = old["password"] if old else secrets.token_hex(32)

    def run(*args):
        return openssl(*args, data=(password + "\n").encode()).decode()

    key = (
        old["key"]
        if old
        else run(
            "genpkey",
            "-algorithm",
            "EC",
            "-pkeyopt",
            "ec_paramgen_curve:P-256",
            "-aes-256-cbc",
            "-pass",
            "stdin",
        )
    )
    now = dt.datetime.now(dt.timezone.utc)
    expires = now.replace(
        year=now.year + 10, day=28 if (now.month, now.day) == (2, 29) else now.day
    )
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "key").write_text(key)
        (root / "index").touch()
        (root / "serial").write_text("01" + secrets.token_hex(15) + "\n")
        (root / "ca.cnf").write_text(f"""[ca]
default_ca=host
[host]
database={root.as_posix()}/index
new_certs_dir={root.as_posix()}
serial={root.as_posix()}/serial
private_key={root.as_posix()}/key
default_md=sha256
policy=subject
x509_extensions=extensions
[subject]
commonName=supplied
[extensions]
basicConstraints=critical,CA:false
""")
        run(
            "req",
            "-new",
            "-key",
            str(root / "key"),
            "-passin",
            "stdin",
            "-subj",
            "/CN=Otter Host",
            "-out",
            str(root / "csr"),
        )
        cert = run(
            "ca",
            "-selfsign",
            "-batch",
            "-notext",
            "-config",
            str(root / "ca.cnf"),
            "-passin",
            "stdin",
            "-in",
            str(root / "csr"),
            "-startdate",
            (now - dt.timedelta(days=1)).strftime("%y%m%d%H%M%SZ"),
            "-enddate",
            expires.strftime("%y%m%d%H%M%SZ"),
        )
    return dict(key=key, password=password, cert=cert, expires=int(expires.timestamp()))


class HostIdentity:
    def __init__(self, store):
        # WindowsVault.load has already generated or renewed the native identity.
        item = store.identity(
            (lambda existing: existing)
            if sys.platform == "win32" and store.vault.persistent
            else issue
        )
        self.pin = spki_pin(ssl.PEM_cert_to_DER_cert(item["cert"]))
        ctx = self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ctx.maximum_version = ssl.TLSVersion.TLSv1_3
        ctx.num_tickets = 0
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "host.pem"
            path.write_text(item["cert"] + "\n" + item["key"], encoding="ascii")
            ctx.load_cert_chain(os.fspath(path), password=item["password"])
