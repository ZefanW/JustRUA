#!/usr/bin/env python3
"""Apply the GEO/AEO additions to the synced project pages.

Run from anywhere after each blog sync:

    python3 .sync/geo_apply.py

The script is idempotent. Every block it inserts sits between
<!-- geo:NAME --> and <!-- /geo:NAME --> markers and is replaced on re-runs,
and every inline edit is skipped once applied. It touches index.html,
zh/index.html and the translation cache in .sync/ (en.html, state.json,
zh-segments.json) so the next translation pass sees both pages in step.

What it adds
- Descriptive <title>, canonical URL, og:url / og:locale, robots snippet
  directive and a link to llms-full.txt.
- One JSON-LD @graph per page: WebPage, ScholarlyArticle, SoftwareSourceCode,
  the replay explorer, the project film (with transcript) and FAQPage.
- A definition of "robot-use agent (RUA)" in the abstract and <h1>.
- A one-sentence result at the start of the harness and geometry sections.
- A visible FAQ section (nav, contents and scroll-spy entries included).

FAQ text lives in FAQ below and feeds both the visible section and the
FAQPage markup, so the two cannot drift apart.
"""
import hashlib
import html
import json
import pathlib
import re
import sys
from datetime import datetime, timedelta, timezone

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE = "https://zefanw.github.io/JustRUA/"
ZH_URL = BASE + "zh/"
REPO = "https://github.com/ZefanW/JustRUA"
ADAPTER_README = REPO + "/blob/main/policy/JustRUA/README.md"
REPLAYS = "https://huggingface.co/spaces/ZefanW/robodojo-replay-explorer"
ARXIV = "https://arxiv.org/abs/2611.16009"
CODE_DOI = "10.5281/zenodo.24645913"
HOME = "https://zefanw.github.io/"
LEAD_AUTHOR = {
    "@id": HOME + "#person", "url": HOME, "alternateName": "王泽凡",
    "sameAs": ["https://scholar.google.com/citations?user=TGTAeiQAAAAJ",
               "https://github.com/ZefanW", "https://x.com/zefan_wang_ai"],
}
BY_OLD = '<span>Zefan Wang<sup>'
BY_NEW = f'<span><a class="by-home" href="{HOME}">Zefan Wang</a><sup>'

AUTHORS = [
    "Zefan Wang", "Yufan Dang", "Xuanwei Shi", "Mingqi Gao", "Cheng Yin",
    "SikYuen Tam", "Hanyu Liu", "Yasheng Wang", "Yaxi Lu", "Songyang Zhang",
    "Xin Cong", "Yuan Yao",
]
ORGS = [
    ("Tsinghua University", "https://en.wikipedia.org/wiki/Tsinghua_University"),
    ("ModelBest", None),
    ("Huazhong University of Science and Technology",
     "https://en.wikipedia.org/wiki/Huazhong_University_of_Science_and_Technology"),
    ("Peking University", "https://en.wikipedia.org/wiki/Peking_University"),
    ("Tencent", "https://en.wikipedia.org/wiki/Tencent"),
]

# --------------------------------------------------------------------------
# FAQ: (id, question, answer HTML). Answers name their subject in full so a
# single answer still makes sense when quoted on its own.
# --------------------------------------------------------------------------
FAQ = {
    "en": [
        ("faq-what", "What is JustRUA?",
         "JustRUA is a controlled study of GPT-6 Astra robot-use agents on the RoboDojo "
         "simulation benchmark, and the policy that results from it. The study tests designs "
         "for the harness, the action interface, the reuse of experience and the scene geometry "
         "given to the model, one at a time in one framework. Starting from the official L3 "
         "harness, JustRUA keeps five designs and raises the score on the 111-episode "
         "evaluation set from 29.7 to 50.3, with no learned policy, self-improvement loop or "
         "task-specific tuning."),
        ("faq-rua", "What is a robot-use agent (RUA)?",
         "A robot-use agent (RUA) is a frontier multimodal model that controls a robot through "
         "a harness, with no robot-specific training and no vision-language-action model in "
         "between. The model looks at camera images, decides where each gripper should go next "
         "and reads the outcome, much as a computer-use agent looks at a screen and decides "
         "where to click. In JustRUA, GPT-6 Astra sends absolute end-effector targets, and a "
         "motion planner turns them into joint controls for the dual-arm ARX X5."),
        ("faq-designs", "Which designs improve GPT-6 Astra on RoboDojo?",
         "In JustRUA, five designs account for the gain from 29.7 to 50.3 on RoboDojo: a Codex "
         "session that keeps the full episode history (34.7), stopping each motion after at "
         "most 20 control steps (38.0), compact robot readings from the grippers (39.8), depth "
         "predicted from RGB (42.4), and code that solves 3D coordinates from pixels with no "
         "decision cap (50.3). Relative targets, named skills, model-chosen step counts, "
         "precomputed affordances and higher reasoning effort did not beat these defaults."),
        ("faq-depth", "Does depth help robot-use agents?",
         "Yes. In JustRUA, depth images cut empty grasps from 41 to 16 in the first round of "
         "42 episodes, even when Depth Pro predicts the depth from RGB alone and is off by "
         "tens of centimetres. Predicted depth raises the evaluation-set score from 39.8 to "
         "42.4, close to the 46.0 reached with simulator depth, which the RoboDojo leaderboard "
         "does not accept for agent entries. The prediction gets the order of depths right, "
         "and that seems to be enough."),
        ("faq-experience", "Do demonstrations or a self-built skill library help?",
         "Not clearly. On the JustRUA testbed, a visual demonstration scored 39.9, a text "
         "trajectory 35.2 and a self-built skill library 37.0, against 38.0 for the default, "
         "and each cost more per episode. These methods draw on the tasks being scored, so "
         "their scores are not comparable with a standard evaluation, and JustRUA keeps none "
         "of them."),
        ("faq-compare", "How does the JustRUA score of 50.3 compare with other RoboDojo results?",
         "The JustRUA score of 50.3 is the average score on the paper's 111-episode evaluation "
         "set, which covers all 42 RoboDojo simulation tasks and estimates the official "
         "2,100-episode evaluation: the official L3 harness scores 29.7 on this set and 29.0 on "
         "all 2,100 episodes. The JustRUA success rate on the same set is 43.3%. Average score "
         "and success rate are different metrics, and results on task subsets, or with "
         "simulator depth, ground-truth object poses or experience from the scored tasks, are "
         "not directly comparable. JustRUA uses none of these."),
        ("faq-cost", "How much does it cost to run JustRUA?",
         "Model usage for JustRUA comes to $12.53 per first-round episode, a lower bound "
         "that assumes all cacheable input hits the cache. The cost rises with each kept "
         "design, from $3.76 with the full-history Codex session to $12.53 with coordinate "
         "solving and no decision cap. GPT-6 Astra runs at medium reasoning effort, which "
         "scored higher than low or high effort."),
        ("faq-run", "How do I run JustRUA?",
         "The JustRUA policy adapter is open source under Apache 2.0 at "
         f'<a href="{REPO}" target="_blank" rel="noopener">github.com/ZefanW/JustRUA</a>. '
         "It runs inside RoboDojo and XPolicyLab, and a full evaluation also needs RoboDojo's "
         "simulator and assets, the Depth Pro checkpoint, the Codex CLI and an account with "
         "access to GPT-6 Astra. The "
         f'<a href="{ADAPTER_README}" target="_blank" rel="noopener">adapter README</a> lists '
         "the setup, an offline WebSocket check and the command that evaluates one task."),
    ],
    "zh": [
        ("faq-what", "JustRUA 是什么？",
         "JustRUA 是对 GPT-6 Astra 机器人使用智能体在 RoboDojo 仿真基准上的受控研究，也是由此得到的策略。"
         "研究在同一个框架里逐一测试 harness、动作接口、经验复用和提供给模型的场景几何。"
         "JustRUA 从官方 L3 harness 出发，保留五项设计，在 111 回合评测集上把得分从 29.7 提高到 50.3，"
         "不用学习得到的策略和自我改进循环，也不针对任务调参。"),
        ("faq-rua", "什么是机器人使用智能体（RUA）？",
         "机器人使用智能体（robot-use agent，RUA）是通过 harness 直接控制机器人的前沿多模态模型，"
         "不做机器人专门训练，中间也没有视觉-语言-动作模型。模型看相机图像，决定每个夹爪下一步去哪里，"
         "再读取结果，就像计算机使用智能体看屏幕、决定点哪里一样。在 JustRUA 中，GPT-6 Astra "
         "给出绝对的末端位姿目标，由运动规划器转换成双臂 ARX X5 的关节控制量。"),
        ("faq-designs", "哪些设计能提升 GPT-6 Astra 在 RoboDojo 上的表现？",
         "在 JustRUA 中，从 29.7 到 50.3 的提升来自五项设计：保留完整回合历史的 Codex 会话（34.7）、"
         "每段运动最多执行 20 个控制步（38.0）、紧凑的夹爪读数（39.8）、由 RGB 预测的深度（42.4），"
         "以及用代码从像素解算 3D 坐标并取消决策上限（50.3）。相对目标、命名技能、让模型自己选步数、"
         "预先算好的可供性和更高的推理强度，都没有超过这些默认做法。"),
        ("faq-depth", "深度信息对机器人使用智能体有帮助吗？",
         "有帮助。在 JustRUA 中，加入深度图后，首轮 42 个回合的空抓从 41 次降到 16 次，"
         "哪怕深度是 Depth Pro 仅凭 RGB 预测的、误差有几十厘米。预测深度把评测集得分从 39.8 提高到 42.4，"
         "接近使用模拟器深度时的 46.0，而 RoboDojo 排行榜不接受智能体条目使用模拟器深度。"
         "预测结果把深度的前后顺序估对了，这似乎就够用了。"),
        ("faq-experience", "示范或自建技能库有用吗？",
         "没有明显帮助。在 JustRUA 的测试平台上，视觉示范得 39.9，文本轨迹得 35.2，自建技能库得 37.0，"
         "默认配置为 38.0，而且三者每回合的花费都更高。这些做法用到的正是被评分的任务，"
         "得分没法和标准评测直接比较，所以 JustRUA 一项都没有采用。"),
        ("faq-compare", "JustRUA 的 50.3 分怎么和其他 RoboDojo 结果比较？",
         "JustRUA 的 50.3 是论文 111 回合评测集上的平均得分。这个评测集覆盖 RoboDojo 全部 42 个仿真任务，"
         "用来估计官方 2,100 回合的完整评测：官方 L3 harness 在这个评测集上得 29.7，在全部 2,100 回合上得 29.0。"
         "JustRUA 在同一评测集上的成功率是 43.3%。平均得分和成功率是两种指标；只测部分任务的结果，"
         "或使用模拟器深度、物体真值位姿、被评分任务经验的结果，都不能直接比较。JustRUA 没有用到其中任何一项。"),
        ("faq-cost", "运行 JustRUA 要花多少钱？",
         "JustRUA 的模型调用开销为每个首轮回合 12.53 美元，这是假设所有可缓存输入都命中缓存时的下限。"
         "开销随每项保留的设计而增加，从完整历史 Codex 会话的 3.76 美元，增加到坐标解算且取消决策上限时的 12.53 美元。"
         "GPT-6 Astra 使用中等推理强度，它的得分高于低强度和高强度。"),
        ("faq-run", "怎么运行 JustRUA？",
         "JustRUA 策略适配器以 Apache 2.0 开源在 "
         f'<a href="{REPO}" target="_blank" rel="noopener">github.com/ZefanW/JustRUA</a>。'
         "它运行在 RoboDojo 和 XPolicyLab 里，完整评测还需要 RoboDojo 的仿真器和资产、Depth Pro 权重、"
         "Codex CLI，以及能访问 GPT-6 Astra 的账号。"
         f'<a href="{ADAPTER_README}" target="_blank" rel="noopener">适配器说明</a>（英文）'
         "列出了安装步骤、离线 WebSocket 检查和评测单个任务的命令。"),
    ],
}

PAGES = {
    "en": dict(
        path="index.html", url=BASE, lang="en", locale="en_US", alt_locale="zh_CN",
        title="JustRUA: A Controlled Study of GPT-6 Robot-Use Agents on RoboDojo",
        page_name="JustRUA: A Controlled Study of GPT-6 Robot-Use Agents",
        rua_title="robot-use agent",
        abstract_old="GPT-6 Astra can drive a robot arm directly through a fixed harness, and scores on RoboDojo have risen quickly since.",
        abstract_new="GPT-6 Astra can drive a robot arm directly through a fixed harness as a robot-use agent (RUA), and scores on RoboDojo have risen quickly since.",
        leads=[
            ('<p class="sec-sub">The first evaluation of GPT-6 Astra on RoboDojo',
             'Changing only the harness and the action loop lifts GPT-6 Astra from 29.7 to 38.0 on RoboDojo. '),
            ('<p class="sec-sub">Recent agent systems give the model depth',
             'Scene geometry gives JustRUA its largest gain, from 38.0 to 50.3. '),
        ],
        nav="FAQ", toc="Frequently asked questions", faq_h="Frequently asked questions",
        faq_sub="Short answers drawn from the results on this page and the paper.",
        film_name="JustRUA project film",
        film_desc="A 1:40 film on how JustRUA raises GPT-6 Astra on RoboDojo from 29.7 to 50.3 with no learned policy, self-improvement loop or task-specific tuning.",
        replay_desc="Browse JustRUA episode videos on the RoboDojo evaluation set.",
    ),
    "zh": dict(
        path="zh/index.html", url=ZH_URL, lang="zh-CN", locale="zh_CN", alt_locale="en_US",
        title="JustRUA：GPT-6 机器人使用智能体在 RoboDojo 上的受控研究",
        page_name="JustRUA：GPT-6 机器人使用智能体的受控研究",
        rua_title="机器人使用智能体（robot-use agent）",
        abstract_old="GPT-6 Astra 可以通过一套固定的 harness 直接控制机械臂，此后 RoboDojo 上的分数涨得很快。",
        abstract_new="GPT-6 Astra 可以作为机器人使用智能体（robot-use agent，RUA），通过一套固定的 harness 直接控制机械臂，此后 RoboDojo 上的分数涨得很快。",
        leads=[
            ('<p class="sec-sub">对 GPT-6 Astra 在 RoboDojo 上的首次评测',
             '只改 harness 和动作循环，GPT-6 Astra 在 RoboDojo 上的得分就从 29.7 提高到 38.0。'),
            ('<p class="sec-sub">近期的智能体系统会用专门的模型',
             '场景几何给 JustRUA 带来最大的提升，得分从 38.0 提高到 50.3。'),
        ],
        nav="常见问题", toc="常见问题", faq_h="常见问题",
        faq_sub="以下回答都来自本页的结果和论文。",
        film_name="JustRUA 项目影片",
        film_desc="1 分 40 秒的影片，介绍 JustRUA 如何不用学习得到的策略、自我改进循环或针对任务的调参，把 GPT-6 Astra 在 RoboDojo 上的得分从 29.7 提高到 50.3。",
        replay_desc="浏览 JustRUA 在 RoboDojo 评测集上的回合视频。",
    ),
}

CSS = (
    "h1 abbr{text-decoration:none;border:0;cursor:inherit}"
    "#faq .qa{margin-top:40px;max-width:var(--measure)}"
    "#faq .qa:first-of-type{margin-top:30px}"
    "#faq .qa h3{font-size:19px;margin:0 0 10px}"
    "#faq .qa .f-sub{margin-bottom:0}"
    ".by-names a.by-home{color:inherit;text-decoration:underline;text-decoration-thickness:1px;text-underline-offset:3px}"
)


def strip_tags(s):
    return html.unescape(re.sub(r"<[^>]+>", "", s))


def block(name, body):
    return f"<!-- geo:{name} -->{body}<!-- /geo:{name} -->"


def put_block(doc, name, body, anchor, before=True):
    """Insert or replace a marked block next to an anchor string."""
    pat = re.compile(re.escape(f"<!-- geo:{name} -->") + r"[\s\S]*?" + re.escape(f"<!-- /geo:{name} -->"))
    new = block(name, body)
    if pat.search(doc):
        return pat.sub(lambda m: new, doc, count=1)
    i = doc.find(anchor)
    if i < 0:
        sys.exit(f"anchor not found for {name}: {anchor[:60]!r}")
    if not before:
        i += len(anchor)
    return doc[:i] + new + ("\n" if before else "") + doc[i:]


def replace_once(doc, old, new, done_marker=None):
    if done_marker and done_marker in doc:
        return doc
    if new in doc:
        return doc
    n = doc.count(old)
    if n != 1:
        sys.exit(f"expected one match, found {n}: {old[:70]!r}")
    return doc.replace(old, new)


def film_transcript(doc):
    m = re.search(r'<script type="text/plain" id="ft-vtt">([\s\S]*?)</script>', doc)
    if not m:
        return None
    lines = [l.strip() for l in m.group(1).splitlines()]
    lines = [l for l in lines if l and l != "WEBVTT" and "-->" not in l and not l.isdigit()]
    return " ".join(lines)


def graph(lang, p, doc, en_doc):
    paper_id = BASE + "#paper"
    abstract = re.search(r'<p class="abstract">([\s\S]*?)</p>', en_doc)
    authors = [dict({"@type": "Person", "name": a}, **(LEAD_AUTHOR if a == "Zefan Wang" else {})) for a in AUTHORS]
    orgs = [dict({"@type": "Organization", "name": n}, **({"sameAs": u} if u else {})) for n, u in ORGS]
    faq = FAQ[lang]
    nodes = [
        {
            "@type": "WebPage", "@id": p["url"], "url": p["url"], "name": p["page_name"],
            "inLanguage": p["lang"], "mainEntity": {"@id": paper_id},
            "primaryImageOfPage": BASE + "og.png",
            **({"translationOfWork": {"@id": BASE}} if lang == "zh" else {"workTranslation": {"@id": ZH_URL}}),
        },
        {
            "@type": "ScholarlyArticle", "@id": paper_id,
            "headline": "JustRUA: A Controlled Study of GPT-6 Robot-Use Agents",
            "name": "JustRUA: A Controlled Study of GPT-6 Robot-Use Agents",
            "alternateName": "JustRUA",
            "abstract": strip_tags(abstract.group(1)) if abstract else None,
            "author": authors, "sourceOrganization": orgs,
            "datePublished": "2026-11-11", "inLanguage": "en",
            "url": BASE, "mainEntityOfPage": {"@id": BASE},
            "sameAs": [ARXIV, "https://doi.org/10.48550/arXiv.2611.16009"],
            "identifier": [
                {"@type": "PropertyValue", "propertyID": "arXiv", "value": "2611.16009"},
                {"@type": "PropertyValue", "propertyID": "DOI", "value": "10.48550/arXiv.2611.16009"},
            ],
            "image": BASE + "og.png",
            "keywords": ["robot-use agent", "RUA", "GPT-6 Astra", "RoboDojo", "agent harness",
                         "robot manipulation", "scene geometry", "Depth Pro", "XPolicyLab"],
            "about": [
                {"@type": "Thing", "name": "Robot-use agent", "alternateName": "RUA"},
                {"@type": "Thing", "name": "RoboDojo", "url": "https://robodojo-benchmark.com/",
                 "sameAs": "https://arxiv.org/abs/2607.04434"},
            ],
            "mentions": [
                {"@type": "SoftwareApplication", "name": "GPT-6 Astra",
                 "author": {"@type": "Organization", "name": "OpenAI"}},
                {"@type": "SoftwareApplication", "name": "Depth Pro",
                 "author": {"@type": "Organization", "name": "Apple"},
                 "url": "https://huggingface.co/apple/DepthPro-hf"},
                {"@type": "SoftwareApplication", "name": "XPolicyLab",
                 "url": "https://github.com/XPolicyLab/XPolicyLab"},
            ],
            "workExample": [{"@id": REPO}, {"@id": REPLAYS}],
            "associatedMedia": {"@id": BASE + "#film"},
            "isAccessibleForFree": True,
        },
        {
            "@type": "SoftwareSourceCode", "@id": REPO, "name": "JustRUA",
            "description": "The JustRUA policy adapter for RoboDojo and XPolicyLab: one GPT-6 Astra conversation per episode, absolute end-effector targets, at most 20 control steps per motion, robot readings, depth predicted by Depth Pro and coordinate solving in code.",
            "codeRepository": REPO, "url": REPO, "programmingLanguage": "Python",
            "version": "1.0.0", "sameAs": "https://doi.org/" + CODE_DOI,
            "identifier": {"@type": "PropertyValue", "propertyID": "DOI", "value": CODE_DOI},
            "runtimePlatform": ["RoboDojo", "XPolicyLab"],
            "license": "https://www.apache.org/licenses/LICENSE-2.0",
            "author": authors, "citation": {"@id": paper_id},
        },
        {
            "@type": "WebApplication", "@id": REPLAYS, "name": "RoboDojo Replay Explorer",
            "url": REPLAYS, "description": p["replay_desc"], "applicationCategory": "ReferenceApplication",
            "operatingSystem": "Any", "isAccessibleForFree": True, "citation": {"@id": paper_id},
        },
        {
            "@type": "VideoObject", "@id": BASE + "#film", "name": p["film_name"],
            "description": p["film_desc"], "inLanguage": "en",
            "thumbnailUrl": [BASE + "media/hero/justrua-film-v10.jpg", BASE + "media/hero/film-thumb.jpg"],
            "contentUrl": BASE + "media/hero/justrua-film-v10.mp4",
            "uploadDate": "2026-11-11", "duration": "PT1M40S", "width": 1920, "height": 1080,
            "transcript": film_transcript(doc),
        },
        {
            "@type": "FAQPage", "@id": p["url"] + "#faq", "inLanguage": p["lang"],
            "isPartOf": {"@id": p["url"]},
            "mainEntity": [
                {"@type": "Question", "name": q,
                 "acceptedAnswer": {"@type": "Answer", "text": strip_tags(a)}}
                for _, q, a in faq
            ],
        },
    ]
    clean = lambda d: {k: v for k, v in d.items() if v is not None}
    return {"@context": "https://schema.org", "@graph": [clean(n) for n in nodes]}


def faq_html(lang, p):
    items = "\n".join(
        f'      <div class="qa" id="{qid}">\n        <h3>{q}</h3>\n        <p class="f-sub">{a}</p>\n      </div>'
        for qid, q, a in FAQ[lang]
    )
    return (
        '\n    <section class="sec" id="faq">\n'
        f'      <h2 class="sec-h">{p["faq_h"]}</h2>\n'
        f'      <p class="sec-sub">{p["faq_sub"]}</p>\n'
        f"{items}\n    </section>\n\n    "
    )


def apply(lang, en_doc=None):
    p = PAGES[lang]
    path = ROOT / p["path"]
    doc = path.read_text(encoding="utf-8")

    doc = re.sub(r"<title>[^<]*</title>", f"<title>{html.escape(p['title'], quote=False)}</title>", doc, count=1)
    doc = re.sub(r'(<meta property="og:title" content=")[^"]*(">)', lambda m: m.group(1) + html.escape(p["page_name"]) + m.group(2), doc, count=1)
    doc = re.sub(r'(<meta name="twitter:title" content=")[^"]*(">)', lambda m: m.group(1) + html.escape(p["page_name"]) + m.group(2), doc, count=1)

    head = (
        f'\n<link rel="canonical" href="{p["url"]}">'
        '\n<meta name="robots" content="index,follow,max-snippet:-1,max-image-preview:large,max-video-preview:-1">'
        f'\n<meta property="og:url" content="{p["url"]}">'
        f'\n<meta property="og:locale" content="{p["locale"]}">'
        f'\n<meta property="og:locale:alternate" content="{p["alt_locale"]}">'
        f'\n<link rel="alternate" type="text/markdown" title="JustRUA full text for language models" href="{BASE}llms-full.txt">'
        f"\n<style>{CSS}</style>\n"
    )
    doc = put_block(doc, "head", head, '<meta property="og:type"')

    doc = replace_once(doc, '<h1><span class="just">Just</span>RUA</h1>',
                       f'<h1><span class="just">Just</span><abbr title="{p["rua_title"]}">RUA</abbr></h1>')
    doc = replace_once(doc, p["abstract_old"], p["abstract_new"])
    doc = replace_once(doc, BY_OLD, BY_NEW)
    for anchor, lead in p["leads"]:
        if lead not in doc:
            doc = replace_once(doc, anchor, anchor.replace('<p class="sec-sub">', '<p class="sec-sub">' + lead))

    nav_old = f'<a href="#refs" data-spy="refs">'
    nav_new = f'<a href="#faq" data-spy="faq">{p["nav"]}</a> '
    if nav_new.strip() not in doc:
        i = doc.find(nav_old)  # first occurrence is the top nav
        sep = "\n    " if lang == "en" else ""
        doc = doc[:i] + nav_new.strip() + (sep if sep else " ") + doc[i:]
    toc_old = '<li><a href="#refs" data-spy="refs">'
    toc_new = f'<li><a href="#faq" data-spy="faq">{p["toc"]}</a></li>\n      '
    doc = replace_once(doc, toc_old, toc_new + toc_old, done_marker='<li><a href="#faq" data-spy="faq">')
    doc = replace_once(doc, '"f-four","refs","cite"]', '"f-four","faq","refs","cite"]')

    doc = put_block(doc, "faq", faq_html(lang, p), '<section class="sec" id="refs">')

    ld = json.dumps(graph(lang, p, doc, en_doc or doc), ensure_ascii=False, separators=(",", ":"))
    doc = re.sub(r'<script type="application/ld\+json">[\s\S]*?</script>',
                 lambda m: f'<script type="application/ld+json">{ld}</script>', doc, count=1)
    path.write_text(doc, encoding="utf-8")
    return doc


def inner(doc, tag_open):
    i = doc.find(tag_open)
    j = doc.find(">", i) + 1
    tag = re.match(r"<(\w+)", tag_open).group(1)
    k = doc.find(f"</{tag}>", j)
    return doc[j:k]


def update_sync(en, zh):
    sync = ROOT / ".sync"
    (sync / "en.html").write_text(en, encoding="utf-8")
    state = json.loads((sync / "state.json").read_text(encoding="utf-8"))
    state["en_sha256"] = hashlib.sha256(en.encode("utf-8")).hexdigest()
    state["synced_at"] = datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")
    (sync / "state.json").write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")

    seg_path = sync / "zh-segments.json"
    seg = json.loads(seg_path.read_text(encoding="utf-8"))
    H, A = seg["html"], seg["attr"]
    E, Z = PAGES["en"], PAGES["zh"]
    # Drop segments whose English source changed.
    for old in (E["abstract_old"],):
        for k in [k for k in H if k.startswith(old)]:
            del H[k]
    for anchor, _ in E["leads"]:
        start = anchor.replace('<p class="sec-sub">', "")
        for k in [k for k in H if k.startswith(start)]:
            del H[k]
    pairs = [
        (inner(en, '<p class="abstract">'), inner(zh, '<p class="abstract">')),
        (E["nav"], Z["nav"]),
        (f'<a href="#faq" data-spy="faq">{E["toc"]}</a>', f'<a href="#faq" data-spy="faq">{Z["toc"]}</a>'),
        (E["faq_h"], Z["faq_h"]),
        (E["faq_sub"], Z["faq_sub"]),
    ]
    for (_, lead_en), (_, lead_zh) in zip(E["leads"], Z["leads"]):
        pairs.append((inner(en, '<p class="sec-sub">' + lead_en), inner(zh, '<p class="sec-sub">' + lead_zh)))
    for (_, qe, ae), (_, qz, az) in zip(FAQ["en"], FAQ["zh"]):
        pairs += [(qe, qz), (ae, az)]
    for k, v in pairs:
        H[k] = v
    for k in [k for k in H if BY_OLD in k]:
        H[k.replace(BY_OLD, BY_NEW)] = H.pop(k).replace(BY_OLD, BY_NEW)
    A[E["rua_title"]] = Z["rua_title"]
    seg_path.write_text(json.dumps(seg, ensure_ascii=False, indent=1), encoding="utf-8")


# --------------------------------------------------------------------------
# llms-full.txt: the English page as plain markdown, rebuilt on every run.
# --------------------------------------------------------------------------
from html.parser import HTMLParser


class _MD(HTMLParser):
    SKIP = {"script", "style", "svg", "nav", "aside", "button", "canvas", "video", "noscript", "template", "footer"}
    BLOCK = {"p", "li", "h1", "h2", "h3", "h4", "pre", "figcaption", "tr", "caption", "dt", "dd"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.buf, self.skip, self.stack = [], [], 0, []
        self.row, self.in_cell, self.table_rows, self.in_table = None, False, [], 0
        self.href = None

    @staticmethod
    def _join(parts):
        raw = "".join(parts)
        wordish = lambda c: c.isalnum() or c in "§†‡*%$"
        out = []
        for i, ch in enumerate(raw):
            if ch != "\x00":
                out.append(ch)
                continue
            left = next((c for c in reversed(out) if c != "\x00"), "")
            right = next((c for c in raw[i + 1:] if c != "\x00"), "")
            if left and right and wordish(left) and wordish(right):
                out.append(" ")
        return re.sub(r"\s+", " ", "".join(out)).strip()

    def flush(self, prefix=""):
        text = self._join(self.buf)
        self.buf = []
        if text:
            self.out.append(prefix + text)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = a.get("class") or ""
        if (self.skip or tag in self.SKIP or "hidden" in a or a.get("aria-hidden") == "true"
                or "hero-links" in cls):
            if tag not in ("br", "img", "source", "track", "path"):
                self.skip += 1
            return
        if tag == "table":
            self.in_table += 1
            self.table_rows = []
        elif tag == "tr" and self.in_table:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.buf, self.in_cell = [], True
        elif tag in self.BLOCK or tag in ("div", "section", "header", "article"):
            if not self.in_cell:
                self.flush()
        elif tag == "a" and a.get("href", "").startswith("http"):
            self.href = a["href"]
        elif tag == "br":
            self.buf.append(" ")
        self.stack.append(tag)

    def handle_endtag(self, tag):
        if self.skip:
            if tag not in ("br", "img", "source", "track", "path"):
                self.skip -= 1
            return
        if tag in ("td", "th") and self.row is not None:
            self.row.append(self._join(self.buf).replace("|", "/"))
            self.buf, self.in_cell = [], False
        elif tag == "tr" and self.row is not None:
            if any(self.row):
                self.table_rows.append(self.row)
            self.row = None
        elif tag == "table" and self.in_table:
            self.in_table -= 1
            if self.table_rows:
                w = max(len(r) for r in self.table_rows)
                rows = [r + [""] * (w - len(r)) for r in self.table_rows]
                md = ["| " + " | ".join(rows[0]) + " |", "|" + " --- |" * w]
                md += ["| " + " | ".join(r) + " |" for r in rows[1:]]
                self.out.append("\n".join(md))
            self.table_rows = []
        elif tag in ("span", "b", "strong", "em", "i", "sup", "sub", "code", "a", "small", "label"):
            self.buf.append("\x00")
            if tag == "a":
                self.href = None
        elif tag in ("h1", "h2", "h3", "h4") and not self.in_table:
            self.flush("#" * (int(tag[1]) + 0) + " ")
        elif tag == "li" and not self.in_table:
            self.flush("- ")
        elif (tag in self.BLOCK or tag in ("div", "section", "header", "article")) and not self.in_cell:
            self.flush()
        if self.stack:
            self.stack.pop()

    def handle_data(self, data):
        if not self.skip:
            self.buf.append(data)


def write_llms_full(en):
    body = en[en.find("<header"):en.find('<section class="sec" id="refs">')]
    body = re.sub(r'<script type="text/plain"[\s\S]*?</script>', "", body)
    md = _MD()
    md.feed(body)
    md.flush()
    lines, seen = [], set()
    for line in md.out:
        key = line.strip()
        if key in seen and not key.startswith("|"):
            continue  # drop repeated labels from interactive widgets
        seen.add(key)
        lines.append(line)
    head = (
        "# JustRUA: A Controlled Study of GPT-6 Robot-Use Agents\n\n"
        f"> Full text of the project page {BASE}, generated for language models. "
        f"A shorter summary is at {BASE}llms.txt. Paper: {ARXIV}. Code: {REPO}.\n\n"
        "Interactive figures on the page are reduced to their text and tables here.\n\n"
    )
    text = head + "\n\n".join(lines) + "\n"
    text = text.replace("\n\n# Just RUA\n\n", "\n\n")
    bib = re.search(r'<pre id="bibtex">([\s\S]*?)</pre>', en)
    if bib:
        text += "\n## Citation\n\n```bibtex\n" + html.unescape(bib.group(1)).strip() + "\n```\n"
    (ROOT / "llms-full.txt").write_text(text, encoding="utf-8")
    return text


if __name__ == "__main__":
    en = apply("en")
    zh = apply("zh", en)
    update_sync(en, zh)
    write_llms_full(en)
    print("applied to", PAGES["en"]["path"], "and", PAGES["zh"]["path"])
