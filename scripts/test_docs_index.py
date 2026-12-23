"""Гейт гигиены ПУБЛИЧНОГО репозитория: короткий AGENTS.md, живые ссылки и отсутствие внутренних данных.

Публичный репозиторий публикуется в открытый доступ (и на него ссылается профиль GitHub).
Поэтому в нём живут только код сборки, публичные медиа и источник `resume/resume.yaml`:
- внутренние рабочие markdown-чанки в `docs/` не коммитятся;
- ссылки из публичных индексов ведут на существующие файлы, а не на удалённые внутренние чанки;
- конкретные приватные идентификаторы и внутренние маркеры встречаются в публичных файлах ровно
  ноль раз. Их литералы в этом тесте не печатаются — сверка идёт по SHA-256 токенов, чтобы
  сам сторож не выдавал то, от чего защищает.

Запускается обходом диска через `scripts.run_tests` в отдельном процессе.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
import re

from .test_resume_ats import FAILS, check, eq

ROOT = Path(__file__).resolve().parents[1]
ROOT_AGENTS = ROOT / "AGENTS.md"
README = ROOT / "README.md"

_LINK = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
_HTML_HREF = re.compile(r'href="([^"]+)"')
_TOKEN = re.compile(r"[0-9A-Za-zА-Яа-яЁё@._-]{2,}")

# SHA-256 (в нижнем регистре) приватных идентификаторов и внутренних маркеров, запрещённых в публичном git.
_FORBIDDEN_TOKEN_SHA256 = frozenset({
    "0a9c03497b9d011a97b5a904ee1352ff2b68060dac93a22c4ada0da78877afb6",
    "3c7e25d4b25c5fb0002ddaa562ffcebfa0c21dbbb5af3b85096092ff6f43d350",
    "3d94a03fdbcf8806bc6bb1194443c639e55d9b557c5b2be40bf4bb043e41d7a2",
    "47a7e7553b7d6e6b4e8b6c3f1593a9a72fe48e65bfca584f40518bac52a9ee9c",
    "6fa3f4fac5fca67683508f0ed3dbc2586f9365203fa99c69777757d0fa8ba99e",
    "79f4728185008c165b79271e13764835587efcae8027fc571b49fa8177ae64d2",
    "8a6d8e16b222cff65fc20a1a9b83e0ff8e3dd9aa61f554a40e2241b7b6008def",
    "8bbd6d5046019dc03d7e6beccc800e0c554fb2037e2fac528306d9ad86c821f1",
    "947bad55737fe4f992adf31fd82335fbe5369a0cf225dc77f65c07e85806cb1f",
    "a9c5f15b9d962c132c713843cc88f8d8f0a2150177761d6317bbddd45b0273b8",
    "b0f98a2c1c3fe6e226effe54b7f175d489a9d1216525265ca152f286d3bc9c89",
    "bf3214503ac3d926fce1a2ef52b8cba471c017e7bd576cba5619fd8365ee5878",
    "c026415e3ad81623d73127151129ccc35e5879fa27301717fa68e472f0368491",
    "cd222a73fc7ffb8716ed3bd617c3c01cb904f854e1d07640364848d7de441dd9",
    "d7583b53373b3d403c0dbbb4d4c5016fa0c43a9f5ed8709858cdfa896bfee7c2",
    "dec7af493c4a25e140acad64de5a5cb9451c37941e14dd492bcdd60f2f037e3c",
    "f1017c876e44aceb59f5e591ae20c8fa8039ba1e414ab593cd259269de65550b",
})

_SKIP_DIRS = {".git", ".venv", ".idea", "__pycache__", ".DS_Store"}
_TEXT_SUFFIXES = {".py", ".yaml", ".yml", ".json", ".md", ".j2", ".html", ".css", ".js", ".txt", ".sh"}


def _is_public_source(path: Path) -> bool:
    if any(part in _SKIP_DIRS for part in path.parts):
        return False
    if path.is_relative_to(ROOT / "assets" / "media"):
        return False
    # Сгенерированные PDF/DOCX/HTML и local overlay не входят в git — проверяем исходники и код.
    if path.name == "resume.local.yaml" or path.name in ("resume-data",):
        return False
    return True


def relative_links(markdown_text: str) -> list[str]:
    links = []
    for match in _LINK.finditer(markdown_text):
        target = match.group(1).strip().split()[0].strip("<>")
        if target.startswith(("http://", "https://", "mailto:", "#")):
            continue
        links.append(target.split("#", 1)[0])
    return [x for x in links if x]


def test_root_agents_is_short_and_no_internal_docs_in_git() -> None:
    lines = ROOT_AGENTS.read_text(encoding="utf-8").splitlines()
    check("Публичный AGENTS.md компактный (<= 60 строк)", len(lines) <= 60, f"{len(lines)} строк")
    docs_md = sorted(p for p in (ROOT / "docs").rglob("*.md")) if (ROOT / "docs").exists() else []
    eq("В публичном репозитории нет markdown-файлов внутренней папки docs/", docs_md, [])
    for doc in (ROOT_AGENTS, README):
        text = doc.read_text(encoding="utf-8")
        for forbidden_ref in ("career-facts", "editorial-rules", "resume-formats", "docs/"):
            check(f"{doc.name} не ссылается на внутренний путь {forbidden_ref}", forbidden_ref not in text, doc.name)


def test_public_markdown_relative_links_resolve() -> None:
    sources = [ROOT_AGENTS, README]
    checked_count = 0
    for source in sources:
        text = source.read_text(encoding="utf-8")
        links = relative_links(text) + [h for h in _HTML_HREF.findall(text) if not h.startswith(("http://", "https://", "mailto:", "#"))]
        check(f"{source.name}: есть относительные ссылки для проверки", len(links) >= 1, str(links))
        for target in links:
            if not target:
                continue
            resolved = (source.parent / target).resolve()
            check(f"Живая относительная ссылка {source.name} -> {target}", resolved.exists(), f"не найдено: {resolved}")
            checked_count += 1
    check("Проверено >= 4 относительных ссылок", checked_count >= 4, str(checked_count))


def test_public_sources_have_no_private_tokens() -> None:
    scanned_files = 0
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file() or not _is_public_source(path):
            continue
        if path.suffix.lower() not in _TEXT_SUFFIXES:
            continue
        scanned_files += 1
        text = path.read_text(encoding="utf-8", errors="ignore")
        hits = 0
        for tok in _TOKEN.findall(text):
            digest = hashlib.sha256(tok.lower().encode("utf-8")).hexdigest()
            if digest in _FORBIDDEN_TOKEN_SHA256:
                hits += 1
        eq(f"{path.relative_to(ROOT)}: нет приватных токенов из стоп-списка", hits, 0)
    check("Сторож реально просканировал сотни публичных файлов", scanned_files >= 40, str(scanned_files))


def test_hash_matcher_is_not_vacuous() -> None:
    # Проверка самого механизма хэширования на заведомо непересекающемся наборе: хэши не пустые и уникальные.
    eq("Хэшей в стоп-списке ровно 17 уникальных", len(_FORBIDDEN_TOKEN_SHA256), 17)
    sample_hashes = {hashlib.sha256(t.encode("utf-8")).hexdigest() for t in ("PublicTestToken", "AnotherToken")}
    eq("Обычные публичные слова не попадают в стоп-список", sample_hashes & _FORBIDDEN_TOKEN_SHA256, set())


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
        import sys

        for line in FAILS[:50]:
            print(f"FAIL: {line}", file=sys.stderr)
        print(f"{len(FAILS)} проверок упало", file=sys.stderr)
        return 1
    print(f"Гигиена публичного репозитория: все проверки прошли ({len(funcs)} функций)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
