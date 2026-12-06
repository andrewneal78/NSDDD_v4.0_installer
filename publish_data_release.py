"""Editor's tool: publish a new data version of NSDDD 4.0 so installed copies update themselves.

Put the data zips that changed (any of model_files.zip, encoder_model.zip, metadata.zip, label_model.zip,
viewer_pages.zip) in a folder, then:

    python publish_data_release.py --dir DATA_ZIPS --version 2026.11.02.1 --notes "Added 12 documents from 2026." [--xhr XHR_FOLDER] [--upload]

--xhr builds viewer_pages.zip from the viewer-pages folder. Without --upload it only writes data_version.json
and prints what it would upload. The manifest lists every zip, so zips not in the folder keep the hash of the
current release. Installed copies download only the zips whose hash changed. Version numbers must increase."""
import argparse, hashlib, json, re, subprocess, sys, zipfile
from pathlib import Path

import data_update as du


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def forbidden_in_zip(path):
    """Reasons a data zip must not be published: private paragraph-layer data (experimental, not for users).
    Looks for para_encodings* files, and in segments.sqlite (header pages hold the schema) a `para` table,
    the seg_para / para_pid indexes or a `para` column on `seg`. Returns a list of strings, empty when clean."""
    problems = []
    with zipfile.ZipFile(path) as z:
        for n in z.namelist():
            if Path(n).name.startswith('para_encodings'):
                problems.append(f'{Path(path).name}: contains {n}')
            if Path(n).name == 'segments.sqlite':
                with z.open(n) as f:
                    head = f.read(1 << 20)
                if not head.startswith(b'SQLite format 3'):
                    problems.append(f'{Path(path).name}: {n} is not a SQLite file')
                    continue
                if re.search(rb'CREATE TABLE "?para"?\s*\(', head):
                    problems.append(f'{Path(path).name}: {n} has a para table')
                if re.search(rb'CREATE INDEX (seg_para|para_pid)\b', head):
                    problems.append(f'{Path(path).name}: {n} has a paragraph index (seg_para / para_pid)')
                m = re.search(rb'CREATE TABLE "?seg"?\s*\(([^)]*)\)', head)
                if m and re.search(rb'[,(]\s*"?para"?\s', m.group(1)):
                    problems.append(f'{Path(path).name}: {n} has a seg.para column')
    return problems


def build_viewer_zip(xhr, out):
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in sorted(Path(xhr).glob('*.html')):
            z.write(p, p.name)


def published_manifest():
    """The live data_version.json. Tries the same URL the installed copies use, then `gh release download` (the GitHub
    API route works on networks where the release-download URL answers 504, as on the editor's Mac on 2026-11-09).
    Stops when neither works: guessing the baseline could publish a manifest that undoes the current release."""
    m = du.fetch_manifest()
    if m:
        return m
    r = subprocess.run(['gh', 'release', 'download', du.TAG, '-p', du.MANIFEST, '-O', '-', '--repo', f'{du.OWNER}/{du.REPO}'],
                       capture_output=True, text=True)
    if r.returncode == 0:
        try:
            m = json.loads(r.stdout)
            if m.get('data_version') and isinstance(m.get('files'), dict):
                print('Read the live manifest through gh (the release-download URL did not answer).')
                return m
        except ValueError:
            pass
    sys.exit('Cannot read the live data_version.json (URL and gh both failed): ' + (r.stderr.strip() or 'unreadable manifest')
             + '\nFix the connection or `gh auth login`, then run again.')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--dir', required=True, help='folder holding the changed data zips')
    ap.add_argument('--version', required=True)
    ap.add_argument('--notes', default='')
    ap.add_argument('--xhr', help='viewer-pages folder: builds viewer_pages.zip in --dir')
    ap.add_argument('--upload', action='store_true')
    ap.add_argument('--key', default='release', help='signing key name in ~/.config/nsddd/ (see release_signing.py)')
    a = ap.parse_args()
    folder = Path(a.dir)
    folder.mkdir(parents=True, exist_ok=True)
    if a.xhr:
        build_viewer_zip(a.xhr, folder / 'viewer_pages.zip')

    current = published_manifest()
    if not du.is_newer(a.version, current['data_version']):
        sys.exit(f'Version {a.version} is not newer than the published {current["data_version"]}.')
    files = {n: dict(i) for n, i in current['files'].items()}
    for n, h in du.BASELINE_FILES.items():
        files.setdefault(n, {'sha256': h, 'size': 0})
    changed = []
    for name in du.TARGETS:
        p = folder / name
        if p.is_file():
            bad = forbidden_in_zip(p)
            if bad:
                sys.exit('Refusing to publish: private paragraph data found.\n  ' + '\n  '.join(bad) +
                         '\nBuild the zip from a copy of segments.sqlite with the para table, its indexes and seg.para removed (then VACUUM).')
            files[name] = {'sha256': sha256(p), 'size': p.stat().st_size}
            changed.append(name)
    if not changed:
        sys.exit('No data zips found in ' + str(folder))
    for n, i in files.items():
        if not i.get('size'):
            sys.exit(f'{n} has no recorded size: put it in the folder too, once.')
    manifest = {'data_version': a.version, 'notes': a.notes, 'files': files}
    mpath = folder / du.MANIFEST
    mpath.write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    # Installed copies (data_update.fetch_manifest) take no data update whose manifest signature does not verify.
    import release_signing as rs
    seed, key_id, _ = rs.load_key(a.key)
    data = mpath.read_bytes()
    sig = rs.sign_minisign(seed, key_id, data, f'NSDDD data version {a.version}')
    if rs.verify_minisign(data, sig) is None:
        sys.exit(f'The signature made with key {a.key!r} does not verify against release_signing.TRUSTED_KEYS.')
    spath = folder / (du.MANIFEST + du.SIG_SUFFIX)
    spath.write_text(sig, encoding='utf-8')
    print('Changed:', ', '.join(changed), '\nManifest:', mpath, '(signed)')
    # data_version.json and its signature go last, so no installed copy sees the new manifest before the zips it lists
    cmd = ['gh', 'release', 'upload', du.TAG, *[str(folder / n) for n in changed], str(spath), str(mpath), '--clobber', '--repo', f'{du.OWNER}/{du.REPO}']
    if not a.upload:
        print('Not uploaded. To publish, run:\n  ' + ' '.join(cmd))
        return
    subprocess.run(cmd, check=True)
    print('Published data version', a.version)


if __name__ == '__main__':
    main()
