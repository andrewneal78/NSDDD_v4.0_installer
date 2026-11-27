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


def apply_zip_update(cwd: Path, remote_version: str) -> bool:
    try:
        with tempfile.TemporaryDirectory(prefix="nsddd_update_") as td:
            tmp = Path(td)
            zip_path = tmp / "update.zip"

            with _open_url(ZIP_URL, HTTP_TIMEOUT_SECONDS) as resp, open(zip_path, "wb") as out:
                last = time.time()
                while True:
                    block = resp.read(1 << 20)
                    if not block:
                        break
                    out.write(block)
                    if time.time() - last > 5:
                        print(f"  ...downloading ({zip_path.stat().st_size / 1e6:,.0f} MB so far)", flush=True)
                        last = time.time()

            extract_dir = tmp / "extract"
            extract_dir.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(extract_dir)

            roots = [p for p in extract_dir.iterdir() if p.is_dir()]
            if not roots:
                print("⚠️  Update failed: could not find extracted root directory.")
                return False

            overlay_tree(roots[0], cwd)
            if remote_version:
                write_local_version(cwd, remote_version)

        print("✓ Download-install update applied.")
        return True
    except Exception as e:
        print(f"⚠️  Download-install update failed: {e}")
        return False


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


def maybe_update_data(cwd: Path, apply: bool = True) -> bool:
    """Download new documents and other data changes published on the data release. Returns True when installed.

    A failed or offline check never stops NSDDD from starting. NSDDD_AUTO_DATA_UPDATE=0 only announces."""
    try:
        import data_update
        manifest = data_update.fetch_manifest()
        if not manifest:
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


def maybe_update(cwd: Path, no_update: bool, apply: bool = False) -> bool:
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
    if apply:
        print("  Installing it now. Keep this window open.")
    print("=" * 62)
    if apply:
        if apply_zip_update(cwd, remote):
            write_update_notice(cwd, local_label, remote)
            print(f"  NSDDD has been updated to version {remote}.")
            return True
        print("  The update could not be installed. NSDDD will start with the current version.")
        return False
    print("ℹ️  Not installed. To update, run:  python launch.py --update")
    return False


def data_update_wanted(args) -> bool:
    """False when the user asked to skip updates (--no-update) or the data check (--no-data-update) on this run."""
    return not (args.no_data_update or args.no_update)


def restart_self():
    """Run the updated launcher as a child process (os.execv on Windows would detach and end the start script early)."""
    print("↻ Restarting with the updated files...")
    rc = subprocess.call([sys.executable, str(Path(__file__)), "--restarted"] + [a for a in sys.argv[1:] if a not in ("--update", "--no-update", "--restarted")])
    sys.exit(rc)


def build_voila_command(py: str) -> list[str]:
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
    return cmd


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
                maybe_update(cwd, False, apply=True)
                maybe_update_data(cwd, apply=True)
        print(f"Program version before: {before or 'unknown'}; now: {local_version(cwd) or 'unknown'}")
        print(f"Data version before: {data_before or 'unknown'}; now: {local_data_version(cwd) or 'unknown'}")
        return

    with update_lock(cwd) as may_update:
        updated = may_update and maybe_update(cwd, args.no_update or args.restarted, apply=args.update)
    if updated:
        restart_self()                           # after the lock is released: the restarted launcher takes it again
    if data_update_wanted(args):
        with update_lock(cwd) as may_update:
            if may_update:
                maybe_update_data(cwd, apply=True)       # data lives outside git, so it is always safe to update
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
    cmd = build_voila_command(py)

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
            open_browser(URL)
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

    open_browser_delayed(URL, delay_seconds=3.0)

    try:
        subprocess.run(cmd, cwd=str(cwd))
    except KeyboardInterrupt:
        print("\nServer stopped.")


if __name__ == "__main__":
    main()
