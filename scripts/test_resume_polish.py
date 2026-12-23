"""Регрессионные проверки вычитки KADR-82: чистота пилюль навыков на сайте, ключевые ATS-теги в файлах и паритет EN/RU.

Запускается автоматически через `scripts.run_tests` обходом `scripts/test_*.py`.
"""

from __future__ import annotations

import re
import sys

from . import generate_resume_outputs as gen
from .test_resume_ats import FAILS, LANGS, check, eq
from .test_site_html import _css_rule_bodies, _parse_css_rules, page_html


def _numbers(text: str) -> list[str]:
    normalized = text.replace(",", ".")
    return sorted(re.findall(r"\d+(?:\.\d+)?", normalized))


def _download_tag_strings(group: dict, lang: str) -> list[str]:
    values = group.get("downloadItems") or group["items"]
    return [gen.localized_tree(v, lang, ["en", "ru"]) for v in values]


def test_site_skill_pills_clean_and_ats_download_tags_preserved() -> None:
    data = gen.load_data(gen.ROOT / "resume/resume.yaml")

    for lang in LANGS:
        _html, root, _source = page_html(lang)
        groups_dom = [
            [item.text() for item in card.find_all("span", "skill-item")]
            for card in root.find_all("article", "skill-card")
            if card.find_all("span", "skill-item")
        ]
        spoken_dom = groups_dom[-1]
        expected_spoken_dom = ["Russian (Native)", "English (B2)"] if lang == "en" else ["Русский (родной)", "Английский (B2)"]
        eq(f"{lang} сайт: пилюли разговорных языков с заглавной буквы", spoken_dom, expected_spoken_dom)
        if lang == "ru":
            core_dom = groups_dom[-2]
            check("RU сайт: в английском блоке Core Areas нет одинокой русской пилюли", "конкурентность в Go" not in core_dom)
            check("RU сайт: тег Go concurrency показан как в источнике Core Areas", "Go concurrency" in core_dom)

        sections = gen.section(data, "skills", lang)["groups"]
        download_by_en_title: dict[str, list[str]] = {}
        source_groups = data["skills"]["groups"]
        for raw_group, localized_group in zip(source_groups, sections):
            title_en = raw_group["title"]["en"] if isinstance(raw_group["title"], dict) else raw_group["title"]
            download_by_en_title[title_en] = _download_tag_strings(localized_group, lang)

        lang_expectations = {
            "Programming Languages": {"Go", "Rust", "Python", "SQL", "Java", "Kotlin", "C++", "C#"},
            "APIs and Messaging": {"gRPC", "MQTT", "WebRTC"},
            "Platform and Delivery": {"CI/CD", "Jenkins", "GitLab CI", "controller-runtime", "GCP"},
            "Security and Identity": {"mTLS", "TLS", "JWT", "JWKS", "Keycloak"},
            "AI and LLM Engineering": {"Claude", "ChatGPT", "DeepSeek", "Kimi", "Claude Code", "Kimi Code", "MCP", "Function calling"},
        }
        for title_en, expected_tags in lang_expectations.items():
            actual = set(download_by_en_title[title_en])
            missing = sorted(expected_tags - actual)
            eq(f"{lang} downloadItems «{title_en}» без потери ключевых ATS-тегов", missing, [])

    source_skills = data["skills"]["groups"]
    spoken_raw = source_skills[-1]
    eq("Разговорные языки: явный downloadItems задан отдельно от сайтовых пилюль", "downloadItems" in spoken_raw, True)
    core_raw = source_skills[-2]
    check("Core Areas: все сайтовые items — единый список строк без смешанных {en, ru} словарей", all(isinstance(v, str) for v in core_raw["items"]), str(core_raw["items"]))
    spoken_dl_en = _download_tag_strings(spoken_raw, "en")
    spoken_dl_ru = _download_tag_strings(spoken_raw, "ru")
    eq("downloadItems разговорных языков EN точные", spoken_dl_en, ["Russian (Native)", "English (B2)"])
    eq("downloadItems разговорных языков RU строчные точные", spoken_dl_ru, ["русский (родной)", "английский (B2)"])


def test_en_ru_number_and_summary_parity() -> None:
    data = gen.load_data(gen.ROOT / "resume/resume.yaml")
    person_en = gen.person(data, "en")
    person_ru = gen.person(data, "ru")
    eq("person.summary: числа EN и RU совпадают", _numbers(person_en["summary"]), _numbers(person_ru["summary"]))
    eq("person.downloadSummary: числа EN и RU совпадают", _numbers(person_en["downloadSummary"]), _numbers(person_ru["downloadSummary"]))
    check("RU person.summary не потерял слово backend и ежедневную разработку", "коммерческой backend-разработки" in person_ru["summary"] and "ежедневно" in person_ru["summary"], person_ru["summary"])
    check("EN person.summary содержит commercial backend development и code daily", "commercial backend development" in person_en["summary"] and "code daily" in person_en["summary"])

    exp_en = gen.section(data, "experience", "en")["items"]
    exp_ru = gen.section(data, "experience", "ru")["items"]
    eq("Опыт: одинаковое число записей EN и RU", len(exp_en), len(exp_ru))
    for a, b in zip(exp_en, exp_ru):
        label = a["company"]
        for field in ("summary", "downloadSummary"):
            eq(f"{label}.{field}: числа EN=RU", _numbers(a[field]), _numbers(b[field]))
        for key in ("highlights", "downloadHighlights"):
            la, lb = a.get(key) or [], b.get(key) or []
            eq(f"{label}.{key}: длина списка EN=RU", len(la), len(lb))
            for i, (x, y) in enumerate(zip(la, lb)):
                eq(f"{label}.{key}[{i}]: числа EN=RU", _numbers(x), _numbers(y))

    proj_en = gen.download_projects(data, "en")
    proj_ru = gen.download_projects(data, "ru")
    eq("Проекты в файлах: одинаковое число EN и RU", len(proj_en), len(proj_ru))
    for a, b in zip(proj_en, proj_ru):
        eq(f"Проект {a['name']}: downloadLine числа EN=RU", _numbers(a.get("downloadLine") or a["summary"]), _numbers(b.get("downloadLine") or b["summary"]))


def test_print_avoids_only_atomic_cards_not_whole_sections() -> None:
    css = (gen.ROOT / "assets/styles.css").read_text(encoding="utf-8")
    rules = _parse_css_rules(css)
    panel_print = _css_rule_bodies(rules, ".panel", "@media print")
    check("В печати большие .panel не получают break-inside: avoid (нет пустых полстраницы)", "break-inside: avoid" not in panel_print, panel_print)
    for selector in (".hero", ".timeline-item", ".skill-card", ".strength-card", ".education-item", ".project-card"):
        body = _css_rule_bodies(rules, selector, "@media print")
        check(f"В печати {selector} не разрывается (break-inside: avoid)", "break-inside: avoid" in body, body)
        check(f"В печати {selector} без тени", "box-shadow: none" in body, body)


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
    print(f"Вычитка и чистота навыков/печати: все проверки прошли ({len(funcs)} функций)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
