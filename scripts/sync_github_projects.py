#!/usr/bin/env python3
"""Синхронизация описаний GitHub-проектов в снимок для сборки резюме.

Единый источник истины описаний проектов — файл `.github/resume-card.json`
в самом репозитории на GitHub (и совпадающее с ним описание репозитория).
В `resume/resume.yaml` для такого проекта задаётся только `repo: owner/name`
и параметры представления (`period`, `media`, `skipDownloads` и т.п.) — тексты
не дублируются.

Сборка (`make build`) читает закоммиченный снимок `resume/github_projects.json`
и не ходит в сеть: сайт, PDF, DOCX, тесты и CI Pages собираются офлайн и
детерминированно. Чтобы подтянуть изменения из GitHub, выполни `make sync-github`
и закоммить обновлённый снимок вместе с изменениями `resume.yaml`.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

try:
    from scripts.download_constants import FORBIDDEN_DOWNLOAD_CHARS
except ModuleNotFoundError:  # запуск `python scripts/sync_github_projects.py` напрямую
    from download_constants import FORBIDDEN_DOWNLOAD_CHARS

import yaml

ROOT = Path(__file__).resolve().parents[1]
DATA_PATH = ROOT / "resume/resume.yaml"
SNAPSHOT_PATH = ROOT / "resume/github_projects.json"
CARD_FILENAME = ".github/resume-card.json"


def gh_run(args: list[str]) -> str:
    try:
        proc = subprocess.run(["gh", *args], capture_output=True, encoding="utf-8", timeout=30)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"gh {' '.join(args)} timed out after 30s") from exc
    if proc.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout


def gh_json(args: list[str]) -> Any:
    return parse_json(gh_run(args), context=f"gh {' '.join(args)}")


def gh_text(args: list[str]) -> str:
    return gh_run(args)


def parse_json(raw: str, context: str) -> Any:
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{context}: ответ не является валидным JSON: {exc}") from exc


def validate_card(card: Any, repo: str) -> None:
    """Контракт карточки: без этого валидного файла подмешивать текст нельзя."""
    if not isinstance(card, dict):
        raise ValueError(f"{repo}: карточка должна быть JSON-объектом")
    for field in ("name", "summary", "downloadLine", "highlights", "stack"):
        if field not in card:
            raise ValueError(f"{repo}: в карточке нет поля {field}")
    if not isinstance(card["name"], str) or not card["name"].strip() or ":" in card["name"]:
        raise ValueError(f"{repo}: name не должен содержать ':' (генератор ставит двоеточие сам)")
    if card["name"] != card["name"].strip() or "\n" in card["name"] or "\r" in card["name"]:
        raise ValueError(f"{repo}: name должен быть одной строкой без краевых пробелов")
    name_found = [f"U+{ord(ch):04X}" for ch in card["name"] if ch in FORBIDDEN_DOWNLOAD_CHARS]
    if name_found:
        raise ValueError(f"{repo}: name содержит запрещённые в файлах символы: {', '.join(name_found)}")
    for field in ("summary", "downloadLine"):
        pair = card[field]
        if not isinstance(pair, dict) or not all(isinstance(pair.get(k), str) and pair[k].strip() for k in ("en", "ru")):
            raise ValueError(f"{repo}: {field} должен содержать непустые en и ru")
    for lang, item in card["downloadLine"].items():
        found = [f"U+{ord(ch):04X}" for ch in item if ch in FORBIDDEN_DOWNLOAD_CHARS]
        if found:
            raise ValueError(f"{repo}: downloadLine ({lang}) содержит запрещённые в файлах символы: {', '.join(found)}")
        if "\n" in item or "\r" in item or item != item.strip():
            raise ValueError(f"{repo}: downloadLine ({lang}) должен быть одной строкой без краевых пробелов")
        if ": " in item:
            raise ValueError(f"{repo}: downloadLine ({lang}) содержит ': ' — генератор уже ставит 'Name: ' сам")
    if not isinstance(card["highlights"], list) or not card["highlights"]:
        raise ValueError(f"{repo}: highlights должен быть непустым списком")
    for item in card["highlights"]:
        if not isinstance(item, dict) or not all(isinstance(item.get(k), str) and item[k].strip() for k in ("en", "ru")):
            raise ValueError(f"{repo}: каждый highlight должен иметь en и ru")
    stack = card["stack"]
    if not isinstance(stack, list) or not stack or not all(isinstance(s, str) and s.strip() for s in stack):
        raise ValueError(f"{repo}: stack должен быть непустым списком строк")
    if len(set(stack)) != len(stack):
        raise ValueError(f"{repo}: в stack есть повторяющиеся теги")
    for tag in stack:
        if "&" in tag or "(" in tag or "/" in tag.replace("CI/CD", ""):
            raise ValueError(f"{repo}: тег stack не является одним навыком: {tag!r}")
        if any(ch in FORBIDDEN_DOWNLOAD_CHARS for ch in tag):
            raise ValueError(f"{repo}: тег stack содержит запрещённый символ: {tag!r}")


def repo_slugs_from_source() -> list[str]:
    source = yaml.safe_load(DATA_PATH.read_text(encoding="utf-8"))
    slugs = [
        item["repo"]
        for item in source["projects"]["items"]
        if "repo" in item
    ]
    if len(slugs) != len(set(slugs)):
        raise ValueError("В projects.items повторяется один и тот же repo")
    return slugs


def sync() -> None:
    repos: dict[str, Any] = {}
    for slug in repo_slugs_from_source():
        meta = gh_json(["api", f"repos/{slug}"])
        raw = gh_text([
            "api",
            "-H", "Accept: application/vnd.github.raw+json",
            f"repos/{slug}/contents/{CARD_FILENAME}",
        ])
        card = parse_json(raw, context=f"{slug} {CARD_FILENAME}")
        validate_card(card, slug)
        repos[slug] = {
            "htmlUrl": meta["html_url"],
            "private": bool(meta["private"]),
            "card": card,
        }
    payload = {"version": 1, "repos": dict(sorted(repos.items()))}
    serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    tmp_path = SNAPSHOT_PATH.with_name(SNAPSHOT_PATH.name + ".tmp")
    try:
        tmp_path.write_text(serialized, encoding="utf-8")
        os.replace(tmp_path, SNAPSHOT_PATH)
    finally:
        tmp_path.unlink(missing_ok=True)
    display_path = str(SNAPSHOT_PATH.relative_to(ROOT)) if SNAPSHOT_PATH.is_relative_to(ROOT) else str(SNAPSHOT_PATH)
    print(f"Synced {len(repos)} GitHub project cards -> {display_path}")


if __name__ == "__main__":
    try:
        sync()
    except Exception as exc:
        print(f"GitHub project sync failed: {exc}", file=sys.stderr)
        raise
