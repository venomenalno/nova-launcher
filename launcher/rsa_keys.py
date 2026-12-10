"""Small, dependency-free RSA helper for the local Yggdrasil server.

The launcher must publish an X.509 public key in its API metadata and sign
Minecraft texture properties with SHA1withRSA.  The environment may not have
``cryptography``/``pycryptodome`` installed, so this module implements just the
pieces needed by authlib-injector on top of Python's big integers.

Only a local, throw-away authentication server uses this key.  It is still kept
in a PEM file so that the same public key is published after every restart.
"""

from __future__ import annotations

import base64
import hashlib
import math
import os
import secrets
import threading
from dataclasses import dataclass
from pathlib import Path


PEM_PRIVATE_HEADER = "-----BEGIN RSA PRIVATE KEY-----"
PEM_PRIVATE_FOOTER = "-----END RSA PRIVATE KEY-----"
PEM_PUBLIC_HEADER = "-----BEGIN PUBLIC KEY-----"
PEM_PUBLIC_FOOTER = "-----END PUBLIC KEY-----"

_SHA1_DIGEST_INFO = bytes.fromhex("3021300906052b0e03021a05000414")


# ---------------------------------------------------------------------------
# DER helpers
# ---------------------------------------------------------------------------

def _der_length(length: int) -> bytes:
    if length < 0x80:
        return bytes([length])
    raw = length.to_bytes((length.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(raw)]) + raw


def _der_tlv(tag: int, value: bytes) -> bytes:
    return bytes([tag]) + _der_length(len(value)) + value


def _der_int(value: int) -> bytes:
    if value < 0:
        raise ValueError("negative DER integer")
    raw = value.to_bytes(max(1, (value.bit_length() + 7) // 8), "big")
    if raw[0] & 0x80:
        raw = b"\x00" + raw
    return _der_tlv(0x02, raw)


def _der_sequence(*items: bytes) -> bytes:
    return _der_tlv(0x30, b"".join(items))


def _der_read_tlv(data: bytes, offset: int = 0) -> tuple[int, bytes, int]:
    if offset >= len(data):
        raise ValueError("truncated DER")
    tag = data[offset]
    offset += 1
    if offset >= len(data):
        raise ValueError("truncated DER length")
    first = data[offset]
    offset += 1
    if first & 0x80:
        count = first & 0x7F
        if count == 0 or offset + count > len(data):
            raise ValueError("bad DER length")
        length = int.from_bytes(data[offset:offset + count], "big")
        offset += count
    else:
        length = first
    end = offset + length
    if end > len(data):
        raise ValueError("truncated DER value")
    return tag, data[offset:end], end


def _der_ints(data: bytes) -> list[int]:
    tag, body, _ = _der_read_tlv(data)
    if tag != 0x30:
        raise ValueError("expected DER sequence")
    result: list[int] = []
    offset = 0
    while offset < len(body):
        item_tag, item_body, offset = _der_read_tlv(body, offset)
        if item_tag != 0x02:
            raise ValueError("expected DER integer")
        result.append(int.from_bytes(item_body, "big", signed=False))
    return result


def _pem(header: str, footer: str, der: bytes) -> str:
    body = base64.b64encode(der).decode("ascii")
    lines = [body[i:i + 64] for i in range(0, len(body), 64)]
    return "\n".join([header, *lines, footer]) + "\n"


def _unpem(text: str) -> bytes:
    payload = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("-----"):
            continue
        payload.append(line)
    return base64.b64decode("".join(payload))


# ---------------------------------------------------------------------------
# Key generation
# ---------------------------------------------------------------------------

_SMALL_PRIMES = (
    3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47, 53, 59, 61, 67,
    71, 73, 79, 83, 89, 97, 101, 103, 107, 109, 113, 127, 131, 137, 139,
    149, 151, 157, 163, 167, 173, 179, 181, 191, 193, 197, 199, 211, 223,
    227, 229, 233, 239, 241, 251, 257, 263, 269, 271, 277, 281, 283, 293,
)


def _is_probable_prime(number: int, rounds: int = 24) -> bool:
    if number < 2:
        return False
    for prime in _SMALL_PRIMES:
        if number == prime:
            return True
        if number % prime == 0:
            return False

    d = number - 1
    shift = 0
    while d % 2 == 0:
        d //= 2
        shift += 1
    for _ in range(rounds):
        base = secrets.randbelow(number - 3) + 2
        value = pow(base, d, number)
        if value in (1, number - 1):
            continue
        for _ in range(shift - 1):
            value = pow(value, 2, number)
            if value == number - 1:
                break
        else:
            return False
    return True


def _random_prime(bits: int) -> int:
    while True:
        candidate = secrets.randbits(bits)
        candidate |= (1 << (bits - 1)) | 1
        if _is_probable_prime(candidate):
            return candidate


def _generate_keypair(bits: int = 2048) -> "RsaKey":
    exponent = 65537
    half = bits // 2
    while True:
        p = _random_prime(half)
        q = _random_prime(bits - half)
        if p == q:
            continue
        n = p * q
        if n.bit_length() != bits:
            continue
        phi = (p - 1) * (q - 1)
        if math.gcd(exponent, phi) != 1:
            continue
        d = pow(exponent, -1, phi)
        return RsaKey(n=n, e=exponent, d=d, p=p, q=q)


# ---------------------------------------------------------------------------
# Key object
# ---------------------------------------------------------------------------

@dataclass
class RsaKey:
    n: int
    e: int
    d: int
    p: int
    q: int

    @property
    def size_bytes(self) -> int:
        return (self.n.bit_length() + 7) // 8

    def public_der(self) -> bytes:
        rsa_public = _der_sequence(_der_int(self.n), _der_int(self.e))
        algorithm = _der_sequence(
            _der_tlv(0x06, bytes.fromhex("2a864886f70d010101")),  # rsaEncryption
            _der_tlv(0x05, b""),  # NULL
        )
        return _der_sequence(algorithm, _der_tlv(0x03, b"\x00" + rsa_public))

    def public_pem(self) -> str:
        return _pem(PEM_PUBLIC_HEADER, PEM_PUBLIC_FOOTER, self.public_der())

    def private_pem(self) -> str:
        der = _der_sequence(
            _der_int(0),
            _der_int(self.n),
            _der_int(self.e),
            _der_int(self.d),
            _der_int(self.p),
            _der_int(self.q),
            _der_int(self.d % (self.p - 1)),
            _der_int(self.d % (self.q - 1)),
            _der_int(pow(self.q, -1, self.p)),
        )
        return _pem(PEM_PRIVATE_HEADER, PEM_PRIVATE_FOOTER, der)

    def sign_sha1(self, data: bytes) -> bytes:
        digest_info = _SHA1_DIGEST_INFO + hashlib.sha1(data).digest()
        size = self.size_bytes
        if len(digest_info) + 11 > size:
            raise ValueError("RSA key is too small")
        padding = b"\xff" * (size - len(digest_info) - 3)
        encoded = b"\x00\x01" + padding + b"\x00" + digest_info
        signature = pow(int.from_bytes(encoded, "big"), self.d, self.n)
        return signature.to_bytes(size, "big")

    def verify_sha1(self, data: bytes, signature: bytes) -> bool:
        try:
            size = self.size_bytes
            if len(signature) != size:
                return False
            encoded = pow(int.from_bytes(signature, "big"), self.e, self.n).to_bytes(size, "big")
            digest_info = _SHA1_DIGEST_INFO + hashlib.sha1(data).digest()
            expected = b"\x00\x01" + b"\xff" * (size - len(digest_info) - 3) + b"\x00" + digest_info
            return encoded == expected
        except Exception:
            return False

    @classmethod
    def from_private_pem(cls, text: str) -> "RsaKey":
        der = _unpem(text)
        numbers = _der_ints(der)
        if len(numbers) == 9:
            _, n, e, d, p, q, _, _, _ = numbers
            return cls(n=n, e=e, d=d, p=p, q=q)
        # PKCS#8: SEQUENCE { version, algorithm, OCTET STRING { PKCS#1 } }
        tag, body, _ = _der_read_tlv(der)
        if tag == 0x30:
            offset = 0
            _, _, offset = _der_read_tlv(body, offset)
            _, _, offset = _der_read_tlv(body, offset)
            item_tag, item_body, _ = _der_read_tlv(body, offset)
            if item_tag == 0x04:
                return cls.from_private_pem(
                    _pem(PEM_PRIVATE_HEADER, PEM_PRIVATE_FOOTER, item_body)
                )
        raise ValueError("unsupported RSA private key format")


# ---------------------------------------------------------------------------
# Persistent key file
# ---------------------------------------------------------------------------

_LOCK = threading.Lock()
_CACHE: dict[Path, RsaKey] = {}


def load_or_create_key(path: Path) -> RsaKey:
    """Load ``path`` or generate a new persistent RSA key next to the launcher."""
    path = Path(path)
    with _LOCK:
        cached = _CACHE.get(path)
        if cached is not None:
            return cached
        key: RsaKey | None = None
        if path.is_file():
            try:
                key = RsaKey.from_private_pem(path.read_text(encoding="ascii"))
            except Exception:
                # A corrupt key must not prevent the launcher from starting.
                # Keep a copy for diagnostics and generate a fresh pair.
                try:
                    path.replace(path.with_suffix(".pem.invalid"))
                except OSError:
                    pass
        if key is None:
            key = _generate_keypair(2048)
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_suffix(".pem.tmp")
                tmp.write_text(key.private_pem(), encoding="ascii")
                os.replace(tmp, path)
            except OSError:
                pass
        _CACHE[path] = key
        return key
