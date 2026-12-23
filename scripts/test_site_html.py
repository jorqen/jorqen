"""Гейт HTML сайта: ссылки с иконками, логотипы без плашек, вкладки, ARIA и прогрессивность.

HTML собирается в память через `generate_site_html` (без записи на диск) и
разбирается стандартным `html.parser` в упорядоченное дерево узлов. Текст узла
склеивается в порядке документа (`content`), а не «родитель раньше детей».

Ожидаемые значения в ключевых проверках берутся из `resume.yaml` и файловой
системы (а не из функций-рендереров, которые проверяются) и сравниваются строго:
число ссылок, точные `src`/`href`, тело CSS-правил. Вакуумных проверок нет.

Запускается обходом диска через `scripts.run_tests` в отдельном процессе.
"""

from __future__ import annotations

from html.parser import HTMLParser
import json
import re
import sys
import tempfile
from pathlib import Path
from typing import Any
import xml.etree.ElementTree as ET

from PIL import Image

from . import generate_resume_outputs as gen
from .test_resume_ats import FAILS, LANGS, check, eq


class Node:
    def __init__(self, tag: str, attrs: list[tuple[str, str | None]], parent: Node | None) -> None:
        self.tag = tag
        self.attrs: dict[str, str] = {k: (v if v is not None else "") for k, v in attrs}
        self.parent = parent
        self.children: list[Node] = []
        self.content: list[str | Node] = []
        self.raw_data = ""

    def cls(self) -> set[str]:
        return set(self.attrs.get("class", "").split())

    def text(self) -> str:
        raw = "".join(part if isinstance(part, str) else part.text() for part in self.content)
        return " ".join(raw.split())

    def descendants(self) -> list[Node]:
        out: list[Node] = []
        for child in self.children:
            out.append(child)
            out.extend(child.descendants())
        return out

    def find_all(self, tag: str | None = None, cls: str | None = None) -> list[Node]:
        return [
            n
            for n in self.descendants()
            if (tag is None or n.tag == tag) and (cls is None or cls in n.cls())
        ]

    def has_descendant(self, tag: str) -> bool:
        return any(n.tag == tag for n in self.descendants())


class DomParser(HTMLParser):
    VOID_TAGS = {
        "area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("#document", [], None)
        self.stack = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = Node(tag, attrs, self.stack[-1])
        self.stack[-1].children.append(node)
        self.stack[-1].content.append(node)
        if tag not in self.VOID_TAGS:
            self.stack.append(node)

    def handle_endtag(self, tag: str) -> None:
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                return

    def handle_data(self, data: str) -> None:
        self.stack[-1].content.append(data)
        self.stack[-1].raw_data += data


def raw_text(node: Node) -> str:
    return node.raw_data


def parse_html(value: str) -> Node:
    parser = DomParser()
    parser.feed(value)
    return parser.root


def by_id(root: Node, node_id: str) -> Node | None:
    matches = [n for n in root.descendants() if n.attrs.get("id") == node_id]
    check(f"id {node_id} встречается не более одного раза", len(matches) <= 1, str(len(matches)))
    return matches[0] if matches else None


def page_html(lang: str) -> tuple[str, Node, dict[str, Any]]:
    data = gen.load_data(gen.ROOT / "resume/resume.yaml")
    html = gen.generate_site_html(data, lang)
    return html, parse_html(html), data


def css_block_body(css: str, selector: str) -> str:
    """Тело последнего правила с таким селектором (учитываются групповые селекторы)."""
    bodies: list[str] = []
    for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        selectors = [s.strip() for s in match.group(1).split(",")]
        normalized = [" ".join(s.split()) for s in selectors]
        if " ".join(selector.split()) in normalized:
            bodies.append(match.group(2))
    return bodies[-1] if bodies else ""


def test_html_ids_unique_and_aria_targets_resolve() -> None:
    for lang in LANGS:
        _html, root, _data = page_html(lang)
        nodes = root.descendants()
        ids = [n.attrs["id"] for n in nodes if "id" in n.attrs]
        eq(f"{lang}: id в документе уникальны", sorted(ids), sorted(set(ids)))
        for attr in ("aria-controls", "aria-labelledby"):
            for node in nodes:
                ref = node.attrs.get(attr)
                if ref:
                    for target_id in ref.split():
                        check(f"{lang}: {attr} -> существующий id", target_id in ids, f"{target_id} у {node.tag}")


def test_every_external_link_has_icon_and_noopener() -> None:
    for lang in LANGS:
        _html, root, _data = page_html(lang)
        external = [a for a in root.find_all("a") if a.attrs.get("href", "").startswith("http")]
        check(f"{lang}: внешние ссылки на сайте есть", len(external) >= 10, str(len(external)))
        for link in external:
            has_icon = link.has_descendant("svg") or link.has_descendant("img")
            check(f"{lang}: у внешней ссылки есть иконка", has_icon, link.attrs["href"])
            check(f"{lang}: у внешней ссылки виден текст", bool(link.text()), link.attrs["href"])
            check(f"{lang}: внешняя ссылка с rel=noopener", "noopener" in link.attrs.get("rel", ""), link.attrs["href"])


def test_project_title_is_exactly_one_link_or_plain_and_bullets_match_by_index() -> None:
    for lang in LANGS:
        _html, root, data = page_html(lang)
        merged = gen.localized_tree(data["projects"]["items"], lang, data["languages"])
        expected = [p for p in merged if not p.get("downloadOnly")]
        grid = by_id(root, "projects-grid")
        check(f"{lang}: сетка проектов есть", grid is not None)
        assert grid is not None
        cards = grid.find_all("article", "project-card")
        eq(f"{lang}: количество карточек проектов", len(cards), len(expected))

        seen_names: list[str] = []
        for card in cards:
            heads = card.find_all("h3", "project-name")
            eq("у карточки ровно один заголовок h3.project-name", len(heads), 1)
            head = heads[0]
            head_name = head.text()
            # Сопоставляем карточку с источником по точному тексту h3 (иконка <svg> текста не даёт)
            matching = [p for p in expected if p["name"] == head_name]
            check(f"{lang}: имя в h3 точно совпадает с одним проектом источника ({head_name})", len(matching) == 1, str(len(matching)))
            item = matching[0]
            seen_names.append(head_name)

            want_url = item.get("url")
            links = head.find_all("a")
            eq(f"{lang}: число ссылок в заголовке {head_name}", len(links), 1 if want_url else 0)
            if want_url and links:
                eq(f"{lang}: href ссылки проекта {head_name}", links[0].attrs.get("href"), want_url)
            # Все буллиты именно этого проекта видны сразу, без expand
            for bullet in item.get("highlights", []):
                lis = [li.text() for li in card.find_all("li")]
                check(f"{lang}: буллит проекта {head_name} виден сразу", bullet in lis, bullet[:40])
            check(f"{lang}: в карточке проекта нет expand", not card.find_all("div", "expand"))

        eq(f"{lang}: набор показанных проектов совпадает с источником", sorted(seen_names), sorted(p["name"] for p in expected))
        # В секции проектов вообще нет блоков expand (стрелки только у опыта)
        projects_section = by_id(root, "projects")
        assert projects_section is not None
        eq(f"{lang}: в секции проектов ноль data-expand", len(projects_section.find_all("div", "expand")), 0)

        for item in merged:
            if item.get("repo") == "jorqen/LyricFlow":
                eq(f"{lang}: приватный LyricFlow без url в данных", item.get("url"), None)
        check(f"{lang}: нет ссылки на приватный GitHub LyricFlow", "github.com/jorqen/LyricFlow" not in _html)
        check(f"{lang}: старого чипа «Живой канал» нет", "Живой канал" not in _html and "Live channel" not in _html)


def test_experience_tabs_partition_roles_and_clean_static_markup() -> None:
    for lang in LANGS:
        _html, root, data = page_html(lang)
        exp = gen.section(data, "experience", lang)
        tabs_roots = root.find_all("div", "experience-tabs")
        eq(f"{lang}: один блок вкладок опыта", len(tabs_roots), 1)
        tabs_root = tabs_roots[0]
        buttons = [b for b in tabs_root.find_all("button") if b.attrs.get("role") == "tab"]
        eq(f"{lang}: ровно две вкладки опыта", len(buttons), 2)
        eq(f"{lang}: подпись первой вкладки", buttons[0].text(), exp["mainTabLabel"])
        eq(f"{lang}: подпись второй вкладки", buttons[1].text(), exp["extraTabLabel"])

        panels = tabs_root.find_all("div", "tab-panel")
        eq(f"{lang}: две панели опыта", len(panels), 2)

        def panel_companies(panel: Node) -> list[str]:
            return [a.text() for a in panel.find_all("a", "company-link")] + [
                s.text() for s in panel.find_all("span", "company-static")
            ]

        p0 = panel_companies(panels[0])
        p1 = panel_companies(panels[1])
        main_names = [i["company"] for i in exp["items"] if not i.get("skipDownloads")]
        extra_names = [i["company"] for i in exp["items"] if i.get("skipDownloads")]
        eq(f"{lang}: компании первой панели — ровно основные работы (без потерь)", sorted(p0), sorted(main_names))
        eq(f"{lang}: компании второй панели — ровно дополнительные работы", sorted(p1), sorted(extra_names))

        eq(f"{lang}: первая вкладка selected=true", buttons[0].attrs.get("aria-selected"), "true")
        eq(f"{lang}: вторая вкладка selected=false", buttons[1].attrs.get("aria-selected"), "false")
        # Статический HTML не содержит hidden (скринридеры и no-JS видят всё); JS ставит hidden при init.
        for panel in panels:
            check(f"{lang}: в статике панель без атрибута hidden", "hidden" not in panel.attrs)
            check(f"{lang}: у tabpanel нет лишнего tabindex=0", "tabindex" not in panel.attrs)
        check(f"{lang}: extraTabLead непустой в источнике", bool(exp.get("extraTabLead")))
        leads = [n.text() for n in panels[1].find_all("p", "tab-lead")]
        eq(f"{lang}: пояснение второй вкладки выводится точно один раз", leads, [exp["extraTabLead"]])

    js_code = (gen.ROOT / "assets/app.js").read_text(encoding="utf-8")
    setup_body = js_code.split("function setupTabs() {", 1)[1].split("\nfunction ", 1)[0]
    check(
        "JS setupTabs проставляет panel.hidden при инициализации (не в комментарии)",
        bool(re.search(r"(?m)^\s*panel\.hidden\s*=\s*!selected\s*;", setup_body)),
    )
    check(
        "JS setupTabs вызывает activate при init (не в комментарии)",
        bool(re.search(r"(?m)^\s*activate\(activeIndex,\s*false,\s*false\);", setup_body)),
    )


def _parse_css_rules(css: str) -> list[tuple[str | None, str, str]]:
    """Правила (media-запрос, селекторы, тело) с разбором вложенных скобок и без комментариев."""
    clean = re.sub(r"/\*[\s\S]*?\*/", "", css)
    rules: list[tuple[str | None, str, str]] = []

    def walk(block: str, media: str | None) -> None:
        i = 0
        while i < len(block):
            while i < len(block) and block[i].isspace():
                i += 1
            if i >= len(block):
                break
            brace = block.find("{", i)
            if brace == -1:
                break
            stops = [x for x in (block.find(";", i), block.find("}", i)) if x != -1 and x < brace]
            if stops:
                i = min(stops) + 1
                continue
            prelude = " ".join(block[i:brace].split())
            depth = 1
            j = brace + 1
            while j < len(block) and depth:
                if block[j] == "{":
                    depth += 1
                elif block[j] == "}":
                    depth -= 1
                j += 1
            body = block[brace + 1 : j - 1]
            if prelude.startswith("@media"):
                walk(body, prelude)
            elif not prelude.startswith("@"):
                rules.append((media, prelude, body))
            i = j

    walk(clean, None)
    return rules


def _css_rule_bodies(rules: list[tuple[str | None, str, str]], selector: str, media: str | None = None) -> str:
    target = " ".join(selector.split())
    return "\n".join(
        body
        for media_q, selectors, body in rules
        if media_q == media and target in [" ".join(s.split()) for s in selectors.split(",")]
    )


def test_hero_compact_full_width_layout_and_contact_labels() -> None:
    css = (gen.ROOT / "assets/styles.css").read_text(encoding="utf-8")
    rules = _parse_css_rules(css)
    summary_body = _css_rule_bodies(rules, ".hero-summary")
    check("summary заполняет колонку hero без узкого max-width: 76ch", "max-width: none" in summary_body and "76ch" not in summary_body, summary_body)
    metrics_body = _css_rule_bodies(rules, ".hero-metrics")
    check("метрики hero идут на всю ширину и тянутся к общему низу ряда", "max-width: none" in metrics_body and "720px" not in metrics_body and "align-items: stretch" in metrics_body, metrics_body)
    metric_body = _css_rule_bodies(rules, ".metric")
    check(
        "базовые метрики оформлены полноширинными карточками с рамкой и акцентной чертой",
        "background: var(--surface-muted)" in metric_body and "border: 1px solid var(--line)" in metric_body and "border-left: 3px solid var(--accent)" in metric_body,
        metric_body,
    )
    cta_body = _css_rule_bodies(rules, ".hero-cta")
    check("общая строка действий hero — flex с переносом и разнесением по краям", "display: flex" in cta_body and "flex-wrap: wrap" in cta_body and "justify-content: space-between" in cta_body, cta_body)

    metrics_m560 = _css_rule_bodies(rules, ".hero-metrics", "@media (max-width: 560px)")
    metric_m560 = _css_rule_bodies(rules, ".metric", "@media (max-width: 560px)")
    check("на <=560px метрики переключаются в одну колонку", "grid-template-columns: 1fr;" in metrics_m560, metrics_m560)
    check("на <=560px строки метрик — flex без карточной рамки и фона", "display: flex" in metric_m560 and "background: transparent" in metric_m560 and "border: 0" in metric_m560, metric_m560)

    links_m680 = _css_rule_bodies(rules, ".hero-cta .hero-links", "@media (max-width: 680px)")
    check("на <=680px контакты — сетка 2×2 без одиночной пилюли", "display: grid" in links_m680 and "repeat(2, minmax(0, 1fr));" in links_m680, links_m680)
    links_m439 = _css_rule_bodies(rules, ".hero-cta .hero-links", "@media (max-width: 439px)")
    check("на <=439px контакты — однострочные полные строки, чтобы email не рвался", "grid-template-columns: 1fr;" in links_m439, links_m439)
    actions_m370 = _css_rule_bodies(rules, ".hero-cta .resume-actions", "@media (max-width: 370px)")
    check("на <=370px кнопки скачивания — ровная сетка 1+2", "display: grid" in actions_m370 and "grid-template-columns: 1fr 1fr;" in actions_m370, actions_m370)

    expected_contacts = {
        "email": ("matvey@jorqen.link", "mailto:matvey@jorqen.link"),
        "github": ("GitHub", "https://github.com/jorqen"),
        "telegram": ("Telegram", "https://t.me/jorqen"),
    }
    for lang in LANGS:
        _html, root, _data = page_html(lang)
        ctas = root.find_all("div", "hero-cta")
        eq(f"{lang}: один блок hero-cta", len(ctas), 1)
        if ctas:
            cta = ctas[0]
            downloads = [n for n in cta.children if n.tag == "div" and "hero-downloads" in n.cls()]
            links_blocks = [n for n in cta.children if n.tag == "div" and "hero-links" in n.cls()]
            eq(f"{lang}: кнопки скачивания — прямой ребёнок hero-cta", len(downloads), 1)
            eq(f"{lang}: контакты — прямой ребёнок hero-cta", len(links_blocks), 1)
            if downloads and links_blocks:
                eq("#resume остаётся на блоке скачивания внутри hero-cta", downloads[0].attrs.get("id"), "resume")
                check("факты hero не смешаны внутрь строки кнопок и контактов", not cta.find_all("div", "hero-facts"))

        for key, (label, href) in expected_contacts.items():
            found = [a for a in root.find_all("a", "action-link") if a.attrs.get("id") == f"hero-{key}"]
            eq(f"{lang}: контакт #{key} найден ровно один", len(found), 1)
            a = found[0]
            eq(f"{lang}: подпись контакта {key}", a.text(), label)
            eq(f"{lang}: href контакта {key}", a.attrs.get("href"), href)
            check(f"{lang}: title контакта {key} хранит полный адрес", href.split(":")[-1].lstrip("/") in a.attrs.get("title", "") or href == a.attrs.get("title", ""), a.attrs.get("title", ""))
            check(f"{lang}: иконка контакта {key} осталась", a.has_descendant("svg") or a.has_descendant("img"))

        linkedin_links = [a for a in root.find_all("a", "action-link") if a.attrs.get("id") == "hero-linkedin"]
        eq(f"{lang}: ссылка LinkedIn на сайте не публикуется", len(linkedin_links), 0)


def test_hero_metrics_self_explanatory_and_no_fact_label_duplicates() -> None:
    data = gen.load_data(gen.ROOT / "resume/resume.yaml")
    for lang in LANGS:
        person = gen.person(data, lang)
        metrics = person["metrics"]
        eq(f"{lang}: три опорных факта в hero", len(metrics), 3)
        for m in metrics:
            check(f"{lang}: подпись метрики без голого слова «брокер»", "брокер" not in m["label"].lower() and "broker" not in m["label"].lower(), m["label"])
            check(f"{lang}: значение и подпись непустые", bool(str(m["value"]).strip()) and bool(m["label"].strip()))
        fact_labels = [f["label"] for f in person["facts"]]
        eq(f"{lang}: подписи фактов без дублей между собой", len(fact_labels), len(set(fact_labels)))
        metric_labels = [m["label"] for m in metrics]
        eq(f"{lang}: факты и метрики не дублируют подписи", set(fact_labels) & set(metric_labels), set())
        keys = {f.get("key") for f in person["facts"]}
        check(f"{lang}: ключи location и format для PDF сохранены", {"location", "format"}.issubset(keys), str(keys))


def test_company_logos_exact_pairs_and_transparent_css() -> None:
    css = (gen.ROOT / "assets/styles.css").read_text(encoding="utf-8")
    icon_body = css_block_body(css, ".company-icon")
    check("CSS .company-icon найден", bool(icon_body), icon_body)
    check("у .company-icon прозрачный фон", "background: transparent" in icon_body, icon_body)
    check("у .company-icon padding: 0", "padding: 0" in icon_body, icon_body)
    check("у .company-icon border: 0", "border: 0" in icon_body, icon_body)
    check(
        "правило dark скрывает light-вариант через display:none",
        "display: none" in css_block_body(css, 'html[data-theme="dark"] .company-icon-light'),
    )
    check(
        "правило light скрывает dark-вариант через display:none",
        "display: none" in css_block_body(css, 'html:not([data-theme="dark"]) .company-icon-dark'),
    )

    data = gen.load_data(gen.ROOT / "resume/resume.yaml")
    source_icons = [
        item["icon"]
        for section_key in ("experience", "education")
        for item in data[section_key]["items"]
        if item.get("icon")
    ]

    for lang in LANGS:
        _html, root, _data = page_html(lang)
        experience_icons = [
            item["icon"] for item in data["experience"]["items"] if item.get("icon")
        ]
        education_items = gen.section(data, "education", lang)["items"]
        # На сайте один вуз = одна карточка и один логотип в общей шапке.
        education_icons = list(dict.fromkeys(item["icon"] for item in education_items if item.get("icon")))
        expected_icons = experience_icons + education_icons
        all_logo_imgs = root.find_all("img", "company-icon")
        unique_icons = list(dict.fromkeys(expected_icons))
        paired_icons = [icon for icon in unique_icons if (gen.MEDIA_ROOT / "dark" / icon).exists()]
        single_icons = [icon for icon in unique_icons if not (gen.MEDIA_ROOT / "dark" / icon).exists()]
        eq(
            f"{lang}: суммарное число тегов img.company-icon",
            len(all_logo_imgs),
            len(single_icons) + 2 * len(paired_icons),
        )

        for icon in paired_icons:
            expected_count = expected_icons.count(icon)
            containers = [
                span for span in root.find_all("span", "company-logo")
                if any(img.attrs.get("src") == f"../assets/media/{icon}" for img in span.find_all("img", "company-icon"))
            ]
            eq(f"{lang}: у пары {icon} контейнеров company-logo по числу вхождений", len(containers), expected_count)
            imgs = containers[0].find_all("img", "company-icon") if containers else []
            srcs = sorted(img.attrs.get("src", "") for img in imgs)
            eq(f"{lang}: пара {icon} имеет точные src light и dark", srcs, sorted([f"../assets/media/{icon}", f"../assets/media/dark/{icon}"]))
            classes = [set(img.cls()) for img in imgs]
            check(f"{lang}: в паре {icon} ровно один light класс", sum("company-icon-light" in c for c in classes) == 1)
            check(f"{lang}: в паре {icon} ровно один dark класс", sum("company-icon-dark" in c for c in classes) == 1)
            dark_path = gen.MEDIA_ROOT / "dark" / icon
            check(f"dark-файл существует: {icon}", dark_path.is_file())
            with Image.open(dark_path) as img:
                eq(f"dark/{icon} размер 128×128", img.size, (128, 128))
                eq(f"dark/{icon} RGBA", img.mode, "RGBA")

        for icon in single_icons:
            matches = [
                img for img in all_logo_imgs
                if img.attrs.get("src") == f"../assets/media/{icon}"
            ]
            eq(f"{lang}: одиночный логотип {icon} встречается столько раз, сколько в источнике", len(matches), expected_icons.count(icon))
            for m in matches:
                cls = m.cls()
                check(f"{lang}: одиночный {icon} НЕ имеет company-icon-light (иначе пропадёт в dark)", "company-icon-light" not in cls)
                check(f"{lang}: одиночный {icon} НЕ имеет company-icon-dark (иначе пропадёт в light)", "company-icon-dark" not in cls)

    # Базовые PNG всех иконок валидны по формату и размеру
    for icon in source_icons:
        with Image.open(gen.MEDIA_ROOT / icon) as img:
            eq(f"{icon} размер 128×128", img.size, (128, 128))
            eq(f"{icon} RGBA", img.mode, "RGBA")


def test_project_thumbnails_and_balanced_two_columns_and_link_tail() -> None:
    css = (gen.ROOT / "assets/styles.css").read_text(encoding="utf-8")
    thumb_body = css_block_body(css, ".project-media-thumb-img")
    check("CSS .project-media-thumb-img найден", bool(thumb_body))
    check("превью не обрезается через object-fit: cover", "cover" not in thumb_body, thumb_body)
    check("превью использует object-fit: contain", "object-fit: contain" in thumb_body, thumb_body)
    box_body = css_block_body(css, ".project-media-thumb")
    check("рамка превью с единым aspect-ratio", "aspect-ratio:" in box_body, box_body)
    check(".link-tail не переносится внутри", "white-space: nowrap" in css_block_body(css, ".link-tail"))

    # Чистая проверка LPT-разбиения и весов колонок на данных источника
    site_items_all = []
    for lang in LANGS:
        _html, root, data = page_html(lang)
        section = gen.section(data, "projects", lang)
        site_items = [it for it in section["items"] if not it.get("downloadOnly")]
        grid = by_id(root, "projects-grid")
        assert grid is not None
        cols = grid.find_all("div", "projects-col")
        eq(f"{lang}: ровно две колонки проектов в разметке", len(cols), 2)
        cards_by_col = [
            [c for c in col.children if c.tag == "article" and "project-card" in c.cls()]
            for col in cols
        ]
        eq(f"{lang}: ни одна колонка не пустая", all(len(c) > 0 for c in cards_by_col), True)

        # Сопоставляем карточки внутри колонок с исходными элементами по имени h3
        weights_per_col = []
        names_in_cols: list[str] = []
        for cards in cards_by_col:
            col_weight = 0.0
            for card in cards:
                h3_text = card.find_all("h3", "project-name")[0].text()
                match = [it for it in site_items if it["name"] == h3_text]
                eq("карточка в колонке соответствует одному проекту", len(match), 1)
                col_weight += gen.estimate_project_weight(match[0])
                names_in_cols.append(h3_text)
            weights_per_col.append(col_weight)
        eq(f"{lang}: все карточки ровно по одному разу во всех колонках", sorted(names_in_cols), sorted(it["name"] for it in site_items))
        max_single = max(gen.estimate_project_weight(it) for it in site_items)
        check(
            f"{lang}: веса колонок сбалансированы (разница <= самой тяжёлой карточке)",
            abs(weights_per_col[0] - weights_per_col[1]) <= max_single,
            str(weights_per_col),
        )

        # Каждый .link-icon у внешней текстовой ссылки компании/проекта/вуза находится внутри .link-tail
        links_with_icons = 0
        for link in root.find_all("a"):
            if link.attrs.get("href", "").startswith("http") and (link.find_all("svg") or link.find_all("img")):
                tails = link.find_all("span", "link-tail")
                # Контакты в hero имеют иконку слева — у них link-tail не обязателен; проверяем те, где есть link-tail
                if tails:
                    check(f"{lang}: ровно один .link-tail в текстовой ссылке", len(tails) == 1)
                    links_with_icons += 1
        tail_anchor_check_links = root.find_all("a", "company-link") + root.find_all("a", "project-title-link")
        for tl in tail_anchor_check_links:
            icons = [svg for svg in tl.find_all("svg") if "link-icon" in svg.cls()]
            if icons:
                tails = tl.find_all("span", "link-tail")
                eq("иконка внешней ссылки лежит ровно в одном .link-tail", len(tails), 1)
                if tails:
                    check("иконка находится внутри .link-tail", icons[0] in tails[0].descendants())
        check(f"{lang}: текстовые ссылки с link-tail вообще проверены", links_with_icons >= 10, str(links_with_icons))


def test_progressive_enhancement_css_bodies_and_no_employment_labels() -> None:
    script = gen.theme_preload_script()
    check("пре-хид скрипт снимает no-js", "classList.remove('no-js')" in script)
    check("пре-хид скрипт ставит js", "classList.add('js')" in script)

    css = (gen.ROOT / "assets/styles.css").read_text(encoding="utf-8")
    check("без JS панели показаны с !important", "display: block !important" in css_block_body(css, "html:not(.js) .tab-panel[hidden]"))
    check("без JS высота expand auto !important", "height: auto !important" in css_block_body(css, "html:not(.js) .expand-body"))
    check("без JS стрелки скрыты", "display: none" in css_block_body(css, "html:not(.js) .expand-toggle"))
    check("фокус-кольцо стрелки на круге, а не на полосе", "outline: 2px solid var(--accent)" in css_block_body(css, ".expand-toggle:focus-visible .expand-arrow"))

    for lang in LANGS:
        _html, root, _data = page_html(lang)
        html_nodes = [n for n in root.descendants() if n.tag == "html"]
        eq(f"{lang}: один тег <html>", len(html_nodes), 1)
        check(f"{lang}: <html> стартует с no-js", "no-js" in html_nodes[0].cls())

        body_text = root.text()
        check(f"{lang}: в HTML сайта нет ключа employmentType", "employmenttype" not in body_text.lower())

        toggles = [b for b in root.find_all("button", "expand-toggle")]
        check(f"{lang}: на сайте есть expand-стрелка для длинного опыта", len(toggles) >= 1)
        for toggle in toggles:
            ctrl = toggle.attrs.get("aria-controls", "")
            check(f"{lang}: стрелка имеет aria-label", bool(toggle.attrs.get("aria-label")))
            eq(f"{lang}: стрелка стартует с aria-expanded=false", toggle.attrs.get("aria-expanded"), "false")
            target = by_id(root, ctrl)
            check(f"{lang}: тело expand по aria-controls найдено", target is not None)
            if target is not None:
                inners = target.find_all("div", "expand-inner")
                eq(f"{lang}: ровно один .expand-inner в теле expand", len(inners), 1)


def test_site_image_sources_and_srcset_format_and_json() -> None:
    for lang in LANGS:
        _html, root, _data = page_html(lang)
        for img in root.find_all("img"):
            src = img.attrs.get("src", "")
            check(f"{lang}: у img есть непустой src", bool(src), repr(src))
            if src.startswith("../assets/"):
                local = gen.ROOT / src.removeprefix("../")
                check(f"{lang}: картинка {src} существует на диске", local.is_file())
            elif src.startswith("https://mc.yandex.ru/"):
                check("внешний src допускается только для пикселя Метрики в noscript", src.startswith("https://mc.yandex.ru/watch/"))
            else:
                check(f"{lang}: неизвестный внешний src картинки запрещён", False, src)
        # srcset адаптивных source: пути вида ../assets/media/generated/<slug>-<width>.(avif|webp)
        srcset_count = 0
        for source in root.find_all("source"):
            srcset = source.attrs.get("srcset", "")
            for entry in srcset.split(","):
                entry = entry.strip()
                if not entry:
                    continue
                srcset_count += 1
                parts = entry.split()
                check("srcset содержит путь и дескриптор ширины", len(parts) == 2 and parts[1].endswith("w"), entry)
                check("srcset указывает в generated AVIF/WebP", parts[0].startswith("../assets/media/generated/") and parts[0].endswith((".avif", ".webp")), parts[0])
        check(f"{lang}: srcset-варианты вообще проверены", srcset_count > 0, str(srcset_count))

        data_scripts = [
            s for s in root.find_all("script")
            if s.attrs.get("type") == "application/json" and s.attrs.get("id") == "resume-data"
        ]
        eq(f"{lang}: один встроенный блок resume-data", len(data_scripts), 1)
        payload = json.loads(raw_text(data_scripts[0]))
        eq(f"{lang}: встроенный lang совпадает", payload["lang"], lang)
        ld_scripts = [s for s in root.find_all("script") if s.attrs.get("type") == "application/ld+json"]
        eq(f"{lang}: ровно один JSON-LD блок", len(ld_scripts), 1)
        parsed_ld = json.loads(raw_text(ld_scripts[0]))
        check("JSON-LD содержит @graph с Person", "@graph" in parsed_ld)


def _has_ancestor_tag(node: Node, tag: str) -> bool:
    current = node.parent
    while current is not None:
        if current.tag == tag:
            return True
        current = current.parent
    return False


def test_company_and_education_logo_is_inside_same_link_and_never_wraps_away() -> None:
    css = (gen.ROOT / "assets/styles.css").read_text(encoding="utf-8")
    link_bodies = [
        match.group(2)
        for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", css)
        if ".company-link" in [" ".join(s.split()) for s in match.group(1).split(",")]
    ]
    link_body = "\n".join(link_bodies)
    check("ссылка компании/вуза — flex без переноса логотипа на отдельную строку", "display: inline-flex" in link_body and "flex-wrap: nowrap" in link_body, link_body)
    label_body = css_block_body(css, ".company-link-text")
    check(".company-link-text позволяет тексту переноситься внутри flex", "min-width: 0" in label_body, label_body)

    for lang in LANGS:
        _html, root, data = page_html(lang)
        exp = gen.section(data, "experience", lang)
        for item in exp["items"]:
            links = [
                a for a in root.find_all("a", "company-link")
                if a.attrs.get("href") == item.get("url") and a.text() == item["company"]
            ]
            eq(f"{lang}: ссылка компании {item['company']} найдена ровно одна", len(links), 1)
            imgs = links[0].find_all("img", "company-icon") if links else []
            expected_imgs = 2 if (gen.MEDIA_ROOT / "dark" / item["icon"]).exists() else 1
            check(f"{lang}: логотип {item['company']} лежит ВНУТРИ ссылки компании", len(imgs) == expected_imgs, str(len(imgs)))
            tails = links[0].find_all("span", "link-tail") if links else []
            eq("иконка внешнего перехода внутри link-tail ссылки с логотипом", len(tails), 1)

        edu = gen.section(data, "education", lang)
        for card in root.find_all("article", "education-item"):
            links = card.find_all("a", "company-link")
            eq("в карточке вуза ровно одна ссылка вуза", len(links), 1)
            if links:
                imgs = links[0].find_all("img", "company-icon")
                eq("логотип вуза лежит внутри ссылки вуза", len(imgs), 1)
            for img in card.find_all("img", "company-icon"):
                check("в карточке вуза нет некликабельного логотипа вне ссылки", _has_ancestor_tag(img, "a"))


def test_education_same_university_is_one_card_with_programs() -> None:
    for lang in LANGS:
        _html, root, data = page_html(lang)
        section_node = by_id(root, "education")
        check(f"{lang}: секция образования найдена", section_node is not None)
        assert section_node is not None
        cards = section_node.find_all("article", "education-item")
        eq(f"{lang}: один университет — одна общая карточка, а не две дублирующиеся", len(cards), 1)

        edu_items = gen.section(data, "education", lang)["items"]
        eq(f"{lang}: в источнике по-прежнему две ступени образования ВГТУ", len(edu_items), 2)
        card = cards[0]
        heads = card.find_all("h3", "education-heading")
        eq("шапка карточки вуза — заголовок h3", len(heads), 1)
        links = card.find_all("a", "company-link")
        eq("вуз представлен ровно одной ссылкой", len(links), 1)
        if links and heads:
            eq("ссылка вуза внутри заголовка h3", links[0].parent is heads[0], True)
            eq("название вуза в ссылке точное", links[0].text(), edu_items[0]["institution"])
            eq("ссылка вуза ведёт на официальный сайт", links[0].attrs.get("href"), "https://cchgeu.ru/")
        degrees = [p.text() for p in card.find_all("p", "education-degree")]
        eq(f"{lang}: обе ступени внутри общей карточки в исходном порядке", degrees, [i["degree"] for i in edu_items])
        metas = [p.text() for p in card.find_all("p", "education-meta")]
        eq(f"{lang}: периоды обеих ступеней на месте", len(metas), 2)
        if len(metas) == 2:
            check(f"{lang}: период бакалавриата 2025-2030 с ожидаемым окончанием", "2025" in metas[0] and "2030" in metas[0] and ("Ожидаемое" in metas[0] or "Expected" in metas[0]), metas[0])
            check(f"{lang}: период СПО 2021-2025", "2021" in metas[1] and "2025" in metas[1], metas[1])

    # Запасная ветка вуза без URL тоже использует только phrasing content внутри h3.
    _html, root, data = page_html("ru")
    labels_data = gen.localized_tree(data["resumeLabels"], "ru", data["languages"])
    no_url_item = {**gen.section(data, "education", "ru")["items"][0], "url": None}
    edu_no_url_root = parse_html(gen.render_education({"items": [no_url_item]}, labels_data, "ru"))
    no_url_h3 = edu_no_url_root.find_all("h3", "education-heading")
    eq("у вуза без URL ровно один заголовок h3", len(no_url_h3), 1)
    eq("внутри h3.education-heading нет блочного div даже без URL", no_url_h3[0].find_all("div"), [])


def test_sber_and_sbertech_logos_are_transparent_and_distinct() -> None:
    sber_path = gen.MEDIA_ROOT / "sber-logo.png"
    sbertech_path = gen.MEDIA_ROOT / "sbertech-logo.png"
    check("Sber и Sber Tech имеют разные файлы логотипа", sber_path.read_bytes() != sbertech_path.read_bytes())
    for name, path in (("sber-logo.png", sber_path), ("sbertech-logo.png", sbertech_path)):
        with Image.open(path) as im:
            eq(f"{name}: размер 128×128", im.size, (128, 128))
            eq(f"{name}: режим RGBA", im.mode, "RGBA")
            rgba = im.convert("RGBA")
            eq(f"{name}: есть полностью прозрачный фон и непрозрачный знак", rgba.getchannel("A").getextrema(), (0, 255))
            pixels = rgba.tobytes()
            opaque_white = sum(
                1 for i in range(0, len(pixels), 4)
                if pixels[i + 3] > 200 and pixels[i] > 240 and pixels[i + 1] > 240 and pixels[i + 2] > 240
            )
            eq(f"{name}: нет непрозрачной белой подложки/окантовки", opaque_white, 0)
            if name == "sbertech-logo.png":
                # Логотип СберТеха монохромный: чёрный на светлом фоне, без цветного оттенка.
                dark_opaque = sum(
                    1 for i in range(0, len(pixels), 4)
                    if pixels[i + 3] > 200 and max(pixels[i], pixels[i + 1], pixels[i + 2]) < 40
                )
                total_opaque = sum(1 for i in range(3, len(pixels), 4) if pixels[i] > 200)
                check("sbertech-logo.png: знак чёрный монохромный", dark_opaque / total_opaque > 0.99)
            left, top, right, bottom = rgba.getchannel("A").getbbox()
            check(
                f"{name}: знак не упирается в край холста и центрирован с полями >=4px",
                min(left, top, 128 - right, 128 - bottom) >= 4 and abs(left - (128 - right)) <= 1,
                str((left, top, right, bottom)),
            )
    dark_st = gen.MEDIA_ROOT / "dark" / "sbertech-logo.png"
    with Image.open(dark_st) as im:
        eq("dark/sbertech-logo.png: размер 128×128", im.size, (128, 128))
        eq("dark/sbertech-logo.png: режим RGBA", im.mode, "RGBA")
        rgba = im.convert("RGBA")
        pixels = rgba.tobytes()
        white_opaque = sum(
            1 for i in range(0, len(pixels), 4)
            if pixels[i + 3] > 200 and min(pixels[i], pixels[i + 1], pixels[i + 2]) > 240
        )
        total_opaque = sum(1 for i in range(3, len(pixels), 4) if pixels[i] > 200)
        check("dark/sbertech-logo.png: знак белый монохромный на прозрачном фоне", total_opaque > 0 and white_opaque / total_opaque > 0.99)


def test_link_label_with_icon_escapes_text_and_keeps_icon_inside_tail() -> None:
    svg = '<svg data-icon="1" aria-hidden="true"></svg>'
    raw = gen.link_label_with_icon('AT&T <Foo> "Bar" Baz', svg)
    check("в тексте ссылки нет сырого тега <Foo>", "<Foo>" not in raw)
    check("амперсанд экранирован в &amp;", "&amp;" in raw)
    check("кавычка экранирована", "&quot;Bar&quot;" in raw)
    root = parse_html(raw)
    tails = root.find_all("span", "link-tail")
    eq("ровно один .link-tail", len(tails), 1)
    eq("последнее слово осталось последним в link-tail", tails[0].text(), "Baz")
    icons = [n for n in tails[0].descendants() if n.tag == "svg" and n.attrs.get("data-icon") == "1"]
    eq("иконка внутри .link-tail", len(icons), 1)


def test_social_preview_cards_are_localized_and_exist() -> None:
    for lang in LANGS:
        raw_html, root, _data = page_html(lang)
        metas = {
            m.attrs.get("property"): m.attrs.get("content", "")
            for m in root.find_all("meta")
            if m.attrs.get("property")
        }
        expected_cover = f"https://jorqen.link/assets/og-cover-{lang}.jpg"
        eq(f"{lang}: og:image указывает на локализованную обложку", metas.get("og:image"), expected_cover)
        eq(f"{lang}: og:image:secure_url совпадает", metas.get("og:image:secure_url"), expected_cover)
        cover_file = Path(gen.ROOT / "assets" / f"og-cover-{lang}.jpg")
        check(f"{lang}: файл обложки существует в assets/", cover_file.is_file(), str(cover_file))
        if cover_file.is_file():
            with Image.open(cover_file) as im:
                eq(f"{lang}: размер обложки 1200×630 под og:image:width/height", im.size, (1200, 630))
        check(f"{lang}: устаревшей позиции Java / Backend Developer в превью нет", "Backend Developer" not in raw_html)


def test_sitemap_and_robots_are_generated_and_deployed() -> None:
    source = gen.load_data(gen.ROOT / "resume/resume.yaml")
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        gen.write_static_site(source, out)
        sitemap_path = out / "sitemap.xml"
        robots_path = out / "robots.txt"
        check("sitemap.xml записан в корень сборки", sitemap_path.is_file())
        check("robots.txt записан в корень сборки", robots_path.is_file())
        root = ET.fromstring(sitemap_path.read_text(encoding="utf-8"))
        ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
        locs = [loc.text for loc in root.findall("sm:url/sm:loc", ns)]
        eq("sitemap.xml содержит ровно URL страниц RU и EN", sorted(locs), ["https://jorqen.link/en/", "https://jorqen.link/ru/"])
        robots_text = robots_path.read_text(encoding="utf-8")
        check("robots.txt открывает индексацию", "User-agent: *\nAllow: /" in robots_text, robots_text)
        check("robots.txt ссылается на абсолютный URL sitemap.xml", "Sitemap: https://jorqen.link/sitemap.xml" in robots_text, robots_text)

    workflow = (gen.ROOT / ".github/workflows/build-resumes.yml").read_text(encoding="utf-8")
    check("workflow Pages копирует robots.txt и sitemap.xml в артефакт сайта", "cp -R index.html robots.txt sitemap.xml en ru assets" in workflow)


def test_theme_preload_sets_data_theme_even_if_storage_is_blocked() -> None:
    script = gen.theme_preload_script()
    check(
        "ошибка localStorage перехвачена локально, а не срывает установку data-theme",
        "}catch(e){}var t=" in script and script.rstrip().endswith('setAttribute("data-theme",t);})();'),
        script,
    )
    p_try = script.find("var s=null;try{")
    p_get = script.find(f"s=localStorage.getItem({gen.json.dumps(gen.THEME_STORAGE_KEY)})")
    p_catch = script.find("}catch(e){}var t=")
    check("фрагменты try/getItem/catch идут в правильном порядке", 0 <= p_try < p_get < p_catch, script)
    check(
        "фигурные и круглые скобки в скрипте сбалансированы (мутация удаления try{ ловится)",
        script.count("{") == script.count("}") and script.count("(") == script.count(")"),
        script,
    )


def test_print_rules_expand_all_content_and_reset_theme_tokens() -> None:
    css = (gen.ROOT / "assets/styles.css").read_text(encoding="utf-8")
    rules = _parse_css_rules(css)
    media = "@media print"
    for selector in (":root", 'html[data-theme="dark"]'):
        body = _css_rule_bodies(rules, selector, media)
        for declaration in (
            "--text-main: #0f1f36",
            "--surface: #ffffff",
            "--surface-muted: #f7f9fc",
            "--accent: #1d5fd1",
            "color-scheme: light",
        ):
            check(f"@media print {selector} сбрасывает токен темы: {declaration}", declaration in body, body)
    check(
        "@media print раскрывает скрытые панели вкладок",
        "display: block !important" in _css_rule_bodies(rules, ".tab-panel[hidden]", media),
    )
    expand_print = _css_rule_bodies(rules, ".expand-body", media)
    check("@media print снимает высоту expand", "height: auto !important" in expand_print, expand_print)
    check("@media print убирает overflow: hidden у expand", "overflow: visible !important" in expand_print, expand_print)
    for hidden_selector in (".expand-toggle", ".expand-frost", ".header-controls", ".tab-list"):
        body = _css_rule_bodies(rules, hidden_selector, media)
        check(f"@media print скрывает {hidden_selector}", "display: none !important" in body, body)

    for lang in LANGS:
        _html, root, _data = page_html(lang)
        mains = [n for n in root.descendants() if n.tag == "main"]
        eq(f"{lang}: ровно один <main>", len(mains), 1)
        if mains:
            eq(f"{lang}: <main> фокусируем программно для skip-link (tabindex=-1)", mains[0].attrs.get("tabindex"), "-1")
        wide_skills = root.find_all("article", "skill-card-wide")
        eq(f"{lang}: ровно одна широкая карточка навыков (разговорные языки)", len(wide_skills), 1)
        if wide_skills:
            h3s = wide_skills[0].find_all("h3")
            eq(f"{lang}: широкая карточка — именно Spoken/Разговорные языки", len(h3s), 1)
            if h3s:
                check("широкая карточка навыков — разговорные языки", gen.is_spoken_skill_group(h3s[0].text()), h3s[0].text())
        media_links = root.find_all("a", "project-media-thumb")
        eq(f"{lang}: обе карточки со скриншотом открываются в полном размере", len(media_links), 2)
        for ml in media_links:
            check("ссылка скриншота ведёт на локальный полный PNG", ml.attrs.get("href", "").endswith(".png"), ml.attrs.get("href", ""))
            check("у ссылки скриншота есть aria-label и текст img", bool(ml.attrs.get("aria-label")) and ml.has_descendant("img"))


def test_root_resolver_has_social_preview_meta() -> None:
    data = gen.load_data(gen.ROOT / "resume/resume.yaml")
    raw_html = gen.generate_root_resolver_html(data)
    root = parse_html(raw_html)
    metas: dict[str, str] = {}
    for m in root.find_all("meta"):
        key = m.attrs.get("property") or m.attrs.get("name")
        if key:
            metas[key] = m.attrs.get("content", "")
    eq("корень / отдаёт краулеру Telegram og:image дефолтной локали", metas.get("og:image"), "https://jorqen.link/assets/og-cover-en.jpg")
    check("корень / отдаёт og:title с позиционированием", "Backend Tech Lead (Go/Rust)" in metas.get("og:title", ""), metas.get("og:title", ""))
    check("корень / отдаёт непустой meta description", bool(metas.get("description")), str(metas.get("description")))
    eq("корень / twitter:card крупная карточка", metas.get("twitter:card"), "summary_large_image")
    check("корень / og:image указывает на существующий файл", (gen.ROOT / "assets/og-cover-en.jpg").is_file())


def main() -> int:
    funcs = [
        (name, fn)
        for name, fn in sorted(globals().items())
        if name.startswith("test_") and callable(fn)
    ]
    for name, fn in funcs:
        try:
            fn()
        except Exception as exc:
            FAILS.append(f"{name} raised {type(exc).__name__}: {exc}")
    if FAILS:
        for line in FAILS[:50]:
            print(f"FAIL: {line}", file=sys.stderr)
        print(f"{len(FAILS)} проверок упало", file=sys.stderr)
        return 1
    print(f"HTML-сайт: все проверки прошли ({len(funcs)} тестовых функций, EN/RU, строгие проверки)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
