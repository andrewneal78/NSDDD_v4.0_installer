"""Signatures for NSDDD releases (program updates and data updates).

Every program release carries RELEASE_MANIFEST.json (the SHA-256 of every file in it) and RELEASE_MANIFEST.json.minisig,
an Ed25519 signature made with the editor's release key. The data release carries data_version.json.minisig the same way.
launch.py and data_update.py install nothing whose signature does not verify against one of the public keys below, so a
compromised GitHub account or a tampered download cannot push code or data to users.

Signatures use the minisign format (https://jedisct1.github.io/minisign/), so anyone can check a release independently:
    minisign -Vm RELEASE_MANIFEST.json -p nsddd_release_key.pub
The secret keys never enter this repository (default location: ~/.config/nsddd/; see `python release_signing.py --help`).

Standard library only (Ed25519 per RFC 8032; BLAKE2b pre-hash as minisign does), so the launcher needs no extra package."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
from pathlib import Path

# Public keys trusted for releases: the editor's working key, then an offline backup key kept elsewhere for the case
# where the working key is lost. Each entry: minisign key id (8 bytes, hex as stored) -> raw Ed25519 public key (hex).
TRUSTED_KEYS: dict[str, str] = {
    "5cde7d548bcd85fb": "2d0b7d3d30bcd6793b5ac6ddc791cb0a4768768305f2f65bc4d0eff1ef7edd70",   # release (minisign id FB85CD8B547DDE5C)
    "a144e5b4f21c0bd5": "2d6ac92133e55d4f059728567ad041e8a4950753d6f7660751d698f577aaae3d",   # backup, kept offline (D50B1CF2B4E544A1)
}

MANIFEST_NAME = "RELEASE_MANIFEST.json"
SIG_SUFFIX = ".minisig"
KEY_DIR = Path(os.environ.get("NSDDD_SIGNING_KEY_DIR") or Path.home() / ".config" / "nsddd")

# ---------------------------------------------------------------- Ed25519 (RFC 8032, section 5.1 and 6)
_P = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, _P - 2, _P) % _P
_SQRT_M1 = pow(2, (_P - 1) // 4, _P)


def _inv(x: int) -> int:
    return pow(x, _P - 2, _P)


def _recover_x(y: int, sign: int) -> int | None:
    if y >= _P:
        return None
    x2 = (y * y - 1) * _inv(_D * y * y + 1) % _P
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P:
        x = x * _SQRT_M1 % _P
    if (x * x - x2) % _P:
        return None
    if (x & 1) != sign:
        x = _P - x
    return x


_GY = 4 * _inv(5) % _P
_GX = _recover_x(_GY, 0)
_G = (_GX, _GY, 1, _GX * _GY % _P)
_IDENTITY = (0, 1, 1, 0)


def _add(p1, p2):
    a = (p1[1] - p1[0]) * (p2[1] - p2[0]) % _P
    b = (p1[1] + p1[0]) * (p2[1] + p2[0]) % _P
    c = 2 * p1[3] * p2[3] * _D % _P
    d = 2 * p1[2] * p2[2] % _P
    e, f, g, h = b - a, d - c, d + c, b + a
    return (e * f % _P, g * h % _P, f * g % _P, e * h % _P)


def _mul(s: int, pt):
    q = _IDENTITY
    while s > 0:
        if s & 1:
            q = _add(q, pt)
        pt = _add(pt, pt)
        s >>= 1
    return q


def _equal(p1, p2) -> bool:
    return (p1[0] * p2[2] - p2[0] * p1[2]) % _P == 0 and (p1[1] * p2[2] - p2[1] * p1[2]) % _P == 0


def _compress(pt) -> bytes:
    zi = _inv(pt[2])
    x, y = pt[0] * zi % _P, pt[1] * zi % _P
    return int.to_bytes(y | ((x & 1) << 255), 32, "little")


def _decompress(s: bytes):
    if len(s) != 32:
        return None
    y = int.from_bytes(s, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    x = _recover_x(y, sign)
    return None if x is None else (x, y, 1, x * y % _P)


def _h_mod_l(data: bytes) -> int:
    return int.from_bytes(hashlib.sha512(data).digest(), "little") % _L


def _expand(seed: bytes) -> tuple[int, bytes]:
    h = hashlib.sha512(seed).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return a, h[32:]


def ed25519_public_key(seed: bytes) -> bytes:
    return _compress(_mul(_expand(seed)[0], _G))


def ed25519_sign(seed: bytes, msg: bytes) -> bytes:
    a, prefix = _expand(seed)
    pub = _compress(_mul(a, _G))
    r = _h_mod_l(prefix + msg)
    big_r = _compress(_mul(r, _G))
    s = (r + _h_mod_l(big_r + pub + msg) * a) % _L
    return big_r + int.to_bytes(s, 32, "little")


def ed25519_verify(pub: bytes, msg: bytes, sig: bytes) -> bool:
    if len(pub) != 32 or len(sig) != 64:
        return False
    a_pt = _decompress(pub)
    r_pt = _decompress(sig[:32])
    if a_pt is None or r_pt is None:
        return False
    s = int.from_bytes(sig[32:], "little")
    if s >= _L:
        return False
    h = _h_mod_l(sig[:32] + pub + msg)
    return _equal(_mul(s, _G), _add(r_pt, _mul(h, a_pt)))


# ---------------------------------------------------------------- minisign format
def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def public_key_file_text(key_id: bytes, pub: bytes) -> str:
    """A minisign public key file (key id shown as minisign shows it: the 8 bytes reversed, in capitals)."""
    return f"untrusted comment: minisign public key {key_id[::-1].hex().upper()}\n{_b64(b'Ed' + key_id + pub)}\n"


def parse_public_key(text: str) -> tuple[bytes, bytes]:
    """(key id, public key) from minisign public key text (the file, or its base64 line alone)."""
    lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip() and not ln.startswith("untrusted comment:")]
    raw = base64.b64decode(lines[0])
    if len(raw) != 42 or raw[:2] != b"Ed":
        raise ValueError("not a minisign Ed25519 public key")
    return raw[2:10], raw[10:]


def sign_minisign(seed: bytes, key_id: bytes, msg: bytes, trusted_comment: str) -> str:
    """A minisign signature file for `msg` (pre-hashed with BLAKE2b-512, algorithm 'ED')."""
    if "\n" in trusted_comment or "\r" in trusted_comment:
        raise ValueError("the trusted comment must be one line")
    sig = ed25519_sign(seed, hashlib.blake2b(msg, digest_size=64).digest())
    global_sig = ed25519_sign(seed, sig + trusted_comment.encode("utf-8"))
    return (f"untrusted comment: signature from NSDDD release key\n{_b64(b'ED' + key_id + sig)}\n"
            f"trusted comment: {trusted_comment}\n{_b64(global_sig)}\n")


def verify_minisign(msg: bytes, sig_text: str, keys: dict[str, str] | None = None) -> str | None:
    """Check a minisign signature against the trusted keys. Returns the trusted comment when it verifies, else None.
    Never raises on bad input."""
    keys = TRUSTED_KEYS if keys is None else keys
    try:
        lines = sig_text.replace("\r\n", "\n").split("\n")
        raw = base64.b64decode(lines[1].strip(), validate=True)
        if not lines[2].startswith("trusted comment: "):
            return None
        comment = lines[2][len("trusted comment: "):]
        global_sig = base64.b64decode(lines[3].strip(), validate=True)
        if len(raw) != 74:
            return None
        alg, key_id, sig = raw[:2], raw[2:10], raw[10:]
        pub_hex = keys.get(key_id.hex())
        if not pub_hex:
            return None
        pub = bytes.fromhex(pub_hex)
        if alg == b"ED":
            signed = hashlib.blake2b(msg, digest_size=64).digest()
        elif alg == b"Ed":
            signed = msg
        else:
            return None
        if not ed25519_verify(pub, signed, sig):
            return None
        if not ed25519_verify(pub, sig + comment.encode("utf-8"), global_sig):
            return None
        return comment
    except Exception:
        return None


# ---------------------------------------------------------------- secret keys (editor's machine only)
_SCRYPT = dict(n=2 ** 15, r=8, p=1, maxmem=64 * 1024 * 1024)


def _key_path(name: str) -> Path:
    return KEY_DIR / f"{name}.key"


def generate_key(name: str, password: str | None = None) -> tuple[bytes, bytes]:
    """Create a new key pair in KEY_DIR (refuses to overwrite). Returns (key id, public key)."""
    path = _key_path(name)
    if path.exists():
        raise FileExistsError(f"{path} already exists")
    seed, key_id = secrets.token_bytes(32), secrets.token_bytes(8)
    pub = ed25519_public_key(seed)
    KEY_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(KEY_DIR, 0o700)
    _write_secret(path, seed, key_id, pub, password)
    return key_id, pub


def _write_secret(path: Path, seed: bytes, key_id: bytes, pub: bytes, password: str | None):
    rec = {"format": "nsddd-ed25519-1", "key_id": key_id.hex(), "public_key": pub.hex()}
    if password:
        salt = secrets.token_bytes(16)
        stream = hashlib.scrypt(password.encode("utf-8"), salt=salt, dklen=32, **_SCRYPT)
        rec.update(salt=salt.hex(), seed_encrypted=bytes(a ^ b for a, b in zip(seed, stream)).hex())
    else:
        rec["seed"] = seed.hex()
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=2)
    tmp.replace(path)


def load_key(name: str, password: str | None = None) -> tuple[bytes, bytes, bytes]:
    """(seed, key id, public key) from KEY_DIR. A password-protected key reads NSDDD_SIGNING_PASSWORD or asks."""
    rec = json.loads(_key_path(name).read_text(encoding="utf-8"))
    if "seed" in rec:
        seed = bytes.fromhex(rec["seed"])
    else:
        if password is None:
            password = os.environ.get("NSDDD_SIGNING_PASSWORD")
        if password is None:
            import getpass
            password = getpass.getpass(f"Password for the NSDDD signing key '{name}': ")
        stream = hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(rec["salt"]), dklen=32, **_SCRYPT)
        seed = bytes(a ^ b for a, b in zip(bytes.fromhex(rec["seed_encrypted"]), stream))
    pub = ed25519_public_key(seed)
    if pub.hex() != rec["public_key"]:
        raise ValueError("wrong password, or the key file is damaged")
    return seed, bytes.fromhex(rec["key_id"]), pub


# ---------------------------------------------------------------- release manifests
def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def build_manifest(version: str, files: dict[str, bytes]) -> bytes:
    """Canonical manifest bytes for a release: {path: sha256 and size} for every file except the manifest itself."""
    listing = {p: {"sha256": sha256_bytes(b), "size": len(b)} for p, b in sorted(files.items())
               if p not in (MANIFEST_NAME, MANIFEST_NAME + SIG_SUFFIX)}
    doc = {"product": "NSDDD_v4.0_installer", "version": version, "files": listing}
    return (json.dumps(doc, indent=1, sort_keys=True) + "\n").encode("utf-8")


def verify_release_tree(root: Path, expected_version: str, keys: dict[str, str] | None = None) -> tuple[dict | None, str]:
    """Check an unpacked program release. Returns (manifest, '') when the signature verifies, the manifest names
    `expected_version`, and every file matches it with nothing missing or added; otherwise (None, reason)."""
    root = Path(root)
    mpath, spath = root / MANIFEST_NAME, root / (MANIFEST_NAME + SIG_SUFFIX)
    if not mpath.is_file() or not spath.is_file():
        return None, "the release has no signed manifest"
    data = mpath.read_bytes()
    comment = verify_minisign(data, spath.read_text(encoding="utf-8", errors="replace"), keys)
    if comment is None:
        return None, "the release signature does not verify"
    try:
        manifest = json.loads(data.decode("utf-8"))
        listing = manifest["files"]
    except Exception:
        return None, "the release manifest cannot be read"
    if manifest.get("version") != expected_version or not comment.endswith(f"version {expected_version}"):
        return None, f"the signed release is version {manifest.get('version')!r}, not {expected_version!r}"
    present = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() or p.is_symlink()}
    present -= {MANIFEST_NAME, MANIFEST_NAME + SIG_SUFFIX}
    missing, extra = set(listing) - present, present - set(listing)
    if missing or extra:
        return None, f"the release files do not match the manifest ({len(missing)} missing, {len(extra)} unexpected)"
    for rel, info in listing.items():
        p = root / rel
        if p.is_symlink() or sha256_file(p) != info.get("sha256"):
            return None, f"{rel} does not match the signed manifest"
    return manifest, ""


def _cli():
    import argparse
    import subprocess
    ap = argparse.ArgumentParser(description="NSDDD release signing (editor's tool).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("generate", help="create a key pair in ~/.config/nsddd/ and print its public key")
    g.add_argument("name", help="key name, e.g. release or backup")
    g.add_argument("--password", action="store_true", help="protect the key with a password (asked for)")
    s = sub.add_parser("sign-file", help="write FILE.minisig")
    s.add_argument("file")
    s.add_argument("--key", default="release")
    s.add_argument("--comment", required=True, help="trusted comment, e.g. 'NSDDD data version 2026.12.06.1'")
    t = sub.add_parser("sign-index", help="write a signed RELEASE_MANIFEST.json for the files in the git index (publish_public.sh)")
    t.add_argument("--key", default="release")
    vt = sub.add_parser("verify-tree", help="check an unpacked release folder against its signed manifest")
    vt.add_argument("folder")
    vt.add_argument("version")
    v = sub.add_parser("verify", help="check FILE against FILE.minisig with the trusted keys")
    v.add_argument("file")
    a = ap.parse_args()

    if a.cmd == "generate":
        pw = None
        if a.password:
            import getpass
            pw = getpass.getpass("New password: ")
            if pw != getpass.getpass("Again: "):
                raise SystemExit("The passwords differ.")
        key_id, pub = generate_key(a.name, pw)
        print(f"Created {_key_path(a.name)}  (back it up; it never goes in the repository)")
        print(f"TRUSTED_KEYS entry:  {key_id.hex()!r}: {pub.hex()!r},")
        print(public_key_file_text(key_id, pub), end="")
    elif a.cmd == "sign-file":
        seed, key_id, _ = load_key(a.key)
        data = Path(a.file).read_bytes()
        sig = sign_minisign(seed, key_id, data, a.comment)
        if verify_minisign(data, sig) is None:
            raise SystemExit("The new signature does not verify against TRUSTED_KEYS: is this key listed there?")
        Path(a.file + SIG_SUFFIX).write_text(sig, encoding="utf-8")
        print(f"Signed {a.file}")
    elif a.cmd == "sign-index":
        seed, key_id, _ = load_key(a.key)
        out = subprocess.run(["git", "ls-files", "-s", "-z"], capture_output=True, check=True).stdout
        files = {}
        for entry in out.split(b"\0"):
            if not entry:
                continue
            meta, path = entry.split(b"\t", 1)
            mode, blob = meta.split()[:2]
            path = path.decode("utf-8")
            if path in (MANIFEST_NAME, MANIFEST_NAME + SIG_SUFFIX):
                continue
            if mode not in (b"100644", b"100755"):
                raise SystemExit(f"{path}: only regular files can be published (mode {mode.decode()})")
            files[path] = subprocess.run(["git", "cat-file", "blob", blob.decode()], capture_output=True, check=True).stdout
        version = Path("VERSION").read_text(encoding="utf-8").strip()
        data = build_manifest(version, files)
        sig = sign_minisign(seed, key_id, data, f"NSDDD program version {version}")
        if verify_minisign(data, sig) is None:
            raise SystemExit("The new signature does not verify against TRUSTED_KEYS: is this key listed there?")
        Path(MANIFEST_NAME).write_bytes(data)
        Path(MANIFEST_NAME + SIG_SUFFIX).write_text(sig, encoding="utf-8")
        print(f"Signed manifest for version {version}: {len(files)} files")
    elif a.cmd == "verify-tree":
        manifest, problem = verify_release_tree(Path(a.folder), a.version)
        if manifest is None:
            raise SystemExit(f"NOT VERIFIED: {problem}")
        print(f"Verified release {a.version}: {len(manifest['files'])} files match the signed manifest")
    elif a.cmd == "verify":
        data = Path(a.file).read_bytes()
        comment = verify_minisign(data, Path(a.file + SIG_SUFFIX).read_text(encoding="utf-8"))
        if not comment:
            raise SystemExit("BAD SIGNATURE")
        print(f"Good signature: {comment}")


if __name__ == "__main__":
    _cli()
