"""Self-contained HTML plus line-oriented evidence and Markdown for agents."""

from __future__ import annotations

import base64
import hashlib
import html
import re
from importlib.resources import files
from pathlib import Path
from urllib.parse import quote

from .analysis import Research
from .integrity import SCHEMA, seal
from .model import unique
from .storage import encoded, write, write_chunks, write_json, write_lines
from .urls import safe_url


def escape(text: str) -> str:
    return re.sub(r"([\\\[\]()*_~#|!$])", r"\\\1", html.escape(text, quote=False))


def md_url(value: str) -> str:
    return quote(safe_url(value), safe=":/?%#&=+.,@!-_~")


def pdf_notes(audit):
    """Show physical page gaps and link scope separately from article reading."""
    index = audit.get("pdf_coverage")
    if not index:
        return []
    lines = [
        "", "## PDF 文档", "",
        f"找到 {index['documents']} 份，检查 {index['reads']} 次，"
        f"保留 {index['excerpts']} 条摘录，读取失败 {index['failed']} 次。"
        "按文件的物理页码计数，与印刷页码可能有差异。导入的文字需要对照原件。",
    ]
    if index.get("ocr_attempts"):
        lines += ["", f"**OCR 识别** · {index['ocr_attempts']} 次识别中有 {index['ocr_recognized']} 次读到文字，"
                  f"保留 {index['ocr_excerpts']} 条机器识别摘录。请对照原页核实人名、编号、数字和单位。"]
    if index.get("omitted_links"):
        lines += ["", f"历次附件检查有 {index['omitted_links']} 处链接超过当时的上限。后续检查可能已找回。"]
    labels = {
        "pending": "未查", "partial": "部分页待查", "read": "读完有命中", "no_match": "读完无命中",
        "needs_text": "需核对原页", "deferred": "暂缓访问", "error": "读取失败",
    }
    lines += [
        "", "| 文档 | 状态 | 已查页数 | 下一页 | 已命中的词 |",
        "| --- | --- | ---: | ---: | --- |",
    ]
    ordered = sorted(index["items"], key=lambda r: not r["reads"])
    for row in ordered[:30]:
        label = row["origins"][0]["title"] if row["origins"] else row["id"]
        current = f"{row['checked_pages']} / {row.get('pages', '?')}"
        title = f"[{escape(label)}](<{md_url(row['url'])}>)"
        terms = escape("、".join(row.get("matched_terms", [])))
        lines.append(f"| {title} | {labels[row['state']]} | {current} | {row['next_page'] or '—'} | {terms} |")
    if len(ordered) > 30:
        lines += ["", f"上表列出前 30 份。其余 {len(ordered)-30} 份可在网页报告的 PDF 文档中查看。"]
    if any(row.get("matched_occurrences") for row in ordered):
        lines += ["", "### PDF 命中与摘录", "",
                  "按最近文件版本和页内的出现顺序统计。相同文字中的同一处重复检查只计一次，"
                  "不同提取版本分别统计。已摘录仍需核实原文。"]
        for row in ordered:
            total = row.get("matched_occurrences")
            if not total:
                continue
            count = total - row["missing_occurrences"]
            lines += ["", f"[{row['id']}](<{md_url(row['url'])}>) · 已摘录 {count} / {total} 处"]
            for gap in row.get("gap_examples", []):
                page = gap["page"]
                link = f"[第 {page} 页](<{md_url(row['url'])}#page={page}>)"
                brief = []
                if gap["missing"]:
                    brief.append(f"尚缺 {gap['missing']} 处")
                if gap["edge"]:
                    brief.append(f"靠近摘录边缘 {gap['edge']} 处")
                lines.append(f"- {link} · {escape(gap['term'])} · {'，'.join(brief)}，"
                             f"最早为该页第 {gap['first_context_gap']} 处")
            if row.get("gap_groups", 0) > 8:
                lines.append(f"- 仅列出前 8 组。详见 `pdf-items RUN --id {row['id']} --needs-context`。")
        lines += ["", "### PDF 各次检查"]
    for record in audit.get("pdf_reads", []):
        tag = {
            "local_pdf": "本地 PDF", "local_text": "导入的分页文字", "publisher": "在线读取",
        }[record["method"]]
        title = f"[{record['ref']}](<{md_url(record['url'])}>) · {tag}"
        if record.get("recovery_limit"):
            title += " · 批量补查"
        if record.get("requested_occurrence"):
            title += f" · 指定第 {record['requested_occurrence']} 处"
        if record["status"] == "error":
            lines += ["", title+" · "+escape(record["reason"])]
            continue
        lines += [
            "", title+f" · 第 {record['first_page']}–{record['last_page']} 页 · "
            f"输入校验值前 12 位 {record['sha256'][:12]}",
        ]
        if "ocr" in record:
            scan = record["ocr"]
            kind = "整页 OCR" if scan["full_page"] else "OCR"
            lines.append(f"- {kind} · Tesseract · {escape(scan['languages'])}")
            if scan.get("compared_to"):
                lines.append("  - 同一文件第二次识别，只列出该页命中次数增加的词。")
            for attempt in scan["pages"]:
                page = attempt["page"]
                link = f"[第 {page} 页](<{md_url(record['url'])}#page={page}>)"
                if attempt["status"] == "text":
                    msg = (f"读出 {attempt['characters']} 个字符，"
                           f"{attempt['words']} 个词元中有 {attempt['low_confidence']} 个置信度较低")
                else:
                    msg = "未识别出文字" if attempt["status"] == "empty" else "识别失败 · " + escape(attempt["reason"])
                change = " · 两次识别的数字有差异" if attempt.get("disagreement") == "numbers" else ""
                lines.append(f"  - {link} · {attempt['edge']} px · {msg}{change}")
        for term, pages in record["matches"].items():
            lines.append(f"- {escape(term)} · 第 "+ "、".join(map(str, pages))+" 页")
        for field, name in (("blank_pages", "无文字页"), ("shortened_pages", "文字截短的页"),
                            ("unquoted_terms", "未保留摘录的词")):
            if record[field]:
                lines.append("- "+name+" · "+escape("、".join(map(str, record[field]))))
    return lines


def markdown(doc: Research) -> str:
    a = doc.audit
    c = a["counts"]
    lines = [
        "# " + escape(a["settings"]["topic"]),
        "",
        ("虚构演示 · " if a.get("demo") else "") + f"Wide Web Search · {a['finished']}",
        "",
        f"**{c['hits']}** 条记录 · **{c['urls']}** 个网址 · **{c['hosts']}** 个主机名 · **{c['unresolved']}** 个未完成任务",
        "",
        "搜索摘要仅供发现线索。不同网址可能转载同一报道。引用前请打开原文，核对作者、时间和上下文。全网召回率未知。",
        "",
        "## 待核对",
        "",
    ]
    if focus := a.get("focus"):
        levels = focus["levels"]
        lines[-2:-2] = [
            f"推测意图 {focus['intent']} · 核心 {levels.get('primary', 0)} · "
            f"延伸 {levels.get('related', 0)} · 弱相关 {levels.get('other', 0)}。"
            "分类可能有误，可在 HTML 报告中查看全部网址。", "",
        ]
    if stats := a.get("corroboration"):
        lines[-2:-2] = [
            f"疑似转载 {stats['copies']} 个，按内容折叠后 {stats['distinct']} 个。"
            f"发现 {stats['conflicts']} 处差异，需核对原始材料和统计口径。", "",
        ]
    if route := a.get("routing"):
        for kind, title in (("recursive", "递归检索"), ("compensation", "失败补查")):
            run = route[kind]
            lines[-2:-2] = [
                f"{title}使用 {run['attempts']} 次请求，带回 {run['new_urls']} 个常规任务未发现的网址。", "",
            ]
    if update := a.get("history"):
        lines[-2:-2] = [
            f"本轮复用 {update['reused']} 项，新增 {update['new_urls']} 个网址，"
            f"另有 {update['updated_urls']} 个旧网址出现新记录。", "",
        ]
    if semantic := a.get("semantic"):
        lines[-2:-2] = [
            f"本地 MiniLM 模型已为 {semantic['scored']} 个网址计算语义相似度。", "",
        ]
    if adaptive := a.get("adaptive_search"):
        lines[-2:-2] = [
            f"自动补搜使用 {adaptive['attempts']} 次请求，新增 {adaptive['new_urls']} 个网址。", "",
        ]
    for gap in a["gaps"]:
        lines.append("- " + escape(gap["detail"]))
    if not a["gaps"]:
        lines.append("- 本次计划未发现已知故障。仍应检查未收录网页、付费墙和未选用的来源。")
    lines += [
        "",
        "## 来源",
        "",
        "| 来源 | 有结果 | 空结果 | 错误 | 跳过 | 网址 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for source, s in a["source_stats"].items():
        lines.append(
            f"| {escape(source)} | {s['ok']} | {s['empty']} | {s['errors']} | {s['skipped']} | {s['urls']} |"
        )
    lines.extend(pdf_notes(a))
    if a.get("collection"):
        lines += [
            "", "## 每轮补到了什么", "",
            "按输入顺序计算。旧网址有新内容可能源自不同的摘要、摘录或日期信息。请核对原文。",
            "",
            "| 轮次 | 主题 | 网址 | 新网址 | 旧网址有新内容 | 仅本轮出现 |",
            "| --- | --- | ---: | ---: | ---: | ---: |",
        ]
        for row in a["collection"]["runs"]:
            lines.append(
                f"| {row['id']} | {escape(row['topic'])} | {row['urls']} | {row['new_urls']} | "
                f"{row['updated_urls']} | {row['exclusive_urls']} |"
            )
    if len(a.get("explorations", [])) > 1:
        history = a["exploration_coverage"]
        lines += [
            "", "## 自动补查汇总", "",
            f"共 {history['passes']} 轮，按请求路径去重后有 {history['quoted_pages']} 页包含摘录。"
            "每轮只统计当时检查的词，合并报告使用输入顺序。", "",
            "| 关键词 | 检查轮数 | 有线索的轮数 | 正文命中轮数 | 有摘录的网页数 | 首条摘录 |",
            "| --- | ---: | ---: | ---: | ---: | --- |",
        ]
        for item in history["terms"]:
            ref = item.get("first_excerpt")
            where = f"第 {ref['pass']} 轮 · {ref['result_id']} #{ref['hit_id']}" if ref else "—"
            values = (item["term"], item["passes"], item["lead_passes"], item["text_passes"],
                      item["quoted_pages"], where)
            lines.append("| " + " | ".join(escape(str(x)) for x in values) + " |")
        if "quoted_pdf_pages" in history:
            lines += [
                "", f"同一份 PDF 的同一页只计一次。共有 {history['quoted_pdf_pages']} 页 PDF 有摘录。"
                f"网页与 PDF 合计覆盖 {history['with_any_excerpt']} 个词，"
                f"另有 {history['without_any_excerpt']} 个词没有摘录。", "",
            ]
            for item in history["terms"]:
                pdf = item.get("pdf", {})
                if ref := pdf.get("first_excerpt"):
                    lines.append(f"- {escape(item['term'])} · PDF 摘录共 {pdf['quoted_pages']} 页 · "
                                 f"首条见第 {ref['pass']} 轮 · {escape(ref['result_id'])} "
                                 f"#{ref['hit_id']} 第 {ref['page']} 页" + (" · OCR" if ref.get("ocr") else ""))
    if a.get("explorations"):
        visit = a["explorations"][-1]
        if seq := visit.get("sequence"):
            lines += [
                "", "## 最近一次连续补查", "",
                f"实际执行 {seq['round']} 轮，上限 {seq['limit']} 轮。"
                f"共请求 {seq['total_requests']} 次，上限 {seq['request_bound']} 次。"
                f"从内存复用 PDF {seq['pdf_reused']} 次。"
                f"本次累计新增 {seq['new_urls']} 个网址、{seq['new_observations']} 条记录。"
                f"最后状态为 {escape(seq['reason'])}。", "",
            ]
        scope = " · ".join(visit.get("batches", []))
        lines += [
            "", "## 自动补查记录" + (" · " + scope if scope else ""), "",
            escape(visit["finished"]) + f" · 新增 {visit['new_urls']} 个网址、"
            f"{visit['new_observations']} 条记录。下表保留当轮结束时的状态。", "",
            "| 主机 | 尝试读页 | 有摘录 | 各阶段错误 | 待查订阅源 | 待查地图 | 待查网页 | 待查 PDF | 状态 |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
        ]
        for host in visit["by_host"]:
            state = {
                "stopped": "已停止访问", "continue": "有待查项", "queue_empty": "队列已清空",
                "storage_limit": "剩余记录空间不足", "stage_disabled": "待查环节的上限为零",
            }.get(host.get("next_step"), "有待查项" if host["can_continue"] else "查看记录")
            if host.get("map_locations_checked") is False and not host["stopped"]:
                state += " · 未检查地图声明"
            fields = (
                host["host"], host["reads"], host["pages_with_excerpts"], host["errors"],
                host["feeds_left"], host["maps_left"], host["pages_left"], host.get("pdfs_left", "—"), state,
            )
            lines.append("| " + " | ".join(escape(str(x)) for x in fields) + " |")
        if visit.get("term_checks"):
            lines += [
                "", "线索来自标题、链接和摘要。正文与摘录的命中页数仅统计本轮打开的页面。"
                "同一页可命中多个词，也可能读完才发现新词。", "",
                "| 关键词 | 线索页 | 待打开 | 正文命中 | 摘录命中 | 摘录来源编号 |",
                "| --- | ---: | ---: | ---: | ---: | --- |",
            ]
            for row in visit["term_checks"]:
                fields = (
                    row["term"], row["leads"], row["unopened"], row["in_text"],
                    row["with_excerpt"], " · ".join(
                        f"{item['result_id']} #{item['hit_id']}" for item in row["excerpts"]
                    ) or "—",
                )
                lines.append("| " + " | ".join(escape(str(x)) for x in fields) + " |")
            if any("pdf" in row for row in visit["term_checks"]):
                lines += ["", "本轮 PDF 核对按文件版本与物理页码去重。", "",
                          "| 关键词 | 命中页数 | 有摘录的页数 | 摘录来源编号 |", "| --- | ---: | ---: | --- |"]
                for row in visit["term_checks"]:
                    if pdf := row.get("pdf"):
                        refs = " · ".join(f"{r['result_id']} #{r['hit_id']} 第 {r['page']} 页"
                                          + (" OCR" if r.get("ocr") else "") for r in pdf["excerpts"])
                        fields = (row["term"], pdf["matched_pages"], pdf["quoted_pages"], refs or "—")
                        lines.append("| " + " | ".join(escape(str(x)) for x in fields) + " |")
    if a.get("publisher_coverage"):
        groups = a["publisher_coverage"]
        lines += [
            "", "## 发布者补查合计", "",
            f"其他来源已有 {groups['baseline_urls']} 个网址，发布者补查后共有 {groups['combined_urls']} 个。"
            f"去重后新增 {groups['additional_urls']} 个。"
            f"另有 {groups['known']} 个网址早已出现在其他来源中。",
            f"新增网址中有 {groups['additional_with_excerpt']} 个附有原文摘录，"
            f"{groups['additional_with_summary']} 个有订阅摘要，"
            f"{groups['additional_title_only']} 个只有订阅标题，"
            f"{groups['additional_link_only']} 个只有链接线索。",
            "这里只比较本报告收录的网址。读取正文不会改变发现途径。以下分组互不重叠。",
            "",
            f"- 仅订阅 {groups['feed_only']} 个，仅列表页 {groups['headline_only']} 个，"
            f"仅订阅和列表页共同找到 {groups['both']} 个。",
        ]
        if "sitemap_only" in groups:
            lines.append(
                f"- 仅站点地图 {groups['sitemap_only']} 个，"
                f"仅订阅和站点地图 {groups['feed_sitemap']} 个，"
                f"仅列表页和站点地图 {groups['headline_sitemap']} 个，"
                f"三个渠道共同找到 {groups['all_three']} 个。"
            )
    if a.get("sitemap_coverage"):
        maps = a["sitemap_coverage"]
        lines += [
            "", "## 站点地图", "",
            f"查看了 {maps['files']} 个文件，在 {maps['entries']} 个位置中检查了 {maps['examined']} 个，"
            f"发现 {maps['matches']} 条匹配，{maps['remaining']} 条因上限未保留。"
            f"同站候选共 {maps['urls']} 个网址，其中 {maps['with_excerpts']} 个有页面摘录。",
            f"尚待检查 {maps['pending_maps']} 个文件，暂缓 {maps['deferred_maps']} 个。"
            f"本地索引列出 {maps['offline_children']} 条子文件链接，需另外提供。"
            f"尚待读取 {maps['pending_pages']} 个网页，暂缓 {maps['deferred_pages']} 个。",
            f"文件或声明检查失败 {maps['errors']} 次，{maps['no_declarations']} 个站点没有声明入口。"
            f"跳过 {maps['skipped']} 条记录，另有 {maps['warnings']} 条格式提示。",
            "网址和标题只提供线索，修改时间与发布时间可能不同。"
            "用 `sitemap-items` 查看原编号和排除原因，追加 `--queue` 查看待检查文件。",
            "",
        ]
        for site in a.get("sitemap_checks", []):
            row = site["url"] + " · " + site.get("reason", site["status"])
            lines.append("- " + escape(row) + f" · 保留 {len(site['roots'])} 个入口，排除 {site['withheld']} 个")
        if maps["files"]:
            lines += [
                "", "| 编号 | 文件 | 状态 | 条目 | 已检查 | 命中 | 候选网址 | 未收录网址 | 子文件网址 |",
                "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        for log in a.get("sitemaps", []):
            fields = (
                log["ref"], log["url"], log.get("reason", log["status"]),
                *(log.get(k, 0) for k in ("entries", "examined", "matches", "urls", "unindexed_urls", "child_urls")),
            )
            lines.append("| " + " | ".join(escape(str(v)) for v in fields) + " |")
    if a.get("headline_coverage"):
        links = a["headline_coverage"]
        lines += [
            "", "## 发布者列表页", "",
            f"在 {links['pages']} 页的 {links['anchors']} 个链接中检查了 {links['examined']} 个标签，"
            f"命中 {links['matches']} 个，其中 {links['remaining']} 个因上限未保留。"
            f"同站候选共 {links['urls']} 个网址，有 {links['with_excerpts']} 个可查到页面摘录。",
            f"有 {links['extra_labels']} 个链接包含多段匹配文字，"
            f"{links['outside_previews']} 个链接有匹配词未完整显示。",
            f"另有 {links['with_shared_page']} 个网址与已读网址指向同一页面。页面摘录的具体位置需另行核对。"
            f"尚待阅读 {links['pending_pages']} 页，暂缓 {links['deferred_pages']} 页。"
            "链接文字只用于发现线索。请用 `headline-items` 核对位置、排除原因和正文读取状态。",
            "",
            "| 编号 | 页面 | 状态 | 全部链接 | 检查标签 | 命中 | 候选网址 | 未收录网址 | 导航区 | 站外 |",
            "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for log in a["headlines"]:
            fields = (
                log["ref"], log["url"], log.get("reason", log["status"]),
                *(log.get(k, 0) for k in ("anchors", "examined", "matches", "urls", "unindexed_urls")),
                *(log["counts"].get(k, 0) for k in ("navigation", "off_host")),
            )
            lines.append("| " + " | ".join(escape(str(v)) for v in fields) + " |")
    if a.get("feeds") or a.get("publisher_checks"):
        lines += ["", "## 发布者订阅补查", ""]
        for site in a.get("publisher_checks", []):
            row = site["url"] + " · " + site.get("reason", site["status"])
            lines.append("- " + escape(row) + f" · 待选 {len(site['pending'])} 个入口")
        for log in a.get("feeds", []):
            if log.get("namespace_spaces"):
                lines.append(
                    f"- {escape(log['ref'])} 解析时在根标签的命名空间声明之间补了 "
                    f"{log['namespace_spaces']} 个空格。文件校验值来自原始字节。"
                )
        if a.get("feed_coverage"):
            check = a["feed_coverage"]
            lines += [
                "",
                f"检查 {check['examined']} 条，命中检索词 {check['term_matches']} 条，"
                f"其中 {check['unretained_matches']} 条无法收录。共保留 {check['kept']} 条。"
                f"相对本报告中的非订阅记录，补到 {check['additional_urls']} 个新网址，"
                f"另有 {check['updated_urls']} 个旧网址出现不同记录。",
                "订阅源只反映返回的这一页。推荐链接和被排除的跳转代码与正文分开记录。",
                f"仅保留部分文字的条目有 {check['partial_entries']} 条，"
                f"含未读取正文的条目有 {check['unread_entries']} 条。检索新词时请重新检查原始订阅。",
                "在离线网页的订阅条目页或用 `feed-items` 核对每条记录的出处和遗漏原因。",
                "",
                "| 编号 | 来源 | 格式 | 状态 | 已检查 | 命中 | 保留 | 推荐区有匹配 | 摘要含跳转代码 |",
                "| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: |",
            ]
            for log in a["feeds"]:
                fields = (
                    log["ref"], log.get("label") or log.get("url") or log["input"],
                    log.get("format", ""), log.get("reason", log["status"]),
                    *(log.get(k, 0) for k in (
                        "examined", "matched", "kept", "related_entries", "withheld_entries",
                    )),
                )
                lines.append("| " + " | ".join(escape(str(v)) for v in fields) + " |")
    if a.get("date_search"):
        data = a["date_search"]
        lines += [
            "", "## 日期检索", "",
            f"按日期检索找到 {data['urls']} 个网址。其中 {data['additional_urls']} 个未出现在其他检索任务中。"
            f"另有 {data['updated_urls']} 个已见网址出现了不同的文字或元数据。",
            "各行的时段对应来源实际使用的字段。提交、提问或目录日期与出版日期可能不同。各行网址可能重复。",
            "",
            "| 时段编号 | 轮次 | 来源 | 字段 | 起始 | 截止 | 完成 | 未完成 | 上限 | 网址 | 补到 | 旧网址新内容 |",
            "| --- | --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for w in data["windows"]:
            fields = (w["id"], w.get("batch", ""), w["source"], w["field"], w["since"],
                      w["until"], w["completed"], w["unresolved"], w["capped"], w["urls"],
                      w["additional_urls"], w["updated_urls"])
            lines.append("| " + " | ".join(escape(str(v)) for v in fields) + " |")
    if a.get("term_coverage"):
        lines += [
            "",
            "## 名称检索记录",
            "",
            "| 名称 | 语言 | 已完成 / 计划 | 本次请求 | 缓存 | 网址 |",
            "| --- | --- | ---: | ---: | ---: | ---: |",
        ]
        for item in a["term_coverage"]:
            lines.append(
                f"| {escape(item['text'])} | {escape(item['lang'])} | "
                f"{item['completed']} / {item['planned']} | {item['attempts']} | "
                f"{item['cached']} | {item['urls']} |"
            )
    if a.get("details"):
        lines += [
            "",
            "## 细节核对",
            "",
            "按不同网址统计标题、摘要或摘录中的原词。共同出现指同一条记录也提到主题或别名。需要打开原文确认事实。",
            "",
            "| 细节 | 提及网址 | 共同出现 | 摘录命中 | 样例编号 |",
            "| --- | ---: | ---: | ---: | --- |",
        ]
        for row in a["details"]:
            sample = ", ".join(row["sample_ids"]) or "—"
            lines.append(
                f"| {escape(row['text'])} | {row['urls']} | {row['with_topic']} | {row['quoted_urls']} | {sample} |"
            )
        for row in a["details"]:
            if row.get("ocr_only_urls"):
                lines += ["", f"{escape(row['text'])} · {row['ocr_only_urls']} 个网址仅在 OCR 中命中，需核对原页。"]
            if row.get("dates"):
                values = ", ".join(f"{k} × {v}" for k, v in row["dates"].items())
                lines += ["", f"文中日期 · {escape(row['text'])} · {values}。???? 表示未写明年份。"]
    leads = a.get("leads", {}).get("items", [])
    if leads:
        state = {"new": "未计划", "pending": "尚未完成", "partial": "部分完成", "checked": "追查完成"}
        lines += [
            "", "## 发现的线索", "",
            f"整理出 {len(leads)} 个新词。这里展示前 30 项，完整清单见离线报告或 leads 命令。"
            "完成指收到响应。核实事实还需查看原文。",
            "",
            "| 线索 | 提及网址 | 查询进度 | 新增匹配网址 | 例证 |",
            "| --- | ---: | --- | ---: | --- |",
        ]
        for item in leads[:30]:
            sample = doc.hits[item["example"]["hit_id"] - 1]
            link = f"[{escape(sample['source'])} #{sample['id']}](<{md_url(sample['url'])}>)"
            if item.get("ocr_only"):
                link += "（仅 OCR）"
            lines.append(
                f"| {escape(item['term'])} | {item['urls']} | {state[item['status']]} | "
                f"{item['new_matching_urls']} | {link} |"
            )
    lines += ["", "## 网页检索待补充", ""]
    lines += ["- " + escape(q) for q in a["pending_web_queries"]] or [
        "- 已有网页线索，仍需核实原文。"
    ]
    if a["weak_web_queries"]:
        lines += ["", "## 网页线索仅有弱匹配", ""]
        lines += ["- " + escape(q) for q in a["weak_web_queries"]]
    lines += [
        "",
        "## 检索结果",
        "",
        "按合并排序列出前 100 个网址。全部记录见 results.jsonl 和 hits.jsonl。",
        "",
    ]
    for x in doc.results[:100]:
        lines.append(f"### {x['position']}. [{escape(x['title'])}](<{md_url(x['url'])}>)")
        lines.append("")
        info = [x["id"], x["host"], ", ".join(x["sources"])]
        if f := x.get("focus"):
            info.extend([f["level"], f["sense"]])
        if x.get("batches"):
            info.append(" / ".join(x["batches"]))
            if x["updated_in"]:
                info.append("补充内容 " + " / ".join(x["updated_in"]))
        for channel in ("headline", "sitemap"):
            if x.get(channel):
                addr = x[channel]
                info.append(f"{addr['ref']} #{addr['entry']} · {addr['field']}")
        if x["published"]:
            info.append(x["date_kind"] + " " + x["published"])
        if x["match_type"] in ("weak", "partial", "link_only"):
            info.append(x["match_type"])
        if x["time_match"] != "any":
            info.append(x["time_match"])
        lines.append(escape(" · ".join(info)))
        if x.get("website_for"):
            links = [f"[{ref.rsplit('/', 1)[-1]}](<{md_url(ref)}>)" for ref in x["website_for"]]
            lines += ["", "Wikidata 候选官网 · " + "、".join(links) + "。请核对对应实体和时效。"]
        if x.get("via") and x["kind"] != "website_candidate":
            lines += ["", f"外部链接来自[此条目](<{md_url(x['via'])}>)，未核实目标内容。"]
        if x["snippet"] and x["kind"] not in ("page_excerpt", "pdf_excerpt"):
            prefix = "条目说明 · " if x["kind"] == "website_candidate" else ""
            lines += ["", "> " + prefix + escape(x["snippet"])]
        for index in x["hits"]:
            hit = doc.hits[index - 1]
            if hit.get("quote"):
                marker = hit.get("pdf", {}).get("ocr")
                if marker:
                    url = md_url(hit["url"])
                    warning = "两次识别的数字有差异 · " if marker.get("disagreement") == "numbers" else ""
                    lines += ["", f"**OCR 识别** · {escape(marker['languages'])} · {marker['edge']} px · {warning}"
                              f"[请核对第 {hit['page']} 页原图](<{url}#page={hit['page']}>)"]
                lines += [
                    "",
                    (f"PDF 摘录 · {hit['pdf']['ref']} · " if hit.get("pdf") else
                     "原文摘录 · " if hit["kind"] == "page_excerpt" else "导入摘录 · ")
                    + (f"{hit['batch']} #{hit['original_hit']} · " if hit.get("batch") else "")
                    + escape(hit["locator"])
                    + "".join(
                        f" · {escape(term)} 第 {start}"+(f"–{end}" if start != end else "")+" 处"
                        for term, (start, end) in hit.get("pdf", {}).get("ordinals", {}).items()
                    ),
                    "",
                    "> " + escape(hit["quote"]),
                ]
        lines += [""]
    return "\n".join(lines) + "\n"


def asset(name):
    return files("wide_web_search").joinpath("assets").joinpath(name).read_text(encoding="utf-8")


def html_parts(doc: Research):
    """Stream the large result and hit arrays while preserving the exact JSON layout."""
    script = asset("report.js")
    hashcode = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    before, after = (
        asset("report.html")
        .replace("@@CSP@@", hashcode)
        .replace("@@STYLE@@", asset("report.css"))
        .replace("@@SCRIPT@@", script)
        .split("@@DATA@@")
    )

    def literal(value):
        # Escape the HTML parser's delimiters even inside untrusted query text.
        return encoded(value).replace("&", r"\u0026").replace("<", r"\u003c").replace(">", r"\u003e")

    yield before
    yield '{"audit": '
    yield literal(doc.audit)
    for field, rows in (("results", doc.results), ("hits", doc.hits)):
        yield ', "' + field + '": ['
        for index, row in enumerate(rows):
            if index:
                yield ", "
            yield literal(row)
        yield "]"
    yield "}"
    yield after


def web_report(doc: Research) -> str:
    return "".join(html_parts(doc))


def export(doc: Research, folder: Path):
    a = doc.audit
    write_lines(folder / "hits.jsonl", doc.hits)
    write_lines(folder / "results.jsonl", doc.results)
    write_json(folder / "audit.json", {**a, "manifest_version": SCHEMA})
    queries = unique([*a["pending_web_queries"], *(q["text"] for q in a["terms"] + a["followups"])])
    write(folder / "queries.txt", "\n".join(queries) + "\n")
    write(folder / "pending.txt", "".join(q + "\n" for q in a["pending_web_queries"]))
    write(folder / "weak.txt", "".join(q + "\n" for q in a["weak_web_queries"]))
    write(folder / "report.md", markdown(doc))
    write_chunks(folder / "report.html", html_parts(doc))
    seal(folder)
