"""Tests for the snippet manager."""

import re

from idlenext.services.snippets import manager as mgr_mod
from idlenext.services.snippets.manager import SnippetManager


def _default_prefixes():
    """Prefixes as declared in source, to detect silently shadowed defaults."""
    src = open(mgr_mod.__file__, encoding="utf-8").read()
    return re.findall(r'prefix="([^"]+)"', src)


def test_no_default_snippet_is_shadowed_by_duplicate_prefix():
    declared = _default_prefixes()
    assert len(declared) == len(set(declared)), "duplicate default prefix"
    assert len(SnippetManager().get_all_snippets()) == len(declared)


def test_dict_comprehension_reachable():
    m = SnippetManager()
    assert m.get_snippet("dictc").name == "Dict comprehension"
    assert m.get_snippet("dc").name == "Dataclass"


def test_every_default_snippet_expands_consistently():
    m = SnippetManager()
    for s in m.get_all_snippets():
        e = m.expand(s, indent="  ")
        assert 0 <= e.final_position <= len(e.text)
        for ts in e.tab_stops:
            assert e.text[ts.start:ts.end] == ts.placeholder, s.prefix
        assert [t.index for t in e.tab_stops] == sorted(t.index for t in e.tab_stops)


def test_expand_indents_continuation_lines_and_tracks_positions():
    m = SnippetManager()
    e = m.expand(m.get_snippet("if"), indent="  ")
    assert e.text == "if condition:\n      pass"
    assert e.tab_stops[0].placeholder == "condition" and e.tab_stops[0].start == 3
    assert e.final_position == len(e.text)
