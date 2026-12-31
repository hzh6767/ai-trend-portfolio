"""Local bilingual nearest-centroid ranking. Never discard a URL or infer verification."""

from __future__ import annotations

import math
import re
from collections import Counter
from urllib.parse import parse_qsl, unquote, urlsplit

from .model import term_key
from .recovery import recover

# Small, inspectable seed documents. Shared terms (e.g. technology) get lower
# weight. The second pass learns additional associations from this run only.
_SEEDS = {
    "business": (
        "company corporation inc ltd corp multinational manufacturer brand computer "
        "technology device products hardware smartphone mobile phone laptop tablet processor "
        "chip silicon electronics earnings revenue stock market launch retailer automotive cars "
        "公司 企业 企業 集团 集團 品牌 科技 产品 產品 手机 手機 电脑 電腦 发布 發表 智能 "
        "数码 數位 设备 裝置 芯片 晶片 处理器 處理器 财报 財報 营收 營收 股价 股價 汽车 汽車"
    ),
    "nature": (
        "animal mammal wildlife species habitat bird reptile snake edible tree plant "
        "fruit crop orchard juice food farming agriculture botanical recipe nutrition "
        "cultivar harvest garden organic stem calyx vegetable seed yeast forest grain diet "
        "水果 果实 果實 果树 果樹 果汁 果园 果園 果属 果屬 果族 植物 乔木 喬木 品种 品種 营养 營養 "
        "种植 種植 农业 農業 栽培 采收 採收 食物 食品 食谱 食譜 热量 熱量 动物 動物 物种 物種 哺乳 爬行"
    ),
    "software": (
        "programming language software operating system developer repository source code "
        "framework compiler library package runtime database kernel script documentation "
        "编程 編程 开发 開發 程式 语言 語言 软件 軟體 系统 系統 代码 代碼 开源 開源 数据库 資料庫 文档 文件"
    ),
    "culture": (
        "novel literature poem book writer story song music singer film album movie "
        "cinema television band lyrics soundtrack game comic character fiction stories melody "
        "小说 小說 文学 文學 歌曲 音乐 音樂 专辑 專輯 电影 電影 作品 电视剧 戲劇 动漫 動漫 乐队 樂團 游戏 遊戲 漫画 漫畫 八音 音盒 曲集"
    ),
    "media": (
        "newspaper journalism tabloid magazine periodical press broadcaster journalist "
        "日报 日報 报纸 報紙 周刊 週刊 杂志 雜誌 报社 報社 媒体 媒體 记者 記者"
    ),
    "places": (
        "city village island mountain lake river railway station district town county "
        "municipality province valley capital airport street geography "
        "地名 城市 地区 地區 街道 车站 車站 铁路 鐵路 地铁 地鐵 捷運 机场 機場 岛屿 島嶼 河流 山脉 山脈"
    ),
    "science": (
        "study research scientific experiment chemistry element planet metal physics "
        "astronomy orbit satellite medical medicine analysis learning diffusion algorithm "
        "model neural dataset theory quantum laboratory "
        "科学 科學 研究 论文 論文 实验 實驗 化学 化學 元素 医学 醫學 物理 行星 天文 算法 模型 学习 學習"
    ),
    "people": (
        "person surname born biography actor actress musician politician athlete scientist "
        "professor businessman entrepreneur footballer player "
        "人物 姓氏 出生 演员 演員 歌手 作家 传记 傳記 教授 球员 球員 企业家 企業家"
    ),
}
SENSES = (*_SEEDS, "general")
FOCUS = ("all", "recommended", "primary", "related", "other", "recovered", "lead_only")
_TOKENS = re.compile(r"[\u3400-\u9fff]+|[a-z0-9]{2,}")
_SUFFIX = re.compile(r"(?:\s+(?:inc|corp|co|ltd|company|corporation)\.?|公司|集团|集團)$")
_ACRONYM = re.compile(r"^([A-Z]{3,12}):\s")
_INDEX = re.compile(
    r"\bdisambiguation\b|\b(?:may|can) (?:also )?refer to\s*:|消歧[义義]"
    r"|\b(?:(?:most )?(?:commonly|usually|often) )?refers to\s*:"
    r"|(?:可以?|主要|通常|可能是?)指(?:以下|下列|\s*[：:])"
)
_LIST_PATH = re.compile(r"(?:^|/)(?:tags?|topics?|search)(?:\.[a-z]+|/[^/]+)?$", re.I)
_BRANDING = re.compile(
    r"\s*\|\s*|\s+[-–—/]\s+|(?<=[\u3400-\u9fff])\s*[-–—]\s*(?=[\u3400-\u9fff])"
)
_DIRECTORY = re.compile(r"(?:工具|网站|網站|网址|網址|资源|資源|链接|連結)(?:导航|導航)$")
_TRAIL = re.compile(r"\s*[»›❯→]\s*|\s+>\s+")
_PROMO = re.compile(
    r"^(?:join our (?:community|newsletter)|sign up (?:for|to)|subscribe to (?:our|the)"
    r"|topics featured in|get (?:all )?the latest (?:news|updates))\b"
)
_DIGEST = re.compile(r"(?:盘点|盤點|速览|速覽|简报|簡報|汇总|彙總|\b(?:roundup|digest)\b)")
_QUALIFIER = re.compile(r"(.+)\(([^()]{2,60})\)$")
_URL_TITLE = re.compile(r"^(?:https?://|www\.|[\w.-]+\.[a-z]{2,}/)")
_PACKAGE = re.compile(r"\.(?:zip|rar|7z|apk|exe|dmg|tar\.gz)$")
_ACCOUNT = re.compile(r"/(?:(?:users?|members?|profiles?)/|@)[^/]+/?$", re.I)
_ARCHIVE = re.compile(
    r"^(.*?)\s+(?:archives|search results)(?:$| [|–—-] )"
    r"|^(.*?)\s*[|–—-]\s*所有相[关關]主[题題](?:内容|內容)"
)
_INSTITUTION = re.compile(
    r"([\u3400-\u9fff]{2,8})(?:博物[馆館院]|[图圖][书書][馆館]|大[学學]|研究[院所]|[医醫]院)$"
)
# A longer legal name or newspaper title may be a different entity even
# when the generic context (e.g. business) matches perfectly.
_ORGANIZATION = re.compile(
    r"[\u3400-\u9fff（）()]{0,18}?(?:有限(?:责任|責任)?公司|日报|日報|周刊|週刊|报社|報社"
    r"|(?:集团|集團)$)"
)
_STOP = frozenset(
    [
        "is",
        "to",
        "of",
        "as",
        "on",
        "or",
        "by",
        "the",
        "an",
        "and",
        "in",
        "for",
        "with",
        "from",
        "at",
        "it",
        "that",
        "are",
        "this",
        "was",
        "be",
    ]
)


def _tokens(text):
    # "Novel" is usually an adjective in research abstracts.
    text = re.sub(
        r"\bnovel (?=method|technique|model|approach|design|framework|algorithm|strategy|system|way)",
        "",
        text,
    )
    for word in _TOKENS.findall(text):
        if word.isascii():
            if word not in _STOP:
                yield (
                    word[:-1]
                    if len(word) > 4 and word.endswith("s") and not word.endswith("ss")
                    else word
                )
        else:
            for i in range(len(word) - 1):
                yield word[i : i + 2]


def _unit(weights):
    norm = math.sqrt(sum(x * x for x in weights.values())) or 1
    return {k: v / norm for k, v in weights.items()}


def _dot(left, right):
    return sum(v * right.get(k, 0) for k, v in left.items())


def _fit():
    samples = {k: Counter(_tokens(text)) for k, text in _SEEDS.items()}
    counts = Counter(t for sample in samples.values() for t in sample)
    idf = {t: math.log((1 + len(samples)) / (1 + n)) for t, n in counts.items()}
    return idf, {k: _unit({t: idf[t] for t in doc}) for k, doc in samples.items()}


_IDF, _PROTOTYPES = _fit()


def _classify(words, feedback=None):
    features = _unit({k: _IDF[k] * math.sqrt(v) for k, v in words.items() if k in _IDF})
    local = _unit(words) if feedback else {}
    scores = {
        k: _dot(features, proto) + 0.65 * _dot(local, feedback[k])
        if feedback and k in feedback
        else _dot(features, proto)
        for k, proto in _PROTOTYPES.items()
    }
    first, second = sorted(scores, key=scores.get, reverse=True)[:2]
    if scores[first] < 0.04 or scores[first] - scores[second] < 0.008:
        return "general", 0.0
    return first, round(scores[first], 4)


def _matches(text, terms):
    for q in terms:
        if q.isascii() and q:
            if re.search(r"(?<![a-z0-9])" + re.escape(q) + r"(?![a-z0-9])", text):
                return True
        elif q and q in text:
            return True
    return False


def _navigation(parts, title, excerpt, terms):
    """Look for index endpoints, not arbitrary occurrences of a word in a URL."""
    path = unquote(parts.path).strip("/")
    for key, value in parse_qsl(parts.query):
        key, value = key.casefold(), term_key(value)
        if (key == "action" and value == "edit") or (key == "redlink" and value == "1"):
            return True
        if not path and key in {"tag", "tags", "topic"} and value.isdigit():
            return True
        # Shared article links also use ?s= for unrelated tracking parameters.
        if not path and key in {"s", "search", "q"} and not value.isdigit():
            return True
        if key in {"s", "q", "search", "tag", "tags", "topic"} and value in terms:
            return True
    if not path and _DIRECTORY.search(title) and title not in terms:
        return True
    if _LIST_PATH.search(path):
        return True
    archive = _ARCHIVE.search(title)
    if archive and (archive[1] or archive[2]) in terms and title not in terms:
        return True
    # An empty title wrapper has no evidence beyond the term and a site label.
    # Keep explicit article headings and substantive summaries intact.
    if path:
        bare = not excerpt or excerpt == title or excerpt in terms
        if bare and _TRAIL.search(title) and _TRAIL.split(title)[-1] in terms:
            return True
        pieces = _BRANDING.split(title, maxsplit=1)
        if len(pieces) == 2:
            heading, brand = pieces
            # A numbered catalogue entry with its own permalink is more
            # specific than a topic archive, even without an excerpt.
            entry = re.match(r"(\d{1,9})\s*[|–—-]", brand)
            numbered = entry and re.search(r"(?<!\d)0*" + entry[1] + r"(?!\d)", path)
            if heading in terms and bare and not numbered:
                return True
            # A portal slogan or subscription pitch is not an article synopsis.
            slogan = heading in terms and len(brand) >= 3 and excerpt.startswith(brand)
            if (slogan or _PROMO.match(excerpt)) and (
                _matches(heading, terms) and not _matches(excerpt, terms)
            ):
                return True
        if bare and any(title.startswith(term + " 了解更多") for term in terms):
            return True
    return False


def _features(item, terms, excluded, language):
    title = term_key(item["title"])
    excerpt = term_key(item["snippet"][:700])
    site = bool(item["website_for"])
    label = title.split(" · ", 1)[0] if site else title
    exact = label in terms or _SUFFIX.sub("", label) in terms
    parts = urlsplit(item["url"])
    protected = site or item.get("pdf") or item.get("kind") == "user_excerpt"
    navigation = not protected and _navigation(parts, title, excerpt, terms)
    index = navigation or (
        not protected and bool(_INDEX.search(title) or _INDEX.search(excerpt[:210]))
    )
    compound = not exact and any(
        _ORGANIZATION.match(title, title.index(name) + len(name))
        for name in terms
        if name and name in title
    )
    if index:
        exact = False
    qualifier = _QUALIFIER.fullmatch(label) if label.endswith(")") else None
    qualified = False
    if not index and qualifier and qualifier[1].rstrip() in terms:
        # A parenthetical class is stronger evidence than a stray term
        # in a long description. Only recognize known, unambiguous classes.
        category, strength = _classify(Counter(_tokens(qualifier[2])))
        qualified = category != "general"
    heading = _matches(title, terms)
    mention = heading or _matches(excerpt, terms)
    words = Counter(_tokens(title))
    words.update(words.copy())
    words.update(_tokens(excerpt))
    for word in excluded:
        words.pop(word, None)
    sense, confidence = _classify(words)
    if qualified:
        sense, confidence = category, strength
    if exact and _SUFFIX.search(label):
        sense = "business"
    root = parts.path.strip("/").lower()
    locale = language.split("-")[0]
    local = locale == "zh" and (
        item["host"].endswith((".cn", ".tw", ".hk")) or root in {"cn", "tw", "hk"}
    )
    native = locale == "zh" and bool(re.search(r"[\u3400-\u9fff]", title))
    acronym = _ACRONYM.match(item["title"])
    return dict(
        words=words,
        sense=sense,
        similarity=confidence,
        exact=exact,
        qualified=qualified,
        catalog="wikidata" in item["sources"] and not site,
        glossary="wiktionary" in item["sources"],
        heading=heading,
        mention=mention,
        native=native,
        index=index,
        navigation=navigation,
        compound=compound,
        site=site,
        protected=bool(protected),
        local=local,
        root=not root,
        acronym=bool(acronym and term_key(acronym[1]) in terms),
    )


def _translation_collisions(cfg, terms, results, data):
    """Guard against a translated common noun and a differently cased proper name.

    Case alone is weak evidence. Require distinct descriptive entries from the
    same host, and only check automatically discovered multiword translations.
    Explicit aliases and the original query always keep their usual weight.
    """
    if not re.search(r"[\u3400-\u9fff]", cfg.topic):
        return
    supplied = {term_key(t) for t in (cfg.topic, *cfg.aliases)}
    translations = {
        term_key(t): t for t in terms
        if t.isascii() and " " in t.strip() and term_key(t) not in supplied
    }
    if not translations:
        return
    supplied.update(term_key(t) for t in terms if not t.isascii())
    variants = {}
    for row, f in zip(results, data, strict=True):
        if not f["exact"] or f["protected"] or len(row["snippet"]) < 24:
            continue
        label = term_key(row["title"])
        if label in translations:
            # Initial capitalization is normally just sentence case.
            variants.setdefault((row["host"], label), set()).add(row["title"][1:])
    ambiguous = {label for (_, label), values in variants.items() if len(values) > 1}
    if not ambiguous:
        return
    for row, f in zip(results, data, strict=True):
        title = term_key(row["title"])
        if f["protected"] or _matches(title, supplied) or not _matches(title, ambiguous):
            continue
        # A longer exact alternative can include the disputed phrase.
        if title in translations and title not in ambiguous:
            continue
        f["ambiguous_translation"] = True
        # Retain a literal spelling of the translated title, but do not
        # allow either meaning to train the subject classifier for this run.
        f["literal_translation"] = (
            title in ambiguous and row["title"][1:] == translations[title][1:]
        )
        f["original_case"] = any(
            translations[name] in row["title"] for name in ambiguous if name in title
        )


def _other_institutions(names, results, data):
    """Learn competing prefixed names from separate reference articles.

    A string directly before a name might just be a verb. Require a distinct
    entry for the longer name or its short form on the same reference host,
    and exempt variants seen in the description of the requested institution.
    """
    labels = {t: m[1] for t in names if (m := _INSTITUTION.fullmatch(t))}
    if not labels:
        return
    anchors = [
        (r["host"], term_key(r["snippet"]))
        for r, f in zip(results, data, strict=True)
        if f["exact"] and not f["index"] and term_key(r["title"]) in labels
        and "reference" in r.get("categories", ()) and len(r["snippet"]) >= 24
    ]
    if not anchors:
        return
    hosts = {host for host, _ in anchors}
    prefixes = set()
    for r, f in zip(results, data, strict=True):
        if (
            r["host"] not in hosts or len(r["snippet"]) < 24 or f["protected"]
            or f["index"] or "reference" not in r.get("categories", ())
        ):
            continue
        title = term_key(r["title"])
        for full, stem in labels.items():
            for suffix in (full, stem):
                prefix = title.removesuffix(suffix)
                if prefix == title or not re.fullmatch(r"[\u3400-\u9fff]{2,4}", prefix):
                    continue
                prefixes.add(prefix)
                # Explicit abbreviated names in another entry are evidence
                # for a competing identity, not free-standing search terms.
                for alias in re.findall(
                    r"(?:简称|簡稱|又称|又稱|、|或)([\u3400-\u9fff]{2})" + stem,
                    r["snippet"][:90],
                ):
                    prefixes.add(alias.replace("臺", "台"))
    variants = {
        p + name for p in prefixes for name in labels
        if p + name not in names and not any(p in desc for _, desc in anchors)
    }
    if not variants:
        return
    ordered = sorted(variants, key=lambda v: (-len(v), v))
    for r, f in zip(results, data, strict=True):
        title = term_key(r["title"])
        if f["protected"] or f["exact"] or not _matches(title, variants):
            continue
        for variant in ordered:
            title = title.replace(variant, "")
        if not _matches(title, names):
            f["alternate_name"] = True


def _lead_reason(r, f, names, signals):
    """Explain why a retained record lacks independent subject evidence."""
    if f["protected"]:
        return ""
    if f["index"]:
        return "navigation" if f["navigation"] else "disambiguation"
    if f.get("alternate_name"):
        return "alternate_name"
    if f.get("ambiguous_translation") and not (f["literal_translation"] or f["original_case"]):
        return "ambiguous_translation"
    if "profile_path" in signals or "secondary_tag" in signals:
        return "profile_path" if "profile_path" in signals else "secondary_tag"
    title, snippet = term_key(r["title"]), term_key(r["snippet"][:700])
    if _URL_TITLE.match(title) and (not snippet or _URL_TITLE.match(snippet)):
        return "metadata_title"
    if f["heading"]:
        pieces = _BRANDING.split(title)
        if len(pieces) >= 2:
            brand, headline = pieces[-1], " ".join(pieces[:-1])
            if (
                brand == term_key(r.get("publisher", ""))
                and _matches(brand, names) and not _matches(headline, names)
                and not _matches(snippet.removesuffix(brand), names)
            ):
                return "publisher_only"
    elif (
        not f["mention"] and r.get("match_type") in {"title", "excerpt", "partial"}
        and not {"shared_context", "topic_vocabulary"}.intersection(signals)
    ):
        # Partial retrieval uses substring matching. A query term buried
        # inside another word cannot by itself identify a subject. Preserve
        # inflection, including simple plurals and possessive suffixes.
        text = title + " " + snippet
        words = {w for name in names for w in _tokens(name) if w.isascii() and len(w) >= 4}
        if words and any(
            re.search(r"(?<![a-z0-9])" + re.escape(w) + r"[a-z]", text)
            and not re.search(re.escape(w.title()) + r"[A-Z]", r["title"])
            for w in words
        ) and not any(
            w in words or w.removesuffix("s") in words for w in _tokens(text)
        ) and not any(name and not name.isascii() and name[:2] in text for name in names):
            return "fragment_match"
    return ""


def _feedback(results, features):
    """Bounded pseudo-relevance feedback from unambiguous subject headings."""
    prototypes = {}
    sources = {}
    # A single catalog can return many identically named, unrelated records.
    # Prefer descriptive articles, even when no seed class fits their text.
    articles = {
        f["sense"]
        for r, f in zip(results, features, strict=True)
        if (f["exact"] or f["qualified"]) and not f["site"] and not f["catalog"]
        and not f["glossary"] and not f.get("ambiguous_translation") and len(r["snippet"]) >= 48
    }
    for r, f in zip(results, features, strict=True):
        sense = f["sense"]
        if f.get("ambiguous_translation"):
            continue
        if articles and (f["catalog"] or f["glossary"]) and sense not in articles:
            continue
        if (f["exact"] or f["qualified"]) and not f["site"] and sense != "general":
            sources.setdefault(sense, set()).add(r["host"])
            model = prototypes.setdefault(sense, Counter())
            model.update(_unit(f["words"]))
    # Many minor homonyms from one catalog should not outweigh a subject
    # represented on several hosts. Leave all senses available as filters.
    supported = {k for k, hosts in sources.items() if len(hosts) > 1}
    return {
        k: _unit(dict(v.most_common(96)))
        for k, v in prototypes.items()
        if not supported or k in supported or k in articles
    }


def _title_weight(row, f, topic, signals, catalog_counts):
    """Estimate topic prominence, independently of the inferred broad class."""
    title = term_key(row["title"])
    if f["index"]:
        return 0.22
    # An imported excerpt takes priority as the displayed observation.
    # Its caption need not be the title that matched in the original search.
    if f["protected"]:
        return 1.0
    if f.get("ambiguous_translation"):
        signals.append("ambiguous_translation")
        return 0.85 if f["literal_translation"] else 0.24
    if _URL_TITLE.match(title) or _PACKAGE.search(title):
        signals.append("metadata_title")
        return 0.42
    if not f["heading"]:
        signals.append("indirect_match")
        return 0.58 if f["mention"] else 0.48
    if f["qualified"]:
        signals.append("subject_class")
        return 1.55
    if f["catalog"] and f["exact"] and catalog_counts[title] > 1:
        # A label is not a unique identifier. Never use it as independent
        # confirmation of the subject in its own description.
        signals.append("ambiguous_label")
        return 0.48
    if f["glossary"] and not f["exact"]:
        return 0.62
    if f["exact"]:
        if _ACCOUNT.search(urlsplit(row["url"]).path):
            signals.append("profile_path")
            return 0.25
        if not term_key(row["snippet"]).removeprefix(title).strip(" .:-|"):
            signals.append("bare_label")
            return 0.38
    weight = 1.0
    if topic and _matches(title, [topic]):
        if title.startswith(("不" + topic, "非" + topic, "non-" + topic)):
            signals.append("negated_title")
            return 0.42
        start = title.index(topic)
        before, after = title[:start], title[start + len(topic):]
        if "|" in before and "|" in after and not row["snippet"]:
            signals.append("secondary_tag")
            return 0.55
        if _DIGEST.search(before) and re.search(r"[;；]", after):
            signals.append("digest")
            return 0.48
        if before.endswith(("致敬", "界的", "版的", "inspired by ")) or after.startswith(
            ("为灵感", "為靈感", "-inspired")
        ):
            signals.append("analogy")
            return 0.55
        if after.startswith(("”", "’", "」", "』")) and re.search(r"[“‘「『][\w-]{1,8}$", before):
            signals.append("quoted_compound")
            return 0.62
        signals.append("query_title")
        weight = 1.12
        if title.startswith(topic):
            weight *= 1.08
        elif start >= 45:
            weight *= 0.7
    return weight


def _related_terms(results, features, active):
    """Vocabulary shared by at least three hosts. May rescue, never promote to primary."""
    hosts = {}
    for r, f in zip(results, features, strict=True):
        if f["heading"] and not f["index"] and not f["compound"] and f["sense"] in active:
            for token in f["words"]:
                if token not in _IDF and not token.isdigit():
                    hosts.setdefault(token, set()).add(r["host"])
    return {word for word, names in hosts.items() if len(names) >= 3}


def _local_context(data, shared):
    """Build a query-specific TF-IDF projection on corroborated context terms.

    Drop ubiquitous boilerplate. The projection can reward a specific concept
    or rescue a match. Absence in this small vocabulary never demotes a URL.
    """
    if not shared or len(data) < 8:
        return {}
    frequency = Counter(t for f in data for t in f["words"] if t in shared)
    return {
        t: math.log((len(data) + 1) / (count + 1))
        for t, count in frequency.items()
        if count * 2 <= len(data) and (not t.isascii() or len(t) >= 3)
    }


def rerank(cfg, terms, results, *, multiple=False):
    """Score the entire set before host diversity. Preserve the original RRF score."""
    names = tuple(dict.fromkeys(term_key(s) for s in terms if s))
    topic = term_key(cfg.topic)
    excluded = set(_tokens(" ".join(names))) - _IDF.keys()
    intent = "general" if multiple else _classify(Counter(_tokens(term_key(cfg.topic))))[0]
    # A qualifier may occur separately from the subject ("Orion company").
    # Only split explicit qualifiers, keeping the full query for exact titles.
    data = [_features(r, names, excluded, cfg.languages[0]) for r in results]
    catalog_counts = Counter(
        term_key(r["title"]) for r, f in zip(results, data, strict=True) if f["catalog"]
    )
    if intent != "general" and not multiple:
        subject = " ".join(word for word in term_key(cfg.topic).split() if word not in _IDF)
        if subject == term_key(cfg.topic):
            subject = re.sub(
                r"[\u3400-\u9fff]{2}$", lambda m: "" if m[0] in _IDF else m[0], subject
            ).strip()
        if len(subject) >= 2 and subject not in names:
            for item, f in zip(results, data, strict=True):
                f["heading"] |= _matches(term_key(item["title"]), [subject])
                f["mention"] |= f["heading"] or _matches(term_key(item["snippet"]), [subject])
    if not multiple:
        _translation_collisions(cfg, terms, results, data)
        _other_institutions(names, results, data)
    feedback = _feedback(results, data)
    active = {intent} if intent != "general" else set(feedback)
    # The entity description may be the only available subject heading.
    if intent == "general":
        active.update(
            x["sense"] for x in data if x["site"] and x["exact"] and x["sense"] != "general"
        )
    shared = _related_terms(results, data, active)
    vocabulary = _local_context(data, shared) if not multiple else {}
    domains = {
        r["host"]: f["sense"]
        for r, f in zip(results, data, strict=True)
        if f["site"] and f["exact"] and f["sense"] in active
    }
    for r, f in zip(results, data, strict=True):
        sense, sim = f["sense"], f["similarity"]
        if not (f["exact"] or f["qualified"]) and feedback:
            sense, sim = _classify(f["words"], feedback)
        signals = []
        if f["exact"]:
            signals.append("subject")
        elif f["heading"]:
            signals.append("title")
        elif f["mention"]:
            signals.append("excerpt")
        if f["index"]:
            sense, sim = "general", 0.0
        elif r["host"] in domains:
            sense = domains[r["host"]]
            signals.append("entity_domain")
        aligned = sense in active
        if aligned:
            signals.append("intent" if intent != "general" else "context")
        conflict = active and sense not in active and sense != "general"
        if f["index"]:
            signals.append("navigation" if f["navigation"] else "disambiguation")
            level = "related"
        elif f["compound"] and not conflict:
            signals.append("qualified_name")
            level = "related"
        elif not active or multiple:
            level = "primary" if f["heading"] or f["site"] else "related"
        elif f["acronym"] and not aligned:
            level = "other"
            signals.append("acronym")
        elif not f["mention"] and r["host"] not in domains:
            level = "related" if aligned or r["matched"] or r.get("pdf") else "other"
        elif conflict:
            level = (
                "other"
                if intent != "general" or sense in {"media", "culture", "places", "people"}
                else "related"
            )
            signals.append("different_context")
        elif f["exact"] or (aligned and (f["heading"] or r["host"] in domains)):
            level = "primary"
        else:
            level = "related"
        # An isolated common word cannot drive this lexical feedback boost.
        support = [vocabulary[t] * math.sqrt(n) for t, n in f["words"].items() if t in vocabulary]
        context = min(1.0, sum(support) / 12) if len(support) >= 2 else 0.0
        if level == "other" and not f["mention"]:
            overlap = shared.intersection(f["words"])
            # A single term needs support in the title AND the description.
            if len(overlap) >= 2 or (
                overlap
                and overlap.intersection(_tokens(term_key(r["title"]))).intersection(
                    _tokens(term_key(r["snippet"][:700]))
                )
            ):
                signals.append("shared_context")
                level = "related"
        factor = {"primary": 1.5, "related": 0.9, "other": 0.32}[level]
        if context and not conflict and not f["acronym"] and not f["index"]:
            factor *= 1 + 0.26 * context
            signals.append("topic_vocabulary")
        if f["exact"] and (aligned or not active):
            factor *= 1.55
        if aligned:
            factor *= 1.1 + min(sim, 0.35)
        if not r["snippet"] and not f["site"]:
            signals.append("title_only")
            factor *= 0.84
        if f["native"]:
            factor *= 1.22
        if f["site"] and f["exact"]:
            factor *= 1.6 if f["local"] else 1.2 if f["root"] else 0.62
            if f["local"]:
                signals.append("local_site")
        if "wikidata" in r["sources"] and not f["site"]:
            factor *= 0.70
        reason = ""
        if not multiple:
            factor *= _title_weight(r, f, topic, signals, catalog_counts)
            reason = _lead_reason(r, f, names, signals)
            if reason:
                if reason not in signals:
                    signals.append(reason)
                if level == "primary":
                    level = "related"
                factor = min(0.18, factor * 0.45)
        r["focus"] = {"level": level, "sense": sense, "signals": signals, "similarity": sim}
        if reason:
            r["focus"]["lead_only"] = True
        r["display_score"] = r["score"] * factor
    if not multiple:
        recover(cfg, names, results, data, active)
    inferred = "unknown" if not active else next(iter(active)) if len(active) == 1 else "mixed"
    return {
        "intent": inferred,
        "basis": "query" if intent != "general" else "headings" if active else "unknown",
        "contexts": sorted(active),
        "levels": dict(Counter(r["focus"]["level"] for r in results)),
        "senses": dict(Counter(r["focus"]["sense"] for r in results)),
    }
