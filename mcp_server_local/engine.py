#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Engine loader for the NSDDD v4.0 search system (multilingual Qwen3-Embedding-0.6B, 256 dimensions).

Executes the engine cells of document_metadata_search_voila.ipynb in a plain
Python namespace, so the MCP server uses exactly the same search code as the
Voila interface (single source of truth — no drift between notebook and
server). UI cells (loading widget, interface display, optional-init stub) are
skipped; IPython magics and top-level display calls are stripped.

All public functions redirect stdout to stderr: the notebook code prints
status messages, and stdout must stay clean for the MCP stdio protocol.
"""

import __future__
import json
import os
import re
import sys
import threading
import typing
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import guidance as _guidance

INSTALLER_ROOT = Path(__file__).resolve().parent.parent
NOTEBOOK_PATH = INSTALLER_ROOT / 'document_metadata_search_voila.ipynb'
OUTPUTS_DIR = INSTALLER_ROOT / 'outputs'

_ns: Optional[Dict[str, Any]] = None
_model_ready = False
_lock = threading.Lock()

# Cells containing these markers are UI-only and are not executed
_EXCLUDE_MARKERS = ('_loading_widget', 'Initialize model (optional')
# IPython cell/line magics
_MAGIC_RE = re.compile(r'^\s*%{1,2}[A-Za-z]\S*.*$', re.M)
# Top-level UI calls that must not run outside the notebook
_UI_CALL_RE = re.compile(r'^(inject_app_favicon\(\)|display\(.*\))\s*$', re.M)


def load_namespace() -> Dict[str, Any]:
    """Execute the notebook's engine cells once; return the namespace."""
    global _ns
    if _ns is not None:
        return _ns

    with _lock:
        if _ns is not None:
            return _ns

        nb = json.loads(NOTEBOOK_PATH.read_text(encoding='utf-8'))
        sources = []
        for cell in nb['cells']:
            if cell.get('cell_type') != 'code':
                continue
            src = ''.join(cell['source'])
            if any(marker in src for marker in _EXCLUDE_MARKERS):
                continue
            src = _MAGIC_RE.sub('', src)
            src = _UI_CALL_RE.sub('', src)
            sources.append(src)

        # In Jupyter, cell 0's `from __future__ import annotations` persists to
        # later cells; plain exec compiles each cell separately, so the flag
        # must be applied to every cell or annotations would be evaluated.
        future_flags = __future__.annotations.compiler_flag

        # Exec into a real registered module: dataclasses (and pickling)
        # resolve cls.__module__ through sys.modules
        import types
        module = types.ModuleType('nsddd_notebook_engine')
        sys.modules['nsddd_notebook_engine'] = module
        ns = module.__dict__
        # Defensive: typing names used by the notebook without import
        ns.update({
            'Any': typing.Any, 'Dict': typing.Dict, 'List': typing.List,
            'Optional': typing.Optional, 'Set': typing.Set,
            'Tuple': typing.Tuple, 'Union': typing.Union,
        })
        prev_cwd = os.getcwd()
        os.chdir(INSTALLER_ROOT)  # the notebook resolves data paths from cwd
        try:
            with redirect_stdout(sys.stderr):
                for i, src in enumerate(sources):
                    code = compile(src, f'<nsddd-notebook-cell-{i}>', 'exec',
                                   future_flags)
                    exec(code, ns)
        finally:
            os.chdir(prev_cwd)

        _ns = ns
        return ns


# Files that make up the search index. The notebook loads ids, language labels and alignments into memory once but reads
# segment text from segments.sqlite on demand, so an index rebuilt under a running server gives silent mismatches (German
# segments labelled 'en', empty text, no semantic hits). The engine therefore reloads when these change on disk.
INDEX_FILES = ('segments.sqlite', 'encoded_segments.json', 'alignment_dict.json', 'alignment_anchor.json',
               'documents_dict.json', 'countries_dict.json', 'segment_encodings_metadata.json',
               'segment_encodings.f16.memmap')
INDEX_SETTLE_SECONDS = 90        # a file written this recently means a rebuild may still be running
_index_sig: Optional[tuple] = None


def _index_signature(ns: Dict[str, Any]) -> Optional[tuple]:
    """((name, mtime_ns, size), ...) of the index files, or None when the notebook has no MODEL_PATH."""
    root = ns.get('MODEL_PATH')
    if root is None:
        return None
    sig = []
    for name in INDEX_FILES:
        try:
            st = (Path(root) / name).stat()
        except OSError:
            continue
        sig.append((name, st.st_mtime_ns, st.st_size))
    return tuple(sig)


def _reload_if_index_changed(ns: Dict[str, Any]) -> None:
    """Drop the in-memory model when the index files changed since it was loaded. Waits out a rebuild in progress."""
    global _index_sig, _model_ready
    if _index_sig is None or ns.get('MODEL_DICT') is None:
        return
    sig = _index_signature(ns)
    if sig is None or sig == _index_sig:
        return
    import time
    newest = max((m for _, m, _ in sig), default=0) / 1e9
    if time.time() - newest < INDEX_SETTLE_SECONDS:
        raise RuntimeError('The search index is being updated. Wait a minute and try again.')
    print('Search index changed on disk since it was loaded: reloading.', file=sys.stderr)
    ns['MODEL_DICT'] = None          # initialize_model() then reads every file again (the encoder is unchanged and kept)
    _model_ready = False
    _index_sig = None


def ensure_loaded(semantic=True) -> Dict[str, Any]:
    """Load data first; keyword/Boolean operations do not load the encoder. Reloads if the index changed on disk."""
    global _model_ready, _index_sig
    ns = load_namespace()
    with _lock:
        _reload_if_index_changed(ns)
        with redirect_stdout(sys.stderr):
            model_dict, encoder = ns['initialize_model'](load_encoder=semantic)
        if model_dict is None:
            raise RuntimeError(f"Model failed to load: {ns.get('MODEL_LOAD_ERROR')}")
        if semantic and encoder is None:
            raise RuntimeError(f"Encoder failed to load: {ns.get('ENCODER_LOAD_ERROR')}")
        if _index_sig is None:
            _index_sig = _index_signature(ns)      # taken after a successful load, so a failed load is retried
        _model_ready = True              # reported by the HTTP API's / and /health
    return ns


def _make_filters(ns: Dict[str, Any], filters: Optional[Dict]) -> Any:
    f = ns['MetadataFilters']()
    if filters:
        for key, value in filters.items():
            if not hasattr(f, key):
                raise ValueError(f'Unknown filter field: {key}')
            if isinstance(getattr(f, key), list) and isinstance(value, str):
                value = [value]             # 'FRA' would otherwise be read as the countries F, R and A
            if key == 'doc_numbers':        # numbers or ranges such as "100-110"; the assistant may send numbers or text
                text = ' '.join(str(v) for v in (value if isinstance(value, (list, tuple)) else [value]))
                bad = ns['_CC'].unusable_document_numbers(text)
                if bad:                     # never fall back to searching every document
                    raise ValueError('doc_numbers must be document numbers or ranges such as "100-110"; cannot use: ' + ', '.join(bad))
                value = ns['_CC'].parse_document_numbers(text)
            elif key in ('year_min', 'year_max') and value is not None:
                try:
                    value = int(value)
                except (TypeError, ValueError):
                    raise ValueError(f'{key} must be a whole year, not {value!r}')
            setattr(f, key, value)
    return f


def _check(name: str, value: Any, lo: float, hi: Optional[float] = None, optional: bool = False) -> None:
    """Refuse a number outside the range the search page itself allows, instead of looping or slicing from the end."""
    if value is None and optional:
        return
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < lo or (hi is not None and value > hi):
        raise ValueError(f'{name} must be a number from {lo:g}' + (f' to {hi:g}' if hi is not None else ' upwards') + f', not {value!r}')


def _truncate(text: str, limit: int) -> str:
    if text and len(text) > limit:
        return text[:limit] + '…'
    return text or ''


def _multilingual_fields(ns: Dict[str, Any], segment_id: str,
                         context_chars: int) -> Dict[str, Any]:
    """v4.0 cross-lingual enrichment for one segment id.

    The notebook (Qwen3-Embedding-0.6B, multilingual) stores per-segment ``lang`` and a
    document-level ``alignment_dict``/``alignment_anchor``. Original-language
    segments have ids of the form ``{prefix}/o/{n}``; English ``{prefix}/{n}``.
    These helpers live in the notebook namespace, so the MCP server stays in
    lock-step with the Voilà UI. Absent (pre-v4.0 notebooks) → empty enrichment.
    """
    seg_lang = ns.get('_seg_lang')
    if seg_lang is None:                       # pre-multilingual notebook
        return {}

    lang = seg_lang(segment_id)
    label_map = ns.get('LANG_LABEL', {})
    is_original = '/o/' in str(segment_id)

    seg_nums = ns.get('_seg_nums')
    segment_number = (seg_nums([segment_id])[0] if seg_nums else
                      str(segment_id).split('/')[-1])

    out: Dict[str, Any] = {
        'language': lang,
        'language_label': label_map.get(lang, lang.upper()),
        'is_original_language': is_original,
        'segment_number': segment_number,
    }

    # Official bilingual pair (the government's own English edition and its own edition in another language): both
    # sides are official editions, the English is the edition of record, and the two are aligned by meaning. Say so,
    # with the catalogue note, instead of leaving the caller to read the English as a translation.
    prefix = str(segment_id).split('/')[0]
    is_official = ns.get('_is_official_pair')
    official = bool(is_official and is_official(prefix))

    def _edition(code: str) -> str:
        if code == 'en':
            return 'official English edition'
        return 'official ' + ns['_orig_lang_name'](prefix, code) + ' edition'

    if official:
        out['edition'] = _edition('en' if not is_original else lang)
        out['document_note'] = ns['_official_pair_note'](prefix)
    # A reader must be able to tell a machine translation and an unverified scan from the government's own words.
    warnings = []
    if ns.get('_is_machine_translation') and ns['_is_machine_translation'](prefix):
        warnings.append('The English is a machine translation, not an official one: quote the original language, or say so.')
    if ns.get('_unverified_scan') and ns['_unverified_scan'](prefix):
        warnings.append('Unverified scan: read by machine from page images, with known reading errors. Check the PDF before quoting.')
    if warnings:
        out['text_warning'] = ' '.join(warnings)

    # Aligned counterpart in the other language. _aligned_other returns
    # (text, label, lang, flag, other_ids); flag '' none, 'low' weak link,
    # 'doc' the whole document's alignment is unreliable. When flagged, the
    # notebook suppresses the (possibly wrong) counterpart text — we mirror that
    # but still report the flag so the caller knows alignment was uncertain.
    aligned_other = ns.get('_aligned_other')
    if aligned_other is not None:
        text, _label, other_lang, flag, other_ids = aligned_other(segment_id)
        nums = (ns['_seg_nums'](other_ids) if other_ids and ns.get('_seg_nums')
                else [])
        if text:
            out['counterpart'] = {
                'language': other_lang,
                'language_label': label_map.get(other_lang, other_lang.upper()),
                'text': _truncate(text, context_chars * 4),
                'segment_ids': list(other_ids),
                'segment_numbers': nums,
            }
            if official:
                out['counterpart']['edition'] = _edition('en' if is_original else other_lang)
        else:
            out['counterpart'] = None
        if flag:
            out['alignment_flag'] = flag      # 'low' or 'doc'
    return out


def _format_response(results: List[Any], cluster_info: Dict, result_limit: int,
                     context_chars: int = 400,
                     ns: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    formatted = []
    for r in sorted(results, key=lambda x: x.score, reverse=True)[:result_limit]:
        row = {
            'segment_id': r.segment_id,
            'score': round(float(r.score), 3),
            'text': r.text,
            'context_before': _truncate(r.context_before, context_chars),
            'context_after': _truncate(r.context_after, context_chars),
            'document': r.document_name,
            'country': r.country,
            'iso': r.country_iso,
            'year': r.year,
            'doc_type': r.doc_type,
            'cluster_id': r.cluster_id,
            'cluster_name': r.cluster_name,
            'region': r.region,
            'income_group': r.income_group,
            'freedom_status': r.freedom_status,
            'aid_status': getattr(r, 'oda_status', ''),
            'vdem_regime': getattr(r, 'vdem_regime', ''),
            'vdem_electoral_democracy': (getattr(r, 'vdem', None) or {}).get('v2x_polyarchy'),
            'vdem_liberal_democracy': (getattr(r, 'vdem', None) or {}).get('v2x_libdem'),
            'vdem_year': getattr(r, 'vdem_year', None),
        }
        if ns is not None:
            row.update(_multilingual_fields(ns, r.segment_id, context_chars))
        formatted.append(row)

    cluster_summary = []
    cluster_dict = cluster_info.get('cluster_dict', {}) if cluster_info else {}
    names = cluster_info.get('cluster_names', {}) if cluster_info else {}
    for cid, indices in cluster_dict.items():
        if cid == 'singletons':
            continue
        cluster_summary.append({
            'cluster_id': cid,
            'name': names.get(cid, ''),
            'example': (cluster_info.get('cluster_examples') or {}).get(cid, ''),
            'size': len(indices),
        })
    cluster_summary.sort(key=lambda c: c['size'], reverse=True)

    return {
        'num_results': len(results),
        'num_clusters': cluster_info.get('num_clusters', 0) if cluster_info else 0,
        'num_singletons': cluster_info.get('num_singletons', 0) if cluster_info else 0,
        'clusters': cluster_summary,
        'clustering_note': cluster_info.get('clustering_note') if cluster_info else None,
        'countries': sorted({r.country_iso for r in results if r.country_iso}),
        'year_range': ([min(r.year for r in results if r.year),
                        max(r.year for r in results if r.year)]
                       if any(r.year for r in results) else None),
        'results': formatted,
    }


def fuzzy_available() -> bool:
    """Whether fuzzy keyword matching can run (needs rapidfuzz or fuzzywuzzy). Loads the notebook cells if needed."""
    return bool(load_namespace().get('FUZZY_AVAILABLE'))


def _export(ns, key: str, results, cluster_info, cfg, file_stem: Optional[str] = None) -> List[str]:
    written = ns['export_search_results'](
        {key: results}, {key: cluster_info}, cfg,
        output_dir=str(OUTPUTS_DIR), enable_export=True, file_stem=file_stem,
        iterative_names=True                      # time-stamped names, so a repeated export never overwrites an earlier one
    )
    return [str(p) for p in (written or [])]


def semantic_search(query: str,
                    search_threshold: float = 0.70,
                    cluster_threshold: float = 0.78,
                    context_window: int = 1,
                    max_results: Optional[int] = None,
                    filters: Optional[Dict] = None,
                    export: bool = False,
                    export_format: str = 'xlsx',
                    export_name: Optional[str] = None,
                    result_limit: int = 20,
                    count_passages_once: bool = True) -> Dict[str, Any]:
    """Semantic search via the notebook's run_similarity_search."""
    _check('search_threshold', search_threshold, 0.5, 1.0)
    _check('cluster_threshold', cluster_threshold, 0.5, 1.0)
    _check('context_window', context_window, 0, 5)
    _check('result_limit', result_limit, 1)
    _check('max_results', max_results, 1, optional=True)
    ns = ensure_loaded()
    with redirect_stdout(sys.stderr):
        cfg = ns['SearchConfig'](
            topics=[query],
            search_threshold=search_threshold,
            cluster_threshold=cluster_threshold,
            context_window=context_window,
            max_results_per_topic=max_results,
            filters=_make_filters(ns, filters),
            export_format=export_format,
            count_passages_once=count_passages_once,
        )
        results, cluster_info = ns['run_similarity_search'](
            query, cfg, ns['MODEL_DICT'], ns['ENCODER']
        )
        export_paths: List[str] = []
        if export and results:
            export_paths = _export(ns, query, results, cluster_info, cfg, file_stem=export_name)

    response = _format_response(results, cluster_info, result_limit, ns=ns)
    _guidance.annotate(response, (r.score for r in results))
    if not results and (cluster_info or {}).get('no_results'):      # say why nothing came back, and what a lower threshold would give
        response['no_results_reason'] = cluster_info['no_results']
    response.update({
        'query': query,
        'search_threshold': search_threshold,
        'pairs_merged': cluster_info.get('pairs_merged', 0),
        'cluster_threshold': cluster_threshold,
        'context_window': context_window,
        'filters': filters or {},
        'export_paths': export_paths,
    })
    return response


def keyword_search(keyword: str,
                   smart_boundaries: bool = True,
                   match_inside_words: bool = False,
                   fuzzy_matching: bool = False,
                   fuzzy_threshold: int = 80,
                   context_window: int = 1,
                   filters: Optional[Dict] = None,
                   export: bool = False,
                   export_format: str = 'xlsx',
                   export_name: Optional[str] = None,
                   result_limit: int = 20,
                   count_passages_once: bool = True) -> Dict[str, Any]:
    """Exact/fuzzy keyword search via the notebook's run_keyword_search."""
    _check('fuzzy_threshold', fuzzy_threshold, 50, 100)
    _check('context_window', context_window, 0, 5)
    _check('result_limit', result_limit, 1)
    ns = ensure_loaded(semantic=False)
    with redirect_stdout(sys.stderr):
        cfg = ns['SearchConfig'](
            topics=[keyword],
            keyword_search=True,
            smart_boundaries=smart_boundaries,
            match_inside_words=match_inside_words,
            fuzzy_matching=fuzzy_matching,
            fuzzy_threshold=fuzzy_threshold,
            context_window=context_window,
            filters=_make_filters(ns, filters),
            export_format=export_format,
            count_passages_once=count_passages_once,
        )
        results, cluster_info = ns['run_keyword_search'](keyword, cfg, ns['MODEL_DICT'])
        export_paths: List[str] = []
        if export and results:
            export_paths = _export(ns, keyword, results, cluster_info, cfg, file_stem=export_name)

    response = _format_response(results, cluster_info, result_limit, ns=ns)
    response.update({
        'keyword': keyword,
        'smart_boundaries': smart_boundaries,
        'match_inside_words': match_inside_words,
        'fuzzy_matching': fuzzy_matching,
        'pairs_merged': cluster_info.get('pairs_merged', 0),
        'context_window': context_window,
        'filters': filters or {},
        'export_paths': export_paths,
    })
    return response


def boolean_search(query: str,
                   scoring: str = 'match_count',
                   match_inside_words: bool = False,
                   context_window: int = 1,
                   filters: Optional[Dict] = None,
                   export: bool = False,
                   export_format: str = 'xlsx',
                   export_name: Optional[str] = None,
                   result_limit: int = 20,
                   count_passages_once: bool = True) -> Dict[str, Any]:
    """Boolean keyword search (AND, OR, NOT, brackets, "phrases", * and ? wildcards) via the notebook's run_boolean_search."""
    _check('context_window', context_window, 0, 5)
    _check('result_limit', result_limit, 1)
    ns = ensure_loaded(semantic=False)
    if scoring not in ('match_count', 'avg_score', 'max_score'):
        return {'error': f"scoring must be 'match_count', 'avg_score' or 'max_score', not {scoring!r}"}
    try:    # the notebook function prints a parse error and returns nothing; say so in the reply instead
        from _library.boolean_parser import BooleanQueryParser
        BooleanQueryParser().parse(query)
    except Exception as e:  # noqa: BLE001
        return {'error': f'Could not parse the Boolean query: {e}',
                'syntax': 'AND (&), OR (|), NOT (!) only after AND, brackets, "exact phrase", wildcards * and ?; '
                          'example: (cyber* OR digital) AND "critical infrastructure" AND NOT terrorism'}
    with redirect_stdout(sys.stderr):
        cfg = ns['SearchConfig'](
            topics=[query],
            boolean_mode=True,
            boolean_scoring=scoring,
            match_inside_words=match_inside_words,
            context_window=context_window,
            filters=_make_filters(ns, filters),
            export_format=export_format,
            count_passages_once=count_passages_once,
        )
        results, cluster_info = ns['run_boolean_search'](query, cfg, ns['MODEL_DICT'])
        export_paths: List[str] = []
        if export and results:
            export_paths = _export(ns, query, results, cluster_info, cfg, file_stem=export_name)

    response = _format_response(results, cluster_info, result_limit, ns=ns)
    response.update({
        'query': query,
        'search_type': 'boolean',
        'scoring': scoring,
        'match_inside_words': match_inside_words,
        'search_notes': ([f'{len(results)} segments match, a broad query. Only {result_limit} are returned. Narrow it with AND terms '
                          'or filters (regions, year_min, doc_types), or set export=true to save all of them to a file.']
                         if len(results) > 500 else []),
        'pairs_merged': cluster_info.get('pairs_merged', 0),
        'context_window': context_window,
        'filters': filters or {},
        'export_paths': export_paths,
    })
    return response


def filter_options() -> Dict[str, Any]:
    """Enumerate available values for every metadata filter field."""
    ns = load_namespace()
    metadata = ns['METADATA']
    doc_df = metadata['documents']

    def col(*candidates):
        for c in candidates:
            if c in doc_df.columns:
                return sorted({str(v) for v in doc_df[c].dropna().unique()})
        return []

    years = []
    for c in ('Year', 'year'):
        if c in doc_df.columns:
            years = [int(doc_df[c].min()), int(doc_df[c].max())]
            break

    return {
        'regions': sorted(metadata.get('unique_regions', [])),
        'subregions': sorted(metadata.get('unique_subregions', [])),
        'countries_iso3': sorted(set(metadata.get('regions', {}).keys())),
        'organizations': sorted(metadata.get('organizations', {}).keys()),
        'income_groups': sorted({g for s in metadata.get('income_history', {}).values() for g in s.values()}
                                or set(metadata.get('income_groups', {}).values())),
        'freedom_house_status': ['Free', 'Partly Free', 'Not Free'],
        'oda_status': sorted({v for h in metadata.get('aid_history', {}).values() for _y, v in h}
                             or set(metadata.get('oda_mapping', {}).values())),
        'vdem_regimes': ns['_CC'].REGIMES,
        'vdem_measures': [{'column': c, 'title': t, 'scale': s} for c, t, s in metadata.get('vdem_measures', [])],
        'small_states_groups': ['Small States', 'SSF', 'UN SIDS'],
        'huntington_civilizations': sorted(metadata.get('huntington_civilizations', [])),
        'doc_types': col('NSS/WP/DD', 'Type', 'type'),
        'year_range': years,
        'notes': ('Income group, Freedom House status, aid status and V-Dem are all taken for the year each document was published '
                  '(a document later than the data uses the data\'s last year). '
                  'doc_numbers takes document numbers or ranges, e.g. ["12", "100-110"]. '
                  'vdem_ranges is a list of {"measure": "v2x_polyarchy", "min": 0.5, "max": null}; vdem_measures lists the choices. '
                  'Within a filter field values are OR; across fields AND. '
                  'countries take ISO3 codes; most_recent_only (bool) keeps each '
                  "country's documents from its latest year only (all of them where several share it)."),
    }


def corpus_summary() -> str:
    """One-line corpus size for tool descriptions, read from the loaded data (empty if unavailable)."""
    try:
        ns = _ns
        md = ns['MODEL_DICT']
        years = filter_options()['year_range']
        span = f', {years[0]}–{years[1]}' if years else ''
        return (f"{len(md['documents_dict']):,} national security documents "
                f"({len(md['countries_dict']):,} countries and territories{span}, "
                f"{len(md['segments_dict']):,} segments)")
    except Exception:
        return 'national security documents'


def corpus_stats() -> Dict[str, Any]:
    """Corpus statistics (loads the model if not yet loaded)."""
    ns = ensure_loaded(semantic=False)
    md = ns['MODEL_DICT']

    # v4.0 cross-lingual: per-segment language breakdown + alignment coverage
    languages: Dict[str, int] = {}
    label_map = ns.get('LANG_LABEL', {})
    for seg in md['segments_dict'].values():
        lang = (seg or {}).get('lang', 'en') if isinstance(seg, dict) else 'en'
        languages[lang] = languages.get(lang, 0) + 1
    language_breakdown = [
        {'language': k, 'label': label_map.get(k, k.upper()), 'segments': v}
        for k, v in sorted(languages.items(), key=lambda kv: kv[1], reverse=True)
    ]
    alignment_dict = md.get('alignment_dict', {})

    stats = {
        'documents': len(md['documents_dict']),
        'countries': len(md['countries_dict']),
        'segments_total': len(md['segments_dict']),
        'segments_encoded': len(md['encoded_segments']),
        'embedding_shape': list(md['segment_encodings'].shape),
        'model_path': str(ns.get('MODEL_PATH', '')),
        'metadata_path': str(ns.get('BASE_PATH', '')),
        'outputs_dir': str(OUTPUTS_DIR),
        'languages': len(languages),
        'language_breakdown': language_breakdown,
        'documents_with_alignment': len(alignment_dict),
        'cross_lingual': bool(alignment_dict),
    }
    return stats
