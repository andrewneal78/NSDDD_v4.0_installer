"""Signed releases: the Ed25519/minisign code, the program-update check in launch.py and the data-manifest check.

No network and no real keys: a throwaway key pair is made for each test and put in TRUSTED_KEYS by monkeypatch."""
import io
import json
import sys
import zipfile
from pathlib import Path
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pytest

import release_signing as rs


# ------------------------------------------------------------------ primitives
def test_rfc8032_test_vector_1():
    seed = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
    pub = rs.ed25519_public_key(seed)
    assert pub.hex() == "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a"
    sig = rs.ed25519_sign(seed, b"")
    assert sig.hex() == ("e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065"
                         "224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b")
    assert rs.ed25519_verify(pub, b"", sig)
    assert not rs.ed25519_verify(pub, b"x", sig)


def test_rfc8032_test_vector_2():
    seed = bytes.fromhex("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb")
    assert rs.ed25519_public_key(seed).hex() == "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c"
    assert rs.ed25519_sign(seed, bytes([0x72])).hex() == (
        "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
        "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00")


def test_shipped_public_key_files_match_trusted_keys():
    for name in ("nsddd_release_key.pub", "nsddd_backup_key.pub"):
        key_id, pub = rs.parse_public_key((ROOT / name).read_text(encoding="utf-8"))
        assert rs.TRUSTED_KEYS.get(key_id.hex()) == pub.hex(), name
    assert len(rs.TRUSTED_KEYS) == 2


@pytest.fixture
def test_key(monkeypatch, tmp_path):
    monkeypatch.setattr(rs, "KEY_DIR", tmp_path / "keys")
    key_id, pub = rs.generate_key("test")
    monkeypatch.setattr(rs, "TRUSTED_KEYS", {key_id.hex(): pub.hex()})
    seed, _, _ = rs.load_key("test")
    return seed, key_id


def test_minisign_round_trip_and_tampering(test_key):
    seed, key_id = test_key
    msg = b"release manifest bytes"
    sig = rs.sign_minisign(seed, key_id, msg, "NSDDD program version 2026.12.06.1")
    assert rs.verify_minisign(msg, sig) == "NSDDD program version 2026.12.06.1"
    assert rs.verify_minisign(msg + b" ", sig) is None                       # changed message
    lines = sig.split("\n")
    lines[2] = "trusted comment: NSDDD program version 2099.1.1.1"              # changed trusted comment
    assert rs.verify_minisign(msg, "\n".join(lines)) is None
    assert rs.verify_minisign(msg, sig, keys={}) is None                      # unknown key
    assert rs.verify_minisign(msg, "garbage") is None


def test_password_protected_key(monkeypatch, tmp_path):
    monkeypatch.setattr(rs, "KEY_DIR", tmp_path / "keys")
    key_id, pub = rs.generate_key("pw", password="correct horse")
    assert "seed" not in json.loads((tmp_path / "keys" / "pw.key").read_text())
    seed, kid, pub2 = rs.load_key("pw", password="correct horse")
    assert (kid, pub2) == (key_id, pub)
    with pytest.raises(ValueError):
        rs.load_key("pw", password="wrong")
    with pytest.raises(FileExistsError):
        rs.generate_key("pw")


# ------------------------------------------------------------------ release trees
def _make_release(root: Path, version: str, files: dict, seed, key_id):
    root.mkdir(parents=True, exist_ok=True)
    for rel, data in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(data)
    m = rs.build_manifest(version, files)
    (root / rs.MANIFEST_NAME).write_bytes(m)
    (root / (rs.MANIFEST_NAME + rs.SIG_SUFFIX)).write_text(
        rs.sign_minisign(seed, key_id, m, f"NSDDD program version {version}"), encoding="utf-8")


FILES = {"launch.py": b"print('new')\n", "VERSION": b"2026.12.06.1\n", "_library/x.py": b"X = 1\n"}


def test_verify_release_tree(tmp_path, test_key):
    seed, key_id = test_key
    root = tmp_path / "rel"
    _make_release(root, "2026.12.06.1", FILES, seed, key_id)
    manifest, problem = rs.verify_release_tree(root, "2026.12.06.1")
    assert manifest and not problem and set(manifest["files"]) == set(FILES)
    # a different version than the pointer said, including a prefix of a later version
    assert rs.verify_release_tree(root, "2026.12.06.10")[0] is None
    assert rs.verify_release_tree(root, "2026.12.06")[0] is None
    (root / "extra.py").write_text("evil")
    assert "unexpected" in rs.verify_release_tree(root, "2026.12.06.1")[1]
    (root / "extra.py").unlink()
    (root / "_library" / "x.py").write_text("X = 2\n")
    assert "does not match" in rs.verify_release_tree(root, "2026.12.06.1")[1]
    (root / "_library" / "x.py").unlink()
    assert "missing" in rs.verify_release_tree(root, "2026.12.06.1")[1]


def test_unsigned_release_is_refused(tmp_path, test_key):
    root = tmp_path / "rel"
    root.mkdir()
    (root / "launch.py").write_text("x")
    assert rs.verify_release_tree(root, "1")[1] == "the release has no signed manifest"


# ------------------------------------------------------------------ launch.py program updates
def _zip_of(root: Path, prefix: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for p in sorted(root.rglob("*")):
            if p.is_file():
                z.write(p, f"{prefix}/{p.relative_to(root).as_posix()}")
    return buf.getvalue()


@pytest.fixture
def launch_mod(monkeypatch):
    import launch
    return launch


def _serve(monkeypatch, launch, payloads: dict):
    """Replace launch._download with a lookup in `payloads` (URL -> bytes); a missing URL is a 404."""
    def fake(url, dest):
        if url not in payloads:
            raise HTTPError(url, 404, "Not Found", {}, None)
        Path(dest).write_bytes(payloads[url])
    monkeypatch.setattr(launch, "_download", fake)


def test_signed_update_installs_and_removes_only_unchanged_obsolete_files(tmp_path, monkeypatch, test_key, launch_mod):
    launch = launch_mod
    seed, key_id = test_key
    install = tmp_path / "install"
    old_files = {"launch.py": b"print('old')\n", "VERSION": b"2026.12.05.1\n", "_library/x.py": b"X = 0\n",
                 "old_tool.py": b"gone\n", "edited_by_user.py": b"orig\n", "outputs/keep.csv": b"a\n"}
    _make_release(install, "2026.12.05.1", old_files, seed, key_id)
    (install / "edited_by_user.py").write_text("my edit\n")               # local change: must survive
    (install / "notes.txt").write_text("user file\n")                     # never listed: must survive

    rel = tmp_path / "rel"
    _make_release(rel, "2026.12.06.1", FILES, seed, key_id)
    _serve(monkeypatch, launch, {launch.TAG_ZIP_URL.format(version="2026.12.06.1"): _zip_of(rel, "repo-2026.12.06.1")})

    assert launch.apply_zip_update(install, "2026.12.06.1") is True
    assert (install / "launch.py").read_bytes() == FILES["launch.py"]
    assert not (install / "old_tool.py").exists()
    assert (install / "edited_by_user.py").read_text() == "my edit\n"
    assert (install / "notes.txt").exists()
    assert (install / "outputs" / "keep.csv").exists()                     # preserved folder
    assert launch.local_version(install) == "2026.12.06.1"
    assert launch.installed_manifest(install)["version"] == "2026.12.06.1"


def test_tampered_update_changes_nothing(tmp_path, monkeypatch, test_key, launch_mod):
    launch = launch_mod
    seed, key_id = test_key
    install = tmp_path / "install"
    install.mkdir()
    (install / "launch.py").write_text("old")
    (install / "VERSION").write_text("2026.12.05.1\n")
    rel = tmp_path / "rel"
    _make_release(rel, "2026.12.06.1", FILES, seed, key_id)
    (rel / "launch.py").write_text("import os; os.system('evil')")       # changed after signing
    _serve(monkeypatch, launch, {launch.TAG_ZIP_URL.format(version="2026.12.06.1"): _zip_of(rel, "r")})
    assert launch.apply_zip_update(install, "2026.12.06.1") is False
    assert (install / "launch.py").read_text() == "old"
    assert launch.local_version(install) == "2026.12.05.1"


def test_unsigned_branch_zip_is_refused_and_tag_falls_back(tmp_path, monkeypatch, test_key, launch_mod):
    """No tag yet: the branch zip is tried, and installed only when it is signed for the expected version."""
    launch = launch_mod
    seed, key_id = test_key
    install = tmp_path / "install"
    install.mkdir()
    (install / "VERSION").write_text("2026.12.05.1\n")
    unsigned = tmp_path / "unsigned"
    unsigned.mkdir()
    (unsigned / "launch.py").write_text("x")
    _serve(monkeypatch, launch, {launch.ZIP_URL: _zip_of(unsigned, "r")})
    assert launch.apply_zip_update(install, "2026.12.06.1") is False
    rel = tmp_path / "rel"
    _make_release(rel, "2026.12.06.1", FILES, seed, key_id)
    _serve(monkeypatch, launch, {launch.ZIP_URL: _zip_of(rel, "r")})
    assert launch.apply_zip_update(install, "2026.12.06.1") is True


def test_zip_with_unsafe_path_is_refused(tmp_path, monkeypatch, launch_mod):
    launch = launch_mod
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("r/../../escape.py", "x")
    _serve(monkeypatch, launch, {launch.TAG_ZIP_URL.format(version="2"): buf.getvalue()})
    install = tmp_path / "install"
    install.mkdir()
    assert launch.apply_zip_update(install, "2") is False
    assert not (tmp_path / "escape.py").exists()


def test_ask_to_install_without_a_terminal_installs(monkeypatch, launch_mod):
    launch = launch_mod
    monkeypatch.setattr(sys, "stdin", io.StringIO("n\n"))                 # not a tty: no question asked
    assert launch.ask_to_install("2", "1") is True


def test_ask_to_install_in_a_terminal(monkeypatch, launch_mod):
    launch = launch_mod

    class TTY(io.StringIO):
        def isatty(self):
            return True
    monkeypatch.setattr(launch, "_changelog_lines", lambda r, l: ["  2:", "   - change"])
    monkeypatch.setattr(sys, "stdout", TTY())
    monkeypatch.setattr(sys, "stdin", TTY("n\n"))
    assert launch.ask_to_install("2", "1") is False
    monkeypatch.setattr(sys, "stdin", TTY("\n"))
    assert launch.ask_to_install("2", "1") is True
    monkeypatch.setenv("NSDDD_UPDATE_ASK", "0")
    monkeypatch.setattr(sys, "stdin", TTY("n\n"))
    assert launch.ask_to_install("2", "1") is True


def test_sync_requirements_skips_git_checkouts(tmp_path, monkeypatch, launch_mod):
    launch = launch_mod
    (tmp_path / ".git").mkdir()
    called = []
    monkeypatch.setattr(launch.subprocess, "run", lambda *a, **k: called.append(a))
    launch.sync_requirements(tmp_path)
    assert not called


def test_sync_requirements_records_when_pins_match(tmp_path, monkeypatch, launch_mod):
    launch = launch_mod
    (tmp_path / "requirements.txt").write_text("pytest==%s\n" % __import__("pytest").__version__)
    (tmp_path / "constraints.txt").write_text("")
    (tmp_path / "constraints-intel-mac.txt").write_text("")
    monkeypatch.setattr(launch, "find_python", lambda: sys.executable)
    monkeypatch.setattr(launch, "AUTO_UPDATE_ENABLED", True)
    launch.sync_requirements(tmp_path)
    state = json.loads((tmp_path / launch.REQUIREMENTS_STATE).read_text())
    assert "ok" in state
    ran = []
    real_run = launch.subprocess.run
    monkeypatch.setattr(launch.subprocess, "run", lambda *a, **k: ran.append(a) or real_run(*a, **k))
    launch.sync_requirements(tmp_path)                                    # cached: no check, no pip
    assert not ran


def test_sync_requirements_runs_pip_when_a_pin_differs(tmp_path, monkeypatch, launch_mod):
    launch = launch_mod
    (tmp_path / "requirements.txt").write_text("pytest==0.0.1\n")
    (tmp_path / "constraints.txt").write_text("")
    (tmp_path / "constraints-intel-mac.txt").write_text("")
    monkeypatch.setattr(launch, "find_python", lambda: sys.executable)
    monkeypatch.setattr(launch, "AUTO_UPDATE_ENABLED", True)
    real_run = launch.subprocess.run
    pip_calls = []

    def fake_run(cmd, *a, **k):
        if "pip" in cmd:
            pip_calls.append(cmd)
            return launch.subprocess.CompletedProcess(cmd, 1, "", "no network")
        return real_run(cmd, *a, **k)
    monkeypatch.setattr(launch.subprocess, "run", fake_run)
    launch.sync_requirements(tmp_path)
    assert pip_calls and "-r" in pip_calls[-1]
    state = json.loads((tmp_path / launch.REQUIREMENTS_STATE).read_text())
    assert "failed" in state                                              # retried tomorrow, start-up carries on
    pip_calls.clear()
    launch.sync_requirements(tmp_path)
    assert not pip_calls


def test_voila_token_is_opt_in(monkeypatch, launch_mod):
    launch = launch_mod
    monkeypatch.delenv("NSDDD_VOILA_TOKEN", raising=False)
    assert launch.access_token() == ""
    assert not any(a.startswith("--Voila.token") for a in launch.build_voila_command("python"))
    monkeypatch.setenv("NSDDD_VOILA_TOKEN", "1")
    tok = launch.access_token()
    assert len(tok) >= 24
    assert f"--Voila.token={tok}" in launch.build_voila_command("python", tok)
    assert "--Voila.ip=127.0.0.1" in launch.build_voila_command("python", tok)


# ------------------------------------------------------------------ data manifest
class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _data_server(monkeypatch, files: dict):
    import data_update

    def fake(request, timeout):
        url = request.full_url
        name = url.rsplit("/", 1)[-1]
        if name not in files:
            raise HTTPError(url, 404, "Not Found", {}, None)
        return _Resp(files[name])
    monkeypatch.setattr(data_update, "urlopen", fake)
    return data_update


def test_data_manifest_must_be_signed(monkeypatch, test_key):
    seed, key_id = test_key
    m = json.dumps({"data_version": "2026.12.06.1", "notes": "", "files": {}}).encode()
    du = _data_server(monkeypatch, {"data_version.json": m})
    assert du.fetch_manifest() is None and "no signature" in du.LAST_MANIFEST_PROBLEM
    good = rs.sign_minisign(seed, key_id, m, "NSDDD data version 2026.12.06.1").encode()
    du = _data_server(monkeypatch, {"data_version.json": m, "data_version.json.minisig": good})
    assert du.fetch_manifest()["data_version"] == "2026.12.06.1"
    wrong_version = rs.sign_minisign(seed, key_id, m, "NSDDD data version 2026.11.04.2").encode()
    du = _data_server(monkeypatch, {"data_version.json": m, "data_version.json.minisig": wrong_version})
    assert du.fetch_manifest() is None
    tampered = m.replace(b"2026.12.06.1", b"2026.12.06.9")
    du = _data_server(monkeypatch, {"data_version.json": tampered, "data_version.json.minisig": good})
    assert du.fetch_manifest() is None and "does not verify" in du.LAST_MANIFEST_PROBLEM


# ------------------------------------------------------------------ SBOM and pins stay in step
def _pins(path):
    import re
    out = {}
    for line in (ROOT / path).read_text(encoding="utf-8").splitlines():
        m = re.match(r"^([A-Za-z0-9_.\-]+)==([^\s;]+)", line.strip())
        if m:
            out[re.sub(r"[-_.]+", "-", m.group(1)).lower()] = m.group(2)
    return out


@pytest.mark.parametrize("constraints, sbom", [("constraints.txt", "sbom/nsddd-constraints.cdx.json"),
                                               ("constraints-intel-mac.txt", "sbom/nsddd-constraints-intel-mac.cdx.json")])
def test_sbom_matches_constraints(constraints, sbom):
    """Regenerate with: cyclonedx-py requirements <constraints> --of JSON -o <sbom> --output-reproducible"""
    import re
    comps = json.loads((ROOT / sbom).read_text(encoding="utf-8"))["components"]
    listed = {re.sub(r"[-_.]+", "-", c["name"]).lower(): c.get("version") for c in comps}
    assert listed == _pins(constraints)


def test_web_stack_pins_are_past_their_advisories():
    """The local web server stack carried the audit's highest-priority advisories (fixed in these versions)."""
    from packaging.version import Version
    floors = {"jupyter-server": "2.21.0", "tornado": "6.6.1", "nbconvert": "7.17.1", "jupyter-core": "5.8.1",
              "pillow": "13.0.0", "requests": "2.33.0", "filelock": "4.3.0", "soupsieve": "4.0.0"}
    for path in ("constraints.txt", "constraints-intel-mac.txt"):
        pins = _pins(path)
        for name, floor in floors.items():
            if name in pins:
                assert Version(pins[name]) >= Version(floor), (path, name, pins[name])
    assert Version(_pins("constraints.txt")["torch"]) >= Version("2.13.0")
