"""Гейт контракта GitHub-карточек, снимка и схемы выгрузочных полей.

Проверяет то, что раньше проходило мимо `make sync-github` и `make build` и ловилось
только поздно на этапе PDF-тестов: запрещённые в выгрузках 12 кодпоинтов, двойные
двоеточия, не-HTTP(S) ссылки (`javascript:` проходил мимо без format_checker),
«призрачные» проекты `downloadOnly + skipDownloads`, а также сохранность старого
снимка при сбое синхронизации.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
import sys
import tempfile

from . import generate_resume_outputs as gen
from . import sync_github_projects as sync
from .test_resume_ats import FAILS, check, eq


def valid_card() -> dict:
    return {
        "name": "Example Project",
        "summary": {"en": "Site summary — with dash allowed on site.", "ru": "Сайт — тире на сайте разрешено."},
        "downloadLine": {
            "en": "Go backend service with PostgreSQL and gRPC",
            "ru": "backend-сервис на Go с PostgreSQL и gRPC",
        },
        "highlights": [{"en": "Built service from scratch.", "ru": "Построил сервис с нуля."}],
        "stack": ["Go", "PostgreSQL", "gRPC", "CI/CD"],
    }


def expect_value_error(label: str, fn) -> None:
    try:
        fn()
    except ValueError:
        check(f"{label}: поймана ValueError", True)
        return
    except Exception as exc:  # KeyError/TypeError — невнятная ошибка вместо контракта ValueError
        check(f"{label}: ожидалась ValueError, а не {type(exc).__name__}: {exc}", False)
        return
    check(f"{label}: мутация НЕ отвергнута (валидация слишком слабая)", False)


def test_sync_module_does_not_import_heavy_pdf_dependencies() -> None:
    import subprocess as _subprocess
    import sys as _sys

    probe = (
        "import sys; import scripts.sync_github_projects; "
        "heavy = [m for m in ('weasyprint', 'docx', 'babel.dates', 'jinja2') if m in sys.modules]; "
        "assert not heavy, f'heavy imports leaked into sync: {heavy}'; "
        "print('sync light ok')"
    )
    proc = _subprocess.run([_sys.executable, "-c", probe], cwd=gen.ROOT, capture_output=True, text=True)
    eq("sync_github_projects не тянет weasyprint/docx/babel/jinja2", proc.returncode, 0)
    check("проверка лёгкости синка реально отработала", "sync light ok" in proc.stdout, proc.stderr)
    eq("генератор и синк используют одну константу символов", gen.FORBIDDEN_DOWNLOAD_CHARS, sync.FORBIDDEN_DOWNLOAD_CHARS)


def test_validate_card_rejects_exotic_chars_and_colon() -> None:
    sync.validate_card(valid_card(), "example/ok")

    for ch in gen.FORBIDDEN_DOWNLOAD_CHARS:
        for field, apply in (
            ("downloadLine", lambda c, ch=ch: c["downloadLine"].__setitem__("ru", c["downloadLine"]["ru"] + ch)),
            ("name", lambda c, ch=ch: c.__setitem__("name", c["name"] + ch)),
            ("stack", lambda c, ch=ch: c["stack"].append("Go" + ch)),
        ):
            mutated = valid_card()
            apply(mutated, ch)
            code = f"U+{ord(ch):04X}"
            expect_value_error(f"карточка: {field} с {code} отклоняется", lambda m=mutated: sync.validate_card(m, "test/repo"))

    eq("константа запрещённых символов содержит ровно 12 кодпоинтов", len(set(gen.FORBIDDEN_DOWNLOAD_CHARS)), 12)

    bad_line = valid_card()
    bad_line["downloadLine"]["en"] = "embedded OPA: Rego rules"
    expect_value_error("карточка: ': ' внутри downloadLine отклоняется", lambda: sync.validate_card(bad_line, "test/repo"))

    newline_line = valid_card()
    newline_line["downloadLine"]["ru"] = "строка 1\nстрока 2"
    expect_value_error("карточка: перенос строки в downloadLine отклоняется", lambda: sync.validate_card(newline_line, "test/repo"))

    dash_name = valid_card()
    dash_name["name"] = "My—Project"
    expect_value_error("карточка: тире в name отклоняется", lambda: sync.validate_card(dash_name, "test/repo"))


def test_parse_json_names_context_on_bad_json() -> None:
    try:
        sync.parse_json("{broken", "jorqen/example .github/resume-card.json")
    except ValueError as exc:
        check("parse_json называет репозиторий в сообщении об ошибке", "jorqen/example" in str(exc), str(exc))
    else:
        check("parse_json должен падать на битом JSON", False)


def test_sync_atomic_write_keeps_old_snapshot_on_failure() -> None:
    original_path = sync.SNAPSHOT_PATH
    original_slugs = sync.repo_slugs_from_source
    original_gh_json = sync.gh_json
    original_gh_text = sync.gh_text
    try:
        with tempfile.TemporaryDirectory(prefix="jorqen-sync-") as tmp:
            target = Path(tmp) / "github_projects.json"
            sentinel = '{\n  "version": 1,\n  "repos": {"old": {"kept": true}}\n}\n'
            target.write_text(sentinel, encoding="utf-8")
            sync.SNAPSHOT_PATH = target
            sync.repo_slugs_from_source = lambda: ["jorqen/demo"]

            sync.gh_json = lambda args: {"html_url": "https://github.com/jorqen/demo", "private": False}
            sync.gh_text = lambda args: "{not valid json"

            failed = False
            try:
                sync.sync()
            except ValueError as exc:
                failed = True
                check("ошибка sync содержит имя репозитория", "jorqen/demo" in str(exc), str(exc))
            check("sync на битом ответе gh падает, а не пишет мусор", failed)
            eq("при падении sync старый снимок остался байт-в-байт тем же", target.read_text(encoding="utf-8"), sentinel)
            eq("временный .tmp файл после сбоя не остался", list(Path(tmp).iterdir()), [target])

            # Успешный прогон заменяет файл атомарно и тоже не оставляет .tmp.
            sync.gh_text = lambda args: json.dumps(valid_card())
            sync.sync()
            saved = json.loads(target.read_text(encoding="utf-8"))
            eq("после успешного sync в снимке новый repo", list(saved["repos"]), ["jorqen/demo"])
            eq("после успешного sync .tmp не остался", list(Path(tmp).iterdir()), [target])
    finally:
        sync.SNAPSHOT_PATH = original_path
        sync.repo_slugs_from_source = original_slugs
        sync.gh_json = original_gh_json
        sync.gh_text = original_gh_text


def _resolved_source() -> dict:
    data = gen.load_yaml_mapping(gen.ROOT / "resume/resume.yaml")
    gen.resolve_github_projects(data)
    return data


def test_schema_and_download_text_rules_reject_mutations() -> None:
    data_path = gen.ROOT / "resume/resume.yaml"

    # Round-trip: результат load_data (с подставленным contacts.website.value) валиден схемой.
    loaded = gen.load_data(data_path)
    gen.validate_source(data_path, loaded)
    check("validate_source(load_data(...)) проходит повторную валидацию без ошибки", True)

    def with_mutation(label: str, mutate) -> dict:
        data = copy.deepcopy(_resolved_source())
        mutate(data)
        expect_value_error(label, lambda d=data: gen.validate_source(data_path, d))
        return data

    def set_url(section_key: str, idx: int, url: str):
        return lambda d: d[section_key]["items"][idx].__setitem__("url", url)

    with_mutation("опыт url javascript: отклоняется", set_url("experience", 0, "javascript:alert(1)"))
    with_mutation("образование url data: отклоняется", set_url("education", 0, "data:text/html,<b>x</b>"))
    with_mutation("проект url без схемы отклоняется", lambda d: d["projects"]["items"][2].__setitem__("url", "not a uri at all ::"))
    with_mutation("url https:// без хоста отклоняется", set_url("experience", 0, "https://"))
    with_mutation("url с пробелом внутри хоста отклоняется", set_url("experience", 0, "https://exa mple.com"))

    with_mutation("тире в education.degree отклоняется", lambda d: d["education"]["items"][0].__setitem__("degree", "B.S. — CS"))
    def set_download_experience_location(d: dict) -> None:
        for exp in d["experience"]["items"]:
            if not exp.get("skipDownloads"):
                exp["location"] = {"en": "Remote", "ru": "Удалённо — РФ"}
                return

    with_mutation("тире в experience.location выгружаемого места отклоняется", set_download_experience_location)
    # Позитивный контроль разграничения: сайтовое место skipDownloads может иметь тире в location (оно не идёт в файлы).
    site_only = _resolved_source()
    site_only["experience"]["items"][0]["location"] = {"en": "Remote", "ru": "Москва — офис"}
    gen.validate_source(data_path, site_only)

    # Позитивный контроль: валидные https и http URL проходят (иначе проверки выше вакуумны).
    ok_url = _resolved_source()
    ok_url["experience"]["items"][0]["url"] = "https://example.com/path"
    ok_url["education"]["items"][0]["url"] = "http://example.com/edu"
    gen.validate_source(data_path, ok_url)

    def ghost_project(d: dict) -> None:
        item = d["projects"]["items"][-1]
        item["downloadOnly"] = True
        item["skipDownloads"] = True

    with_mutation("downloadOnly + skipDownloads (невидимый нигде проект) отклоняется", ghost_project)

    def download_only_without_line(d: dict) -> None:
        for item in d["projects"]["items"]:
            if "downloadLine" in item:
                item["downloadOnly"] = True
                item.pop("downloadLine", None)
                return

    with_mutation("downloadOnly без downloadLine отклоняется", download_only_without_line)

    def en_dash_in_line(d: dict) -> None:
        for item in d["projects"]["items"]:
            if item.get("name") == "zerobyte_it" or item.get("downloadLine"):
                item["downloadLine"]["ru"] = "бот — для новостей"
                return

    with_mutation("длинное тире в downloadLine отклоняется до генерации PDF", en_dash_in_line)

    def nbsp_in_skill(d: dict) -> None:
        d["skills"]["groups"][0]["downloadItems"][0] = {"en": "Go", "ru": "Go" + "\u00a0" + "Lang"}

    with_mutation("NBSP в downloadItems навыка отклоняется", nbsp_in_skill)

    with_mutation("неполная локализация headline отклоняется", lambda d: d["person"].__setitem__("headline", {"en": "Only English"}))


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
    print(f"Карточки GitHub и правила схемы/выгрузок: все проверки прошли ({len(funcs)} функций)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
