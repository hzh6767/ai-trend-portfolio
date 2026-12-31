"use strict";
(() => {
  const $ = id => document.getElementById(id);
  const {audit:a, results, hits} = JSON.parse($("data").textContent);
  const cfg = a.settings, c = a.counts, stats = a.source_stats;
  const capped = new Set(a.capped_jobs), unresolved = new Set(a.unresolved_jobs);
  const words = {
    compareHelp:["基于整份报告中相似的标题和文本。转载不算独立佐证，不同网站也可能使用同一消息源。数值或措辞差异可能来自不同口径、时间或识别误差，请对照原文。",
      "Across the full report, similar wording may reflect republication. Hosts can share a source. Check scope, timing and extraction errors before drawing conclusions."],
    representativeOnly:["每组相似内容仅看一条","One URL per content group"],
    similarOnly:["疑似转载及相似内容","Likely copies and similar content"],
    cmp_quantity:["数值","Measurement"],cmp_event_date:["正文日期","Date in text"],
    cmp_publication_date:["发布日期","Publication date"],cmp_wording:["措辞","Wording"],
    cmp_headline:["同标题","Same headline"],cmp_positive:["肯定","Affirmative"],cmp_negative:["否定","Negative"],
    cmp_different:["有差异，待核对","Difference to review"],cmp_same:["同值","Same value"],cmp_compare:["对照原文","Compare texts"],
    cmp_same_url:["同一网址","Same URL"],cmp_same_origin:["同站或可能同源","Same host or likely shared source"],
    cmp_cross_host:["不同主机","Different hosts"],cmp_title:["标题","Title"],cmp_snippet:["摘要","Snippet"],
    cmp_quote:["摘录","Excerpt"],cmp_published:["发布日期","Publication date"],
    focusLabel:["按相关性筛选","Filter by relevance"],
    focusSense:["按含义筛选","Filter by meaning"],
    focusMeanings:["全部含义","All meanings"],
    focusClear:["清除分类筛选","Clear category filters"],
    focus_recommended:["推荐","Recommended"],focus_lead_only:["仅作线索","Leads only"],focus_all:["全部","All"],
    focus_recovered:["从弱相关找回","Recovered"],
    focus_primary:["核心","Primary"],focus_related:["延伸","Related"],focus_other:["弱相关","Weak"],
    sense_business:["公司与产品","Companies and products"],sense_nature:["自然与食品","Nature and food"],
    sense_software:["软件与开发","Software and development"],sense_culture:["文化与作品","Arts and culture"],
    sense_places:["地名与地理","Places and geography"],sense_science:["科研与技术","Science and technology"],
    sense_people:["人物","People"],sense_media:["媒体","Media"],sense_general:["其他","Other"],
    pdfs:["PDF 文档","PDFs"],kind_pdfs:["PDF 核对","PDF checks"],
    pdfGuide:["按文件所在的主机筛选。","Filter by the host of the document."],
    pdfFilter:["查找文件、页码、关键词或已保存的摘录","Search files, pages, terms or saved quotations"],
    pdfNote:["页码按文件顺序计算，可能与印刷页码不同。无文字的页面可能是扫描件或空白页。标题和链接只提供线索，核实前请打开原文。",
      "Physical pages can differ from printed numbers. Pages without text may contain images or be blank. Verify all leads in the original."],
    pdf_pending:["未查正文","Not checked"],pdf_partial:["部分页待查","More pages"],
    pdf_read:["页已查完 · 有命中","Pages checked · found"],pdf_no_match:["已查完，未命中","Checked, no match"],
    pdf_needs_text:["需核对原页","Inspect original pages"],pdf_deferred:["暂缓访问","Deferred"],
    pdf_error:["读取失败","Read failed"],pdf_has_quotes:["有摘录","With excerpts"],
    pdf_multiple:["多份输入版本","Multiple versions"],pdf_unquoted_filter:["有命中未摘录","Missing excerpts"],
    pdf_publisher:["在线读取","Publisher download"],pdf_local_text:["导入的分页文字","Supplied page text"],
    pdf_local_pdf:["本地 PDF","Local PDF"],pdf_versions:["同一链接的文件内容不同，页码分开计算。"],
    pdf_unread:["有 PDF 链接或页码尚未核对，请在 PDF 文档中查看。"],
    pdf_ocr_filter:["含 OCR 文字","With OCR text"],pdf_blank_filter:["仍有无文字页","Pages without text"],
    pdf_ocr_numbers:["同一页在两次 OCR 中出现了不同的数字，请打开标出的原页核实。"],
    onlyOCR:["仅 OCR 摘录","Only OCR excerpts"],excludeOCR:["排除 OCR 摘录","Exclude OCR excerpts"],
    pdf_numbers_filter:["OCR 数字有分歧","Conflicting OCR numbers"],
    pdf_ocr_review:["OCR 可能读错人名、编号、日期或单位，请打开原页核对。"],
    pdf_ocr_failed:["部分页面的本地 OCR 失败，请在「PDF 文档」中查看页码和原因。"],
    pdf_text:["部分 PDF 页没有可提取的文字或超过长度上限，请对照原件。"],
    pdf_links_limited:["部分页面的附件链接未完整收集。可查看该页面的读取记录。"],
    pdf_unquoted:["部分 PDF 关键词命中没有保留摘录，建议单独按词复查。"],
    pdf_occurrences:["部分 PDF 命中尚未摘录，可在「PDF 文档」中查看页码和出现序号。"],
    pdf_edges:["部分 PDF 命中靠近摘录边缘，留意相邻的数字和更正说明。"],
    pdf_context_filter:["需补查上下文","Missing or clipped context"],
    pdf_variants:["同一文件的部分页面提取出了不同的文字，按文字版本分开统计。"],
    boundary:["数字只描述本轮检索。摘要、外部链接和重复出现的报道都需要核对原文，无法据此推算全网召回率。",
      "Counts describe this run. Verify excerpts, outgoing links and syndicated stories at the original source. Total web recall is unknown."],
    runTitle:["每轮补到了什么","What each input adds"],
    runHelp:["按输入顺序对比各轮。点击轮次名称看本轮全部记录，或只看新网址和旧网址的新内容。相同网址可包含多条不同记录。","Inputs are compared in the order supplied. Select a name to see that input or choose new URLs or additional evidence. A URL may have several observations."],
    wholeBatch:["显示本轮全部记录","Show this whole input"],
    allBatches:["全部轮次","All inputs"],allChanges:["所有变化","All changes"],
    new_url:["新网址","New URLs"],new_evidence:["旧网址的新内容","Additional evidence"],
    repeat:["重复内容","Repeated evidence"],kind_merge:["补充导入","Import"],kind_read:["原文读取","Page reading"],
    comparePair:["对照两条记录","Compare two observations"],
    changedFields:["差异字段","Changed fields"],
    field_title:["标题","Title"],field_snippet:["摘要","Snippet"],field_quote:["摘录","Passage"],
    field_locator:["摘录位置","Locator"],field_publisher:["发布方","Publisher"],
    field_published:["日期","Date"],field_date_kind:["日期类型","Date type"],field_via:["上游链接","Referrer"],
    compareHelp:["同一规范网址的两条样例。差异可能来自摘要、来源或元数据，不能据此断定原文被修改。其余记录可在下方展开。","Two examples for one canonical URL. Snippets, sources or metadata may differ even if the page never changed. Expand the full list below for all observations."],
    sitemaps:["站点地图","Sitemaps"],kind_sitemaps:["站点地图补查","Publisher sitemaps"],
    mapGuide:["按文件统计保留的匹配位置和子文件链接。","Counts include saved matches and child file links per sitemap."],
    mapFilter:["搜网址、日期或编号 M1#3","URL, date or M1#3"],
    byLabelTerm:["按命中词筛选","Matched term"],anyLabelTerm:["全部检索词","All terms"],
    labelTermHint:["各词显示已保留 / 总命中位置。数量按选中文件统计。","Counts show saved / matching positions in the selected files."],
    labelTermUnknown:["部分旧文件缺少逐词计数。这里只检索保留的位置。","Some older files lack per-term counts. Only retained positions are searchable."],
    mapHelp:["原始编号可能不连续。网址和标题只提供线索，修改时间与发布时间可能不同。子文件与文章分别统计。",
      "Position numbers follow the original files. A URL or title is a lead. A modification date can differ from publication. Child files and articles are counted separately."],
    mapLog:["查看文件、入口声明和未收录原因","Review files, declarations and exclusions"],
    mapOrigin:["来源文件","Source file"],mapDate:["新闻发布时间","News publication"],mapUpdate:["修改时间","Modified"],
    mapLocal:["未标明时区","Timezone unspecified"],mapFile:["查看文件记录","Show file record"],
    mapEmpty:["没有条目","No entries"],mapHidden:["地址已隐藏","Address withheld"],
    label_map_only:["仅站点地图找到","Only in sitemaps"],
    label_news_title:["新闻标题","News title"],label_news_keywords:["新闻关键词","News keywords"],
    label_video_title:["视频标题","Video title"],label_image_title:["图片标题","Image title"],
    label_image_caption:["图片说明","Image caption"],label_path:["网址路径","URL path"],label_slug:["路径分词","Path words"],
    label_slug_code:["保留编号的路径","Path with identifiers"],
    label_child:["同站子文件","Same-host child"],label_offline:["离线子文件链接","Offline child link"],
    label_map_checked:["子文件已检查","Child checked"],label_map_error:["子文件检查失败","Child error"],
    label_map_pending:["子文件待检查","Child pending"],label_map_deferred:["子文件暂缓","Child deferred"],
    sitemap_error:["部分站点地图或入口声明未能读取，可在站点地图页核查。"],
    sitemap_none:["部分站点没有声明站点地图。仍可能有相关文章。"],
    sitemap_empty:["部分站点地图没有记录，请核对文件格式和范围。"],
    sitemap_queue:["仍有文件待处理。用 sitemap-items 加 --queue 查看待检查和暂缓的文件。"],
    sitemap_offline:["本地索引包含子文件链接。可单独提供这些文件继续检查。"],
    sitemap_metadata:["部分网址或元数据无法使用，详见文件记录。"],
    sitemap_limit:["部分条目、匹配位置或检索词超出上限，详见文件记录。"],
    sitemap_previews:["部分匹配词在已保存的预览以外，请核对原文件。"],
    sitemap_pending:["部分候选网页尚未检查。请在引用前核对原文。"],
    sitemap_terms:["部分网页只查过其他词。请核对站点地图中尚未检查的词。"],
    sitemap_other:["部分文件或匹配网址超出指定站点或读取范围。"],
    headlines:["列表页链接","Page links"],kind_headlines:["列表页补查","Publisher pages"],
    headlineGuide:["按实际页面统计保留的链接，包括重复和未收录的条目。","Counts include every saved match on each list page, including repeats and excluded links."],
    headlineFilter:["搜索链接文字、检索词、网址或 H1#2 等编号","Find labels, terms, URLs or positions like H1#2"],
    headlineLog:["核对列表页、检索词和跳过原因","Check pages, terms and skipped links"],
    headlineHelp:["编号沿用原页面的链接顺序。链接文字只供选取线索，不能当作目标页的原文。导航、站外和不符合条件的链接单独列出。",
      "Numbers follow link order on the original page. Link labels are leads. Check the destination before quoting. Navigation, off-site links and other exclusions are shown separately."],
    headline_error:["有列表页无法读取，请核查列表页记录。"],
    headline_limit:["检索词或链接超出上限。请查看各页未收录的数量，必要时用 --max-matches 扩大范围。"],
    headline_previews:["有检索词未包含在已保存的链接文字中，请查看原列表页。"],
    headline_pending:["部分命中链接尚未打开。链接文字只供发现线索。"],
    headline_other:["部分匹配出现在导航、站外或不符合读取条件的链接中，需单独核查。"],
    label_candidate:["同站候选","Same-host candidate"],label_navigation:["导航或推荐区","Navigation or related"],
    label_off_host:["站外链接","Different host"],label_query:["含参数，地址已隐藏","Query URL withheld"],
    label_same_page:["当前页面","Same page"],label_http:["非 HTTPS","HTTP only"],
    label_unusable:["地址不可用","Unusable URL"],label_other_format:["其他格式或端口","Other format or port"],
    label_over_limit:["超出收录上限","Over retention limit"],label_pending:["等待读取","Pending"],
    label_deferred:["暂缓读取","Deferred"],label_read:["有页面摘录","Passages saved"],
    headline_terms:["部分页面只查过其他检索词，可在列表页链接中筛选尚未核对的词。"],
    label_other_terms:["只查过其他词","Other terms checked"],
    label_quoted:["已摘录的检索词","Terms in excerpts"],label_outside_quotes:["命中但未摘录","Matched outside excerpts"],
    label_unchecked:["尚未核对的词","Unchecked terms"],label_no_match:["已查但未命中","Checked without a match"],
    label_shared_page:["同页其他网址有摘录","Passage at another URL on this page"],
    sharedPageHelp:["以下摘录来自同一页面的另一个网址，无法证明它对应当前锚点。","The excerpt is from another URL for the same page. Check which section it describes."],
    label_no_matching_text:["正文无匹配","No matching passage"],label_error:["读取失败","Read failed"],
    label_checked:["已检查","Checked"],label_empty:["无匹配","No match"],
    label_caption:["链接文字","Link text"],label_aria:["无障碍名称","Accessible name"],
    label_alt:["图片说明","Image alternative"],label_title:["标题属性","Title attribute"],
    label_hidden:["隐藏","Hidden"],label_unlabeled:["无标签","No label"],label_restricted_link:["限制读取","Restricted"],
    label_additional:["仅列表页找到","Only on list pages"],label_known:["其他渠道也有","Also found elsewhere"],
    label_shortened:["只保留部分文字","Partial label"],label_terms:["未显示的匹配词","Matches outside preview"],
    label_publisher:["发布者页面","Publisher page"],label_show:["查看已存摘录","Show saved passages"],
    group_additional:["全部新增","All additions"],group_headline_only:["仅列表页","List pages only"],
    group_feed_only:["仅订阅","Feeds only"],group_both:["订阅和列表页","Feeds + list pages"],
    group_sitemap_only:["仅站点地图","Sitemaps only"],group_feed_sitemap:["订阅和站点地图","Feeds + maps"],
    group_headline_sitemap:["列表页和站点地图","List pages + maps"],group_all_three:["三个渠道都有","All three"],
    group_known:["其他来源已收录","Already in other sources"],
    group_help:["各组按整份报告的网址去重。读到正文后，发现途径保持不变。可再用下方条件缩小范围。",
      "Groups count distinct URLs in the full report. Reading a page preserves its discovery group. Apply the filters below to narrow the list."],
    feeds:["订阅条目","Feed entries"],kind_feeds:["订阅补查","Publisher feeds"],
    feedGuide:["按格式统计已检查条目，包含未命中和重复的网址。","Counts show examined entries by format, including non-matches and repeated URLs."],
    feedList:["订阅来源","Publisher feed"],allFeeds:["全部订阅源","All feeds"],
    feedImpact:["订阅条目与其他来源对照","Feeds vs. other sources"],
    feedFilter:["搜索条目标题、链接、词或出处编号","Find titles, links, terms or entry numbers"],
    feedLog:["查看订阅源与未读取原因","Review feeds and access issues"],
    feedHelp:["每份订阅只反映返回的这一页。推荐链接单独列出。新增网址是与本报告内全部非订阅记录比较的结果。",
      "Each feed covers only the returned snapshot. Related links are separate. New URLs are compared with all non-feed records here."],
    feed_recovered:["订阅源的根标签中有相邻的命名空间声明，解析时补了空格。引用前请核对原文。"],
    feed_unavailable:["部分订阅源未能读取或没有条目，请检查订阅记录。"],
    feed_limit:["有订阅源还有下一页，或部分条目、关键词、摘要超过上限。"],
    unretained_feed_matches:["有条目命中检索词但无法收录。可筛选“命中但未收录”核对原因。"],
    feed_unretained:["命中但未收录","Matched but not retained"],
    feed_previews:["部分条目只保留了片段。查找新词时，请重新检查原始订阅。"],
    feed_content:["部分 Atom 正文是外部链接或不支持的格式，尚未读取。"],
    feed_preview:["只保留部分文字","Partial text saved"],
    feed_unread:["正文未读取","Unread content"],
    feed_external:["正文在外部链接中，未读取","External content was not fetched"],
    feed_unsupported:["正文格式暂不支持","Unsupported content type"],
    feed_badDate:["有日期无法解析","Unrecognized date"],
    feed_fields:["部分条目的网址、文字或日期不完整。"],
    feed_skipped:["部分条目未命中检索词，可在订阅条目里核对，或用 --all-entries 收录全部可用条目。"],
    feed_related:["推荐链接也包含检索词，请与正文分开核对。"],
    feed_withheld:["部分摘要是跳转代码，已排除。可打开原始页面核对。"],
    publisher_missing:["部分指定网站的首页未能提供可用的订阅入口。"],
    publisher_pending:["有些公布的入口未选中，或不符合读取条件。请检查订阅记录。"],
    feed_matched:["命中且已收录","Matched and retained"],feed_no_match:["未命中检索词","No term match"],
    feed_kept_unmatched:["未命中，仍保留","Kept without term match"],
    feed_related_only:["仅推荐区命中","Related links only"],
    feed_no_url:["无可用网址","No usable URL"],feed_no_text:["无可用文字","No readable text"],
    feed_over_limit:["超出条目上限","Over the entry limit"],
    feed_held:["含跳转代码","Redirect code withheld"],feed_links:["含相关推荐","With related links"],
    feed_checked:["已读取","Checked"],feed_empty:["空订阅源","Empty feed"],feed_error:["读取失败","Failed"],
    feed_none:["没有找到订阅入口","No feed found"],feed_found:["找到订阅入口","Feed links found"],
    feed_snapshot:["传入的订阅内容","Supplied snapshot"],
    feed_file:["本地文件","Local file"],feed_publisher:["官网首页","Publisher homepage"],
    feedEvidence:["查看对应记录","Show observations"],
    feedSecondary:["相关阅读，仅作线索","Related links for follow-up"],
    feedAdditional:["新增网址","New URLs"],
    feedMore:["订阅源另有后续页","Another feed page is available"],
    feedMissing:["未包含在摘要中","Outside the saved snippets"],
    feedUnseen:["有未检查的条目","Entries left unchecked"],
    windows:["日期检索","Date searches"],
    byWindow:["按来源和检索时段","Provider and search interval"],
    byImpact:["日期检索相对其他检索","Date results vs. other searches"],
    datePair:["与其他检索的记录对照","Compare with an unfiltered record"],
    windowUpdated:["查看旧网址的新内容","Show additional evidence"],
    allWindows:["全部检索任务","All search tasks"],
    byPublication:["发布日期与原检索范围","Publication date vs. original range"],
    anyDate:["所有发布日期","All publication dates"],
    spanUnchecked:["尚无成功查询","Unchecked"],spanPartial:["仍需补查","Unfinished or capped"],
    spanEmpty:["已查询，无结果","Checked, no results"],spanResults:["已查询，有结果","Checked with results"],
    spanAdditional:["补到新网址","Additional URLs"],spanOutside:["返回日期有偏差","Returned dates outside bounds"],
    dateFilter:["筛选来源、字段或日期","Filter by provider, field or date"],
    windowLog:["查看搜索记录","View search log"],windowExtra:["只看补到的网址","Show additional URLs"],
    windowHelp:["日期按各来源的字段检索。初版、提交、提问及目录日期含义不同。按年检索时可能查到所选月份以外的内容。查询已完成也可能有遗漏。","Each search uses the date field shown. First publication, submission, question and catalog dates differ. Annual filters may return records outside the requested months. Completed searches can still miss items."],
    window_mismatch:["部分返回日期与检索时段不符。请核对来源标注和边界日期。"],
    mixed_dates:["各轮的日期范围不同，记录中保留各自的日期判断，不统一筛选日期。"],
    input_unread_pages:["部分输入仍有未读网页，请结合原始范围与后续读取记录核对。"],
    checklist:["细节核对","Detail checklist"],
    leads:["发现的线索","Discovered leads"],
    leadHelp:["从提到主题的同一条记录中提取。追查完成只表示收到了响应，仍需核对原文。下方的网址数按整份报告统计。","These terms occur alongside the subject. A completed lookup can return unrelated results. URL counts cover the full report."],
    leadIdentifier:["编号","Identifier"],leadDate:["日期","Date"],leadQuantity:["量值","Measurement"],
    leadNew:["尚未计划","No lookup planned"],leadPending:["尚未完成","Pending"],
    leadPartial:["部分完成","Partially checked"],leadChecked:["追查完成","Lookup complete"],
    leadFilter:["筛选线索、原文或检索词","Filter leads, original text or queries"],
    leadShow:["查看命中网址","Show matching URLs"],leadLog:["查看追查记录","Show lookups"],
    lead_limit:["线索索引达到上限。可用 mentions 直接查询原始记录。"],
    checkHelp:["点击一项查看标题、摘要或摘录含该词的网址。共同出现指同一条记录也提到了主题或别名。命中不代表说法成立。","Select a detail to see URLs where it appears in a title, snippet or passage. The topic count requires a topic or alias in the same observation. A match does not establish a claim."],
    yearUnknown:["年份不明","year unknown"],weakQueries:["网页仅有弱匹配","Only indirect web matches"],
    web_queries_weak:[(a.weak_web_queries?.length||0)+" 个网页查询只有间接匹配，建议换词复查。"],
    withTopic:["共同出现","with topic"],quoted:["摘录命中","in passages"],missing:["尚未命中","No text matches"],
    details_dates:["有相同月日对应不同年份，或没有注明年份。请检查每条记录的日期。"],
    relatedYear:["需复核年份","Review year"],dateForms:["文中日期","Dates found"],
    details_missing:[c.details_missing+" 项细节尚未在标题、摘要或摘录中出现。"],
    details_isolated:[c.details_isolated+" 项细节未与主题或别名出现在同一条记录。"],
    detail_limit:["自动提取已达上限，可把剩余重点显式加入检索。"],
    queries:["待补搜的网页查询","Queries without general web hits"],
    sources:["按来源筛选","Filter by source"],
    guide:["右侧为不同网址数。! 表示仍有错误或未完成的请求。","Numbers count distinct URLs. ! indicates errors or unfinished requests."],
    links:["检索结果","Results"],activity:["搜索记录","Search log"],clear:["重置","Reset"],
    next:["下一页","Next"],back:["上一页","Back"],offline:["离线报告 · 访问原始链接时才会联网","Offline report · Only opening a link uses the network"],
    urls:["不同网址","Unique URLs"],hosts:["主机名","Hosts"],hits:["原始记录","Observations"],
    coverage:["有结果的来源","Sources with hits"],unresolved:["未完成任务","Unresolved tasks"],
    gaps:["项需核对 · 查看已知缺口与待搜词","issues to review · Gaps and follow-up queries"],
    none:["暂无此项记录","No matching items"],all:["全部来源","All sources"],
    any:["全部状态","Any status"],multiple:["多来源命中","Multiple sources"],duplicate:["同标题线索","Repeated titles"],
    websites:["候选官网","Website candidates"],websiteNote:["Wikidata 所列官网，需核对实体和时效","Website listed by Wikidata. Check identity and date."],
    linked:["外部链接","Outbound links"],excerpt:["带摘录","With excerpts"],weak:["无直接词匹配","No lexical match"],
    partial:["部分匹配","Partial match"],link_only:["仅链接","Link only"],read_incomplete:["部分页面未能读取或没有可用正文。"],unread_pages:["指定站点仍有可读的候选页面，可继续读取。"],
    inside:["日期在范围内","Within dates"],outside:["日期在范围外","Outside dates"],
    uncertain:["日期不精确","Imprecise date"],unknown:["发布日期不明","Date unknown"],conflict:["日期冲突","Conflicting dates"],
    ok:["有结果","With results"],empty:["未命中","Empty"],error:["错误","Error"],skipped:["跳过","Skipped"],
    unresolvedOnly:["失败或未完成","Failed or unfinished"],limited:["达到上限","Capped"],cached:["来自已有记录","Cached"],
    filter:["搜索标题、摘要、域名或检索词","Filter by title, excerpt, host or query"],
    via:["仅有线索，链接取自","Unverified link found on"],from:["查看检索出处","Show observations"],
    submitted:["提交","Submitted"],asked:["提问","Asked"],catalog_date:["目录日期","Catalogued"],
    first_published:["初版","First published"],published:["发布","Published"],updated:["更新","Updated"],indexed:["收录","Indexed"],
    mirror:["同标题","Same title as"],request:["请求次数","Attempts"],page:["页","Page"],
    visited:["检索时间","Fetched"],blind:["仍需检查未收录和受限的内容。","Unindexed and restricted content may be missing."],
    window:["关注日期","Requested dates"],plan:["任务","Tasks"],retrieved:["条记录","observations"],
    web_missing:["通用网页来源没有命中。请使用 AI 自带的网页搜索补查。"],
    news_missing:["新闻来源没有命中。请补查带日期的报道和原始公告。"],
    incomplete_jobs:[c.unresolved+" 个任务未完成，可在搜索记录中查看原因并断点续搜。"],
    remaining_pages:[c.capped+" 个查询仍有下一页或命中上限。部分服务不提供翻页。"],
    web_queries_pending:[a.pending_web_queries.length+" 个查询尚未得到通用网页或导入结果。"],
    site_missing:["目标站点缺少直接网址。"],
    source_warnings:["有来源返回不完整的数据或超过单页上限。"],
    metadata_only:["DataCite 的部分响应过大，已改为只取标题、年份和发布者。请核对原始条目，或在新目录中减小每页条数后重查。"],
    metadataTag:["未取摘要","Description omitted"],
    deferred_pages:["部分站点已暂停读取。请先检查访问规则和冷却时间。"],
    excerpt_limit:["有匹配内容超出摘录上限，请在原文读取记录中核对剩余段落和关键词。"],
    terms_unchecked:[c.terms_unchecked+" 个名称还没有完成查询。请查看名称检索记录。"],
    terms_empty:[c.terms_empty+" 个名称已查过，但未返回网址。请检查拼写或补充别名。"],
    language_gap:["部分语言未能匹配实体名，可补充别名或翻译。"],
    host_concentration:["超过半数网址来自同一主机，请追溯原始发布方。"],
    date_review:["含有日期不明、不精确、冲突或在指定时间以外的线索，已全部保留。"],
    no_hits:["本轮没有可用结果，仍需补搜。"],
  };
  let en = 0, tab = "results", source = "", facet = "", detail = "", leadTerm = "", page = 1;
  let jobLead = null, batch = "", change = "";
  let windowId = "", publication = "", windowChange = "";
  const intervals = a.date_search?.windows || [];
  const pdfRows=a.pdf_coverage?.items||[], pdfStats=Object.create(null);
  const pdfChecks=new Map((a.pdf_reads||[]).map(log=>[log.ref,log]));
  for (const row of pdfRows) pdfStats[row.host]=(pdfStats[row.host]||0)+1;
  const feeds = a.feeds || [], publisherChecks = a.publisher_checks || [];
  const feedRows = feeds.flatMap(log=>log.items.map(item=>({log,item})));
  const feedStats = {};
  for (const f of feeds) {
    if (!f.items.length) continue;
    const key="feed/"+f.format;
    feedStats[key]=(feedStats[key]||0)+f.items.length;
  }
  let feedId = "", feedChange = "", publisherGroup = "";
  const listings = a.headlines || [];
  const labelRows = listings.flatMap(log=>log.items.map(item=>({log,item})));
  const listingStats = Object.fromEntries(listings.map(log=>[log.ref,log.items.length]));
  const listingNames = new Map(listings.map(log=>[log.ref,log.ref+" · "+new URL(log.url).hostname]));
  const maps = a.sitemaps || [];
  // Put article leads ahead of index children while keeping original position IDs.
  const mapRows = ["items","children"].flatMap(k=>maps.flatMap(log=>log[k].map(item=>({log,item}))));
  let labelTerm="";
  const mapStats = Object.fromEntries(maps.map(f=>[f.ref,f.items.length+f.children.length]));
  for (const f of maps) listingNames.set(f.ref,f.ref+" · "+new URL(f.url).hostname);
  const listTab = key => key==="headlines" || key==="sitemaps";
  const hasDates = Boolean(cfg.since || cfg.until || a.batches?.some(
    b => b.settings?.since || b.settings?.until));
  const tabsList = ["results","leads","windows","feeds","headlines","sitemaps","pdfs","jobs"];
  const windowStatus = status => "span" + status[0].toUpperCase() + status.slice(1);
  const windowText = w => (w.since || "…") + (w.since && w.since===w.until ? "" : " – "+(w.until || "…"));
  const windowLabel = w => [w.batch,w.id,w.source,windowText(w)].filter(Boolean).join(" · ");
  const optionLabel = w => {
    const year=w.since?.slice(0,4);
    if (year && w.since===year+"-01-01" && w.until===year+"-12-31") {
      return [w.batch,w.id,w.source,year].filter(Boolean).join(" · ");
    }
    return windowLabel(w);
  };
  const windowTag = item => node("span",[item.window_id,t(item.window.date_kind),windowText(item.window),
    item.window_change?t(item.window_change):""].filter(Boolean).join(" · "),"windowChip");
  const runs = a.collection?.runs || [];
  const leads = a.leads?.items || [];
  const byLead = new Map();
  for (const hit of hits) {
    for (const [term,field] of Object.entries(hit.lead_evidence || {})) {
      if (!byLead.has(term)) byLead.set(term,[]);
      byLead.get(term).push({hit,field});
    }
  }
  const leadKey = key => "lead" + key[0].toUpperCase() + key.slice(1);
  const limit = 15;
  const t = key => words[key]?.[en] ?? key;
  const focusLevels = ["primary","related","other"];
  const levelOf = x => focusLevels.includes(x.focus?.level) ? x.focus.level : "";
  const senseOf = x => levelOf(x) && typeof x.focus.sense==="string" ? x.focus.sense.trim() : "";
  const senseName = key => words["sense_"+key]?.[en] || key;
  const hasLeads = results.some(x=>x.focus?.lead_only);
  const hasRecovered = results.some(x=>x.focus?.recovered);
  const hasFocus = results.some(levelOf), hasOther = results.some(x=>levelOf(x)==="other");
  const senses = [...new Set(results.map(senseOf).filter(Boolean))];
  // An empty mode follows the context. An explicit choice stacks with other filters.
  let focusMode="", focusSense="";
  const node = (tag, text, cls) => {
    const el = document.createElement(tag);
    if (text !== undefined) el.textContent = text;
    if (cls) el.className = cls;
    return el;
  };
  const link = (url, title) => {
    let dest;
    try { dest = new URL(url); } catch { return node("span", title); }
    if (!["https:", "http:"].includes(dest.protocol) || dest.username || dest.password) return node("span", title);
    const el = node("a", title); el.href = dest.href;
    el.target = "_blank"; el.rel = "noopener noreferrer nofollow";
    return el;
  };
  const printedDate = value => value.startsWith("????-") ? value.slice(5)+" ("+t("yearUnknown")+")" : value;
  const day = item => item.published ? t(item.date_kind) + " " + item.published : "";
  function batchMatches(hit) {
    return (!batch || hit.batch===batch) && (!change || hit.contribution===change)
      && (!feedId || hit.feed?.ref===feedId) && (!feedChange || hit.feed?.change===feedChange)
      && (!windowId || hit.window_id===windowId)
      && (!publication || (hit.original_time_match || hit.time_match)===publication)
      && (!windowChange || hit.window_change===windowChange);
  }
  function origin(hit) {
    if (!hit.batch) return "";
    return hit.batch+" #"+hit.original_hit+" · "+t(hit.contribution);
  }
  function pickBatch(id, kind) {
    focusMode=focusSense="";
    batch=id;change=kind;tab="results";page=1;
    feedId=feedChange=publisherGroup="";
    windowId=publication="";windowChange="";
    jobLead=null;leadTerm="";source="";detail="";facet="";$("filter").value="";
    draw();
    $("batch").focus({preventScroll:true});
    $("collection").scrollIntoView();
  }
  function inputList() {
    $("timeline").hidden=!runs.length;
    $("batchTools").hidden=!runs.length || tab==="pdfs";
    if (!runs.length) return;
    const list=$("runList");
    list.replaceChildren();
    $("runTotals").textContent=en
      ? runs.length+" inputs · "+a.collection.shared_urls+" shared URLs · "+a.collection.updated_urls+" with additional evidence"
      : runs.length+" 轮输入 · "+a.collection.shared_urls+" 个网址多次出现 · "+a.collection.updated_urls+" 个网址有新内容";
    for (const run of runs) {
      const box=node("div",undefined,"inputCard");
      const name=[run.id,run.kind==="search"?run.topic:t("kind_"+run.kind)].join(" · ");
      const note=en
        ? run.urls+" URLs · "+run.exclusive_urls+" only here · "+run.new_hosts+" new hosts"
        : "共 "+run.urls+" 个网址 · 仅本轮有 "+run.exclusive_urls+" 个 · 新增 "+run.new_hosts+" 个主机";
      const label=node("button",name,"runName");
      label.type="button";
      label.title=t("wholeBatch");
      label.setAttribute("aria-pressed",String(run.id===batch && !change));
      label.onclick=()=>pickBatch(run.id,"");
      box.append(label,node("p",note,"meta"));
      const actions=node("div",undefined,"runActions");
      for (const [key,n] of [["new_url",run.new_urls],["new_evidence",run.updated_urls]]) {
        const button=node("button",t(key)+" · "+n);
        button.type="button";
        button.dataset.change=key;
        button.setAttribute("aria-label",run.id+" · "+button.textContent);
        button.setAttribute("aria-pressed",String(batch===run.id && change===key));
        button.disabled=n===0;
        button.onclick=()=>pickBatch(run.id,key);
        actions.append(button);
      }
      box.append(actions);
      list.append(box);
    }
    for (const [id,options,current] of [
      ["batch",runs.map(r=>[r.id,r.id+" · "+(r.kind==="search"?r.topic:t("kind_"+r.kind))]),batch],
      ["change",["new_url","new_evidence","repeat"].map(k=>[k,t(k)]),change],
    ]) {
      const select=$(id), title=t(id==="batch"?"allBatches":"allChanges");
      select.setAttribute("aria-label",title);
      select.replaceChildren();
      for (const [value,name] of [["",title],...options]) {
        const option=node("option",name);
        option.value=value;select.append(option);
      }
      select.value=current;
    }
  }
  function compareEvidence(result, entries) {
    const later=entries.find(h=>h.contribution==="new_evidence");
    if (!later) return null;
    const prior=result.hits.map(id=>hits[id-1]).filter(h=>Number(h.batch.slice(1))<Number(later.batch.slice(1)));
    if (!prior.length) return null;
    // A follow-up query may give the same link an unrelated snippet. Prefer
    // comparable observations, then the most recent batch and best rank.
    const affinity=h=>4*Number(h.source===later.source) + 2*Number(h.query===later.query)
      + Number(Boolean(later.locator && h.locator===later.locator));
    const previous=prior.reduce((best,h)=>{
      const order=affinity(h)-affinity(best) || Number(h.batch.slice(1))-Number(best.batch.slice(1))
        || best.rank-h.rank;
      return order>0 ? h : best;
    });
    const field=(h,k)=>k==="locator" && (h.feed || h.headline) ? "" : h[k]??"";
    const changed=a.collection.evidence_fields.filter(k=>field(previous,k)!==field(later,k));
    const title=t("comparePair")+" · "+previous.batch+" / "+later.batch;
    return pair(previous,later,title,changed,change==="new_evidence");
  }
  function compareDate(entries) {
    const dated=entries.find(h=>h.comparison_hit_id);
    if (!dated) return null;
    const other=hits[dated.comparison_hit_id-1];
    const title=t("datePair")+" · #"+other.id+" / "+dated.window_id+" #"+dated.id;
    return pair(other,dated,title,dated.different_fields,windowChange==="new_evidence");
  }
  function pair(previous,later,title,changed,open) {
    const box=node("details",undefined,"versions");
    box.open=open;
    box.append(node("summary",title));
    box.append(node("p",[t("changedFields"),...changed.map(k=>t("field_"+k))].join(" · "),"changedFields"));
    box.append(node("p",t("compareHelp"),"note"));
    const columns=node("div",undefined,"pair");
    for (const item of [previous,later]) {
      const side=node("div");
      side.append(node("strong",origin(item)||"#"+item.id),node("div",[item.source,item.publisher,day(item)].filter(Boolean).join(" · "),"meta"));
      side.append(node("div",item.query,"meta"),link(item.url,item.title));
      if (item.snippet && item.snippet!==item.quote) side.append(node("p",item.snippet));
      if (item.pdf?.ocr) side.append(ocrNote(item));
      if (item.quote) side.append(node("blockquote",item.quote));
      if (item.locator) side.append(node("div",item.locator,"meta"));
      if (item.via) side.append(node("div",item.via,"mono"));
      side.append(node("div",item.fetched_at,"meta"));
      columns.append(side);
    }
    box.append(columns);
    return box;
  }
  function headline() {
    document.documentElement.lang = en ? "en" : "zh-CN";
    document.title = cfg.topic + " · Wide Web Search";
    $("lang").textContent = en ? "中文" : "English";
    for (const el of document.querySelectorAll("[data-t]")) el.textContent = t(el.dataset.t);
    $("stamp").textContent = [a.demo ? (en?"Fictional demo":"虚构演示") : "",cfg.mode, a.finished, cfg.languages.join(" / "),
      cfg.since || cfg.until ? t("window")+" "+(cfg.since || "…")+" — "+(cfg.until || "…") : ""].filter(Boolean).join("  ·  ");
    $("topic").textContent = cfg.topic;
    $("metrics").replaceChildren();
    for (const key of ["urls","hosts","hits","coverage","unresolved"]) {
      const cell = node("div",undefined,"metric");
      cell.append(node("strong",key==="coverage" ? c.sources_with_hits+"/"+c.sources : c[key]),node("span",t(key)));
      $("metrics").append(cell);
    }
    const extra=[];
    for (const [key,zh,english] of [["recursive","递归","Recursive"],["compensation","失败补查","Recovery"]]) {
      const row=a.routing?.[key];
      if (Number.isInteger(row?.attempts) && Number.isInteger(row.new_urls)) extra.push(en
        ? english+" · Requests "+row.attempts+" / New URLs "+row.new_urls
        : zh+" "+row.attempts+" 次请求 / "+row.new_urls+" 个新网址");
    }
    if (Number.isInteger(a.history?.reused)) extra.push(en
      ? "Reused tasks "+a.history.reused : "增量复用 "+a.history.reused+" 项");
    if (Number.isInteger(a.history?.new_urls)) extra.push(en
      ? "New URLs since previous run "+a.history.new_urls : "新增 "+a.history.new_urls+" 个网址");
    if (Number.isInteger(a.semantic?.scored)) extra.push(en
      ? "Neural embeddings scored "+a.semantic.scored : "神经向量覆盖 "+a.semantic.scored+" 项");
    $("extraMetrics").hidden=!extra.length;
    $("extraMetrics").textContent=extra.join(" · ");
    $("gapSummary").textContent = a.gaps.length + " " + t("gaps");
    $("warnings").replaceChildren();
    for (const g of a.gaps) {
      const detail = en ? g.detail : (words[g.code]?.[0] ?? g.detail);
      const li=node("li",detail);
      if (!en && ["site_missing","source_warnings"].includes(g.code)) li.append(node("div",g.detail,"mono"));
      $("warnings").append(li);
    }
    $("unserved").replaceChildren();
    for (const q of a.pending_web_queries) $("unserved").append(node("code",q));
    if (!a.pending_web_queries.length) $("unserved").append(node("p",t("blind")));
    if (a.weak_web_queries?.length) {
      $("unserved").append(node("h2",t("weakQueries")));
      for (const q of a.weak_web_queries) $("unserved").append(node("code",q));
    }
    if (a.term_coverage?.length) {
      $("unserved").append(node("h2",en ? "Searches by name" : "名称检索记录"));
      for (const row of a.term_coverage) {
        const counts = en
          ? row.completed + "/" + row.planned + " tasks completed · " + row.attempts +
            " requests · " + row.cached + " cached · " + row.urls + " URLs"
          : "完成 " + row.completed + "/" + row.planned + " 项 · 本次请求 " + row.attempts +
            " 次 · 缓存 " + row.cached + " 项 · " + row.urls + " 个网址";
        $("unserved").append(node("code", [row.text, row.lang, counts].join(" · ")));
      }
    }
    if (a.reads?.length) {
      $("unserved").append(node("h2",en ? "Page readings" : "原文读取记录"));
      for (const r of a.reads) {
        const info = [r.batch, r.status, r.reason, r.url];
        if (r.target_terms?.length) info.push((en ? "Lead terms · " : "线索匹配 · ")+r.target_terms.join(" / "));
        if (r.matched_terms?.length) info.push((en ? "Found in page · " : "正文命中 · ")+r.matched_terms.join(" / "));
        if (r.terms?.length) info.push((en ? "Checked · " : "检索词 · ") + r.terms.join(" / "));
        if (r.omitted_paragraphs) info.push(en
          ? r.omitted_paragraphs + " more matching blocks"
          : "另有 " + r.omitted_paragraphs + " 个命中段落");
        if (r.unquoted_terms?.length) info.push(
          (en ? "Matches outside excerpts · " : "命中但未摘录 · ") + r.unquoted_terms.join(" / "));
        $("unserved").append(node("code", info.filter(Boolean).join(" · ")));
      }
    }
    $("filter").placeholder = t("filter");
    $("filter").setAttribute("aria-label",t("filter"));
    $("facet").setAttribute("aria-label",t("any"));
  }
  function checklist() {
    const list=$("detailList"), rows=a.details||[];
    $("checklist").hidden=!rows.length;
    list.replaceChildren();
    for (const row of rows) {
      const b=node("button");
      b.type="button";
      if (!row.urls) b.className="missing";
      b.setAttribute("aria-pressed",String(detail===row.text));
      const bar=node("div",undefined,"bar");
      bar.dataset.level=row.ocr_only_urls===row.urls && row.urls ? "ocr" : row.quoted_urls ? "quote" : row.urls ? "mention" : "none";
      const info=row.urls ? [row.urls+" "+t("urls"),row.with_topic+" "+t("withTopic"),row.quoted_urls+" "+t("quoted")].join(" · ") : t("missing");
      b.append(bar,node("strong",row.text),node("span",info));
      if (row.ocr_only_urls) b.append(node("span",en?
        row.ocr_only_urls+" URL(s) match only in OCR":row.ocr_only_urls+" 个网址仅在 OCR 中命中","warn"));
      if (row.dates && Object.keys(row.dates).length) b.append(node("span",Object.entries(row.dates).map(([k,n])=>printedDate(k)+" × "+n).join(" · ")));
      if (row.review_urls) b.append(node("span",t("relatedYear")+" · "+row.review_urls,"warn"));
      b.addEventListener("click",()=>{
        leadTerm=publisherGroup="";jobLead=null;
        detail=detail===row.text ? "" : row.text;
        focusMode=focusSense="";
        tab="results";page=1;source="";facet="";$("filter").value="";
        draw();
        $("collection").scrollIntoView();
        $("detailList").querySelectorAll("button")[rows.indexOf(row)].focus({preventScroll:true});
      });
      list.append(b);
    }
  }
  function sources() {
    const area=$("sourceList");
    area.replaceChildren();
    const documents=tab==="pdfs";
    const entries=tab==="feeds", labels=listTab(tab), files=tab==="sitemaps";
    $("sourceGuide").textContent=t(documents?"pdfGuide":entries?"feedGuide":files?"mapGuide":labels?"headlineGuide":"guide");
    const counts=documents ? pdfStats : entries ? feedStats : files ? mapStats : labels ? listingStats :
      Object.fromEntries(Object.entries(stats).map(([s,v])=>[s,v.urls]));
    const max=Math.max(1,...Object.values(counts));
    for (const name of ["",...Object.keys(counts)]) {
      const count=name ? counts[name] : documents ? pdfRows.length : entries ? feedRows.length : files ? mapRows.length : labels ? labelRows.length : c.urls;
      const label=name && labels ? listingNames.get(name) : name;
      const button=node("button");
      button.setAttribute("aria-pressed",String(name===source));
      const row=node("div",undefined,"row");
      row.append(node("span",label || t("all")));
      const issue=name && !documents && !entries && !labels && Object.keys(stats[name].reasons).length;
      row.append(node("span",(issue ? "! " : "")+count,issue ? "count warn" : "count"));
      button.append(row);
      if (name) {
        const bar=node("progress"); bar.max=max; bar.value=count; bar.setAttribute("aria-label",label); button.append(bar);
      }
      button.addEventListener("click",()=>{
        source=name; page=1; sources(); labelControls(); show();
        if (matchMedia("(max-width:850px)").matches) $("collection").scrollIntoView();
      });
      area.append(button);
    }
  }
  const feedLabel=r=>[r.ref,r.label || r.url || t("feed_"+r.input)].join(" · ");
  const entryAddress=(r,x)=>r.ref+" #"+x.rank;
  const isFeedAddress=q=>/^(?:r[1-9][0-9]*\/)?f[1-9][0-9]* #[1-9][0-9]*$/.test(q);
  const feedTag=h=>node("span",[
    h.feed.ref+" #"+h.feed.entry,t(h.feed.change)
  ].join(" · "),"windowChip");

  const visits=a.explorations || [];
  let selectedVisit=visits.length-1;
  function visitEvidence(card,term,refs) {
    if (!refs.length) return;
    const actions=node("div",undefined,"visitActions");
    refs.forEach(({result_id:id,hit_id:hit,pass,page,ocr},i)=>{
      const pdf=page ? (en?"PDF p. "+page:"PDF 第 "+page+" 页")+(ocr?" · OCR":"") : "";
      const label=pdf ? pdf+(pass?(en?" · pass ":" · 第 ")+pass+(en?"":" 轮"):"") : pass
        ? (en?"First excerpt · pass "+pass:"首条摘录 · 第 "+pass+" 轮")
        : (en?"Page ":"查看原文摘录 ")+(i+1);
      const b=node("button",label);
      b.type="button";
      b.title=id;
      b.setAttribute("aria-label",term+" · "+b.textContent+" · "+id);
      b.dataset.visitTarget=String($("visitTerms").childElementCount)+(pdf?"-pdf-":"-")+i;
      b.onclick=()=>openRecord(id,{hit,back:{pass:selectedVisit,key:b.dataset.visitTarget,term}});
      actions.append(b);
    });
    card.append(actions);
  }
  function sequenceStatus(visit) {
    const out=$("visitSequence"), s=visit?.sequence;
    out.replaceChildren();
    if (!s) return;
    const why={
      queue_empty:en?"Known queue empty":"已知队列已清空",
      stopped:en?"One or more publishers stopped":"部分或全部站点已停止访问",
      stage_disabled:en?"Remaining stages are disabled":"其余环节未启用",
      storage_limit:en?"Record limit reached":"剩余记录空间不足",
      no_progress:en?"No progress on this queue":"队列没有进展",
      round_limit:en?"Round limit reached":"达到轮数上限",
      continue:en?"More work was available":"当时还有待查资料"
    }[s.reason] || "";
    const requests=en
      ? s.total_requests+" publisher requests so far (limit "+s.request_bound+") · "+s.round_requests+" this round"
      : "本次补查累计请求 "+s.total_requests+" 次，上限 "+s.request_bound+" 次 · 本轮 "+s.round_requests+" 次";
    out.append(node("strong",(en?"Automatic round ":"自动连续补查 ")+s.round+" / "+s.limit+" · "+why));
    out.append(node("div",requests,"note"));
    const reuse=s.pdf_reused ? (en?" · "+s.pdf_reused+" PDF slices from memory":" · "+s.pdf_reused+" 次复用已下载 PDF") : "";
    out.append(node("div",(en
      ? "Since the start of this run · "+s.new_urls+" new URLs · "+s.new_observations+" new observations"
      : "本次连续补查累计新增 "+s.new_urls+" 个网址、"+s.new_observations+" 条记录")+reuse,"meta"));
  }
  function visitPdf(card,row,all=false) {
    const pdf=row.pdf;
    if (!pdf) return;
    if (all) {
      if (!pdf.quoted_pages) return;
      card.append(node("p",en?"PDF excerpts on "+pdf.quoted_pages+" pages":"PDF 摘录命中 "+pdf.quoted_pages+" 页","note"));
      visitEvidence(card,row.term,[pdf.first_excerpt]);
    } else {
      if (!pdf.matched_pages) return;
      card.append(node("p",en
        ? "PDF · "+pdf.matched_pages+" pages matched · "+pdf.quoted_pages+" with excerpts"
        : "PDF 命中 "+pdf.matched_pages+" 页 · 有摘录 "+pdf.quoted_pages+" 页","note"));
      const missed=pdf.matched_pages-pdf.quoted_pages;
      if (missed) card.append(node("div",en
        ? missed+" PDF pages matched without an excerpt"
        : "另有 "+missed+" 页 PDF 命中但未收入摘录","warn"));
      visitEvidence(card,row.term,pdf.excerpts);
    }
  }
  function allVisits(grid) {
    const log=a.exploration_coverage;
    $("visitTotals").textContent=en
      ? log.passes+" publisher passes · "+log.quoted_pages+" pages with excerpts"
      : "自动补查共 "+log.passes+" 轮 · "+log.quoted_pages+" 页有摘录";
    $("visitStamp").textContent=en
      ? log.with_excerpts+" terms with excerpts · "+log.without_excerpts+" without"
      : log.with_excerpts+" 个词有摘录 · "+log.without_excerpts+" 个词尚无摘录";
    $("visitHelp").textContent=en
      ? "Only terms checked in each publisher pass count. Repeated page paths count once. Combined reports use input order."
      : "只统计每轮自动补查时指定的词。按请求路径去重，合并报告使用输入顺序。";
    if (log.quoted_pdf_pages!==undefined) {
      $("visitTotals").textContent=en
        ? log.passes+" publisher passes · "+log.quoted_pages+" HTML pages and "+log.quoted_pdf_pages+" PDF pages with excerpts"
        : "自动补查共 "+log.passes+" 轮 · "+log.quoted_pages+" 个网页、"+log.quoted_pdf_pages+" 页 PDF 有摘录";
      $("visitStamp").textContent=en
        ? log.with_any_excerpt+" terms with excerpts · "+log.without_any_excerpt+" without"
        : log.with_any_excerpt+" 个词有摘录 · "+log.without_any_excerpt+" 个词尚无摘录";
      $("visitHelp").textContent=en
        ? "HTML counts use page paths. PDF counts use the file hash and page number. Several OCR readings of a page count once."
        : "网页按请求路径去重。PDF 按文件校验值和物理页码去重，同页多次识别只算一页。";
    }
    for (const row of log.terms) {
      const card=node("div");
      if (!row.quoted_pages && !row.pdf?.quoted_pages) card.className="unquoted";
      card.append(node("strong",row.term));
      card.append(node("p",en
        ? (row.pdf?"HTML · ":"")+row.passes+" passes · leads in "+row.lead_passes+" · text matches in "+row.text_passes+" · "+row.quoted_pages+" pages with excerpts"
        : (row.pdf?"网页 · ":"")+"补查 "+row.passes+" 轮 · "+row.lead_passes+" 轮有线索 · "+row.text_passes+" 轮命中正文 · "+row.quoted_pages+" 页有摘录","note"));
      if (row.first_excerpt) {
        card.append(node("div",(en?"Passes with excerpts · ":"有摘录的轮次 · ")+row.excerpt_passes.join(", "),"meta"));
        visitEvidence(card,row.term,[row.first_excerpt]);
      }
      visitPdf(card,row,true);
      grid.append(card);
    }
  }
  function visitControls() {
    const box=$("publisherVisits");
    box.hidden=tab!=="results" || !visits.length;
    if (box.hidden) return;
    const select=$("visitSelect"), visit=visits[selectedVisit];
    $("visitPicker").hidden=visits.length<2;
    $("visitLabel").textContent=en?"Publisher pass":"补查轮次";
    if (!select.options.length) {
      select.add(new Option("", "-1"));
      visits.forEach((item,i)=>{
        const stamp=item.finished.slice(0,16).replace("T"," ");
        select.add(new Option((i+1)+" · "+stamp,String(i)));
      });
    }
    select.options[0].textContent=en?"All passes":"全部轮次汇总";
    select.value=String(selectedVisit);
    select.onchange=()=>{
      selectedVisit=Number(select.value);
      visitControls();
    };
    const hosts=$("visitHosts"), grid=$("visitTerms");
    hosts.replaceChildren();
    grid.replaceChildren();
    sequenceStatus(visit);
    if (selectedVisit===-1) return allVisits(grid);
    const pages=visit.by_host.reduce((n,row)=>n+row.pages_with_excerpts,0);
    $("visitTotals").textContent=en
      ? "Publisher pass "+(selectedVisit+1)+" · "+visit.new_urls+" new URLs · "+pages+" pages with excerpts"
      : "自动补查第 "+(selectedVisit+1)+" 轮 · 新增 "+visit.new_urls+" 个网址 · "+pages+" 页有摘录";
    const pdfQuotes=visit.by_host.reduce((n,row)=>n+(row.pdf_excerpts || 0),0);
    if (pdfQuotes) $("visitTotals").textContent+=en
      ? " · "+pdfQuotes+" PDF excerpts" : " · PDF 摘录 "+pdfQuotes+" 段";
    const scope=visit.batches?.length ? visit.batches.join(" / ")+" · " : "";
    $("visitStamp").textContent=scope+(en?"At the end of this pass · ":"本轮结束时的记录 · ")+visit.finished;
    for (const row of visit.by_host) {
      const card=node("div");
      if (row.stopped) card.className="stopped";
      const status={
        stopped:en?"Publisher stopped":"已停止访问",
        queue_empty:en?"No queued paths":"当前队列已清空",
        stage_disabled:en?"Remaining stages disabled by limits":"待查环节的本轮上限为零",
        storage_limit:en?"Insufficient room for more records":"剩余记录空间不足",
        continue:en?"Work remaining":"还有待查资料"
      }[row.next_step] || (row.stopped ? (en?"Publisher stopped":"已停止访问") :
        row.can_continue ? (en?"Work remaining":"还有待查资料") : (en?"No queued paths":"当前队列已清空"));
      card.append(node("strong",row.host),node("div",status,row.stopped?"warn":"meta"));
      card.append(node("p",en
        ? row.reads+" pages attempted · "+row.excerpts+" excerpts · "+row.errors+" errors across stages"
        : "尝试读取 "+row.reads+" 页 · 摘录 "+row.excerpts+" 段 · 各环节共 "+row.errors+" 项出错","note"));
      card.append(node("div",en
        ? "Left · "+row.feeds_left+" feeds · "+row.maps_left+" maps · "+row.pages_left+" pages"
        : "待查 · "+row.feeds_left+" 个订阅源 · "+row.maps_left+" 份地图 · "+row.pages_left+" 个页面","meta"));
      if (row.pdf_reads || row.pdfs_left) {
        card.append(node("div",en
          ? "PDF · "+row.pdf_reads+" files attempted · "+row.pdf_excerpts+" excerpts · "+row.pdfs_left+" files pending"
          : "PDF 尝试读取 "+row.pdf_reads+" 份 · 摘录 "+row.pdf_excerpts+" 段 · 待查 "+row.pdfs_left+" 份","meta"));
      }
      if (row.map_locations_checked===false && !row.stopped) {
        card.append(node("div",en?"Sitemap declarations not checked":"尚未检查站点地图声明","warn"));
      }
      hosts.append(card);
    }
    const checks=visit.term_checks;
    $("visitHelp").textContent=!checks.length?"":en
      ? "Leads include labels and search snippets. Page matches and excerpts count only pages read in this pass. One page may cover several terms."
      : "线索包含链接文字和搜索摘要。正文与摘录只统计本轮读取的页面，同一页可命中多个词。";
    if (visit.omitted_terms) $("visitHelp").append(node("span",en
      ? " · "+visit.omitted_terms+" terms over limit"
      : " · 另有 "+visit.omitted_terms+" 个词超出上限","warn"));
    for (const row of checks) {
      const card=node("div");
      if (!row.with_excerpt && !row.pdf?.quoted_pages) card.className="unquoted";
      card.append(node("strong",row.term));
      card.append(node("p",en
        ? (row.pdf?"HTML · ":"")+row.leads+" leads · "+row.unopened+" unvisited · "+row.in_text+" page matches · "+row.with_excerpt+" with excerpts"
        : (row.pdf?"网页 · ":"")+"线索 "+row.leads+" 页 · 未打开 "+row.unopened+" 页 · 正文命中 "+row.in_text+" 页 · 摘录命中 "+row.with_excerpt+" 页","note"));
      if (row.outside_excerpts) card.append(node("div",en
        ? row.outside_excerpts+" page matches outside saved excerpts"
        : "另有 "+row.outside_excerpts+" 页正文命中但未收入摘录","warn"));
      visitEvidence(card,row.term,row.excerpts);
      visitPdf(card,row);
      grid.append(card);
    }
  }

  function comparisonControls() {
    const stats=a.corroboration, panel=$("corroboration");
    panel.hidden=tab!=="results" || !(stats?.groups || stats?.comparisons || stats?.limited_hits);
    if (panel.hidden) return;
    $("compareTotals").textContent=en
      ? "Cross-checks · Similar groups "+stats.groups+" · Differences to review "+stats.conflicts
      : "交叉核查 · "+stats.groups+" 组相似内容 · "+stats.conflicts+" 处差异待核对";
    const counts=en
      ? "URLs after grouping "+stats.distinct+" · Groups spanning hosts "+stats.cross_host_groups+
        " · Cross-host comparisons "+stats.cross_checks
      : "每组保留一条后共 "+stats.distinct+" 个网址 · "+stats.cross_host_groups+" 组跨站相似 · "+
        stats.cross_checks+" 处跨站对照";
    $("compareStats").textContent=counts+
      (stats.omitted?(en?" · More comparisons omitted: "+stats.omitted:" · 另有 "+stats.omitted+" 处对照未展示"):"")+
      (stats.limited_hits?(en?" · Partially scanned observations: "+stats.limited_hits:" · "+stats.limited_hits+" 条记录未完整对照"):"");
    const list=$("comparisons");
    list.replaceChildren();
    for (const check of stats.checks) {
      const entry=node("details"), sides=node("div",undefined,"sides");
      const refs=[check.left,check.right];
      const value=ref=>check.kind==="wording"?t("cmp_"+ref.value):ref.value;
      const title=[t("cmp_"+check.kind),t("cmp_"+check.status),t("cmp_"+check.scope)];
      if (check.left.value) title.push(refs.map(value).join(" / "));
      entry.append(node("summary",title.join(" · "),check.status==="different"?"warn":""));
      for (const ref of refs) {
        const h=hits[ref.hit_id-1];
        if (!h || h.result_id!==ref.result_id) continue;
        const side=node("div");
        const label=[h.source,"#"+h.id,t("cmp_"+ref.field),ref.ocr?"OCR":""];
        side.append(node("div",label.filter(Boolean).join(" · "),"meta"),link(h.url,h.title));
        if (ref.field!=="title") side.append(node("p",h[ref.field]));
        if (h.locator) side.append(node("p",h.locator,"note"));
        sides.append(side);
      }
      entry.append(sides);
      list.append(entry);
    }
  }
  function publisherControls() {
    const groups=a.publisher_coverage, section=$("publisherStats");
    section.hidden=tab!=="results" || !groups;
    if (section.hidden) return;
    const counts=groups.baseline_urls+" → "+groups.combined_urls;
    $("publisherTotals").textContent=en
      ? "Publisher additions · "+counts+" URLs · "+groups.additional_urls+" new"
      : "发布者补查 · "+counts+" 个网址 · 去重新增 "+groups.additional_urls+" 个";
    const area=$("publisherGroups");
    area.replaceChildren();
    for (const name of ["additional","feed_only","headline_only","sitemap_only","both","feed_sitemap","headline_sitemap","all_three","known"]) {
      const count=name==="additional" ? groups.additional_urls : groups[name];
      if (!count) continue;
      const button=node("button",t("group_"+name)+" · "+count);
      button.type="button";
      button.dataset.group=name;
      button.setAttribute("aria-pressed",String(publisherGroup===name));
      button.onclick=()=>{
        publisherGroup=publisherGroup===name ? "" : name;
        page=1;
        for (const b of area.children) b.setAttribute("aria-pressed",String(b.dataset.group===publisherGroup));
        show();
      };
      area.append(button);
    }
    $("publisherProgress").textContent=en
      ? "New URLs · "+groups.additional_with_excerpt+" with excerpts · "+groups.additional_with_summary+
        " with summaries · "+groups.additional_title_only+" titles only · "+groups.additional_link_only+" links only"
      : "新增网址中，"+groups.additional_with_excerpt+" 个有原文摘录，"+groups.additional_with_summary+" 个有订阅摘要，"+
        groups.additional_title_only+" 个只有订阅标题，"+groups.additional_link_only+" 个只有链接线索。";
  }

  let passageLink=null;
  function openRecord(query,{feed="",hit=0,back=null}={}) {
    if (back) {
      const state=[feedId,feedChange,publisherGroup,batch,change,publication,windowId,windowChange,
        detail,leadTerm,jobLead,page,source,facet,$("filter").value];
      back.restore=()=>{
        [feedId,feedChange,publisherGroup,batch,change,publication,windowId,windowChange,
          detail,leadTerm,jobLead,page,source,facet,$("filter").value]=state;
        passageLink=null;
        if (back.pdf) {
          tab="pdfs";
          draw();
          const button=$("cards").querySelector('[data-pdf-hit="'+back.pdf+'"]');
          if (button) {
            button.closest("details").open=true;
            button.focus({preventScroll:true});
            button.scrollIntoView({block:"center"});
          }
          return;
        }
        selectedVisit=back.pass;
        draw();
        $("publisherVisits").open=true;
        const button=Array.from($("visitTerms").querySelectorAll("button")).find(b=>b.dataset.visitTarget===back.key);
        const origin=button || $("visitTotals");
        origin.focus({preventScroll:true});
        origin.scrollIntoView({block:"center"});
      };
    }
    passageLink=hit?{query,hit,back}:null;
    feedId=feed;feedChange=publisherGroup=batch=change=publication=windowId=windowChange="";
    detail=leadTerm="";jobLead=null;page=1;tab="results";
    source=hit?hits[hit-1].source:"";
    facet=hit?"excerpt":"";
    $("filter").value=query;
    draw();
    const passage=$("cards").querySelector(".chosenPassage blockquote");
    if (passage) {
      passage.tabIndex=-1;
      passage.focus({preventScroll:true});
      passage.scrollIntoView({block:"center"});
      return;
    }
    $("results").focus({preventScroll:true});
    $("collection").scrollIntoView();
  }

  const isLabelAddress=q=>/^(?:r[1-9][0-9]*\/)?[hm][1-9][0-9]* #[1-9][0-9]*$/.test(q);
  const originTag=record=>node("span",[
    record.ref+" #"+record.entry,t("label_"+record.field),t("label_"+record.read_status)
  ].join(" · "),"windowChip");

  function mapControls() {
    const info=a.sitemap_coverage;
    $("sitemaps").hidden=!info;
    $("sitemaps").textContent=t("sitemaps")+" ("+mapRows.length+")";
    $("mapHelp").hidden=tab!=="sitemaps";
    if (!info || tab!=="sitemaps") return;
    $("mapTotals").textContent=en
      ? info.files+" files · "+info.examined+" of "+info.entries+" entries checked · "+
        info.matches+" matches · "+info.urls+" candidate URLs · "+info.with_excerpts+" with passages"
      : info.files+" 个文件 · 已查 "+info.examined+" / "+info.entries+" 条 · 命中 "+info.matches+
        " 条 · 候选网址 "+info.urls+" 个 · 有摘录 "+info.with_excerpts+" 个";
    $("mapPending").textContent=en
      ? "Files · "+info.pending_maps+" pending · "+info.deferred_maps+" deferred · "+info.offline_children+
        " offline child links. Articles · "+info.pending_pages+" pending · "+info.deferred_pages+" deferred."
      : "文件待查 "+info.pending_maps+" 个，暂缓 "+info.deferred_maps+" 个，离线子文件链接 "+info.offline_children+
        " 条。文章待读 "+info.pending_pages+" 页，暂缓 "+info.deferred_pages+" 页。";
    const logs=$("mapLogs");
    logs.replaceChildren();
    for (const f of [...(a.sitemap_checks||[]),...maps]) {
      const box=node("div",undefined,"feedLogItem");
      const state=f.status==="empty"?t("mapEmpty"):t("label_"+f.status);
      const format=[f.format,f.gzip?"gzip":""].filter(Boolean).join(" + ");
      const title=f.roots?[f.batch,"robots.txt",f.roots.length+(en?" eligible files":" 个有效入口")]:[f.ref,state,format];
      box.append(node("strong",title.filter(Boolean).join(" · ")),node("div",f.url,"mono"));
      if (f.reason) box.append(node("p",f.reason,"warn"));
      if (f.retry_after_seconds) box.append(node("p",(en?"Retry after ":"需间隔 ")+f.retry_after_seconds+" s","warn"));
      if (f.roots) {
        box.append(node("p",en ? f.declared+" declared · "+f.withheld+" excluded · "+f.duplicates+" repeated"
          : "声明 "+f.declared+" 个入口 · 排除 "+f.withheld+" 个 · 重复 "+f.duplicates+" 个","note"));
        if (f.roots.length) {
          const roots=node("details");
          roots.append(node("summary",en?"Declared locations":"声明的入口地址"));
          roots.append(node("div",f.roots.join(" · "),"mono"));
          box.append(roots);
        }
      } else if (f.entries!==undefined) {
        box.append(node("p",en
          ? f.examined+" checked · "+f.child_urls+" child URLs · "+f.matches+" matches · "+f.urls+" article URLs"
          : "检查 "+f.examined+" 条 · 子文件 "+f.child_urls+" 个 · 命中 "+f.matches+" 条 · 文章网址 "+f.urls+" 个","note"));
        if (f.parent) box.append(node("div",(en?"From ":"来自 ")+f.parent,"mono"));
        if (f.unindexed_urls) box.append(node("p",(en?"Unindexed URLs · ":"未收录网址 · ")+f.unindexed_urls,"warn"));
        if (f.outside_previews) box.append(node("p",(en?"Labels partly shown · ":"匹配词超出预览 · ")+f.outside_previews,"warn"));
        for (const [name,values] of [
          [en?"Skipped":"跳过",f.skipped],[en?"Warnings":"提示",f.warnings],
          [en?"Omitted children":"未保留的子文件",f.omitted_children],
          [en?"Omitted matches":"未保留的匹配",f.omitted_matches]
        ]) {
          const pairs=Object.entries(values).map(([key,n])=>(words["label_"+key]?t("label_"+key):key)+" × "+n);
          if (pairs.length) box.append(node("p",[name,...pairs].join(" · "),"warn"));
        }
      }
      if (f.roots && f.remaining) box.append(node("p",(en?"Locations over limit · ":"超出上限的入口 · ")+f.remaining,"warn"));
      box.append(node("div",[f.checked_at,f.sha256?"SHA-256 "+f.sha256:""].filter(Boolean).join(" · "),"mono"));
      box.append(node("p",f.terms.join(" / "),"meta"));
      if (f.omitted_terms) box.append(node("p",(en?"Terms over limit ":"检索词超限 ")+f.omitted_terms,"warn"));
      if (f.ref) box.dataset.mapFile=f.ref;
      logs.append(box);
    }
    for (const [host,count] of Object.entries(info.remaining_by_host)) {
      logs.append(node("p",host+" · "+count+(en?" unvisited · sitemap-items --queue":" 个待检查文件 · sitemap-items --queue"),"note"));
    }
  }

  const mapTime=(row,k)=>row[k]+(row[k+"_local"]?" ("+t("mapLocal")+")":"");
  function mapDetails(card,x) {
    for (const [k,text] of [["news_published","mapDate"],["lastmod","mapUpdate"]]) {
      if (x[k]) card.append(node("p",t(text)+" · "+mapTime(x,k),"note"));
    }
    if (x.map_ref) {
      const button=node("button",t("mapFile")+" · "+x.map_ref);
      button.type="button";
      button.onclick=()=>{
        $("mapDetail").open=true;
        const record=Array.from($("mapLogs").children).find(row=>row.dataset.mapFile===x.map_ref);
        if (record) {
          record.tabIndex=-1;
          record.focus();
          record.scrollIntoView({block:"center"});
        }
      };
      card.append(button);
    }
  }

  function headlineControls() {
    const info=a.headline_coverage;
    $("headlines").hidden=!info;
    $("headlines").textContent=t("headlines")+" ("+labelRows.length+")";
    $("headlineHelp").hidden=tab!=="headlines";
    if (!info || tab!=="headlines") return;
    $("headlineTotals").textContent=en
      ? info.examined+" of "+info.anchors+" labels checked · "+info.matches+" matched · "+
        info.urls+" candidate URLs · "+info.with_excerpts+" with saved passages · "+
        info.pending_pages+" pages pending · "+info.deferred_pages+" deferred"
      : "共 "+info.anchors+" 个链接，检查 "+info.examined+" 个标签 · 命中 "+info.matches+
        " 个 · 候选网址 "+info.urls+" 个 · 有摘录 "+info.with_excerpts+" 个 · 待读 "+
        info.pending_pages+" 页 · 暂缓 "+info.deferred_pages+" 页";
    if (info.with_shared_page) $("headlineTotals").textContent+=en
      ? " · "+info.with_shared_page+" share another URL’s page"
      : " · 另有 "+info.with_shared_page+" 个网址与已读页面共用路径";
    const logs=$("headlineLogs");
    logs.replaceChildren();
    for (const f of listings) {
      const box=node("div",undefined,"feedLogItem");
      box.append(node("strong",[f.ref,t("label_"+f.status),f.encoding].filter(Boolean).join(" · ")),
        node("div",f.url,"mono"));
      if (f.reason) box.append(node("p",f.reason,"warn"));
      if (f.retry_after_seconds) box.append(node("p",(en?"Retry after ":"需间隔 ")+f.retry_after_seconds+" s","warn"));
      if (f.anchors!==undefined) {
        box.append(node("p",en
          ? f.examined+" of "+f.anchors+" labels checked · "+f.matches+" matches · "+f.urls+" candidate URLs"
          : f.anchors+" 个链接中检查 "+f.examined+" 个标签 · 命中 "+f.matches+" 个 · 候选网址 "+f.urls+" 个","note"));
        if (f.extra_labels) box.append(node("p",(en?"Links with multiple matching labels · ":"有多段匹配文字 · ")+f.extra_labels,"note"));
        if (f.outside_previews) box.append(node("p",(en?"Links with omitted matches · ":"未显示全部匹配词 · ")+f.outside_previews,"warn"));
        const skipped=Object.entries(f.skipped).map(([k,n])=>t("label_"+k)+" "+n);
        if (skipped.length) box.append(node("p",skipped.join(" · "),"note"));
        if (f.remaining) {
          const omitted=Object.entries(f.omitted_matches).map(([k,n])=>t("label_"+k)+" "+n);
          box.append(node("p",[(en?"Matches beyond limit · ":"超出上限的匹配 · ")+f.remaining,...omitted].join(" · "),"warn"));
        }
        if (f.unindexed_urls) box.append(node("p",en
          ? f.unindexed_urls+" distinct candidate URLs on this page were not indexed"
          : "此页有 "+f.unindexed_urls+" 个不同的候选网址未收录","warn"));
      }
      box.append(node("div",[f.checked_at,f.sha256?"SHA-256 "+f.sha256:""].filter(Boolean).join(" · "),"mono"));
      box.append(node("p",f.terms.join(" / "),"meta"));
      if (f.omitted_terms) box.append(node("p",(en?"Terms over limit ":"检索词超限 ")+f.omitted_terms,"warn"));
      logs.append(box);
    }
  }

  function labelControls() {
    const group=$("labelScope"), picker=$("labelTerm"), note=$("labelProgress");
    group.hidden=!listTab(tab);
    if (group.hidden) { labelTerm="";return; }
    const rows=tab==="sitemaps" ? maps : listings;
    const summary=new Map();
    const keys=["matches","eligible","indexed","retained","quoted"];
    for (const f of rows) {
      if (f.status==="error" || f.format==="sitemapindex" ||
          (source && f.ref!==source) || (batch && f.batch!==batch)) continue;
      const counts=new Map((f.term_counts||[]).map(v=>[v.term,v]));
      for (const term of f.terms) {
        const name=fold(term);
        if (!summary.has(name)) summary.set(name,{term,complete:true,...Object.fromEntries(keys.map(k=>[k,0]))});
        const totals=summary.get(name), fields=counts.get(term);
        if (!fields) totals.complete=false;
        else for (const k of keys) totals[k]+=fields[k];
      }
    }
    if (!summary.has(labelTerm)) labelTerm="";
    group.hidden=!summary.size;
    picker.replaceChildren(new Option(t("anyLabelTerm"),""));
    for (const [name,v] of summary) {
      const count=v.complete ? " · "+v.retained+"/"+v.matches : "";
      picker.add(new Option(v.term+count,name));
    }
    picker.value=labelTerm;
    const row=summary.get(labelTerm);
    const partial=[...summary.values()].filter(v=>v.complete && v.indexed<v.eligible).length;
    if (!row) {
      note.textContent=partial
        ? (en ? partial+" terms have unindexed candidate positions. Choose a term to check." :
          "有 "+partial+" 个词的候选位置未全部收录，可选词核对。")
        : t("labelTermHint");
    } else if (!row.complete) note.textContent=t("labelTermUnknown");
    else note.textContent=en
      ? row.retained+"/"+row.matches+" matches saved · "+row.indexed+"/"+row.eligible+" eligible positions indexed · "+
        row.quoted+" with this term in a saved excerpt"
      : "匹配位置保留 "+row.retained+" / "+row.matches+" · 同站候选收录 "+row.indexed+" / "+row.eligible+
        " · 原文摘录有此词 "+row.quoted+" 处";
    note.className=(row ? row.complete && row.indexed<row.eligible : partial)?"note warn":"note";
  }

  function linkMatch({log:f,item:x},query) {
    if (labelTerm && !x.matched?.some(term=>fold(term)===labelTerm)) return false;
    if ((batch && f.batch!==batch) || (source && f.ref!==source)) return false;
    const other=x.other_labels || [];
    const changeKey=tab==="sitemaps" && x.change==="additional"?"map_only":x.change;
    if (facet && ![x.status,x.read_status,x.map_status,changeKey,x.field,...Object.keys(x.term_checks || {}),...other.map(row=>row.field)]
      .some(k=>k && facet==="label_"+k)) return false;
    if (isLabelAddress(query)) return fold(entryAddress(f,x))===query;
    return !query || [entryAddress(f,x),f.url,x.url,x.title,x.result_id,x.lastmod,x.news_published,
      ...(x.matched||[]),...other.map(row=>row.title),x.field&&t("label_"+x.field),t("label_"+x.status)]
      .some(v=>fold(v).includes(query));
  }

  function linkCard({log:f,item:x}) {
    const card=node("article"), meta=node("div",undefined,"meta");
    const fromMap=tab==="sitemaps";
    card.dataset[fromMap?"sitemapRef":"headlineRef"]=entryAddress(f,x);
    meta.append(node("span",entryAddress(f,x),"position"));
    if (x.field) meta.append(node("span",t("label_"+x.field)));
    meta.append(node("span",t("label_"+x.status),x.status==="candidate"?"tag ok":"tag skipped"));
    if (x.status==="navigation" && x.address!=="candidate") meta.append(node("span",t("label_"+x.address),"tag"));
    if (x.change) meta.append(node("span",t(fromMap && x.change==="additional"?"label_map_only":"label_"+x.change),"tag"));
    if (x.read_status) meta.append(node("span",t("label_"+x.read_status),x.read_status==="read"?"tag ok":"tag"));
    if (x.map_status) meta.append(node("span",t("label_"+x.map_status),x.map_status==="map_checked"?"tag ok":"tag"));
    const title=node("h3");
    title.append(x.url ? link(x.url,x.title || x.url) : node("span",x.title || t("mapHidden")));
    card.append(meta,title);
    if (x.title && x.url) card.append(node("div",x.url,"mono"));
    if (x.matched) card.append(node("p",x.matched.join(" / "),"meta"));
    if (x.title && Array.from(x.title).length<x.length) card.append(node("p",t("label_shortened"),"note"));
    for (const extra of x.other_labels || []) {
      const label=node("div",undefined,"secondaryLabel");
      label.append(node("span",t("label_"+extra.field),"tag"),node("span",extra.title));
      if (Array.from(extra.title).length<extra.length) label.append(node("span",t("label_shortened"),"note"));
      card.append(label);
    }
    if (x.not_shown?.length) card.append(node("p",t("label_terms")+" · "+x.not_shown.join(" / "),"warn"));
    if (fromMap) mapDetails(card,x);
    const from=node("div",t(fromMap?"mapOrigin":"label_publisher")+" · ","meta");
    from.append(link(f.url,f.url));
    card.append(from);
    for (const [status,terms] of Object.entries(x.term_checks || {})) {
      card.append(node("p",t("label_"+status)+" · "+terms.join(" / "),status==="unchecked"?"warn":"note"));
    }
    if (x.hit_id) {
      const controls=node("div",undefined,"headlineActions");
      const inspect=node("button",t("feedEvidence"));
      inspect.type="button";
      inspect.onclick=()=>openRecord(entryAddress(f,x));
      controls.append(inspect);
      if (x.first_excerpt) {
        const first=hits[x.first_excerpt-1];
        const passage=node("div",undefined,"evidence");
        if (x.excerpt_url) passage.append(node("p",t("sharedPageHelp"),"warn"),link(x.excerpt_url,x.excerpt_url));
        if (first.pdf?.ocr) passage.append(ocrNote(first));
        passage.append(node("strong",t("field_quote")+" · #"+first.id+" · "+first.locator),
          node("blockquote",first.quote));
        card.append(passage);
        const showPassages=node("button",t("label_show")+" ("+x.excerpt_count+")");
        showPassages.type="button";
        showPassages.onclick=()=>openRecord(first.result_id,{hit:first.id});
        controls.append(showPassages);
      }
      card.append(controls);
    }
    return card;
  }

  function ocrNote(hit) {
    const data=hit.pdf.ocr;
    const note=node("div",undefined,"ocrNote");
    const label=node("strong",en?"Machine-read · OCR":"OCR 识别");
    const page=en?"Verify page "+hit.page:"核对第 "+hit.page+" 页原图";
    note.append(label,node("span",data.languages+" · "+data.edge+" px"),link(hit.url+"#page="+hit.page,page+" ↗"));
    if (data.disagreement==="numbers") note.append(node("strong",en?
      "Two readings differ on numbers on this page.":"本页两次识别的数字有差异。","warn"));
    else if (data.disagreement) note.append(node("span",en?
      "The readings of this page differ.":"本页两次识别的文字有差异。"));
    if (data.low_confidence) note.append(node("span",en?
      data.low_confidence+" low-confidence tokens on this page":
      "本页有 "+data.low_confidence+" 个识别把握较低的词"));
    return note;
  }
  function ocrPages(log) {
    const list=node("div",undefined,"ocrPages");
    const scan=log.ocr;
    list.append(node("strong","OCR · Tesseract · "+scan.languages));
    list.append(node("p",en?"Compare names, dates, numbers and units with the original. Confidence is per token, not a guarantee.":
      "请对照原图核实名称、日期、数字和单位。低置信度按词统计，其余内容也可能有误。","note"));
    if (scan.compared_to) list.append(node("p",en?
      "Second rendering. Only terms with more occurrences on a page are listed. The two readings share one source.":
      "同一文件第二次识别。只列出该页命中次数增加的词，两次识别共用一个来源。","note"));
    for (const r of scan.pages) {
      const row=node("div");
      const key=en?"Page "+r.page:"第 "+r.page+" 页";
      const value=r.status==="error" ? (en?"Failed · ":"识别失败 · ")+r.reason :
        r.status==="empty" ? (en?"No recognized text":"未识别出文字") : en?
        r.characters+" characters · "+r.low_confidence+" of "+r.words+" tokens below 60":
        r.characters+" 个字符 · "+r.words+" 个词中有 "+r.low_confidence+" 个置信度低于 60";
      row.append(link(log.url+"#page="+r.page,key+" ↗"),node("span",r.edge+" px · "+value));
      if (r.disagreement==="numbers") row.append(node("strong",en?"Numbers differ":"两次识别的数字有差异","warn"));
      list.append(row);
    }
    return list;
  }
  function pdfControls() {
    const info=a.pdf_coverage;
    $("pdfs").hidden=!pdfRows.length;
    $("pdfs").textContent=t("pdfs")+" ("+pdfRows.length+")";
    $("pdfHelp").hidden=tab!=="pdfs";
    if (!info || tab!=="pdfs") return;
    const count=info.states, left=(count.pending||0)+(count.partial||0);
    $("pdfTotals").textContent=en
      ? info.documents+" files · "+left+" pending or incomplete · "+info.excerpts+" saved excerpts · "+info.failed+" failed reads"
      : info.documents+" 份文档 · "+left+" 份未查或未查完 · "+info.excerpts+" 条摘录 · "+info.failed+" 次读取失败";
    if (info.ocr_attempts) $("pdfTotals").textContent+=en
      ? " · "+info.ocr_excerpts+" OCR excerpts to verify"
      : " · "+info.ocr_excerpts+" 条 OCR 摘录需核对";
    if (info.ocr_new_excerpts) $("pdfTotals").textContent+=en
      ? " · "+info.ocr_new_excerpts+" excerpts from a second rendering"
      : " · 其中 "+info.ocr_new_excerpts+" 条来自第二次识别";
    if (info.missing_occurrences) $("pdfTotals").textContent+=en
      ? " · "+info.missing_occurrences+" mentions outside excerpts"
      : " · "+info.missing_occurrences+" 处命中尚未摘录";
    if (info.edge_occurrences) $("pdfTotals").textContent+=en
      ? " · "+info.edge_occurrences+" near excerpt edges"
      : " · "+info.edge_occurrences+" 处靠近摘录边缘";
    $("pdfOmitted").textContent=!info.omitted_links?"":(en
      ? "Attachment links beyond a page limit across all checks · "+info.omitted_links+". Later checks may recover them."
      : "历次网页检查有 "+info.omitted_links+" 处附件链接超过当时的上限。后续补查可能已经找回。");
  }
  function pdfMatch(row,q) {
    if (source && row.host!==source) return false;
    if (facet==="pdf_multiple" ? row.versions<2 :
        facet==="pdf_has_quotes" ? !row.reads.some(ref=>pdfChecks.get(ref)?.excerpts) :
        facet==="pdf_context_filter" ? !row.next_context :
        facet==="pdf_ocr_filter" ? !row.ocr_pages :
        facet==="pdf_blank_filter" ? !row.blank_pages :
        facet==="pdf_numbers_filter" ? !row.ocr_number_pages?.length :
        facet==="pdf_unquoted_filter" ? !row.unquoted_terms?.length && !row.missing_occurrences :
        facet && facet!=="pdf_"+row.state) return false;
    const contains=x=>fold(x).includes(q);
    return !q || [row.id,row.url,row.host,t("pdf_"+row.state)].some(contains)
      || row.origins.some(o=>[o.ref,o.via,o.title,o.source,o.batch].some(contains))
      || row.reads.some(ref=>{
        const r=pdfChecks.get(ref);
        return [ref,r.sha256,r.reason,t("pdf_"+r.method),r.ocr?.languages,...r.terms].some(contains)
          || Object.values(r.matches||{}).some(list=>list.some(n=>contains("page "+n)||contains("第 "+n+" 页")))
          || r.hit_ids.some(id=>contains(hits[id-1].quote));
      });
  }
  function pdfPass(log,q) {
    const box=node("details",undefined,"pdfPass");
    let label=log.ref+" · "+t("pdf_"+log.method);
    if (log.ocr) label+=(log.ocr.full_page?(en?" · Full-page OCR ":" · 整页 OCR "):" · OCR ")+log.ocr.languages;
    if (log.ocr?.compared_to) label+=en?" · Additional matches":" · 补充命中";
    if (log.recovery_limit) label+=en?" · Recovery":" · 批量补查";
    if (log.requested_occurrence) label+=en?" · Occurrence #"+log.requested_occurrence:" · 第 "+log.requested_occurrence+" 次出现";
    const span=log.first_page===log.last_page?String(log.first_page):log.first_page+"–"+log.last_page;
    const range=span+" / "+log.pages;
    const meta=log.status==="error" ? log.reason :
      (en?(log.first_page===log.last_page?"Page ":"Pages ")+range+" · "+log.excerpts+" excerpts":"第 "+range+" 页 · "+log.excerpts+" 条摘录");
    box.append(node("summary",label+" · "+meta));
    box.append(node("p",(en?"Checked terms · ":"本次查词 · ")+log.terms.join(" / "),"meta"));
    if (log.status==="error") {
      box.append(node("p",log.started+" · "+log.reason,"warn"));
      return box;
    }
    const timing=node("p",(log.checked_at||log.started)+" · SHA-256 · "+log.sha256,"mono");
    box.append(timing);
    if (log.ocr) box.append(ocrPages(log));
    for (const [term,indices] of Object.entries(log.matches)) {
      const pages=en?term+(indices.length===1?" · page ":" · pages ")+indices.join(", "):term+" · 第 "+indices.join("、")+" 页";
      const rows=log.occurrences?.[term];
      const total=rows?.reduce((n,r)=>n+r.total,0);
      const omitted=log.unquoted_occurrences?.[term];
      const saved=total-(Number.isInteger(omitted)?omitted:0);
      const label=total?(en?" · Quoted this pass "+saved+"/"+total:" · 本次摘录 "+saved+"/"+total+" 处"):"";
      box.append(node("p",pages+label));
    }
    if (log.status==="no_match") box.append(node("p",log.ocr?.compared_to?
      (en?"No additional matches.":"未发现新增命中。"):(en?"No term found in this slice.":"这组页面没有命中。")));
    for (const [values,cn,english] of [
      [log.blank_pages,"无可提取文字","No extracted text"],
      [log.shortened_pages,"只检查了开头","Text shortened on pages"],
      [log.unquoted_terms,"未摘录的词","Terms without a quotation"],
    ]) {
      if (values.length) box.append(node("p",(en?english:cn)+" · "+values.join(", "),"warn"));
    }
    for (const id of log.hit_ids) {
      const hit=hits[id-1], row=node("div",undefined,"pdfEvidence");
      const page=hit.page, key=en?"Page "+page:"第 "+page+" 页";
      const shortcut=node("button",(en?"Inspect excerpt #":"核对摘录 #")+id,"pdfJump");
      shortcut.type="button";
      shortcut.dataset.pdfHit=String(id);
      shortcut.onclick=()=>openRecord(hit.result_id,{hit:id,back:{pdf:id,term:log.ref+" · "+key}});
      const actions=node("div",undefined,"meta");
      actions.append(hit.pdf.ocr?node("span",key):link(log.url+"#page="+page,key+" ↗"),shortcut);
      const positions=hit.pdf.terms.map(term=>{
        const span=hit.pdf.ordinals?.[term];
        if (!span) return term;
        const range=span[0]===span[1]?span[0]:span.join("–");
        return en?term+" · #"+range:term+" · 第 "+range+" 处";
      });
      row.append(actions);
      if (hit.pdf.ocr) row.append(ocrNote(hit));
      row.append(node("blockquote",hit.quote),node("p",positions.join(" / "),"note"));
      box.append(row);
      if (q && fold(hit.quote).includes(q)) box.open=true;
    }
    return box;
  }
  function pdfMentions(row) {
    const panel=node("div",undefined,"pdfMentions");
    const total=row.matched_occurrences, left=row.missing_occurrences;
    const count=(total-left)+" / "+total;
    panel.append(node("strong",en?"Mentions in excerpts · "+count:"已摘录的命中 · "+count));
    panel.append(node("p",en?"Latest file, all checked terms. Repeated checks of the same mention count once.":
      "统计最近文件版本中查过的所有词，同一处命中重复检查只计一次。","note"));
    if (row.variant_pages?.length) panel.append(node("p",en?"Counts include different text extractions on pages "+row.variant_pages.join(", "):
      "以下页码有多个提取版本，已分别计数 · "+row.variant_pages.join("、"),"warn"));
    if (row.edge_occurrences) panel.append(node("p",en?
      row.edge_occurrences+" mentions near an excerpt edge. Review neighboring numbers or corrections on the source pages.":
      row.edge_occurrences+" 处命中靠近摘录边缘，请对照原页核对相邻的数字或更正说明。","warn"));
    if (row.next_context) {
      const list=node("ul");
      for (const gap of row.gap_examples) {
        const entry=node("li");
        const label=en?"Page "+gap.page:"第 "+gap.page+" 页";
        let pos="";
        if (gap.missing) pos+=en?" · "+gap.missing+" missing":" · 尚缺 "+gap.missing+" 处";
        if (gap.edge) pos+=en?" · "+gap.edge+" near edges":" · 靠近边缘 "+gap.edge+" 处";
        pos+=en?" · first #"+gap.first_context_gap:" · 从第 "+gap.first_context_gap+" 处开始";
        entry.append(link(row.url+"#page="+gap.page,label+" ↗"),document.createTextNode(" · "+gap.term+pos));
        list.append(entry);
      }
      panel.append(list);
      if (row.gap_groups>row.gap_examples.length) panel.append(node("p",en?
        "Showing the first 8 of "+row.gap_groups+" term and page pairs.":"共 "+row.gap_groups+" 组词与页码，列出前 8 组。","note"));
      const help=node("details");
      help.append(node("summary",en?"How to review missing excerpts":"如何补查"));
      help.append(node("p",en?"List missing positions offline. Replace RUN with the saved report directory.":
        "将 RUN 换成已保存的报告目录，即可离线查看缺口。","note"),
        node("code","pdf-items RUN --id "+row.id+" --needs-context"));
      help.append(node("p",en?"To save up to eight more excerpts, repeat the pdfs command with the same URL and input. Replace the page or occurrence selection with this option.":
        "用相同的地址和输入来源再次运行 pdfs，将页码或出现序号选项换成下面的参数，最多再保留 8 条摘录。","note"),
        node("code","--recover 8"));
      panel.append(help);
    }
    return panel;
  }
  function pdfCard(row,q) {
    const el=node("article",undefined,"pdfCard"), meta=node("div",undefined,"meta");
    meta.append(node("span",row.id,"position"),node("span",row.host),
      node("span",t("pdf_"+row.state),"tag "+(row.state==="read"?"ok":"skipped")));
    const heading=node("h3");
    heading.append(link(row.url,row.origins[0]?.title||row.url));
    el.append(meta,heading);
    if (row.origins.length) {
      const origins=node("details");
      origins.append(node("summary",(en?"Link origins":"链接出处")+" ("+row.origin_count+")"));
      for (const o of row.origins) {
        const label=o.ref || [o.batch,o.source,"#"+o.hit_id].filter(Boolean).join(" · ");
        const line=node("p");
        line.append(o.via?link(o.via,label):node("span",label),document.createTextNode(" · "+o.title));
        origins.append(line);
      }
      if (row.origin_count>row.origins.length) origins.append(node("p",
        en?"Showing the first "+row.origins.length+" origins.":"仅列前 "+row.origins.length+" 个出处。","note"));
      el.append(origins);
    }
    if (row.pages) {
      const count=row.checked_pages+" / "+row.pages;
      const msg=en?"Pages checked · "+count:"已检查 "+count+" 页";
      const progress=node("progress");
      progress.max=row.pages; progress.value=row.checked_pages; progress.setAttribute("aria-label",msg);
      el.append(node("p",msg+(row.next_page?(en?" · Next page ":" · 下一页 ")+row.next_page:"")),progress);
      if (row.matched_terms.length) el.append(node("p",(en?"Matched · ":"命中 · ")+row.matched_terms.join(" / ")));
      if (row.blank_pages || row.shortened_pages) el.append(node("p",en?
        row.blank_pages+" pages without text · "+row.shortened_pages+" shortened pages":
        row.blank_pages+" 页无文字 · "+row.shortened_pages+" 页未完整提取","warn"));
    }
    if (row.ocr_attempts) el.append(node("p",en?
      row.ocr_pages+" pages with OCR text · "+row.ocr_weak_pages+" with low confidence · "+row.ocr_failed+" failed attempts":
      "OCR 读出 "+row.ocr_pages+" 页文字 · "+row.ocr_weak_pages+" 页含低置信度词 · "+row.ocr_failed+" 次识别失败","warn"));
    if (row.ocr_number_pages?.length) {
      const mismatch=node("p",en?"Verify numbers on these pages · ":"两次 OCR 的数字有差异，请核对原页 · ","warn");
      for (const n of row.ocr_number_pages.slice(0,12)) {
        mismatch.append(link(row.url+"#page="+n,en?"Page "+n:"第 "+n+" 页"),document.createTextNode(" "));
      }
      if (row.ocr_number_pages.length>12) mismatch.append(document.createTextNode(en?"See each check for all pages.":"完整页码见各次检查。"));
      el.append(mismatch);
    }
    if (row.matched_occurrences) el.append(pdfMentions(row));
    if (row.versions>1) el.append(node("p",en?"Different input versions. Progress covers the latest successful version and term set.":
      "同一链接存在不同版本，进度只统计最近一次成功读取的版本与检索词。","warn"));
    if (row.last_error) el.append(node("p",row.last_error,"warn"));
    const receipts=row.reads.map(ref=>pdfChecks.get(ref));
    const views=receipts.map(r=>pdfPass(r,q));
    if (!q && views.length) views[views.length-1].open=true;
    el.append(...views);
    return el;
  }

  function feedControls() {
    const active=tab==="feeds";
    const hasAny=feeds.length || publisherChecks.length;
    $("feeds").hidden=!hasAny;
    $("feeds").textContent=t("feeds")+" ("+feedRows.length+")";
    $("feedHelp").hidden=!active;
    $("feedScope").hidden=(!active && tab!=="results") || !feeds.length;
    if (!hasAny) return;
    const picker=$("feedId"),impact=$("feedChange");
    picker.replaceChildren(new Option(t("allFeeds"),""));
    for (const log of feeds) picker.add(new Option(feedLabel(log),log.ref));
    picker.value=feedId;
    impact.replaceChildren(new Option(t("any"),""));
    for (const key of ["new_url","new_evidence","repeat"]) impact.add(new Option(t(key),key));
    impact.value=feedChange;
    if (!active) return;
    const info=a.feed_coverage;
    $("feedTotals").textContent=info ? (en
      ? info.examined+" checked · "+info.term_matches+" matched ("+info.unretained_matches+
        " could not be retained) · "+info.kept+" kept · "+
        info.additional_urls+" new URLs · "+info.updated_urls+" with different records"
      : "检查 "+info.examined+" 条 · 命中 "+info.term_matches+" 条（其中 "+info.unretained_matches+
        " 条无法收录）· 保留 "+info.kept+
        " 条 · 新增 "+info.additional_urls+" 个网址 · "+info.updated_urls+" 个旧网址有不同记录")
      : t("feed_none");
    const list=$("feedLogs");
    list.replaceChildren();
    for (const p of publisherChecks) {
      const box=node("div",undefined,"feedLogItem");
      box.append(node("strong",[p.batch,t("feed_publisher"),t("feed_"+p.status)].filter(Boolean).join(" · ")));
      box.append(node("div",p.url,"mono"));
      if (p.reason) box.append(node("p",p.reason,"warn"));
      if (p.excluded || p.omitted) box.append(node("p",en
        ? p.excluded+" excluded · "+p.omitted+" more candidates beyond the list"
        : p.excluded+" 个链接不符合条件 · "+p.omitted+" 个入口超出展示上限","note"));
      for (const url of p.continued || []) box.append(node("div",(en?"Checked later · ":"后续已查 · ")+url,"mono"));
      for (const url of p.pending) box.append(node("div",(en?"Pending · ":"待查 · ")+url,"mono"));
      list.append(box);
    }
    for (const f of feeds) {
      const box=node("div",undefined,"feedLogItem");
      box.append(node("strong",feedLabel(f)));
      const summary=[t("feed_"+f.status),f.format?.toUpperCase(),f.encoding,f.reason];
      if (f.examined) summary.push(en
        ? f.term_matches+" of "+f.examined+" matched · "+f.kept+" kept"
        : "共检查 "+f.examined+" 条 · 命中 "+f.term_matches+" 条 · 保留 "+f.kept+" 条");
      if (f.namespace_spaces) summary.push(en
        ? "Inserted "+f.namespace_spaces+" missing spaces between namespace declarations"
        : "解析时在命名空间声明之间补了 "+f.namespace_spaces+" 个空格");
      if (f.has_more) summary.push(t("feedMore"));
      if (f.remaining) summary.push(t("feedUnseen")+" "+f.remaining);
      if (f.omitted_terms) summary.push((en?"Terms over limit ":"检索词超限 ")+f.omitted_terms);
      if (f.retry_after_seconds) summary.push((en?"Retry after ":"需间隔 ")+f.retry_after_seconds+" s");
      box.append(node("div",summary.filter(Boolean).join(" · "),"note"));
      if (f.url) box.append(node("div",f.url,"mono"));
      box.append(node("div",[f.checked_at,f.sha256 ? "SHA-256 "+f.sha256:""].filter(Boolean).join(" · "),"mono"));
      box.append(node("p",f.terms.join(" / "),"meta"));
      list.append(box);
    }
  }

  function feedCard({log:f,item:x}) {
    const card=node("article"),meta=node("div",undefined,"meta");
    card.dataset.feedRef=entryAddress(f,x);
    meta.append(node("span",entryAddress(f,x),"position"),
      node("span",t("feed_"+x.status),x.status==="matched"?"tag ok":"tag skipped"),
      node("span",f.label || f.format?.toUpperCase()));
    if (x.published) meta.append(node("span",day(x)));
    const records=x.hit_ids.map(id=>hits[id-1]);
    for (const key of new Set(records.map(h=>h.feed.change))) meta.append(node("span",t(key),"tag"));
    const title=node("h3"), label=x.title || x.url || t("feed_no_text");
    title.append(x.url ? link(x.url,label) : node("span",label));
    card.append(meta,title);
    if (x.matched.length) card.append(node("p",x.matched.join(" / "),"mono"));
    if (x.withheld) card.append(node("p",t("feed_held"),"warn"));
    if (x.invalid_date) card.append(node("p",t("feed_badDate"),"warn"));
    if (x.partial_text) card.append(node("p",t("feed_preview"),"note"));
    if (x.unread_content) card.append(node("p",t("feed_"+x.unread_content),"warn"));
    if (x.unrepresented) card.append(node("p",t("feedMissing")+" · "+x.unrepresented.join(" / "),"warn"));
    if (records.length) {
      for (const h of records) {
        const info=[x.published ? "" : day(h),h.feed.field,"#"+h.id,h.result_id];
        card.append(node("div",info.filter(Boolean).join(" · "),"meta"));
        if (h.snippet) card.append(node("p",h.snippet));
        else card.append(node("span",t("metadataTag"),"tag"));
      }
      const button=node("button",t("feedEvidence"));
      button.type="button";
      button.onclick=()=>openRecord(entryAddress(f,x),{feed:f.ref});
      card.append(button);
    }
    if (x.related) {
      const related=node("div",undefined,"evidence");
      related.append(node("strong",t("feedSecondary")));
      for (const lead of x.related) {
        const line=node("p");
        line.append(lead.url ? link(lead.url,lead.text) : node("span",lead.text));
        related.append(line);
      }
      if (x.remaining_related) related.append(node("p",(en?"More matches · ":"另有命中 · ")+x.remaining_related,"warn"));
      card.append(related);
    }
    return card;
  }

  function feedMatch({log:f,item:x},query) {
    if ((batch && f.batch!==batch) || (feedId && f.ref!==feedId)) return false;
    if (source && "feed/"+f.format!==source) return false;
    if (facet && facet!=="feed_"+x.status && !(
      (facet==="feed_held" && x.withheld) || (facet==="feed_links" && x.related)
      || (facet==="feed_preview" && x.partial_text) || (facet==="feed_unread" && x.unread_content)
      || (facet==="feed_unretained" && x.matched.length && !x.hit_ids.length)
    )) return false;
    if (isFeedAddress(query) && fold(entryAddress(f,x))!==query) return false;
    const contains=part=>fold(part).includes(query);
    const matchEntry=!query || [entryAddress(f,x),f.label,x.title,x.url,x.published,...x.matched].some(contains)
      || x.related?.some(r=>[r.text,r.url,...r.matched].some(contains));
    if (matchEntry && !feedChange) return true;
    return x.hit_ids.some(id=>{
      const h=hits[id-1];
      return (!feedChange || h.feed.change===feedChange)
        && (matchEntry || [h.title,h.snippet,h.result_id].some(contains));
    });
  }

  function dateControls() {
    const overview=tab==="windows";
    const log=tab==="jobs";
    $("windows").hidden=!intervals.length;
    $("windows").textContent=t("windows")+" ("+intervals.length+")";
    $("windowHelp").hidden=!overview;
    $("dateScope").hidden=tab==="pdfs" || tab==="feeds" || listTab(tab) || overview || (!intervals.length && (!hasDates || log));
    $("windowScope").hidden=!intervals.length;
    $("pubScope").hidden=!hasDates || log;
    $("impactScope").hidden=!intervals.length || log;
    if (hasDates) {
      const select=$("publication");
      select.replaceChildren(new Option(t("anyDate"),""));
      for (const key of ["inside","outside","uncertain","unknown"]) {
        select.add(new Option(t(key),key));
      }
      select.value=publication;
    }
    if (!intervals.length) return;
    const select=$("windowId");
    select.replaceChildren(new Option(t("allWindows"),""));
    for (const w of intervals) select.add(new Option(optionLabel(w),w.id));
    select.value=windowId;
    const impact=$("windowChange");
    impact.replaceChildren(new Option(t("allWindows"),""));
    for (const key of ["new_url","new_evidence","repeat"]) {
      impact.add(new Option(t(key),key));
    }
    impact.value=windowChange;
    const total=a.date_search.additional_urls, updated=a.date_search.updated_urls;
    $("windowTotals").textContent=en
      ? "Date searches found "+a.date_search.urls+" URLs, including "+total+
        " absent from other searches and "+updated+" known URLs with different text or metadata."
      : "日期检索共找到 "+a.date_search.urls+" 个网址，补到 "+total+" 个新网址，另有 "+
        updated+" 个已见网址出现了不同的文字或元数据。";
  }

  function windowCard(x) {
    const article=node("article",undefined,"windowCard");
    const meta=node("div",undefined,"meta");
    meta.append(node("span",[x.batch,x.id,x.source].filter(Boolean).join(" · "),"position"));
    const done=["results","empty"].includes(x.status);
    meta.append(node("span",t(windowStatus(x.status)),done?"tag ok":"tag skipped"));
    meta.append(node("span",t(x.date_kind)+" · "+x.field));
    const bounds=node("h3",windowText(x));
    const counts=en
      ? x.hits+" observations · "+x.urls+" URLs · "+x.additional_urls+" additional · "+x.updated_urls+" with different records"
      : x.hits+" 条记录 · "+x.urls+" 个网址 · 补到 "+x.additional_urls+" 个 · "+x.updated_urls+" 个旧网址有新内容";
    const status=[
      en ? x.completed+" completed" : "已完成 "+x.completed+" 项",
      x.unresolved ? (en ? x.unresolved+" unresolved" : "未完成 "+x.unresolved+" 项") : "",
      x.capped ? (en ? x.capped+" capped" : "达到上限 "+x.capped+" 项") : "",
      x.exhausted ? (en ? x.exhausted+" skipped after the last page" : "已到末页，跳过 "+x.exhausted+" 项") : "",
    ].filter(Boolean).join(" · ");
    article.append(meta,bounds,node("p",counts),node("p",status,"meta"));
    const checks=Object.entries(x.returned_dates).map(([key,n])=>(
      key==="unknown" ? (en?"Unverified field date":"字段日期不明") : t(key))+" × "+n);
    if (checks.length) article.append(node("p",checks.join(" · "),x.returned_dates.outside?"warn":"meta"));
    const controls=node("div",undefined,"windowControls");
    for (const [label,disabled] of [
      ["leadShow",!x.urls],["windowExtra",!x.additional_urls],["windowLog",false],
      ...(x.updated_urls ? [["windowUpdated",false]] : []),
    ]) {
      const b=node("button",t(label));
      b.disabled=disabled;
      b.type="button";
      b.setAttribute("aria-label",t(label)+" · "+windowLabel(x));
      b.onclick=()=>{
        windowId=x.id;
        batch=x.batch||"";
        tab=label==="windowLog" ? "jobs" : "results";
        focusMode=focusSense="";
        windowChange=label==="windowExtra" ? "new_url" : label==="windowUpdated" ? "new_evidence" : "";
        change=publication=facet=source=detail=leadTerm="";
        jobLead=null;page=1;$("filter").value="";
        draw();
        $("windowId").focus({preventScroll:true});
        $("collection").scrollIntoView();
      };
      controls.append(b);
    }
    article.append(controls);
    return article;
  }

  function tabs() {
    pdfControls();
    dateControls();
    feedControls();
    visitControls();
    publisherControls();
    comparisonControls();
    headlineControls();
    mapControls();
    labelControls();
    for (const key of tabsList) $(key).setAttribute("aria-pressed",String(tab===key));
    $("leads").textContent=t("leads")+" ("+leads.length+")";
    $("leadHelp").hidden=tab!=="leads";
    $("change").hidden=["jobs","windows","feeds","headlines","sitemaps","pdfs"].includes(tab);
    const searchLabel=t(tab==="pdfs" ? "pdfFilter" : tab==="sitemaps" ? "mapFilter" : tab==="headlines" ? "headlineFilter" : tab==="feeds" ? "feedFilter" : tab==="leads" ? "leadFilter" : tab==="windows" ? "dateFilter" : "filter");
    $("filter").placeholder=searchLabel;
    $("filter").setAttribute("aria-label",searchLabel);
    const options=tab==="pdfs" ? ["pdf_pending","pdf_partial","pdf_read","pdf_no_match",
      "pdf_needs_text","pdf_deferred","pdf_error","pdf_has_quotes","pdf_multiple","pdf_unquoted_filter","pdf_context_filter","pdf_ocr_filter","pdf_blank_filter","pdf_numbers_filter"]
      : tab==="leads"
      ? ["leadIdentifier","leadQuantity","leadDate","leadNew","leadPending","leadPartial","leadChecked"]
      : listTab(tab) ? [
        "candidate",tab==="sitemaps"?"map_only":"additional","known","pending","deferred","read","shared_page",
        "no_matching_text","error","other_terms","unchecked","no_match","quoted","outside_quotes",
        "off_host","query","same_page","other_format","http","over_limit",
        ...(tab==="sitemaps"
          ? ["child","map_pending","map_checked","map_error","map_deferred","offline",
            "news_title","news_keywords","image_title","image_caption","video_title","path","slug","slug_code"]
          : ["navigation","unusable","caption","aria","alt","title"])
      ].map(k=>"label_"+k)
      : tab==="feeds" ? ["feed_matched","feed_no_match","feed_kept_unmatched","feed_related_only",
        "feed_unretained","feed_no_url","feed_no_text","feed_over_limit","feed_held","feed_links",
        "feed_preview","feed_unread"]
      : tab==="windows" ? ["spanAdditional","spanOutside","spanPartial","spanUnchecked","spanResults","spanEmpty"]
      : tab==="jobs" ? ["unresolvedOnly","error","empty","skipped","ok","cached","limited"] :
      ["multiple","duplicate","linked","websites","excerpt",...(a.pdf_coverage?.ocr_excerpts?["onlyOCR","excludeOCR"]:[]),"weak","partial",...(cfg.since||cfg.until ? ["conflict"] : [])];
    if (tab==="results" && a.corroboration?.groups) options.push("representativeOnly","similarOnly");
    if ((c.metadata_only_hits && tab==="results") || (tab==="jobs" && a.jobs.some(j=>j.metadata_only && j.count))) {
      options.push("metadataTag");
    }
    $("facet").replaceChildren();
    for (const key of ["",...options]) {
      const option=node("option",t(key || "any"));
      option.value=key; $("facet").append(option);
    }
    $("facet").value=facet;
  }
  const fold = text => String(text || "").normalize("NFKC").toLowerCase();
  const isResultId = query => /^w[0-9a-f]{16}$/.test(query);

  function selectedFields(hit) {
    if (leadTerm) {
      const field=hit.lead_evidence?.[leadTerm];
      return field && (facet!=="excerpt" || field==="quote") ? [{field,status:"match"}] : [];
    }
    const map=hit.detail_evidence || {};
    if (!detail || !Object.hasOwn(map,detail)) return [];
    return facet==="excerpt" ? map[detail].filter(field=>field.field==="quote") : map[detail];
  }

  function accepts(hit,row,query) {
    if (!batchMatches(hit) || (source && source!==hit.source)) return false;
    if ((detail || leadTerm) && !selectedFields(hit).length) return false;
    if (facet==="metadataTag" && !hit.metadata_only) return false;
    if (facet==="linked" && !hit.via) return false;
    if (facet==="websites" && hit.kind!=="website_candidate") return false;
    if (facet==="excerpt" && !hit.quote) return false;
    if (facet==="onlyOCR" && !hit.pdf?.ocr || facet==="excludeOCR" && hit.pdf?.ocr) return false;
    if (isResultId(query)) return fold(row.id)===query;
    if ((listings.length || maps.length) && isLabelAddress(query)) {
      const origin=hit.headline || hit.sitemap;
      return !!origin && fold(origin.ref+" #"+origin.entry)===query;
    }
    if (feeds.length && isFeedAddress(query)) {
      return !!hit.feed && fold(hit.feed.ref+" #"+hit.feed.entry)===query;
    }
    return !query || [row.id,row.url,hit.source,hit.title,hit.snippet,hit.publisher,
      hit.query,hit.quote,hit.locator,hit.url,hit.via].some(value=>fold(value).includes(query));
  }

  function bestEvidence(entries) {
    const candidates=[];
    for (const hit of entries) {
      for (const item of selectedFields(hit)) {
        const quality=(item.status==="match" ? 0 : 6) + 2*["quote","snippet","title"].indexOf(item.field) + (hit.pdf?.ocr?1:0);
        candidates.push({hit,item,quality});
      }
    }
    return candidates.sort((a,b)=>a.quality-b.quality)[0];
  }
  function detailBlock(best) {
    const {hit,item}=best;
    const names={quote:en?"Passage":"摘录",snippet:en?"Snippet":"摘要",title:en?"Title":"标题"};
    const box=node("div",undefined,"evidence");
    const status=item.status==="match" ? (en?"Match":"命中") : t("relatedYear");
    box.append(node("div",[status,names[item.field],hit.source,"#"+hit.id,origin(hit)].filter(Boolean).join(" · "),"meta"));
    if (hit.pdf?.ocr) box.append(ocrNote(hit));
    box.append(node("p",hit[item.field]));
    if (item.field==="quote" && hit.locator) box.append(node("div",hit.locator,"meta"));
    box.append(link(hit.url,en?"Open this source":"打开这条记录的原始链接"));
    return box;
  }

  function resultCard(x,query) {
    const el=node("article"), meta=node("div",undefined,"meta");
    const entries=x.hits.map(id=>hits[id-1]).filter(hit=>accepts(hit,x,query));
    const highlight=passageLink && passageLink.query===x.id && entries.some(v=>v.id===passageLink.hit)
      ? passageLink : null;
    if (highlight) entries.sort((a,b)=>Number(b.id===highlight.hit)-Number(a.id===highlight.hit));
    const best=(leadTerm || detail) ? bestEvidence(entries) : null;
    const filtered=batch || change || source || query || feedId || feedChange || windowId || windowChange || publication || ["websites","linked","excerpt","onlyOCR","excludeOCR","metadataTag"].includes(facet);
    const lead=best?.hit || (filtered ? entries[0] : x);
    meta.append(node("span","#"+x.position,"position"),node("span",x.host),node("span",day(lead)));
    const level=levelOf(x), sense=senseOf(x);
    if (level) {
      const label=t("focus_"+level)+(sense?" · "+senseName(sense):"");
      meta.append(node("span",label,"tag focus-"+level));
    }
    if (x.focus?.lead_only) meta.append(node("span",t("focus_lead_only"),"tag skipped"));
    if (["weak","partial","link_only"].includes(x.match_type)) meta.append(node("span",t(x.match_type),"tag skipped"));
    if (x.publisher_group) meta.append(node("span",t("group_"+x.publisher_group),"tag"));
    if (x.website_for?.length) meta.append(node("span",t("websiteNote"),"tag"));
    const when = lead.original_time_match || lead.time_match;
    if (when && when!=="any") meta.append(node("span",t(when),"tag"));
    if (x.time_match==="conflict" && when!=="conflict") meta.append(node("span",t("conflict"),"tag skipped"));
    if (lead.window) meta.append(windowTag(lead));
    if (lead.feed) meta.append(feedTag(lead));
    if (lead.headline || lead.sitemap) meta.append(originTag(lead.headline || lead.sitemap));
    if (lead.metadata_only) meta.append(node("span",t("metadataTag"),"tag skipped"));
    if (x.batches) meta.append(node("span",x.batches.join(" / "),"tag"));
    if (lead.batch) meta.append(node("span",origin(lead),"tag ok"));
    if (x.content_group) {
      const g=x.content_group;
      const label=x.same_content_as
        ? (en?"Similar to ":"内容相似于 ")+g.representative+" · "+Math.round(g.similarity*100)+"%"
        : (en?"Similar content · "+g.size+" URLs":"相似内容 · "+g.size+" 个网址");
      meta.append(node("span",label,"tag"));
    } else if (x.same_title_as) meta.append(node("span",t("mirror")+" "+x.same_title_as,"tag"));
    const h=node("h3"); h.append(link(lead.url,lead.title)); el.append(meta,h);
    if (!best && lead.pdf?.ocr) el.append(ocrNote(lead));
    if (best) el.append(detailBlock(best));
    else if (lead.snippet) el.append(node("p",(lead.kind==="website_candidate" ? (en ? "Entity description · " : "条目说明 · ") : "")+lead.snippet));
    if (lead.via) {
      const via=node("p",t("via")+" "); via.append(link(lead.via,lead.via));el.append(via);
    }
    const strict=facet==="onlyOCR" || facet==="excludeOCR";
    for (const [target,found] of Object.entries(strict?{}:x.detail_dates||{})) {
      const needsReview=x.date_review?.[target]?.length;
      el.append(node("p",[target,t(needsReview?"relatedYear":"dateForms"),found.map(printedDate).join(", ")].join(" · "),needsReview?"warn":"meta"));
    }
    if (!strict && intervals.length) {
      const version=compareDate(entries);
      if (version) el.append(version);
    }
    if (!strict && x.updated_in?.length) {
      const version=compareEvidence(x,entries);
      if (version) el.append(version);
    }
    const tags=node("div",undefined,"meta");
    const sources=strict ? new Set(entries.map(hit=>hit.source)) : x.sources;
    for (const name of sources) tags.append(node("span",name,"tag"));
    for (const key of x.detail_matches||[]) {
      if (strict && !entries.some(h=>h.detail_evidence?.[key]?.some?.(item=>item.status==="match"))) continue;
      tags.append(node("span",key,"tag ok"));
    }
    tags.append(node("span",x.id,"mono")); el.append(tags);
    const details=node("details");
    details.append(node("summary",t("from")+" ("+(strict?entries.length:x.hits.length)+")"));
    const included=new Set(entries.map(v=>v.id));
    // Bring filtered observations to the front without renumbering any record.
    details.open=!!highlight;
    const indices=strict ? [...included] : !highlight && entries.length===x.hits.length ? x.hits :
      [...included,...x.hits.filter(id=>!included.has(id))];
    const records=node("div",undefined,"observations");
    const step=20;
    const controls=node("div",undefined,"observationPages");
    const previous=node("button",t("back")),next=node("button",t("next"));
    const label=node("span");
    label.setAttribute("role","status");
    previous.type=next.type="button";
    controls.append(previous,label,next);
    if (indices.length>step) details.append(controls);
    details.append(records);
    const showRecords=offset=>{
      records.replaceChildren();
      const end=Math.min(offset+step,indices.length);
      label.textContent=(offset+1)+"–"+end+" / "+indices.length;
      previous.disabled=offset===0;
      next.disabled=end===indices.length;
      previous.onclick=()=>showRecords(Math.max(0,offset-step));
      next.onclick=()=>showRecords(offset+step);
      for (const index of indices.slice(offset,end)) {
        const v=hits[index-1], hit=node("div",undefined,"hit");
        hit.dataset.hitId=String(index);
        if (v.batch) {
          hit.append(node("strong",origin(v),"meta"));
        }
        if (v.window) hit.append(windowTag(v));
        if (v.feed) hit.append(feedTag(v));
        if (v.headline || v.sitemap) hit.append(originTag(v.headline || v.sitemap));
        if (v.metadata_only) hit.append(node("span",t("metadataTag"),"tag skipped"));
        if ((batch || change || feedId || feedChange || isFeedAddress(query) || isLabelAddress(query) || windowId || publication || windowChange) && included.has(index)) {
          hit.classList.add("matchedInput");
        }
        hit.append(node("div",[v.source,v.query,"#"+v.rank,v.publisher,day(v)].filter(Boolean).join(" · "),"meta"));
        if ((leadTerm || detail) && selectedFields(v).length) {
          const exact=selectedFields(v).some(item=>item.status==="match");
          hit.append(node("span",(leadTerm || detail)+" · #"+v.id,exact?"tag ok":"tag skipped"));
        }
        hit.append(node("p",v.title));
        if (v.snippet && v.snippet!==v.quote) hit.append(node("p",v.snippet));
        if (highlight && highlight.hit===index) {
          hit.classList.add("chosenPassage");
          if (highlight.back) {
            const {pass,term,restore}=highlight.back;
            const label=highlight.back.pdf ? (en?"Back to PDF":"返回 PDF") : pass===-1 ? (en?"Back to all passes":"返回全部轮次汇总")
              : (en?"Back to pass "+(pass+1):"返回补查第 "+(pass+1)+" 轮");
            const button=node("button",label+" · "+term,"visitReturn");
            button.type="button";
            button.onclick=restore;
            hit.append(button);
          }
        }
        if (v.pdf?.ocr) hit.append(ocrNote(v));
        if (v.quote) hit.append(node("blockquote",v.quote),node("p",v.locator));
        if (v.pdf) {
          if (!v.pdf.ocr) hit.append(link(v.url+"#page="+v.page,(en?"Open PDF page ":"打开 PDF 第 ")+v.page+(en?"":" 页")));
          hit.append(node("p",t("pdf_"+v.pdf.method)+" · "+v.pdf.ref,"note"));
        }
        if (v.via) hit.append(link(v.via,t("via")+" "+v.via),node("br"));
        hit.append(link(v.url,v.url),node("p",t("visited")+" "+v.fetched_at,"meta"));
        records.append(hit);
      }
    };
    showRecords(0);
    el.append(details);
    return el;
  }
  function leadHits(x,query) {
    const matches=!query || [x.term,...x.queries].some(value=>fold(value).includes(query));
    return (byLead.get(x.term)||[]).filter(({hit,field})=>
      batchMatches(hit) && (!source || source===hit.source) && (matches || [hit[field],hit.url,hit.source,hit.locator]
        .some(value=>fold(value).includes(query))));
  }
  function leadCard(x,query) {
    const el=node("article"), meta=node("div",undefined,"meta");
    meta.append(node("span",t(leadKey(x.kind)),"position"),
      node("span",t(leadKey(x.status)),x.status==="checked" ? "tag ok" : "tag skipped"),
      node("span",x.urls+" "+t("urls")+" · "+x.hosts+" "+t("hosts")));
    if (x.ocr_only) meta.append(node("span",en?"OCR only · check the page":"仅有 OCR 线索，请核对原页","tag skipped"));
    el.append(meta,node("h3",x.term));
    const entries=leadHits(x,query);
    const {hit,field}=entries.find(v=>v.hit.id===x.example.hit_id) || entries[0];
    el.append(detailBlock({hit,item:{field,status:"match"}}));
    for (const wording of x.queries) {
      el.append(node("p",(en?"Follow-up query · ":"追查词 · ")+wording,"mono"));
    }
    if (x.planned_tasks) {
      el.append(node("p",en
        ? x.completed_tasks+"/"+x.planned_tasks+" tasks completed · "+x.returned_urls+" URLs returned · "+x.new_matching_urls+(x.new_matching_urls===1?" new match":" new matches")
        : "完成 "+x.completed_tasks+"/"+x.planned_tasks+" 项 · 返回 "+x.returned_urls+" 个网址 · 新增 "+x.new_matching_urls+" 个匹配网址","meta"));
    }
    const actions=node("div",undefined,"leadActions");
    for (const key of (x.planned_tasks ? ["leadShow","leadLog"] : ["leadShow"])) {
      const button=node("button",t(key));
      button.type="button";
      button.onclick=()=>{
        const log=key==="leadLog";
        tab=log?"jobs":"results";page=1;facet="";detail="";
        focusMode=focusSense="";
        leadTerm=log?"":x.term;
        if (log) { source="";batch="";change="";windowId=publication="";windowChange=""; }
        jobLead=log?x:null;
        $("filter").value="";
        draw();
        $(tab).focus({preventScroll:true});
        $("collection").scrollIntoView();
      };
      actions.append(button);
    }
    el.append(actions);
    return el;
  }
  function jobCard(x) {
    const el=node("article"), meta=node("div",undefined,"meta");
    meta.append(node("span",x.source,"position"),node("span",t(x.status),"tag "+x.status));
    if (x.batch) meta.append(node("span",x.batch,"tag"));
    if (x.window) meta.append(windowTag(x));
    if (x.cached) meta.append(node("span",t("cached"),"tag"));
    if (capped.has(x.key)) meta.append(node("span",t("limited"),"tag"));
    const info=[t("page")+" "+x.page,x.count+" "+t("retrieved"),t("request")+" "+x.attempts,x.lang,x.angle,x.fetched_at];
    el.append(meta,node("h3",x.text),node("p",info.filter(Boolean).join(" · "),"meta"));
    if (x.entity) el.append(link(x.origin,x.entity.qid+" · "+x.entity.label));
    const reason=[x.reason,...(x.warnings || [])].filter(Boolean).join(" · ");
    if (reason) el.append(node("p",reason,"mono warn"));
    return el;
  }
  function match(x,query) {
    if (tab==="pdfs") return pdfMatch(x,query);
    if (tab==="feeds") return feedMatch(x,query);
    if (listTab(tab)) return linkMatch(x,query);
    if (tab==="leads") {
      if (facet && facet!==leadKey(x.status) && facet!==leadKey(x.kind)) return false;
      return leadHits(x,query).length>0;
    }
    if (tab==="windows") {
      if ((source && x.source!==source) || (batch && x.batch!==batch)) return false;
      if (facet==="spanAdditional" ? !x.additional_urls : facet==="spanOutside"
          ? !x.returned_dates.outside : facet && facet!==windowStatus(x.status)) return false;
      return !query || [x.id,x.field,x.source,x.batch,x.since,x.until,t(x.date_kind)]
        .some(part=>fold(part).includes(query));
    }
    if (tab==="jobs") {
      if (batch && x.batch!==batch) return false;
      if (windowId && x.window_id!==windowId) return false;
      if (jobLead && (x.origin!==jobLead.origin || !["lead","lead_variant"].includes(x.angle))) return false;
      if (source && source!==x.source) return false;
      if (facet==="unresolvedOnly" && !unresolved.has(x.key)) return false;
      if (facet==="cached" && !x.cached) return false;
      if (facet==="metadataTag" && !(x.metadata_only && x.count)) return false;
      if (facet==="limited" && !capped.has(x.key)) return false;
      if (["error","empty","skipped","ok"].includes(facet) && x.status!==facet) return false;
      return !query || [x.text,x.source,x.reason,x.lang,x.angle,x.entity?.qid,x.entity?.label,x.window_id,x.window?.since,x.window?.until].some(v=>fold(v).includes(query));
    }
    if (publisherGroup==="additional" ? !x.publisher_group || x.publisher_group==="known" :
        publisherGroup && publisherGroup!==x.publisher_group) return false;
    if (source && !x.sources.includes(source)) return false;
    if (detail && !x.detail_matches?.includes(detail) && !Object.hasOwn(x.date_review||{},detail)) return false;
    if (["weak","partial"].includes(facet) && x.match_type!==facet) return false;
    if (facet==="multiple" && x.sources.filter(s=>s!=="page" && s!=="pdf").length<2) return false;
    if (facet==="duplicate" && !x.same_title_as) return false;
    if (facet==="similarOnly" && !x.content_group) return false;
    if (["inside","outside","uncertain","unknown","conflict"].includes(facet) && x.time_match!==facet) return false;
    return x.hits.some(id=>accepts(hits[id-1],x,query));
  }
  function focusResults(rows,query) {
    // Never lose an exact observation, publisher entry or return-from-PDF target.
    const exact=isResultId(query) || (feeds.length && isFeedAddress(query))
      || ((listings.length || maps.length) && isLabelAddress(query));
    const scope=$("focusScope");
    scope.hidden=tab!=="results" || !hasFocus || Boolean(exact);
    if (scope.hidden) return rows;
    const narrowed=query || source || facet || batch || change || detail || leadTerm ||
      publisherGroup || feedId || feedChange || publication || windowId || windowChange;
    const mode=focusMode || ((hasOther || hasLeads) && !narrowed && !focusSense ? "recommended" : "all");
    const counts={all:0,primary:0,related:0,other:0,recovered:0,lead_only:0};
    const meanings=new Map();
    const visible=rows.filter(x=>{
      const level=levelOf(x), sense=senseOf(x);
      const bySense=!focusSense || sense===focusSense;
      const byLevel=mode==="all" || (mode==="recommended" ? level!=="other" && !x.focus?.lead_only :
        ["recovered","lead_only"].includes(mode) ? Boolean(x.focus?.[mode]) : level===mode);
      if (bySense) {
        counts.all++;
        if (level) counts[level]++;
        if (x.focus?.recovered) counts.recovered++;
        if (x.focus?.lead_only) counts.lead_only++;
      }
      // Picking a meaning explicitly opens all levels unless one was selected.
      if ((!focusMode || byLevel) && sense) meanings.set(sense,(meanings.get(sense)||0)+1);
      return bySense && byLevel;
    });
    const group=$("focusLevels");
    group.setAttribute("aria-label",t("focusLabel"));
    for (const b of group.children) {
      const key=b.dataset.focus;
      b.hidden=key==="recovered" ? !hasRecovered : key==="lead_only" ? !hasLeads :
        key==="recommended" ? !hasOther && !hasLeads : key==="other" && !hasOther;
      b.setAttribute("aria-pressed",String(key===mode));
      b.textContent=t("focus_"+key);
      if (key!=="recommended") b.append(node("span",counts[key],"count"));
    }
    const select=$("focusSense");
    select.hidden=!senses.length;
    select.setAttribute("aria-label",t("focusSense"));
    select.replaceChildren();
    for (const sense of ["",...senses]) {
      const text=sense ? senseName(sense)+" ("+(meanings.get(sense)||0)+")" : t("focusMeanings");
      const option=node("option",text);
      option.value=sense;
      select.append(option);
    }
    select.value=focusSense;
    const hidden=rows.length-visible.length;
    const weak=mode==="recommended" && !focusSense;
    const note=hidden
      ? (en ? hidden+(weak?" weak or uncertain":"")+(hidden===1?" match hidden":" matches hidden")
        : "已收起 "+hidden+(weak?" 条弱相关或证据不足的结果":" 条结果"))
      : (en ? "Showing all matches" : "已显示全部匹配结果");
    $("focusStatus").textContent=(en?"Automatic labels · ":"自动分类 · ")+note;
    if (mode==="lead_only") $("focusStatus").textContent+=en
      ? " · Insufficient evidence. Check titles, context and the original page before citing."
      : " · 标题或上下文证据不足，请核对原文后再引用。";
    if (mode==="recovered") $("focusStatus").textContent+=en
      ? " · Reassessed matches are also listed under Related. Check the original evidence."
      : " · 找回的结果也在延伸组中，请核对原始证据。";
    $("focusClear").hidden=!focusSense;
    return visible;
  }
  function show() {
    const rows=tab==="pdfs" ? pdfRows : tab==="sitemaps" ? mapRows : tab==="headlines" ? labelRows : tab==="feeds" ? feedRows : tab==="jobs" ? a.jobs : tab==="windows" ? intervals : tab==="leads" ? leads : results;
    let query=fold($("filter").value.trim());
    if ((feeds.length || listings.length || maps.length) && ["results","feeds","headlines","sitemaps"].includes(tab)) {
      query=query.replace(/^((?:r[1-9][0-9]*\/)?[fhm][1-9][0-9]*)\s*#([1-9][0-9]*)$/,"$1 #$2");
    }
    if (tab!=="results" || facet!=="excerpt" || query!==fold(passageLink?.query)) passageLink=null;
    const matched=rows.filter(x=>match(x,query));
    let visible=focusResults(matched,query);
    if (tab==="results" && facet==="representativeOnly") {
      // Group only after filtering: the matching URL may be a secondary copy.
      const first=new Map();
      for (const row of visible) {
        const group=row.same_content_as || row.id;
        if (!first.has(group)) first.set(group,row);
      }
      visible=[...first.values()];
    }
    const pages=Math.max(1,Math.ceil(visible.length/limit));
    page=Math.max(1,Math.min(pages,page));
    $("page").textContent=page+" / "+pages;
    $("prev").disabled=page===1; $("next").disabled=page===pages;
    const label=(listTab(tab)||tab==="pdfs")?tab:tab==="feeds"?"feeds":tab==="jobs"?"plan":tab==="windows"?"windows":tab==="leads"?"leads":"urls";
    const selected=intervals.find(w=>w.id===windowId);
    $("current").textContent=[
      batch,change?t(change):"",publisherGroup?t("group_"+publisherGroup):"",feedId,feedChange?t("feeds")+" · "+t(feedChange):"",selected ? windowLabel({...selected,batch:""}) : "",
      publication?t(publication):"",windowChange?t("windows")+" · "+t(windowChange):"",
      source || (selected ? "" : t("all")),jobLead?.term||leadTerm||detail,
      visible.length+" / "+rows.length,t(label)
    ].filter(Boolean).join(" · ");
    $("cards").replaceChildren();
    const render=tab==="pdfs"?pdfCard:listTab(tab)?linkCard:tab==="feeds"?feedCard:tab==="jobs"?jobCard:tab==="windows"?windowCard:tab==="leads"?leadCard:resultCard;
    for (const x of visible.slice((page-1)*limit,page*limit)) $("cards").append(render(x,query));
    if (!visible.length) {
      const hidden=en ? "All matches are hidden by category." : "匹配的结果都被分类筛选收起了。";
      $("cards").append(node("p",matched.length ? hidden : t("none")));
    }
  }
  function draw(){ headline();inputList();checklist();sources();tabs();show(); }
  $("sourcePanel").open=!matchMedia("(max-width:850px)").matches;
  $("lang").onclick=()=>{en=1-en;draw();};
  $("filter").oninput=()=>{page=1;show();};
  for (const button of $("focusLevels").children) button.onclick=()=>{
    focusMode=button.dataset.focus;
    page=1;show();
  };
  $("focusSense").onchange=()=>{focusSense=$("focusSense").value;page=1;show();};
  $("focusClear").onclick=()=>{
    focusMode="all";focusSense="";page=1;show();
    $("focusLevels").querySelector('[data-focus="all"]').focus({preventScroll:true});
  };
  $("labelTerm").onchange=()=>{page=1;labelTerm=$("labelTerm").value;labelControls();show();};
  $("facet").onchange=()=>{page=1;facet=$("facet").value;show();};
  $("batch").onchange=()=>{batch=$("batch").value;page=1;inputList();labelControls();show();};
  $("change").onchange=()=>{change=$("change").value;page=1;inputList();show();};
  $("feedId").onchange=()=>{
    feedId=$("feedId").value;
    if (feedId) windowId=windowChange="";
    page=1;dateControls();show();
  };
  $("feedChange").onchange=()=>{
    feedChange=$("feedChange").value;
    if (feedChange) windowId=windowChange="";
    page=1;dateControls();show();
  };
  $("windowId").onchange=()=>{
    windowId=$("windowId").value;
    if (windowId) feedId=feedChange="";
    page=1;feedControls();show();
  };
  $("publication").onchange=()=>{publication=$("publication").value;page=1;show();};
  $("windowChange").onchange=()=>{
    windowChange=$("windowChange").value;
    if (windowChange) feedId=feedChange="";
    page=1;feedControls();show();
  };
  $("reset").onclick=()=>{page=1;focusMode=focusSense="";labelTerm=feedId=feedChange=publisherGroup="";windowId=publication="";windowChange="";batch="";change="";source="";facet="";detail="";leadTerm="";jobLead=null;$("filter").value="";draw();};
  for (const key of tabsList) $(key).onclick=()=>{
    if (tab!==key) {
      labelTerm="";
      $("filter").value="";
      publisherGroup="";
      if (listTab(tab) || listTab(key) || tab==="pdfs" || key==="pdfs") source="";
    }
    if (key==="pdfs") batch=change=publication=windowChange=windowId="";
    if (listTab(key)) change=publication=windowChange=windowId="";
    if (key==="jobs" || key==="windows") { change=publication="";windowChange=""; }
    if (key==="windows") windowId="";
    if (key==="feeds") {
      windowId=windowChange=publication=change="";
      if (!source.startsWith("feed/")) source="";
    }
    if (key!=="feeds" && key!=="results") feedId=feedChange="";
    tab=key;page=1;facet="";detail="";leadTerm="";jobLead=null;inputList();checklist();sources();tabs();show();
  };
  for (const key of ["prev","next"]) $(key).onclick=()=>{page+=key==="next"?1:-1;show();$("collection").scrollIntoView();};
  draw();
})();
