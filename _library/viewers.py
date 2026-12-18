"""Generate absent document viewers from the installed SQLite texts and alignments.

Existing supplied viewers are preserved. Generation streams one document at a time.
"""
import csv
import json
import re
import sqlite3
from contextlib import closing
from html import escape
from pathlib import Path

STYLE = '''<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<style>body{font:18px/1.6 system-ui;max-width:1200px;margin:30px auto;padding:0 20px}p{scroll-margin:30px}
.target{background:#fff3a6}table{width:100%;table-layout:fixed}td{vertical-align:top;padding:10px;overflow-wrap:anywhere}
</style></head><body>'''
SCRIPT = '''<script>const id=new URLSearchParams(location.search).get('segment');
const el=document.getElementById(id);if(el){el.classList.add('target');el.scrollIntoView({block:'center'});}</script></body></html>'''


OFFICIAL_PAIR_NOTE = 'Official English edition and official'   # start of the catalogue note for official pairs


def _native_notes(model_dir):
    """{prefix: 'Native edition note'} from the installed catalogue (empty when it has no such column)."""
    path = Path(model_dir).parent / 'metadata' / 'document_metadata.csv'
    try:
        with path.open(encoding='utf-8-sig', newline='') as f:
            return {str(r.get('File prefix') or '').split('.')[0]: (r.get('Native edition note') or '').strip()
                    for r in csv.DictReader(f)}
    except (OSError, csv.Error):
        return {}


def _other_language(info):
    for lang in (info.get('languages') or [])[1:]:
        name = re.sub(r'\s*\(original\)\s*$', '', str(lang), flags=re.I).strip()
        if name and 'english' not in name.lower():
            return name
    return 'other-language'


def official_pair_note(info, note, has_original):
    """The catalogue note when the document is an official pair (official English edition of record and an official
    edition in another language), else ''. Without a note: Language 1 'English' or 'English (Official parallel)' and an
    original-language text. Translated documents are never official pairs."""
    if note:
        return note if note.startswith(OFFICIAL_PAIR_NOTE) else ''
    langs = info.get('languages') or []
    if has_original and langs and str(langs[0]).strip().lower() in ('english', 'english (official parallel)'):
        return (OFFICIAL_PAIR_NOTE + ' ' + _other_language(info) + ' edition; aligned by meaning, not sentence for '
                'sentence; the English is the edition of record')
    return ''


def ensure_viewers(model_dir, destination):
    model_dir, destination = Path(model_dir), Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    docs = json.loads((model_dir / 'documents_dict.json').read_text(encoding='utf-8'))
    notes = _native_notes(model_dir)
    align = json.loads((model_dir / 'alignment_dict.json').read_text(encoding='utf-8'))
    created = 0
    with closing(sqlite3.connect((model_dir / 'segments.sqlite').resolve().as_uri() + '?mode=ro', uri=True)) as con:
        original_docs = {r[0] for r in con.execute("SELECT DISTINCT doc FROM seg WHERE id LIKE '%/o/%'")}
        for doc, info in docs.items():
            if not str(doc).isdigit():
                raise ValueError('Invalid document ID in viewer filename')
            variants = [(f'{doc}.html', False)]
            if doc in original_docs:
                variants.append((f'{doc}_original.html', True))
            for filename, original in variants:
                path = destination / filename
                if path.is_file() and path.stat().st_size:
                    continue
                with path.with_suffix('.tmp').open('w', encoding='utf-8') as f:
                    f.write(STYLE + '<h1>' + escape(info.get('name', doc)) + '</h1>')
                    for sid, text in con.execute('SELECT id,text FROM seg WHERE doc=? ORDER BY row', (doc,)):
                        if ('/o/' in sid) == original:
                            f.write(f'<p id="{escape(sid.rsplit("/",1)[1], quote=True)}">{escape(text)}</p>\n')
                    f.write(SCRIPT)
                path.with_suffix('.tmp').replace(path)
                created += 1
            path = destination / f'{doc}_bilingual.html'
            if doc not in align or (path.is_file() and path.stat().st_size):
                continue
            texts = dict(con.execute('SELECT id,text FROM seg WHERE doc=?', (doc,)))
            def paragraph(sid, prefix):
                return f'<p id="{prefix}{escape(sid.rsplit("/",1)[1], quote=True)}">{escape(texts.get(sid, ""))}</p>'
            official = official_pair_note(info, notes.get(str(doc), ''), doc in original_docs)
            # An official pair shows the English edition of record first and names both sides as official editions.
            row = ((lambda o, e: '<tr><td>' + e + '</td><td>' + o + '</td></tr>') if official else
                   (lambda o, e: '<tr><td>' + o + '</td><td>' + e + '</td></tr>'))
            with path.with_suffix('.tmp').open('w', encoding='utf-8') as f:
                f.write(STYLE + '<h1>' + escape(info.get('name', doc)) + '</h1>')
                if official:
                    f.write('<p class="note">' + escape(official) + '</p><table><thead><tr><th>Official English edition</th><th>Official ' +
                            escape(_other_language(info)) + ' edition</th></tr></thead><tbody>')
                else:
                    f.write('<table><thead><tr><th>Original</th><th>English</th></tr></thead><tbody>')
                seen = set()
                for original, english, *_ in align[doc]:
                    f.write(row(''.join(paragraph(s, 'o') for s in original), ''.join(paragraph(s, 'e') for s in english)))
                    seen.update(original + english)
                # Preserve any unaligned sentences too, including deep links.
                for sid in texts.keys() - seen:
                    f.write(row(paragraph(sid, 'o') if '/o/' in sid else '', paragraph(sid, 'e') if '/o/' not in sid else ''))
                f.write('</tbody></table>' + SCRIPT)
            path.with_suffix('.tmp').replace(path)
            created += 1
    return created
