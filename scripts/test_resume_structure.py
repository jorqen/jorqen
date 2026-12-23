"""Гейт структуры источника: единый источник проектов и один навык на тег.

Проверяет правила, нарушение которых не ловит `jsonschema`:
1. Описания GitHub-проектов не дублируются в `resume/resume.yaml`, а совпадают
   с синхронизированными карточками `.github/resume-card.json` из снимка.
2. Приватный репозиторий не получает внешней ссылки (рекрутер ушёл бы в 404).
3. Каждый тег навыков и стека — ровно один навык: без `&`, скобочных перечислений
   и склейки нескольких технологий через `/`.
4. Поле `employmentType` не попадает в источник, а неописанные плашки не попадают в файлы.

Запускается автоматически через `scripts.run_tests` обходом `scripts/test_*.py`.
"""

from __future__ import annotations

from typing import Any

import yaml

from . import generate_resume_outputs as gen
from .test_resume_ats import FORMATS, LANGS, check, eq, texts

SPOKEN_MARKERS = ("spoken", "разговорн")


def is_spoken_group(title: Any) -> bool:
    text = title if isinstance(title, str) else " ".join(str(v) for v in title.values())
    return any(marker in text.lower() for marker in SPOKEN_MARKERS)


def assert_single_skill_tags(tags: list[str], where: str) -> None:
    check(f"{where}: теги не пустые", bool(tags), str(tags))
    eq(f"{where}: нет повторов тегов", sorted(tags), sorted(set(tags)))
    for tag in tags:
        is_bad = (
            "&" in tag
            or "(" in tag
            or "/" in tag.replace("CI/CD", "")
            or "\u2014" in tag
            or "\u00a0" in tag
        )
        check(f"{where}: один тег = один навык", not is_bad, repr(tag))


def run() -> None:
    raw = yaml.safe_load((gen.ROOT / "resume/resume.yaml").read_text(encoding="utf-8"))
    merged = gen.load_data(gen.ROOT / "resume/resume.yaml")
    snapshot = yaml.safe_load((gen.ROOT / "resume/github_projects.json").read_text(encoding="utf-8"))
    repos = snapshot["repos"]
    forbidden_on_repo = {"name", "summary", "downloadLine", "highlights", "stack", "url"}

    raw_projects = raw["projects"]["items"]
    repo_items = [item for item in raw_projects if "repo" in item]
    check("есть проекты, берущие описание из GitHub", len(repo_items) >= 4, str(len(repo_items)))

    merged_by_repo_order = merged["projects"]["items"]
    for raw_item in repo_items:
        slug = raw_item["repo"]
        overlap = sorted(forbidden_on_repo & set(raw_item))
        eq(f"{slug}: тексты не дублируются в YAML", overlap, [])
        check(f"{slug}: карточка есть в снимке", slug in repos, slug)
        card = repos[slug]["card"]
        check(
            f"{slug}: слияние даёт тексты карточки",
            any(
                m.get("name") == card["name"]
                and m.get("downloadLine") == card["downloadLine"]
                and m.get("highlights") == card["highlights"]
                and m.get("stack") == card["stack"]
                for m in merged_by_repo_order
            ),
        )

    for merged_item in merged_by_repo_order:
        if merged_item.get("repo") in repos and repos[merged_item["repo"]]["private"]:
            check(
                f"приватный {merged_item['repo']}: без внешней ссылки в 404",
                not merged_item.get("url"),
                str(merged_item.get("url")),
            )

    # В файлах ровно 5 последовательных официальных работ, первая — ATOM (сторож от потери записи).
    main_exp = [item for item in merged["experience"]["items"] if not item.get("skipDownloads")]
    eq("в опыте источника 7 записей (5 основных + 2 во второй вкладке)", len(merged["experience"]["items"]), 7)
    eq("в файлы выгружается ровно 5 основных работ", len(main_exp), 5)
    eq("первая основная работа в опыте — ATOM", main_exp[0]["company"], {"en": "ATOM", "ru": "АТОМ"})

    # Теги навыков: только строковые навыки, разговорные языки идут отдельной группой.
    skills_raw = raw["skills"]["groups"]
    for group in skills_raw:
        title = group["title"]["en"]
        if is_spoken_group(group["title"]):
            continue
        for key in ("items", "downloadItems"):
            values = group.get(key)
            if values:
                for lang in LANGS:
                    tags = [v[lang] if isinstance(v, dict) else v for v in values]
                    assert_single_skill_tags(tags, f"skills {title}.{key}.{lang}")

    # Стек в опыте и проектах тоже без перечислений через & и скобок.
    for item in raw["experience"]["items"]:
        company = item["company"] if isinstance(item["company"], str) else item["company"]["en"]
        for lang in LANGS:
            tags = [v[lang] if isinstance(v, dict) else v for v in item["stack"]]
            assert_single_skill_tags(tags, f"stack {company}.{lang}")
        check(f"{company}: без employmentType", "employmentType" not in item)

    for lang in LANGS:
        for m_item in gen.section(merged, "experience", lang)["items"]:
            assert_single_skill_tags(m_item["stack"], f"{lang} exp stack")
        for m_proj in gen.section(merged, "projects", lang)["items"]:
            assert_single_skill_tags(m_proj["stack"], f"{lang} proj stack")
        for group in gen.section(merged, "skills", lang)["groups"]:
            if is_spoken_group(group["title"]):
                continue
            for key in ("items", "downloadItems"):
                values = group.get(key)
                if values:
                    assert_single_skill_tags(values, f"{lang} {group['title']}.{key}")

        for fmt in FORMATS:
            whole = " ".join(texts()[lang][fmt].split())
            check(f"{lang}/{fmt}: нет ключа employmentType в тексте", "employmenttype" not in whole.lower())
            email = merged["contacts"]["email"]["value"]
            check(f"{lang}/{fmt}: новый адрес почты виден", email in whole, email)


def main() -> int:
    import sys

    from .test_resume_ats import FAILS

    run()
    if FAILS:
        for line in FAILS[:40]:
            print(f"FAIL: {line}", file=sys.stderr)
        print(f"{len(FAILS)} проверок упало", file=sys.stderr)
        return 1
    print("структурные проверки пройдены (GitHub single-source, один навык на тег, чистые файлы)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
