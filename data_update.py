"""Data updates for the NSDDD 4.0 pre-release.

New documents and corrections reach an installed copy as a new *data version* on the project's GitHub data release
(tag data-4.0-pre). The release carries a small file, data_version.json, listing each data zip with its SHA-256.
Each start compares it with the data on this computer and downloads only the zips that changed. Everything is
downloaded, checked and unpacked into a temporary folder before any installed file is touched.

Standard library only. Programs: launch.py (checks at start-up), install.py (checks each download against this
manifest and records the version after a fresh install), publish_data_release.py (the editor's tool that builds data_version.json)."""
import hashlib, http.client, json, os, shutil, ssl, time, zipfile
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen as _urlopen

OWNER, REPO, TAG = 'andrewneal78', 'NSDDD_v4.0_installer', 'data-4.0-pre'
BASE_URL = os.environ.get('NSDDD_DATA_BASE_URL') or f'https://github.com/{OWNER}/{REPO}/releases/download/{TAG}/'
MANIFEST, STATE = 'data_version.json', 'DATA_STATE.json'
SIG_SUFFIX = '.minisig'      # data_version.json.minisig: the editor's signature over data_version.json (release_signing.py)
HEADERS = {'User-Agent': 'NSDDD-4.0-DataUpdate'}
NETWORK_ERRORS = (HTTPError, URLError, TimeoutError, ConnectionError, http.client.HTTPException, ssl.SSLError, OSError)

# Every copy installed before data versions existed holds exactly this data.
BASELINE_VERSION = '2026.10.12.1'
BASELINE_FILES = {
    'model_files.zip': '874f82f4085b57a4ba06de891eb08ec1a2e782e00f541ab9a53cfee6693c568e',
    'encoder_model.zip': '10d4c31e29eb8c0248dd2806087075afb4c828c2c810c5e0fe070c92165dd147',
    'metadata.zip': 'c0394d9990395e4ec526f253e226f6533452fa1fca9f574b540ebe88f87963a1',
    'label_model.zip': '77bc65a477274c1df43ca382365c3de13a9435f795a191070105ff9aeacb4797',
    'viewer_pages.zip': '6c33594e4d9feb16637e5f3379609b85f3874eeab7fa463567580f0fa45356a7',
}
# zip name -> (where it unpacks, how). 'merge' replaces the files it contains; 'replace' swaps the whole folder.
# '@XHR' is the viewer-pages folder next to the app; everything else is under the data folder.
TARGETS = {
    'model_files.zip': ('model', 'merge'),
    'encoder_model.zip': ('model/qwen3-embedding-0.6b', 'replace'),
    'metadata.zip': ('metadata', 'merge'),
    'label_model.zip': ('model/label_model', 'replace'),
    'viewer_pages.zip': ('@XHR', 'replace'),
}


def urlopen(request, timeout):
    """urlopen that falls back to the certifi bundle when the system store lacks GitHub's root certificate."""
    try:
        return _urlopen(request, timeout=timeout)
    except URLError as e:
        if not isinstance(getattr(e, 'reason', None), ssl.SSLError):
            raise
        try:
            import certifi
        except ImportError:
            raise e
        return _urlopen(request, timeout=timeout, context=ssl.create_default_context(cafile=certifi.where()))


def is_newer(remote, local):
    def key(v):
        return [int(p) if p.isdigit() else 0 for p in str(v).strip().split('.')]
    return bool(remote) and key(remote) > key(local)


def locate(app_dir):
    """(data folder, viewer-pages folder) for this install, or (None, None) when it is not set up."""
    app_dir = Path(app_dir)
    try:
        cfg = json.loads((app_dir / 'install_config.json').read_text(encoding='utf-8'))
        raw = cfg.get('install_path')
        if not raw:
            return None, None
        p = Path(raw)
        data = (p if p.is_absolute() else (app_dir / p)).resolve()
    except Exception:
        return None, None
    return (data, app_dir / 'XHR') if data.is_dir() else (None, None)


def read_state(data_dir):
    try:
        s = json.loads((Path(data_dir) / STATE).read_text(encoding='utf-8'))
        return s.get('version', BASELINE_VERSION), dict(s.get('files', {}))
    except Exception:
        return BASELINE_VERSION, {}


def write_state(data_dir, version, files, notes=''):
    tmp = Path(data_dir) / (STATE + '.tmp')
    tmp.write_text(json.dumps({'version': version, 'files': files, 'notes': notes}, indent=2), encoding='utf-8')
    tmp.replace(Path(data_dir) / STATE)


LAST_MANIFEST_PROBLEM = ''


def fetch_manifest(timeout=15):
    """The data release's current data_version.json, or None when it cannot be read or its signature does not verify.

    The manifest lists the SHA-256 of every data zip, so its signature (data_version.json.minisig, made with the editor's
    release key) covers the data itself: nothing is downloaded on the word of an unsigned manifest. When the result is
    None, LAST_MANIFEST_PROBLEM says why (empty when the release simply could not be reached)."""
    global LAST_MANIFEST_PROBLEM
    LAST_MANIFEST_PROBLEM = ''
    try:
        with urlopen(Request(BASE_URL + MANIFEST, headers=HEADERS), timeout) as r:
            raw = r.read()
        with urlopen(Request(BASE_URL + MANIFEST + SIG_SUFFIX, headers=HEADERS), timeout) as r:
            sig = r.read().decode('utf-8', errors='replace')
    except HTTPError as e:
        if e.code == 404:
            LAST_MANIFEST_PROBLEM = 'the data release has no signature file'
        return None
    except Exception:
        return None
    try:
        import release_signing
        comment = release_signing.verify_minisign(raw, sig)
        m = json.loads(raw.decode('utf-8'))
    except Exception:
        comment, m = None, {}
    if comment is None:
        LAST_MANIFEST_PROBLEM = 'the data release signature does not verify'
        return None
    if not (m.get('data_version') and isinstance(m.get('files'), dict)) or not comment.endswith(f"version {m['data_version']}"):
        LAST_MANIFEST_PROBLEM = 'the signed data manifest is not the version it claims'
        return None
    return m


def pending(app_dir, manifest):
    """(changed zips, local version) for an installed copy. Zips that are not installed here (such as the optional
    heading model) are left alone."""
    data_dir, xhr_dir = locate(app_dir)
    if data_dir is None:
        return [], ''
    version, have = read_state(data_dir)
    if not is_newer(manifest['data_version'], version):
        return [], version
    changed = []
    for name, info in manifest['files'].items():
        if name not in TARGETS:
            continue
        sub, _ = TARGETS[name]
        target = xhr_dir if sub == '@XHR' else data_dir / sub
        if not target.is_dir():
            continue
        if info.get('sha256') != have.get(name, BASELINE_FILES.get(name)):
            changed.append(name)
    return changed, version


def _download(name, size, sha, dest, log):
    for attempt in range(1, 8):
        have = dest.stat().st_size if dest.exists() else 0
        if have > size:
            dest.unlink()
            have = 0
        if have < size:
            headers = dict(HEADERS)
            if have:
                headers['Range'] = f'bytes={have}-'
            try:
                with urlopen(Request(BASE_URL + name, headers=headers), 60) as r:
                    if have and getattr(r, 'status', 206) == 200:
                        have = 0
                    with open(dest, 'ab' if have else 'wb') as f:
                        last = time.time()
                        while True:
                            block = r.read(1 << 20)
                            if not block:
                                break
                            f.write(block)
                            if time.time() - last > 5:
                                log(f'      {dest.stat().st_size / size:.0%} of {size / 1e6:,.0f} MB')
                                last = time.time()
            except NETWORK_ERRORS as e:
                log(f'      interrupted ({e}); retrying ({attempt} of 7)...')
                time.sleep(3)
                continue
        if dest.exists() and dest.stat().st_size == size:
            h = hashlib.sha256()
            with open(dest, 'rb') as f:
                for block in iter(lambda: f.read(1 << 20), b''):
                    h.update(block)
            if h.hexdigest() == sha:
                return True
            log(f'      {name} arrived damaged; downloading it again...')
            dest.unlink()
    return False


# The swap covers every changed zip together: either all of them are in place, or all the old files are back. The list of
# files being replaced is written down first, so that a start after a crash or power cut can put the old files back.
JOURNAL = 'DATA_UPDATE_IN_PROGRESS.json'


def _remove(path):
    path = Path(path)
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    elif path.exists() or path.is_symlink():
        path.unlink()


def _plan(stages, data_dir, xhr_dir):
    """[(new item, installed item, where the old one is kept)] for every staged zip."""
    plan = []
    for name, stage in stages:
        sub, mode = TARGETS[name]
        target = xhr_dir if sub == '@XHR' else Path(data_dir) / sub
        if mode == 'merge':
            target.mkdir(parents=True, exist_ok=True)
            plan += [(item, target / item.name, target / (item.name + '.upd_old')) for item in stage.iterdir()]
        else:
            plan.append((stage, target, target.with_name(target.name + '.old')))
    return plan


def _undo(data_dir):
    """Put every old file back from the journal. Raises when one cannot be moved; the journal then stays."""
    path = Path(data_dir) / JOURNAL
    for e in reversed(json.loads(path.read_text(encoding='utf-8'))):
        dest, keep = Path(e['dest']), Path(e['keep'])
        if keep.exists() or keep.is_symlink():
            _remove(dest)
            os.replace(keep, dest)
        elif not e['had']:
            _remove(dest)
    path.unlink()


def recover(app_dir, log=print):
    """Finish undoing a data update that was interrupted. True when the installed data is one complete version."""
    data_dir, _ = locate(app_dir)
    if data_dir is None or not (data_dir / JOURNAL).exists():
        return True
    try:
        _undo(data_dir)
        log('  A data update was interrupted earlier; the previous data has been put back.')
        return True
    except Exception as e:
        log(f'  A data update was interrupted and the previous data could not be put back ({e}).')
        return False


def _swap_all(stages, data_dir, xhr_dir, record):
    """Swap in every staged zip and call record(); on any failure put every old file back and raise."""
    plan = _plan(stages, data_dir, xhr_dir)
    for _, dest, keep in plan:
        if dest.exists() or dest.is_symlink():
            _remove(keep)              # left by an update that had finished
    # The version record is put back with the data: a computer that stopped just after record() used to start with the old data
    # under the new version number, and was never offered the update again (second audit 2026-12-23, G11).
    state = Path(data_dir) / STATE
    state_keep = state.with_name(state.name + '.upd_old')
    _remove(state_keep)
    had_state = state.exists()
    if had_state:
        shutil.copy2(state, state_keep)
    journal = Path(data_dir) / JOURNAL
    part = journal.with_suffix('.tmp')
    part.write_text(json.dumps([{'dest': str(d), 'keep': str(k), 'had': d.exists() or d.is_symlink()} for _, d, k in plan]
                               + [{'dest': str(state), 'keep': str(state_keep), 'had': had_state}]), encoding='utf-8')
    os.replace(part, journal)
    try:
        for _, dest, keep in plan:     # fails at once on a file a running copy of NSDDD holds open, before anything new is in
            if dest.exists() or dest.is_symlink():
                os.replace(dest, keep)
        for new, dest, _ in plan:
            shutil.move(str(new), str(dest))
        record()
    except BaseException:
        _undo(data_dir)
        raise
    journal.unlink()                   # from here the new data is complete
    for keep in [k for _, _, k in plan] + [state_keep]:
        try:
            _remove(keep)
        except OSError:
            pass


def _catalogue(data_dir):
    """(documents, countries) from the installed index, or None when unreadable."""
    try:
        model = Path(data_dir) / 'model'
        return (json.loads((model / 'documents_dict.json').read_text(encoding='utf-8')),
                json.loads((model / 'countries_dict.json').read_text(encoding='utf-8')))
    except Exception:
        return None


def _title(doc_id, info):
    name = str(info.get('name') or doc_id)
    return name[len(doc_id) + 1:] if name.startswith(str(doc_id) + ' ') else name


def describe_changes(before, after):
    """What a data update added or removed, from the catalogues before and after (None when either is unknown)."""
    if not before or not after:
        return {}
    docs0, ctry0 = before
    docs1, ctry1 = after
    def label(i):
        d = docs1[i]
        return {'id': i, 'title': _title(i, d), 'type': d.get('type', ''), 'year': str(d.get('year', ''))}
    added = sorted((i for i in docs1 if i not in docs0), key=lambda i: (len(str(i)), str(i)))
    removed = sorted((i for i in docs0 if i not in docs1), key=lambda i: (len(str(i)), str(i)))
    def cname(c, k):
        v = c.get(k)
        return (v.get('country') or v.get('short_name') or k) if isinstance(v, dict) else (v or k)
    return {'documents_added': [label(i) for i in added],
            'documents_removed': [{'id': i, 'title': _title(i, docs0[i])} for i in removed],
            'countries_added': sorted(cname(ctry1, k) for k in ctry1 if k not in ctry0)}


def apply(app_dir, manifest, changed, log=print):
    """Download, check, unpack, then swap in the changed zips. Returns a dict (version, plus the documents and
    countries added or removed) on success, or False. All zips are swapped in together: when anything fails, every
    installed file is put back."""
    data_dir, xhr_dir = locate(app_dir)
    if data_dir is None or not changed or not recover(app_dir, log):
        return False
    need = sum(int(manifest['files'][n].get('size', 0)) for n in changed)
    free = shutil.disk_usage(data_dir).free
    if free < need * 2.2:
        log(f'  Not enough free disk space for the data update (needs about {need * 2.2 / 1e9:.1f} GB, {free / 1e9:.1f} GB free).')
        return False
    tmp = data_dir / '_update'
    shutil.rmtree(tmp / 'stage', ignore_errors=True)
    tmp.mkdir(parents=True, exist_ok=True)
    stages = []
    before = _catalogue(data_dir)
    try:
        for i, name in enumerate(changed, 1):
            info = manifest['files'][name]
            log(f'  [{i} of {len(changed)}] {name} ({int(info["size"]) / 1e6:,.0f} MB)')
            zpath = tmp / name
            if not _download(name, int(info['size']), info['sha256'], zpath, log):
                log(f'  Could not download {name}; the data is unchanged.')
                return False
            stage = tmp / 'stage' / name
            with zipfile.ZipFile(zpath) as z:
                z.extractall(stage)
            stages.append((name, stage))
        version, have = read_state(data_dir)
        have.update({name: manifest['files'][name]['sha256'] for name, _ in stages})
        state = data_dir / STATE
        was = state.read_bytes() if state.exists() else None

        def record():
            try:
                write_state(data_dir, manifest['data_version'], have, manifest.get('notes', ''))
            except BaseException:
                if was is None:
                    state.unlink(missing_ok=True)
                else:
                    state.write_bytes(was)
                raise
        _swap_all(stages, data_dir, xhr_dir, record)
        return dict(describe_changes(before, _catalogue(data_dir)), version=manifest['data_version'])
    except Exception as e:
        if (data_dir / JOURNAL).exists():
            log(f'  The data update stopped part-way ({e}) and the previous data could not be put back.')
        else:
            log(f'  The data update did not finish ({e}); the data is unchanged or was restored.')
        return False
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def record_current(data_dir, verified=None, manifest=None):
    """After a fresh install: note which data version was just downloaded (never replaces a record).

    verified: {zip name: SHA-256} of the archives this install checked. The version is recorded only when every one
    of them matches `manifest` (the one the install checked against); otherwise nothing is written, and the next start
    treats the data as the baseline and updates it. Returns True when a record was written."""
    data_dir = Path(data_dir)
    if (data_dir / STATE).exists():
        return False
    m = manifest or fetch_manifest()
    if not m:
        return False
    published = {n: i.get('sha256') for n, i in m['files'].items() if n in TARGETS and n != 'viewer_pages.zip'}
    if verified is not None and any(published.get(n) != h for n, h in verified.items()):
        return False
    write_state(data_dir, m['data_version'], dict(published, **(verified or {})), m.get('notes', ''))
    return True
