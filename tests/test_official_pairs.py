"""Official bilingual pairs (editor's yes, 2026-12-16): the English edition of record leads and the other side is the
'Official {Language} edition'; translated documents keep 'original' / 'translation' labels exactly as before.

743 (Switzerland, catalogue note 'Official English edition and official German edition; ...') and 670 (South Korea,
Language 1 'English', no note: the fallback rule) are official pairs; 712 (Norway, 'English (Translated)') is not."""
import __future__
import ast
import json
import re
import sqlite3
import types
from contextlib import closing
from html import escape
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
NOTE_743 = ('Official English edition and official German edition; aligned by meaning, not sentence for sentence; '
            'the English is the edition of record')

NOTEBOOK_FUNCS = ['_doc_languages', '_orig_lang_name', '_native_note', '_is_official_pair', '_official_pair_note',
                  '_edition_label', '_english_label', '_matched_language', '_seg_lang', '_lang_badge', '_aligned_other',
                  '_seg_nums', '_collapse_pairs', '_voila_base', 'segment_links', 'segment_links_html', '_has_original',
                  '_catalogue_value', '_is_machine_translation', '_unverified_scan', '_num_tag', '_build_result_context_html', '_render_result_card']
NOTEBOOK_VARS = ['LANG_LABEL', 'MIN_ALIGN_SIM', 'MIN_DOC_ANCHOR', 'OFFICIAL_PAIR_NOTE', '_NATIVE_NOTES']


def _model_dict():
    docs = {'743': {'name': '743 Switzerland', 'languages': ['English (Official parallel)', 'German']},
            '670': {'name': '670 South Korea', 'languages': ['English', 'Korean']},
            '712': {'name': '712 Norway', 'languages': ['English (Translated)', 'Norwegian (Original)']}}
    langs = {'743': 'de', '670': 'ko', '712': 'no'}
    segs, align = {}, {}
    for p, lang in langs.items():
        segs[f'{p}/1'] = {'text': f'English sentence of {p}.', 'lang': 'en'}
        segs[f'{p}/o/1'] = {'text': f'Original sentence of {p}.', 'lang': lang}
        align[p] = [[[f'{p}/o/1'], [f'{p}/1'], 0.9]]
    return {'documents_dict': docs, 'segments_dict': segs, 'alignment_dict': align, 'alignment_anchor': {}}


def _notebook_ns(with_notes=True):
    nb = json.loads((ROOT / 'document_metadata_search_voila.ipynb').read_text(encoding='utf-8'))
    nodes = {}
    for cell in nb['cells']:
        src = ''.join(cell['source'])
        if '_aligned_other' not in src:
            continue
        for node in ast.parse(src.replace('%%capture', '', 1)).body:
            name = getattr(node, 'name', None) or (isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', None))
            if name in NOTEBOOK_FUNCS + NOTEBOOK_VARS:
                nodes[name] = node
    missing = set(NOTEBOOK_FUNCS + NOTEBOOK_VARS) - set(nodes)
    assert not missing, missing
    shown = []
    catalogue = pd.DataFrame({'File prefix': ['743', '670', '712'],
                              'Native edition note': [NOTE_743, None, None]})
    ns = {'re': re, 'os': __import__('os'), 'escape': escape, 'MODEL_DICT': _model_dict(),
          'METADATA': {'documents': catalogue if with_notes else catalogue[['File prefix']]},
          'display': lambda h: shown.append(h), 'HTML': lambda s: s, 'SearchResult': object, 'shown': shown}
    code = compile(ast.Module(list(nodes.values()), []), 'notebook_cells', 'exec',
                   flags=__future__.annotations.compiler_flag)
    exec(code, ns)
    return ns


def _card(ns, seg_id):
    r = types.SimpleNamespace(segment_id=seg_id, text=ns['MODEL_DICT']['segments_dict'][seg_id]['text'],
                              cluster_name='', cluster_id=None, context_before='', context_after='', score=0.8)
    ns['shown'].clear()
    ns['_render_result_card'](r, 'Result 1')
    return ns['shown'][0]


def _lead_and_beneath(html):
    lead = re.search(r'line-height: 1.6;">\s*(.*?)</p>', html, re.S).group(1)
    beneath = re.search(r'border-left:3px solid #bfe3cf.*?</div>', html, re.S).group(0)
    return lead, beneath


def test_official_pair_card_leads_with_english_and_names_the_other_official_edition():
    ns = _notebook_ns()
    for seg_id in ('743/1', '743/o/1'):            # whichever side matched, the English leads
        html = _card(ns, seg_id)
        lead, beneath = _lead_and_beneath(html)
        assert 'English sentence of 743.' in lead
        assert '<em>Official German edition:</em> ' in beneath and 'Original sentence of 743.' in beneath
        assert 'EN &middot; Official English edition' in html
        assert 'Official German edition</a>' in html and 'Official English edition</a>' in html
        assert '(original)' not in html and 'translat' not in html.lower()
    assert ns['_official_pair_note']('743') == NOTE_743


def test_official_pair_without_a_catalogue_note_uses_the_language_rule():
    ns = _notebook_ns(with_notes=False)
    assert ns['_is_official_pair']('670') and ns['_is_official_pair']('743') and not ns['_is_official_pair']('712')
    lead, beneath = _lead_and_beneath(_card(ns, '670/o/1'))
    assert 'English sentence of 670.' in lead and 'Official Korean edition:' in beneath
    assert ns['_official_pair_note']('670').startswith('Official English edition and official Korean edition;')


def test_translated_document_card_is_unchanged():
    ns = _notebook_ns()
    for seg_id in ('712/1', '712/o/1'):
        html = _card(ns, seg_id)
        lead, beneath = _lead_and_beneath(html)
        assert 'Original sentence of 712.' in lead                       # the original leads, as before
        assert '<em>English (translated):</em> English sentence of 712.' in beneath
        assert 'NO &middot; Norwegian (original)' in html
        assert 'Official' not in html
    # CSV 'Matched language' values are as before for both kinds of document
    assert ns['_matched_language']('712/o/1') == 'Norwegian (original)'
    assert ns['_matched_language']('712/1') == 'English (translated)'
    assert ns['_matched_language']('743/1') == 'English (official parallel)'


def test_collapse_keeps_the_english_card_of_an_official_pair_and_the_original_of_a_translation():
    ns = _notebook_ns()
    r = lambda sid: types.SimpleNamespace(segment_id=sid)
    kept = [x.segment_id for x in ns['_collapse_pairs']([r('743/1'), r('743/o/1'), r('712/1'), r('712/o/1')])]
    assert kept == ['743/1', '712/o/1']


def test_mcp_results_label_official_editions_and_carry_the_note():
    from mcp_server_local import engine
    ns = _notebook_ns()
    en = engine._multilingual_fields(ns, '743/1', 400)
    assert en['edition'] == 'official English edition' and en['document_note'] == NOTE_743
    assert en['counterpart']['edition'] == 'official German edition'
    orig = engine._multilingual_fields(ns, '743/o/1', 400)
    assert orig['edition'] == 'official German edition' and orig['counterpart']['edition'] == 'official English edition'
    for sid in ('712/1', '712/o/1'):                 # translated: today's fields only
        out = engine._multilingual_fields(ns, sid, 400)
        assert 'edition' not in out and 'document_note' not in out and 'edition' not in out['counterpart']


def test_generated_parallel_page_names_official_editions_and_shows_the_note_once(tmp_path):
    from _library.viewers import ensure_viewers
    model, dest, meta = tmp_path / 'model', tmp_path / 'XHR', tmp_path / 'metadata'
    model.mkdir(); meta.mkdir()
    md = _model_dict()
    (model / 'documents_dict.json').write_text(json.dumps(md['documents_dict']))
    (model / 'alignment_dict.json').write_text(json.dumps(md['alignment_dict']))
    pd.DataFrame({'File prefix': ['743', '670', '712'], 'Native edition note': [NOTE_743, '', '']}).to_csv(
        meta / 'document_metadata.csv', index=False)
    with closing(sqlite3.connect(model / 'segments.sqlite')) as con, con:
        con.execute('CREATE TABLE seg(id TEXT, text TEXT, doc TEXT, row INTEGER)')
        con.executemany('INSERT INTO seg VALUES (?,?,?,?)',
                        [(sid, v['text'], sid.split('/')[0], i) for i, (sid, v) in enumerate(md['segments_dict'].items())])
    ensure_viewers(model, dest)
    page = (dest / '743_bilingual.html').read_text(encoding='utf-8')
    assert '<th>Official English edition</th><th>Official German edition</th>' in page
    assert page.count(NOTE_743) == 1
    assert page.index('English sentence of 743.') < page.index('Original sentence of 743.')
    assert '<th>Official English edition</th><th>Official Korean edition</th>' in (dest / '670_bilingual.html').read_text()
    page = (dest / '712_bilingual.html').read_text(encoding='utf-8')
    assert '<th>Original</th><th>English</th>' in page and 'Official' not in page
    assert page.index('Original sentence of 712.') < page.index('English sentence of 712.')


def test_machine_translations_and_unverified_scans_are_labelled():
    """Second audit 2026-12-23, G10 and G04."""
    from mcp_server_local import engine
    ns = _notebook_ns()
    df = ns['METADATA']['documents']
    df['Text source'] = ['Official English edition', 'Official English edition', 'Machine translation']
    df['Text check'] = ['Words found in a reading of the PDF', 'Unverified scan: check the PDF', '']
    for seg_id in ('712/1', '712/o/1'):
        assert '<em>English (machine translation):</em>' in _card(ns, seg_id)
    assert ns['_matched_language']('712/1') == 'English (machine translation)'
    assert 'English (machine translation)' in ns['_lang_badge']('en', '712')
    assert 'Unverified scan' in _card(ns, '670/1') and 'Unverified scan' not in _card(ns, '743/1')
    assert 'machine translation' in engine._multilingual_fields(ns, '712/1', 400)['text_warning']
    assert 'Unverified scan' in engine._multilingual_fields(ns, '670/o/1', 400)['text_warning']
    assert 'text_warning' not in engine._multilingual_fields(ns, '743/1', 400)


def test_generated_pages_carry_the_machine_translation_and_scan_labels(tmp_path):
    from _library.viewers import ensure_viewers
    model, dest, meta = tmp_path / 'model', tmp_path / 'XHR', tmp_path / 'metadata'
    model.mkdir(); meta.mkdir()
    md = _model_dict()
    (model / 'documents_dict.json').write_text(json.dumps(md['documents_dict']))
    (model / 'alignment_dict.json').write_text(json.dumps(md['alignment_dict']))
    pd.DataFrame({'File prefix': ['743', '670', '712'], 'Native edition note': [NOTE_743, '', ''],
                  'Text source': ['Official English edition', 'Official English edition', 'Machine translation'],
                  'Text check': ['', 'Unverified scan: check the PDF', '']}).to_csv(meta / 'document_metadata.csv', index=False)
    with closing(sqlite3.connect(model / 'segments.sqlite')) as con, con:
        con.execute('CREATE TABLE seg(id TEXT, text TEXT, doc TEXT, row INTEGER)')
        con.executemany('INSERT INTO seg VALUES (?,?,?,?)',
                        [(sid, v['text'], sid.split('/')[0], i) for i, (sid, v) in enumerate(md['segments_dict'].items())])
    ensure_viewers(model, dest)
    page = lambda n: (dest / n).read_text(encoding='utf-8')
    assert 'Machine translation.' in page('712.html') and 'Machine translation.' not in page('712_original.html')
    assert '<th>English (machine translation)</th>' in page('712_bilingual.html')
    assert all('Unverified scan.' in page(n) for n in ('670.html', '670_original.html', '670_bilingual.html'))
    assert not any(w in page(n) for n in ('743.html', '743_bilingual.html') for w in ('Machine translation.', 'Unverified scan.'))
