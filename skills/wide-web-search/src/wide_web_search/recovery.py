"""Recover title evidence obscured by broad, conflicting subject classes."""

from __future__ import annotations

import re
from collections import defaultdict

from .model import term_key

_HAN = re.compile(r"[\u3400-\u9fff]")
_WORD = re.compile(r"[a-z]{2,}")
_GAP = re.compile(r"[\s\-‐‑‒–—]+")
_UNSAFE = {
    "ambiguous_translation", "digest", "acronym", "ambiguous_label", "metadata_title",
    "profile_path", "bare_label",
    "negated_title", "analogy", "quoted_compound", "disambiguation", "navigation",
}
_NAME = re.compile(r"[a-z0-9\u3400-\u9fff]+(?:[\s·\-‐‑‒–—]+[a-z0-9\u3400-\u9fff]+)*")
_QUERY_SYNTAX = re.compile(r"\b(?:AND|OR|NOT)\b|(?:^|\s)-|[:|*()]")
_DIRECTORY = re.compile(
    r"\b(?:archives|lyrics|fanlisting|definition and meaning|blu-ray|word game)\b"
    r"|小说网|小說網|博彩|投注|歌词|歌詞|企业名录|企業名錄"
)
_WORK = re.compile(
    r"(?:电影|電影|歌曲|单曲|單曲|小说|小說|专辑|專輯)\s*《[^》]+》"
    r"|[”」』](?:企业|企業|服务|服務|创业|創業|游戏|遊戲)*(?:平台|品牌|公司)"
    r"|\bp\d+\s+(?:short|full)\s+ver\b"
)


def _headline(row):
    # News feeds commonly append the publisher to every title. Its name
    # alone cannot prove that the article is about the query.
    title = term_key(row["title"])
    publisher = term_key(row.get("publisher", ""))
    if publisher and title.endswith(publisher):
        before = title.removesuffix(publisher)
        if not before or before.endswith((" ", "-", "–", "—", "|")):
            title = before.rstrip(" -–—|")
    return title


def _pattern(term):
    # Hyphenation, word spacing and simple plurals are common
    # variants of multiword terms. Keep ASCII token boundaries intact.
    body = r"[\s\-‐‑‒–—]+".join(map(re.escape, _GAP.split(term)))
    if term[0].isascii() and term[0].isalnum():
        body = "(?<![a-z0-9])" + body
    if term[-1].isascii() and term[-1].isalnum():
        if len(term.split()) > 1 and re.search(r"[a-z]{3}[a-rt-z]$", term):
            body += "s?"
        body += "(?![a-z0-9])"
    return re.compile(r"(?<!without )(?<!non-)" + body)


def _split_phrases(names):
    # For an unsegmented Chinese phrase, require *all* of its characters,
    # in order, with at least two consecutive characters on each side.
    for term in names:
        if re.fullmatch(r"[\u3400-\u9fff]{4,12}", term):
            for cut in range(2, len(term) - 1):
                yield re.compile(term[:cut] + r".{1,18}" + term[cut:])


def _abbreviations(names, rows, titles):
    # Chinese headlines can omit an internal modifier or a final class
    # character. Preserve both ends for internal cuts, and keep at least
    # three characters. Never turn a short name into a single bigram.
    variants = set()
    for name in names:
        term = name.rsplit("·", 1)[-1]
        if re.fullmatch(r"[\u3400-\u9fff]{5,12}", term):
            variants.add(term[:-1])
            for cut in range(1, len(term) - 2):
                # Removing a whole internal pair from a three-part phrase
                # can silently drop its defining subject. Only drop a pair
                # at a single-character boundary or in a longer phrase.
                for n in (1,) if len(term) == 6 and cut == 2 else (1, 2):
                    if cut + n <= len(term) - 2:
                        variants.add(term[:cut] + term[cut + n:])
    # Abbreviations are speculative. Require recurrence in different
    # headlines from different outlets; copies alone do not qualify.
    trusted = set()
    for short in variants:
        attribution, examples = set(), set()
        for row, title in zip(rows, titles, strict=True):
            if short in title and not any(name in title for name in names):
                attribution.add(term_key(row.get("publisher") or row["host"]))
                examples.add(title)
                if len(attribution) >= 2 and len(examples) >= 2:
                    trusted.add(short)
                    break
    return trusted


def _paired_terms(names, rows, titles):
    """Learn context for three-part Chinese queries from direct headlines.

    Require all three parts in a reordered title, or two adjacent parts plus
    a distinct expression also seen in a directly matching headline. Never
    use inferred matches as training data.
    """
    for name in names:
        if not re.fullmatch(r"[\u3400-\u9fff]{6}", name):
            continue
        parts = (name[:2], name[2:4], name[4:])
        if len(set(parts)) != 3:
            continue
        witnesses = defaultdict(set)
        for row, headline in zip(rows, titles, strict=True):
            if name not in headline or "news" not in row.get("categories", ()):
                continue
            outlet = term_key(row.get("publisher") or row["host"])
            for strand in re.findall(r"[\u3400-\u9fff]+", headline.replace(name, " ")):
                for pos in range(len(strand) - 1):
                    word = strand[pos:pos + 2]
                    if word not in name:
                        witnesses[word].add(outlet)
        yield parts, {word for word, outlets in witnesses.items() if len(outlets) >= 2}


def _paired_match(title, pairs):
    for (start, middle, end), context in pairs:
        if start in title and middle in title and (
            end in title or any(t in title for t in context)
        ):
            return True
    return False


def _supported_subjects(topic, rows, features, titles):
    # A qualified query can have a much shorter subject in headlines.
    # Allow a shortened match only when the original, aligned headings
    # establish the subject on multiple hosts before any recoveries.
    if " " not in topic:
        return set()
    subject = {t for t in topic.split() if len(t) >= 4 and t.isalpha()}
    hosts = defaultdict(set)
    for row, f, title in zip(rows, features, titles, strict=True):
        if (
            f["heading"] and row["focus"]["level"] == "primary" and not f["site"]
            and not f.get("ambiguous_translation")
        ):
            for word in _WORD.findall(title):
                if word in subject:
                    hosts[word].add(row["host"])
    return {k for k, v in hosts.items() if len(v) >= 3}


def recover(cfg, terms, results, data, active):
    """Promote a weak result at most to related. Never change its source score."""
    if not active or not results or not any(r["focus"]["level"] == "other" for r in results):
        return 0
    if _QUERY_SYNTAX.search(cfg.topic):
        return 0
    topic = term_key(cfg.topic)
    names = tuple(dict.fromkeys(
        s for s in (topic, *terms) if 2 <= len(s) <= 120 and _NAME.fullmatch(s) and not s.isdigit()
    ))
    if not names:
        return 0
    labels = [(_pattern(s), len(_HAN.findall(s)) >= 3 or len(_WORD.findall(s)) >= 2)
              for s in names]
    split = tuple(_split_phrases(names))
    titles = [_headline(row) for row in results]
    short = _abbreviations(names, results, titles)
    pairs = tuple(_paired_terms(names, results, titles))
    supported = _supported_subjects(topic, results, data, titles)
    recovered = 0
    for r, f, title in zip(results, data, titles, strict=True):
        focus = r["focus"]
        if focus["level"] != "other" or not title or _UNSAFE.intersection(focus["signals"]):
            continue
        if (
            focus.get("lead_only") or f["index"] or f.get("ambiguous_translation") or f["compound"]
            or f["site"] or f["catalog"] or f["glossary"]
            or r.get("match_type") == "link_only" or _DIRECTORY.search(title)
            or (_WORK.search(title) and "culture" not in active)
        ):
            continue
        categories = r.get("categories", ())
        article = "news" in categories or "papers" in categories
        hits = [long for pattern, long in labels if pattern.search(title)]
        # A lone surname or place name is especially prone to collisions.
        if (
            hits and not any(hits) and not _HAN.search(title)
            and focus["sense"] in {"people", "places"}
            and re.search(r"\b[A-Z][a-z]+ [A-Z][a-z]+\b", r["title"].split(" - ")[0])
            and not re.search(r"\d", title)
        ):
            continue
        if any(hits) and (
            article or focus["sense"] not in {"culture", "media", "places"}
        ):
            signal = "topic_phrase"
        elif (
            article and hits and (focus["sense"] != "culture" or _HAN.search(title))
            and len(title) >= 7
        ):
            signal = "topic_headline"
        elif article and any(pattern.search(title) for pattern in split):
            signal = "split_phrase"
        elif "news" in categories and _paired_match(title, pairs):
            signal = "paired_terms"
        elif article and any(term in title for term in short):
            signal = "short_phrase"
        elif (
            f["heading"] and not hits and supported.intersection(_WORD.findall(title))
            and (article or "books" in categories or "web" in categories)
            and focus["sense"] != "culture"
            # A series of proper names can be nothing more than tags.
            and not re.fullmatch(r"(?:[A-Z][a-z]+ ){2,}[A-Z][a-z]+", r["title"].split(" - ")[0])
        ):
            signal = "supported_subject"
        else:
            continue
        focus["level"] = "related"
        focus["recovered"] = True
        focus["signals"].append(signal)
        # Preserve the ordering penalty for the conflicting class. A rescued
        # result should not displace strong primary evidence.
        r["display_score"] *= 1.6
        recovered += 1
    return recovered
