"""The server's own certificate (SEC-9, D-9, D-62): made at the first start, so a clinic needs none of its own.

The server makes a small certificate authority for this clinic alone and signs its own certificate with it.
Each computer that connects learns that authority once, by a check code of four groups that a manager
reads from the server's screen: the certificate can then be renewed, or the server's address change, without
asking anyone again. Both keys are kept in the encrypted vault and nowhere else.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import secrets
import tempfile
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from deid.vault.tokens import ALPHABET

AUTHORITY_DAYS = 3650
CERTIFICATE_DAYS = 397                   # the longest that browsers and macOS accept without question
RENEW_BEFORE_DAYS = 30


@dataclass(frozen=True)
class Identity:
    """The authority and the certificate it signed, as PEM text. The keys are secrets."""

    authority: str
    authority_key: str
    certificate: str
    key: str
    hosts: tuple[str, ...]               # names and addresses the certificate is for

    def __repr__(self) -> str:
        return f"Identity({check_code(self.authority)})"

    def text(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_text(cls, text: str) -> "Identity":
        values = json.loads(text)
        return cls(**{**values, "hosts": tuple(values["hosts"])})


def check_code(authority: str) -> str:
    """
    What a person compares or types to know the right server: 80 bits of the authority's fingerprint.

    Args:
        authority (str): The authority's certificate, PEM.

    Returns:
        str: Four groups of four, with no letter O, I or L.
    """
    der = x509.load_pem_x509_certificate(authority.encode()).public_bytes(serialization.Encoding.DER)
    number = int.from_bytes(hashlib.sha256(der).digest()[:10], "big")
    letters = "".join(ALPHABET[(number >> shift) & 31] for shift in range(75, -1, -5))
    return "-".join(letters[i:i + 4] for i in range(0, 16, 4))


def only_first(authority: str) -> str:
    """
    The one certificate `check_code` speaks for. A file can hold several, and whoever sends the clinic's public
    certificate can put one of their own behind it: that one was never checked, so it is never kept or trusted.

    Args:
        authority (str): PEM, as it came.

    Returns:
        str: PEM of the first certificate alone. Raises ValueError when there is none.
    """
    return x509.load_pem_x509_certificate(authority.encode()).public_bytes(serialization.Encoding.PEM).decode()


def _pem(key) -> str:
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption()).decode()


def _signed(subject: str, public_key, issuer: str, signing_key, days: int, now: datetime, extensions: list) -> str:
    name = lambda text: x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, text)])      # noqa: E731
    builder = (x509.CertificateBuilder().subject_name(name(subject)).issuer_name(name(issuer)).public_key(public_key)
               .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
               .not_valid_after(now + timedelta(days=days)))
    for extension, critical in extensions:
        builder = builder.add_extension(extension, critical=critical)
    return builder.sign(signing_key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM).decode()


def _usage(authority: bool) -> x509.KeyUsage:
    return x509.KeyUsage(digital_signature=not authority, key_cert_sign=authority, crl_sign=authority,
                         content_commitment=False, key_encipherment=False, data_encipherment=False, key_agreement=False,
                         encipher_only=False, decipher_only=False)


def _alternative(host: str) -> x509.GeneralName:
    try:
        return x509.IPAddress(ipaddress.ip_address(host))
    except ValueError:
        return x509.DNSName(host)


def new_identity(hosts: list[str], now: datetime | None = None) -> Identity:
    """An authority for this clinic and a first certificate for `hosts`."""
    now, key = now or datetime.now(timezone.utc), ec.generate_private_key(ec.SECP256R1())
    label = f"ClinicSafeAI clinic server {secrets.token_hex(3)}"
    # The authority may sign nothing beyond this one step: it can vouch for a server, not for another authority.
    authority = _signed(label, key.public_key(), label, key, AUTHORITY_DAYS, now, [
        (x509.BasicConstraints(ca=True, path_length=0), True), (_usage(True), True),
        (x509.SubjectKeyIdentifier.from_public_key(key.public_key()), False)])
    return renewed(Identity(authority, _pem(key), "", "", ()), hosts, now)


def renewed(identity: Identity, hosts: list[str], now: datetime | None = None) -> Identity:
    """
    A new certificate from the same authority.

    Args:
        identity (Identity): What the server has.
        hosts (list[str]): The names and addresses it answers to now.
        now (datetime | None): For tests.

    Returns:
        Identity: With a new certificate and key; the check code stays as it was.
    """
    now = now or datetime.now(timezone.utc)
    signing = serialization.load_pem_private_key(identity.authority_key.encode(), None)
    issuer = x509.load_pem_x509_certificate(identity.authority.encode())
    key = ec.generate_private_key(ec.SECP256R1())
    certificate = _signed("ClinicSafeAI", key.public_key(), issuer.subject.rfc4514_string().removeprefix("CN="), signing,
                          CERTIFICATE_DAYS, now, [
        (x509.BasicConstraints(ca=False, path_length=None), True), (_usage(False), True),
        (x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False),
        (x509.SubjectAlternativeName([_alternative(h) for h in hosts]), False),
        (x509.AuthorityKeyIdentifier.from_issuer_public_key(signing.public_key()), False)])
    return Identity(identity.authority, identity.authority_key, certificate, _pem(key), tuple(hosts))


def current(identity: Identity, hosts: list[str], now: datetime | None = None) -> bool:
    """Whether the certificate covers every address, has begun (one made while this computer's clock was ahead has not, and
    every app refuses it) and does not end soon."""
    certificate, now = x509.load_pem_x509_certificate(identity.certificate.encode()), now or datetime.now(timezone.utc)
    begun, soon = certificate.not_valid_before_utc <= now, now + timedelta(days=RENEW_BEFORE_DAYS)
    return set(hosts) <= set(identity.hosts) and begun and certificate.not_valid_after_utc > soon


@contextmanager
def files(identity: Identity) -> Iterator[dict[str, str]]:
    """
    The certificate as files for as long as the web server needs to read them: OpenSSL takes no text. The key's
    file is encrypted with a password that exists in memory only, in a folder only this account can open.

    Yields:
        dict[str, str]: The certificate options of uvicorn.
    """
    password = secrets.token_urlsafe(32)
    key = serialization.load_pem_private_key(identity.key.encode(), None)
    with tempfile.TemporaryDirectory(prefix="clinicsafeai-") as folder:
        certificate, secret = Path(folder) / "server.pem", Path(folder) / "server.key"
        certificate.write_text(identity.certificate + identity.authority, encoding="ascii")
        with open(os.open(secret, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
            stream.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.BestAvailableEncryption(password.encode())))
        yield {"ssl_certfile": str(certificate), "ssl_keyfile": str(secret), "ssl_keyfile_password": password}


def put_in(context, identity: Identity) -> None:
    """Gives a running web server a new certificate: calls that begin from now on get it."""
    with files(identity) as certificate:
        context.load_cert_chain(certificate["ssl_certfile"], certificate["ssl_keyfile"], certificate["ssl_keyfile_password"])
