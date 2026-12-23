"""
NSDDD v4.0 Installer launcher.

- Starts the Voilà interface.
- Checks for updates at startup.
  - Git installs: uses `git fetch` + `git pull --ff-only`.
  - Download/ZIP installs: compares local VERSION with remote VERSION,
    then downloads and overlays the latest repo zip while preserving user data.
"""

from __future__ import annotations   # 'str | None' annotations must not stop an older Python before it can say so

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import urllib.error
import zipfile
from contextlib import contextmanager
from pathlib import Path

HOST = "127.0.0.1"
PORT = 8867
URL = f"http://{HOST}:{PORT}"
NOTEBOOK = "document_metadata_search_voila.ipynb"

REPO_OWNER = "andrewneal78"
REPO_NAME = "NSDDD_v4.0_installer"
DEFAULT_BRANCH = "main"

RAW_VERSION_URL = (
    f"https://raw.githubusercontent.com/{REPO_OWNER}/{REPO_NAME}/{DEFAULT_BRANCH}/VERSION"
)
ZIP_URL = f"https://github.com/{REPO_OWNER}/{REPO_NAME}/archive/refs/heads/{DEFAULT_BRANCH}.zip"
# Each release is tagged v<VERSION> on the public repo (publish_public.sh). Updates download the tagged release, which cannot
# change after publication; the branch zip is the fallback for a release published without a tag. Either way the download is
# installed only when its signed manifest verifies (release_signing.py), so neither GitHub nor the network has to be trusted.
TAG_ZIP_URL = f"https://github.com/{REPO_OWNER}/{REPO_NAME}/archive/refs/tags/v{{version}}.zip"
TAG_CHANGELOG_URL = f"https://raw.githubusercontent.com/{REPO_OWNER}/{REPO_NAME}/v{{version}}/CHANGELOG.json"
ASK_SECONDS = 60          # a launch in a terminal asks before installing an update; no answer in this time installs it
REQUIREMENTS_STATE = ".nsddd_requirements.json"

# Updates (pre-release, October 2026): a download-install (the Windows package, or a Mac install from the GitHub zip) checks for a
# new version each time it starts, installs it, and tells the user (in this window and on the search page). A git checkout
# does the same by a fast-forward pull, but only while no tracked file has local changes; a checkout with edits only announces
# the update (run `python launch.py --update` to pull). Set NSDDD_AUTO_UPDATE=0 to stop automatic installs everywhere, or
# NSDDD_AUTO_UPDATE=1 to allow them in a git checkout that has local changes.
AUTO_UPDATE_SETTING = os.environ.get("NSDDD_AUTO_UPDATE", "")
AUTO_UPDATE_ENABLED = AUTO_UPDATE_SETTING != "0"
UPDATE_NOTICE = "update_notice.json"
DATA_UPDATE_HOLD = "no_data_update"   # an empty file with this name next to launch.py: new data is announced, never installed
SHOW_TRACEBACKS_ENABLED = os.environ.get("NSDDD_SHOW_TRACEBACKS", "1") != "0"
HTTP_TIMEOUT_SECONDS = 8

# Preserve local data/environments when overlaying ZIP updates.
PRESERVE_TOP_LEVEL = {
    ".git",
    ".venv",
    "NSDDD_v3.5_workspace",
    "NSDDD_v4.0_workspace",
    "XHR",
    "install_config.json",
    "data",
    "wheels",
    "outputs",
    "__pycache__",
    ".ipynb_checkpoints",
}


def configured_python(cwd: Path) -> str | None:
    """Return the installer-selected Python, if recorded and still present."""
    config_path = cwd / "install_config.json"
    if not config_path.exists():
        return None

    try:
        import json

        data = json.loads(config_path.read_text(encoding="utf-8"))
    except Exception:
        return None

    python_path = data.get("python")
    if not python_path:
        return None

    from _library.runtime import resolve_path
    py = resolve_path(python_path, cwd)
    return str(py) if py.exists() else None


def find_python():
    """Return a Python executable that has voila importable."""
    cwd = Path(__file__).parent
    candidates = []

    configured = configured_python(cwd)
    if configured:
        candidates.append(Path(configured))

    if os.name == "nt":
        candidates.extend(
            [
                cwd / ".venv" / "Scripts" / "python.exe",
                cwd / "venv" / "Scripts" / "python.exe",
            ]
        )
    else:
        candidates.extend(
            [
                cwd / ".venv" / "bin" / "python3",
                cwd / "venv" / "bin" / "python3",
            ]
        )

    candidates.append(Path(sys.executable))

    seen = set()
    for py in candidates:
        if not py.exists():
            continue
        resolved = str(py.resolve())
        if resolved in seen:
            continue
        seen.add(resolved)
        r = subprocess.run([str(py), "-c", "import voila"], capture_output=True)
        if r.returncode == 0:
            return str(py)
    return sys.executable


def choose_port(preferred=8867):
    """Select an unused loopback port without terminating another application."""
    import socket
    with socket.socket() as sock:
        try:
            sock.bind((HOST, preferred))
        except OSError:
            sock.bind((HOST, 0))
        return sock.getsockname()[1]


def _open_url(url, timeout):
    """urlopen that also works when the system certificate store lacks GitHub's root (a fresh Windows install
    or virtual machine): tries the system store first, then the certifi bundle that Setup installs."""
    import ssl
    try:
        return urllib.request.urlopen(url, timeout=timeout)
    except urllib.error.URLError as e:
        if not isinstance(getattr(e, "reason", None), ssl.SSLError):
            raise
        try:
            import certifi
        except ImportError:
            raise e
        return urllib.request.urlopen(url, timeout=timeout, context=ssl.create_default_context(cafile=certifi.where()))


def fetch_text(url: str) -> str | None:
    try:
        with _open_url(url, HTTP_TIMEOUT_SECONDS) as resp:
            return resp.read().decode("utf-8").strip()
    except Exception:
        return None


def local_version(cwd: Path) -> str:
    vf = cwd / "VERSION"
    if not vf.exists():
        return ""
    return vf.read_text(encoding="utf-8").strip()


def local_data_version(cwd: Path) -> str:
    """The data version this install holds (DATA_STATE.json in the data folder), or '' when it cannot be read."""
    try:
        import data_update
        data_dir, _ = data_update.locate(cwd)
        return data_update.read_state(data_dir)[0] if data_dir else ""
    except Exception:
        return ""


def write_local_version(cwd: Path, version: str):
    (cwd / "VERSION").write_text(version.strip() + "\n", encoding="utf-8")


def is_git_install(cwd: Path) -> bool:
    return (cwd / ".git").exists()


def git_rev(cwd: Path, ref: str) -> str:
    r = subprocess.run(
        ["git", "-C", str(cwd), "rev-parse", ref],
        capture_output=True,
        text=True,
    )
    return r.stdout.strip() if r.returncode == 0 else ""


def git_is_clean(cwd: Path) -> bool:
    """True when no tracked file has local changes, so a fast-forward pull cannot disturb anyone's work."""
    r = subprocess.run(["git", "-C", str(cwd), "status", "--porcelain", "--untracked-files=no"], capture_output=True, text=True)
    return r.returncode == 0 and not r.stdout.strip()


def check_git_update(cwd: Path) -> tuple[bool, str, str]:
    fetch = subprocess.run(
        ["git", "-C", str(cwd), "fetch", "origin", DEFAULT_BRANCH],
        capture_output=True,
        text=True,
    )
    if fetch.returncode != 0:
        return False, "", ""

    local = git_rev(cwd, "HEAD")
    remote = git_rev(cwd, f"origin/{DEFAULT_BRANCH}")
    if not local or not remote:
        return False, local, remote
    if local == remote:
        return False, local, remote
    # Local commits that are ahead of origin (a developer's checkout) are not an update.
    ahead = subprocess.run(["git", "-C", str(cwd), "merge-base", "--is-ancestor", remote, local], capture_output=True)
    return ahead.returncode != 0, local, remote


def apply_git_update(cwd: Path) -> bool:
    pull = subprocess.run(
        ["git", "-C", str(cwd), "pull", "--ff-only", "origin", DEFAULT_BRANCH],
        capture_output=True,
        text=True,
    )
    if pull.returncode == 0:
        print("✓ Git update applied.")
        return True

    print("⚠️  Git update failed:")
    if pull.stderr.strip():
        print(pull.stderr.strip())
    return False


def _is_newer(remote: str, local: str) -> bool:
    """True when `remote` is a later version than `local` (dotted numbers, e.g. 2026.10.12.1); never downgrades."""
    def key(v: str):
        return tuple(int(x) for x in re.findall(r"\d+", v or ""))
    return key(remote) > key(local) if key(local) else bool(key(remote))


def check_zip_update(cwd: Path) -> tuple[bool, str, str]:
    local = local_version(cwd)
    remote = fetch_text(RAW_VERSION_URL) or ""
    if not remote:
        return False, local, remote
    return _is_newer(remote, local), local, remote


def remove_path(path: Path):
    if not path.exists():
        return
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink()


def overlay_tree(src: Path, dst: Path):
    """Copy src over dst (except the preserved folders). If any copy fails, every file already replaced is put back,
    so a failed update never leaves a mix of old and new program files."""
    backup = Path(tempfile.mkdtemp(prefix="nsddd_backup_"))
    saved: list[tuple[Path, Path]] = []
    created: list[Path] = []
    try:
        for item in src.iterdir():
            if item.name in PRESERVE_TOP_LEVEL:
                continue
            if item.is_dir():
                if (dst / item.name).exists() and not (dst / item.name).is_dir():
                    remove_path(dst / item.name)
                files = [(f, f.relative_to(src)) for f in item.rglob("*") if f.is_file()]
            else:
                files = [(item, Path(item.name))]
            for f, rel in files:
                target = dst / rel
                if target.is_dir():
                    remove_path(target)
                if target.exists():
                    kept = backup / rel
                    kept.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(target, kept)
                    saved.append((target, kept))
                else:
                    created.append(target)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, target)
    except Exception:
        for target in created:
            target.unlink(missing_ok=True)
        for target, kept in saved:
            shutil.copy2(kept, target)
        raise
    finally:
        shutil.rmtree(backup, ignore_errors=True)


def _download(url: str, dest: Path):
    with _open_url(url, HTTP_TIMEOUT_SECONDS) as resp, open(dest, "wb") as out:
        last = time.time()
        while True:
            block = resp.read(1 << 20)
            if not block:
                break
            out.write(block)
            if time.time() - last > 5:
                print(f"  ...downloading ({dest.stat().st_size / 1e6:,.0f} MB so far)", flush=True)
                last = time.time()


def _safe_extract(zf: zipfile.ZipFile, dest: Path):
    """Unpack a zip, refusing any member that would land outside `dest` (absolute paths, '..')."""
    root = dest.resolve()
    for member in zf.infolist():
        target = (dest / member.filename).resolve()
        if target != root and root not in target.parents:
            raise ValueError(f"unsafe path in the update: {member.filename}")
    zf.extractall(dest)


def installed_manifest(cwd: Path) -> dict | None:
    """The signed manifest of the release installed here, when it is present and its signature verifies (installs from
    before signed releases have none)."""
    try:
        import release_signing as rs
        data = (cwd / rs.MANIFEST_NAME).read_bytes()
        sig = (cwd / (rs.MANIFEST_NAME + rs.SIG_SUFFIX)).read_text(encoding="utf-8")
        if rs.verify_minisign(data, sig) is None:
            return None
        return json.loads(data.decode("utf-8"))
    except Exception:
        return None


def remove_obsolete_files(cwd: Path, old: dict | None, new: dict) -> list[str]:
    """Delete program files that the previous signed release had and the new one does not. Only files listed in the
    old signed manifest, outside the preserved folders and still unchanged since that release, are touched, so user
    files and local edits are never removed. Returns the paths removed."""
    if not old:
        return []
    import release_signing as rs
    removed = []
    for rel in sorted(set(old.get("files", {})) - set(new.get("files", {}))):
        parts = Path(rel).parts
        if not parts or parts[0] in PRESERVE_TOP_LEVEL or ".." in parts:
            continue
        p = cwd / rel
        try:
            if p.is_file() and not p.is_symlink() and rs.sha256_file(p) == old["files"][rel].get("sha256"):
                p.unlink()
                removed.append(rel)
                parent = p.parent
                while parent != cwd and parent.is_dir() and not any(parent.iterdir()):
                    parent.rmdir()
                    parent = parent.parent
        except OSError:
            pass
    return removed


def apply_zip_update(cwd: Path, remote_version: str) -> bool:
    """Download release `remote_version`, check it against its signed manifest, then install it over this copy."""
    try:
        import release_signing as rs
        with tempfile.TemporaryDirectory(prefix="nsddd_update_") as td:
            tmp = Path(td)
            zip_path = tmp / "update.zip"
            try:
                _download(TAG_ZIP_URL.format(version=remote_version), zip_path)
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise
                _download(ZIP_URL, zip_path)          # a release published without its tag

            extract_dir = tmp / "extract"
            extract_dir.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(zip_path, "r") as zf:
                _safe_extract(zf, extract_dir)

            roots = [p for p in extract_dir.iterdir() if p.is_dir()]
            if len(roots) != 1:
                print("⚠️  Update failed: could not find extracted root directory.")
                return False

            manifest, problem = rs.verify_release_tree(roots[0], remote_version)
            if manifest is None:
                print(f"⚠️  Update NOT installed: {problem}.")
                print("   The download did not match the release signed by the NSDDD editor, so nothing was changed.")
                print("   NSDDD will start with the current version. If this happens again, please report it.")
                return False

            previous = installed_manifest(cwd)
            overlay_tree(roots[0], cwd)
            removed = remove_obsolete_files(cwd, previous, manifest)
            if removed:
                print(f"  Removed {len(removed)} file(s) that are no longer part of NSDDD.")
            write_local_version(cwd, remote_version)

        print("✓ Download-install update applied (signature verified).")
        return True
    except Exception as e:
        print(f"⚠️  Download-install update failed: {e}")
        return False


def _changelog_lines(remote_version: str, local: str) -> list[str]:
    """What changed between `local` and `remote_version`, from the tagged release's CHANGELOG.json (display only)."""
    text = fetch_text(TAG_CHANGELOG_URL.format(version=remote_version)) or ""
    try:
        entries = json.loads(text)
    except Exception:
        return []
    lines = []
    for e in entries if isinstance(entries, list) else []:
        v = str(e.get("version", ""))
        if not _is_newer(v, local) or _is_newer(v, remote_version):
            continue
        lines.append(f"  {v}:")
        for c in (e.get("changes") or [])[:6]:
            lines.append(f"   - {str(c)[:200]}")
    return lines[:40]


def ask_to_install(remote_version: str, local: str) -> bool:
    """In a terminal, show what the update changes and ask. No answer within ASK_SECONDS installs it, so updates still
    reach people who do not look at the window. Without a terminal (the Windows launcher, a desktop shortcut) and with
    NSDDD_UPDATE_ASK=0 the update installs without asking, as before; it is still checked against its signature."""
    if os.environ.get("NSDDD_UPDATE_ASK") == "0":
        return True
    try:
        interactive = sys.stdin is not None and sys.stdin.isatty() and sys.stdout.isatty()
    except Exception:
        interactive = False
    if not interactive:
        return True
    lines = _changelog_lines(remote_version, local)
    if lines:
        print("  What is new:")
        print("\n".join(lines))
    print(f"  Install version {remote_version} now? [Y/n]  (it installs in {ASK_SECONDS} seconds if you do not answer)")
    answer: list[str] = []

    def _read():
        try:
            answer.append(sys.stdin.readline())
        except Exception:
            pass

    t = threading.Thread(target=_read, daemon=True)
    t.start()
    t.join(ASK_SECONDS)
    reply = (answer[0] if answer else "").strip().lower()
    if reply in ("n", "no"):
        print("  Not installed. You will be asked again next time (or run:  python launch.py --update-only).")
        return False
    return True


def write_update_notice(cwd: Path, before: str, after: str):
    """Record a code update for the green box on the search page (shown once; the page reads CHANGELOG.json for what changed)."""
    try:
        (cwd / UPDATE_NOTICE).write_text(json.dumps({"from": before, "to": after}), encoding="utf-8")
    except OSError:
        pass


def write_data_notice(cwd: Path, version: str, notes: str, changes: dict | None = None):
    """Add the data update to update_notice.json (shown once on the search page)."""
    path = cwd / UPDATE_NOTICE
    try:
        info = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except Exception:
        info = {}
    info["data"] = dict(changes or {}, version=version, notes=notes)
    try:
        path.write_text(json.dumps(info), encoding="utf-8")
    except OSError:
        pass


UPDATE_LOCK = ".nsddd_update.lock"
UPDATE_LOCK_STALE_SECONDS = 6 * 3600     # longer than any update; a lock left by a crashed launch expires


@contextmanager
def update_lock(cwd: Path):
    """Yield True when this launch may update program files and data, False when another launch is doing so.
    Two launches updating at once (easy on Windows, where Launch.vbs updates with no window) would share the data
    staging folder and overlay the same files."""
    path = cwd / UPDATE_LOCK
    for _ in range(2):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                if time.time() - path.stat().st_mtime > UPDATE_LOCK_STALE_SECONDS:
                    path.unlink()
                    continue
            except OSError:
                continue
            print("ℹ️  Another NSDDD window is installing an update; this one starts without checking for updates.")
            yield False
            return
        except OSError:
            yield True               # cannot create a lock here (read-only folder): carry on as before
            return
        try:
            os.write(fd, f"{os.getpid()} {time.strftime('%Y-%m-%d %H:%M:%S')}\n".encode())
            os.close(fd)
            yield True
        finally:
            path.unlink(missing_ok=True)
        return
    yield False                      # the lock kept changing under us: leave updating to the other launch


def data_is_whole(cwd: Path) -> bool:
    """False while the installed data is a mixture of two versions (an update that was cut off and cannot be undone now)."""
    import data_update
    data_dir, _ = data_update.locate(cwd)
    if data_dir is None or not (data_dir / data_update.JOURNAL).exists():
        return True
    with update_lock(cwd) as may_update:
        return bool(may_update) and data_update.recover(cwd)


def maybe_update_data(cwd: Path, apply: bool = True) -> bool:
    """Download new documents and other data changes published on the data release. Returns True when installed.

    A failed or offline check never stops NSDDD from starting. NSDDD_AUTO_DATA_UPDATE=0 only announces."""
    try:
        import data_update
        manifest = data_update.fetch_manifest()
        if not manifest:
            if getattr(data_update, "LAST_MANIFEST_PROBLEM", ""):
                print(f"⚠️  Data update check: {data_update.LAST_MANIFEST_PROBLEM}; no new data was installed.")
            return False
        changed, local = data_update.pending(cwd, manifest)
        if not changed:
            return False
        size_mb = sum(int(manifest["files"][n].get("size", 0)) for n in changed) / 1e6
        print()
        print("=" * 62)
        print(f"  NEW DATA AVAILABLE: {local} -> {manifest['data_version']}")
        if manifest.get("notes"):
            print(f"  {manifest['notes']}")
        install_now = apply and os.environ.get("NSDDD_AUTO_DATA_UPDATE") != "0" and AUTO_UPDATE_ENABLED and not (cwd / DATA_UPDATE_HOLD).exists()
        if install_now:
            print(f"  Downloading it now (about {size_mb:,.0f} MB). Keep this window open.")
        print("=" * 62)
        if not install_now:
            if (cwd / DATA_UPDATE_HOLD).exists():
                why = f"the '{DATA_UPDATE_HOLD}' file next to launch.py holds data updates"
            elif os.environ.get("NSDDD_AUTO_DATA_UPDATE") == "0" or not AUTO_UPDATE_ENABLED:
                why = "automatic updates are switched off by an environment setting"
            else:
                why = "this start-up was not set to install updates"
            print(f"ℹ️  Not installed ({why}). To update, run:  python launch.py --update-only")
            return False
        result = data_update.apply(cwd, manifest, changed)
        if result:
            write_data_notice(cwd, manifest["data_version"], manifest.get("notes", ""), result)
            if result.get("documents_added"):
                print(f"  {len(result['documents_added'])} new document(s) added.")
            print(f"  The data has been updated to version {manifest['data_version']}.")
            return True
        print("  The data update could not be installed. NSDDD will start with the current data.")
    except Exception as e:
        print(f"ℹ️  Data update check failed ({e}). Carrying on with the current data.")
    return False


def maybe_update(cwd: Path, no_update: bool, apply: bool = False, ask: bool = True) -> bool:
    """Check for updates and install them when allowed. Returns True when files were updated.

    A download-install installs an available update unless NSDDD_AUTO_UPDATE=0; a git checkout only announces it
    unless apply=True (--update) or NSDDD_AUTO_UPDATE=1. A failed check never stops NSDDD from starting."""
    if no_update:
        return False
    git = is_git_install(cwd)
    # Every install updates itself at start-up. A git checkout does so only while it has no local changes to tracked
    # files (a pull could then never disturb anyone's work); a checkout with edits only announces the update.
    apply = apply or (AUTO_UPDATE_ENABLED and (not git or git_is_clean(cwd))) or AUTO_UPDATE_SETTING == "1"

    if git:
        print("Checking for updates (git)...")
        available, local, remote = check_git_update(cwd)
        if not available:
            print("✓ Already up to date.")
            return False
        print(f"🔄 Update available: {local[:7]} -> {remote[:7]}")
        if apply:
            return apply_git_update(cwd)
        print("ℹ️  Not installed. To update, run:  python launch.py --update")
        return False

    current = local_version(cwd)
    print(f"Checking for updates (current: v{current or 'unknown'})...")
    available, local, remote = check_zip_update(cwd)
    if not remote:
        print("ℹ️  Could not check for updates (no internet connection?). Carrying on with this version.")
        return False
    if not available:
        print("✓ Already up to date.")
        return False

    local_label = local or "(none)"
    print()
    print("=" * 62)
    print(f"  UPDATE AVAILABLE: {local_label} -> {remote}")
    print("=" * 62)
    if apply and ask and not ask_to_install(remote, local):
        return False
    if apply:
        print("  Installing it now. Keep this window open.")
        if apply_zip_update(cwd, remote):
            write_update_notice(cwd, local_label, remote)
            print(f"  NSDDD has been updated to version {remote}.")
            return True
        print("  The update could not be installed. NSDDD will start with the current version.")
        return False
    print("ℹ️  Not installed. To update, run:  python launch.py --update")
    return False


# Run with the Python that serves the app: prints the packages whose installed version differs from the pins (requirements.txt
# for this platform, and the constraints file for everything installed). Uses only `packaging`, which pip-installed setups have.
_PIN_CHECK = r"""
import sys, re, json
from importlib import metadata
from packaging.requirements import Requirement
from packaging.version import Version
def norm(n): return re.sub(r"[-_.]+", "-", n).lower()
bad = []
for path in sys.argv[1:]:
    for line in open(path, encoding="utf-8"):
        line = line.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        req = Requirement(line)
        if req.marker is not None and not req.marker.evaluate():
            continue
        if norm(req.name) in ("pip", "wheel"):                  # installer tools: pip install -r does not change them
            continue
        pins = [sp.version for sp in req.specifier if sp.operator == "=="]
        if not pins:
            continue
        try:
            have = metadata.version(req.name)
        except metadata.PackageNotFoundError:
            if path.endswith("requirements.txt"):
                bad.append(req.name + " (missing)")
            continue
        if Version(have).public != Version(pins[0]).public:
            bad.append(f"{req.name} {have} -> {pins[0]}")
print(json.dumps(sorted(set(bad))))
"""


def _constraints_file(cwd: Path) -> Path:
    import platform
    intel_mac = sys.platform == "darwin" and platform.machine() == "x86_64"
    return cwd / ("constraints-intel-mac.txt" if intel_mac else "constraints.txt")


def sync_requirements(cwd: Path) -> None:
    """Bring this install's Python packages up to the versions the current release pins (security fixes, for example).

    Program updates replace requirements.txt and the constraints file but, before December 2026, never installed what
    they pin. At each start the pins are compared with what is installed (a quick check, cached until the pin files
    change); when anything differs, pip installs the pinned versions. A failure never stops NSDDD from starting: the app
    runs on the packages it has and tries again a day later. Skipped in a git checkout (the developer manages the
    environment) and with NSDDD_AUTO_UPDATE=0."""
    if is_git_install(cwd) or not AUTO_UPDATE_ENABLED:
        return
    req, con = cwd / "requirements.txt", _constraints_file(cwd)
    if not req.is_file() or not con.is_file():
        return
    import hashlib
    try:
        py = find_python()
    except SystemExit:
        return
    digest = hashlib.sha256(req.read_bytes() + con.read_bytes() + str(py).encode()).hexdigest()
    state_path = cwd / REQUIREMENTS_STATE
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except Exception:
        state = {}
    if state.get("ok") == digest:
        return
    if state.get("failed") == digest and time.time() - float(state.get("failed_at", 0)) < 24 * 3600:
        return

    def record(**kw):
        try:
            state_path.write_text(json.dumps(kw), encoding="utf-8")
        except OSError:
            pass

    try:
        r = subprocess.run([py, "-c", _PIN_CHECK, str(req), str(con)], capture_output=True, text=True, timeout=120)
        differ = json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else None
    except Exception:
        differ = None
    if differ == []:
        record(ok=digest)
        return
    print()
    print("=" * 62)
    print("  UPDATING PYTHON PACKAGES for this version of NSDDD")
    if differ:
        print(f"  {len(differ)} package(s) to change, e.g. " + ", ".join(differ[:4]))
    print("  This happens once and can take several minutes. Keep this window open.")
    print("=" * 62, flush=True)
    import platform
    steps = []
    if platform.system() == "Linux":
        # CPU-only PyTorch, as install.py does; --no-deps so its dependencies come from the pinned install below
        pin = next((ln.split(";")[0].strip() for ln in req.read_text(encoding="utf-8").splitlines()
                    if ln.startswith("torch==") and "!=" in ln), None)
        if pin:
            steps.append([py, "-m", "pip", "install", "--no-deps", pin, "--index-url", "https://download.pytorch.org/whl/cpu"])
    steps.append([py, "-m", "pip", "install", "--disable-pip-version-check", "-r", str(req), "-c", str(con)])
    for cmd in steps:
        try:
            r = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, timeout=3600)
        except Exception as e:
            r = subprocess.CompletedProcess(cmd, 1, "", str(e))
        if r.returncode != 0:
            print("⚠️  The package update did not finish; NSDDD starts with the packages it has and tries again tomorrow.")
            for line in (r.stderr or "").strip().splitlines()[-6:]:
                print(f"    {line}")
            record(failed=digest, failed_at=time.time())
            return
    print("✓ Python packages updated.")
    record(ok=digest)


def data_update_wanted(args) -> bool:
    """False when the user asked to skip updates (--no-update) or the data check (--no-data-update) on this run."""
    return not (args.no_data_update or args.no_update)


def restart_self():
    """Run the updated launcher as a child process (os.execv on Windows would detach and end the start script early)."""
    print("↻ Restarting with the updated files...")
    rc = subprocess.call([sys.executable, str(Path(__file__)), "--restarted"] + [a for a in sys.argv[1:] if a not in ("--update", "--no-update", "--restarted")])
    sys.exit(rc)


def build_voila_command(py: str, token: str = "") -> list[str]:
    cmd = [
        py,
        "-m",
        "voila",
        NOTEBOOK,
        f"--port={PORT}",
        "--Voila.port_retries=0",
        f"--Voila.ip={HOST}",
        "--no-browser",
        "--strip_sources=True",
        "--progressive_rendering=True",
        # Pass each pattern separately (the list-literal form is deprecated in traitlets 5 and
        # also triggers an invalid-escape SyntaxWarning when it eval's the list string).
        # Voila matches these against the path in the operating system's own form (XHR\84.html on Windows, XHR/84.html
        # elsewhere), so the separator is matched by [^A-Za-z0-9_] rather than '/' (a '/' pattern gave 403 on every Windows link).
        '--VoilaConfiguration.file_allowlist=outputs[^A-Za-z0-9_].*[.](csv|xlsx|svg|html)$',
        '--VoilaConfiguration.file_allowlist=XHR[^A-Za-z0-9_].*',
        '--VoilaConfiguration.file_allowlist=NSDDD_Topic_Search_guide_v4[.]0[.]pdf$',     # the user guide linked from the search page
    ]
    if SHOW_TRACEBACKS_ENABLED:
        cmd.append("--show_tracebacks=True")
    if token:
        cmd.append(f"--Voila.token={token}")
    return cmd


def access_token() -> str:
    """NSDDD_VOILA_TOKEN=1 (for computers that several people log in to): a random token for this run, so other users of
    the machine cannot open the search page. The browser opens with it and keeps a cookie. Off by default, so bookmarks of
    http://127.0.0.1:8867 keep working; the page only ever listens on this computer (127.0.0.1)."""
    if os.environ.get("NSDDD_VOILA_TOKEN") != "1":
        return ""
    import secrets
    return secrets.token_urlsafe(24)


def open_browser(url: str):
    """Open the app URL using a platform-appropriate method."""
    try:
        if os.name == "nt":
            os.startfile(url)  # type: ignore[attr-defined]
            return
    except Exception:
        pass

    import webbrowser

    try:
        webbrowser.open(url)
    except Exception:
        pass


def open_browser_delayed(url: str, delay_seconds: float = 3.0):
    """Open the browser after a short delay without blocking server startup."""
    def _open():
        open_browser(url)

    timer = threading.Timer(delay_seconds, _open)
    timer.daemon = True
    timer.start()


def wait_for_server(url: str, timeout_seconds: float = 20.0) -> bool:
    """Poll until the local server responds or timeout expires."""
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as resp:
                if resp.status < 500:
                    return True
        except Exception:
            time.sleep(0.5)
    return False


def ensure_widget_comms_ok(py: str) -> None:
    """Disable JupyterLab extensions that break voila's widget comm layer.
    jupyter-collaboration's docprovider/collaboration extensions raise a federated-module error
    in voila ("Shared module @jupyterlab/statusbar doesn't exist"), which leaves all widgets
    (incl. the Search buttons) unresponsive. Best-effort + idempotent."""
    # Scope changes to this app and avoid repeating JupyterLab subprocesses.
    marker = Path(os.environ['JUPYTER_CONFIG_DIR']) / 'widget_comms_fixed'
    if marker.exists():
        return
    # Ask the interpreter that runs Voila, which may not be the one running this launcher.
    probe = ("import sys; from importlib.util import find_spec as f; "
             "sys.exit(0 if f('jupyter_collaboration') or f('jupyter_docprovider') else 1)")
    if subprocess.run([py, "-c", probe], capture_output=True).returncode != 0:
        return
    marker.parent.mkdir(parents=True, exist_ok=True)
    for ext in ("@jupyter/docprovider-extension", "@jupyter/collaboration-extension"):
        try:
            subprocess.run([py, "-m", "jupyter", "labextension", "disable", ext],
                           capture_output=True, text=True, timeout=15, check=True)
        except Exception:
            return
    marker.touch()


def main():
    parser = argparse.ArgumentParser(description="Launch NSDDD search interface")
    global PORT, URL
    parser.add_argument("--low-power", action="store_true", help="Use two CPU threads, optional charts/exports and a smaller clustering limit")
    parser.add_argument("--detach", action="store_true", help="Start in background, open browser, then exit")
    parser.add_argument("--no-update", action="store_true", help="Skip the check for a new version and for new data on this run")
    parser.add_argument("--restarted", action="store_true", help=argparse.SUPPRESS)   # set by restart_self: the program was just updated, so skip only that check
    parser.add_argument("--update", action="store_true", help="Install an available update (updates are otherwise only announced)")
    parser.add_argument("--no-data-update", action="store_true", help="Skip the check for new data on this run")
    parser.add_argument("--update-only", action="store_true", help="Check for and install an update, then exit without starting the app")
    args = parser.parse_args()

    cwd = Path(__file__).parent

    if args.update_only:
        before, data_before = local_version(cwd), local_data_version(cwd)
        with update_lock(cwd) as may_update:
            if may_update:
                maybe_update(cwd, False, apply=True, ask=False)      # the user asked for this update
                sync_requirements(cwd)
                maybe_update_data(cwd, apply=True)
        print(f"Program version before: {before or 'unknown'}; now: {local_version(cwd) or 'unknown'}")
        print(f"Data version before: {data_before or 'unknown'}; now: {local_data_version(cwd) or 'unknown'}")
        return

    with update_lock(cwd) as may_update:
        updated = may_update and maybe_update(cwd, args.no_update or args.restarted, apply=args.update, ask=not args.update)
    if updated:
        restart_self()                           # after the lock is released: the restarted launcher takes it again
    if not args.no_update:
        with update_lock(cwd) as may_update:
            if may_update:
                sync_requirements(cwd)
    if data_update_wanted(args):
        with update_lock(cwd) as may_update:
            if may_update:
                maybe_update_data(cwd, apply=True)       # data lives outside git, so it is always safe to update
    if not data_is_whole(cwd):
        print("❌ NSDDD did not start: a data update was cut off, and the search index and the document pages may not match.")
        print("   Close every other NSDDD window and start NSDDD again. If this message comes back, run the installer again.")
        raise SystemExit(1)
    try:
        import usage_ping                         # anonymous once-a-day start-up count; see usage_ping.py and the README
        usage_ping.ping_once_a_day(cwd, local_version(cwd))
    except Exception:
        pass

    if args.no_update or args.restarted:
        os.environ['NSDDD_AUTO_UPDATE'] = '0'
    if args.low_power:
        os.environ['NSDDD_LOW_POWER'] = '1'
    from _library.runtime import configure_runtime
    configure_runtime()
    os.environ['JUPYTER_CONFIG_DIR'] = str(cwd / '.jupyter')
    PORT = choose_port(PORT)
    URL = f'http://{HOST}:{PORT}'
    os.environ['NSDDD_VOILA_BASE_URL'] = URL

    py = find_python()
    ensure_widget_comms_ok(py)
    token = access_token()
    cmd = build_voila_command(py, token)
    open_url = f"{URL}/?token={token}" if token else URL

    if args.detach:
        log_path = cwd / "launch.log"
        log_file = open(log_path, "a", encoding="utf-8")
        log_file.write(f"\n=== Launch at {time.strftime('%Y-%m-%d %H:%M:%S')} ===\n")
        log_file.flush()
        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd),
            start_new_session=True,
            stdout=log_file,
            stderr=subprocess.STDOUT,
        )
        if wait_for_server(URL, timeout_seconds=20.0):
            open_browser(open_url)
            sys.exit(0)

        rc = proc.poll()
        if rc is not None:
            print(f"NSDDD failed to start. See launch.log for details. (exit code {rc})")
            sys.exit(1)

        print("NSDDD started, but the browser did not open automatically.")
        print(f"Open {URL} manually if needed.")
        sys.exit(0)

    print("NSDDD Search Interface")
    print(f"  URL : {URL}")
    print("  Stop: Ctrl+C")
    print("  Note: browser may show 'server not found' for a few seconds.")
    print("  Please be patient and wait for the server to be ready.")
    print()

    if token:
        print(f"  Access: this run uses a private link (NSDDD_VOILA_TOKEN=1): {open_url}")
    open_browser_delayed(open_url, delay_seconds=3.0)

    try:
        subprocess.run(cmd, cwd=str(cwd))
    except KeyboardInterrupt:
        print("\nServer stopped.")


if __name__ == "__main__":
    main()
