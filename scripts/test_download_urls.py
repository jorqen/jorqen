"""Гейт ссылок, типографики строк и паритета выгрузок PDF / DOCX / TXT.

Что стережём:
1. В печатном тексте адреса без `http://` и `https://` (только домен и путь),
   а кликабельные гиперссылки (`/URI` в PDF и external hyperlink `Target` в DOCX)
   ведут на ПОЛНЫЕ `https://...` для компаний, вузов, контактов и ссылочных проектов.
2. Проверки не самоссылочные: эталонные домены заданы литералами, а не вызовом
   `gen.display_url`. `display_url` дополнительно проверяется юнит-таблицей.
3. Строки переносов заголовков в PDF не начинаются и не заканчиваются разделителями
   `·` или `|` (ни «· Удалённо» в начале строки, ни висячего «|» в конце).
4. PDF, DOCX и TXT совпадают по словарному составу ТОЧНО (множества слов равны),
   все PDF — строго 2 страницы.

Запускается обходом диска через `scripts.run_tests` в отдельном процессе.
"""

from __future__ import annotations

import html as html_mod
import re
import shutil
import subprocess
import sys
from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile
import zlib

from . import generate_resume_outputs as gen
from .test_resume_ats import FAILS, FORMATS, LANGS, block_lines, built, check, eq, source, texts

_WORD = re.compile(r"[0-9A-Za-zА-Яа-яЁё+#]+")


def _unescape_pdf_literal(raw: bytes) -> bytes:
    # Стандартные экранирования PDF-строк: \( \) \\ и восьмеричные \ddd
    out = bytearray()
    i = 0
    while i < len(raw):
        if raw[i] == 0x5C and i + 1 < len(raw):
            nxt = raw[i + 1]
            if 48 <= nxt <= 55:
                oct_bytes = bytes([nxt])
                i += 2
                for _ in range(2):
                    if i < len(raw) and 48 <= raw[i] <= 55:
                        oct_bytes += bytes([raw[i]])
                        i += 1
                    else:
                        break
                out.append(int(oct_bytes, 8) & 0xFF)
                continue
            mapping = {ord("n"): 10, ord("r"): 13, ord("t"): 9, ord("b"): 8, ord("f"): 12}
            out.append(mapping.get(nxt, nxt))
            i += 2
            continue
        out.append(raw[i])
        i += 1
    return bytes(out)


def pdf_uri_targets(path: Path) -> set[str]:
    raw = path.read_bytes()
    chunks: list[bytes] = [raw]
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw, re.S):
        try:
            chunks.append(zlib.decompress(match.group(1)))
        except zlib.error:
            continue
    blob = b"\n".join(chunks)
    uris = [
        _unescape_pdf_literal(m.group(1))
        for m in re.finditer(rb"/URI\s*\(((?:\\.|[^\\()])*)\)", blob)
    ]
    for hex_uri in re.findall(rb"/URI\s*<([0-9A-Fa-f]+)>", blob):
        uris.append(bytes.fromhex(hex_uri.decode("ascii")))
    return {u.decode("utf-8", errors="replace") for u in uris}


def docx_hyperlink_targets(path: Path) -> set[str]:
    """Только внешние гиперссылки из rels (не styles.xml и не внутренние связи)."""
    with zipfile.ZipFile(path) as archive:
        root = ET.fromstring(archive.read("word/_rels/document.xml.rels"))
    targets: set[str] = set()
    for rel in root:
        if rel.attrib.get("Type", "").endswith("/hyperlink") and rel.attrib.get("TargetMode") == "External":
            target = rel.attrib.get("Target", "")
            targets.add(html_mod.unescape(target))
    return targets


def pdf_page_count(path: Path) -> int:
    tool = shutil.which("pdfinfo")
    if tool is None:
        raise SystemExit("не найден pdfinfo (poppler) — поставь poppler / poppler-utils")
    out = subprocess.run([tool, str(path)], capture_output=True, text=True, check=True).stdout
    match = re.search(r"^Pages:\s+(\d+)", out, re.M)
    check("pdfinfo вернул Pages", match is not None, out[:200])
    return int(match.group(1)) if match else 0


def test_display_url_unit_table() -> None:
    cases = {
        "https://cchgeu.ru/": "cchgeu.ru",
        "https://magnus-tech.ru": "magnus-tech.ru",
        "http://example.com/path/": "example.com/path",
        "https://jorqen.link": "jorqen.link",
    }
    for url, expected in cases.items():
        eq(f"display_url({url})", gen.display_url(url), expected)


def test_printed_text_clean_domains_and_full_click_targets() -> None:
    # Буквальные эталоны — ловят поломку самого display_url / contact_link_text
    literal_expected = {
        "jorqen.link",
        "matvey@jorqen.link",
        "github.com/jorqen",
        "t.me/jorqen",
        "atom.auto",
        "sbertech.ru",
        "magnus-tech.ru",
        "exnode.ru",
        "kskkaluga.ru",
        "cchgeu.ru",
    }
    data = source()
    check("linkedin не публикуется в резюме", "linkedin" not in data["contacts"], data["contacts"])
    for key in ("website", "email", "github", "telegram"):
        shown = gen.contact_link_text(gen.contact(data, key, "en"), shorten_web_urls=True)
        check(f"контакт {key} отображается доменом/путём из литерального эталона", shown in literal_expected, shown)

    for lang in LANGS:
        site_urls = {i["url"] for i in gen.experience_items(data, lang) if i.get("url")}
        site_urls |= {i["url"] for i in gen.section(data, "education", lang)["items"] if i.get("url")}
        full_urls = set(site_urls)
        for key in gen.contact_keys(data):
            href = gen.contact_href(gen.contact(data, key, lang))
            if href and href.startswith("http"):
                full_urls.add(href)
        for proj in gen.download_projects(data, lang):
            if proj.get("url"):
                full_urls.add(proj["url"])

        for fmt in FORMATS:
            whole = " ".join(texts()[lang][fmt].split())
            check(f"{lang}/{fmt}: нет печатного https://", "https://" not in whole)
            check(f"{lang}/{fmt}: нет печатного http://", "http://" not in whole)
            for url in site_urls:
                domain = url.removeprefix("https://").removeprefix("http://").rstrip("/")
                check(f"{lang}/{fmt}: домен {domain} напечатан текстом", domain in whole)

        expected_targets = set(full_urls)
        for key in gen.contact_keys(data):
            href = gen.contact_href(gen.contact(data, key, lang))
            if href and href.startswith(("mailto:", "tel:")):
                expected_targets.add(href)

        targets_pdf = pdf_uri_targets(built()[lang]["pdf"])
        targets_docx = docx_hyperlink_targets(built()[lang]["docx"])
        eq(f"{lang}/pdf: множество /URI совпадает с ожидаемым точно (нет лишних ссылок)", targets_pdf, expected_targets)
        eq(f"{lang}/docx: множество hyperlink Target совпадает с ожидаемым точно", targets_docx, expected_targets)
        for target in sorted(targets_pdf | targets_docx):
            check(f"{lang}: ссылочная цель безопасной схемы {target}", target.startswith(("https://", "mailto:", "tel:")))


def test_pdf_section_lines_have_no_edge_separators() -> None:
    for lang in LANGS:
        exp_lines = block_lines(lang, "pdf", "experience", "projects")
        edu_lines = block_lines(lang, "pdf", "education", "skills")
        titles_caps = {
            gen.download_section_title(source(), lang, key).upper()
            for key in ("experience", "projects", "education", "skills", "profile")
        }
        for label, lines in (("experience", exp_lines), ("education", edu_lines)):
            for line in lines:
                stripped = line.strip()
                if not stripped or stripped.upper() in titles_caps:
                    continue
                check(f"{lang}/pdf {label}: строка не начинается с разделителя", not stripped.startswith(("·", "|")), repr(stripped))
                check(f"{lang}/pdf {label}: строка не заканчивается разделителем", not stripped.endswith(("·", "|")), repr(stripped))


def test_all_pdfs_two_pages_and_exact_word_parity() -> None:
    data = source()
    for lang in LANGS:
        eq(f"{lang}: PDF строго 2 страницы", pdf_page_count(built()[lang]["pdf"]), 2)
        words = {fmt: {w.casefold() for w in _WORD.findall(t)} for fmt, t in texts()[lang].items()}
        eq(f"{lang}: словарный состав PDF и DOCX равен точно", words["pdf"], words["docx"])
        eq(f"{lang}: словарный состав PDF и TXT равен точно", words["pdf"], words["txt"])

        body_txt = " ".join(texts()[lang]["txt"].split())
        body_docx = " ".join(texts()[lang]["docx"].split())
        for item in gen.experience_items(data, lang):
            check(f"{lang}/txt: компания {item['company']}", item["company"] in body_txt)
            check(f"{lang}/docx: компания {item['company']}", item["company"] in body_docx)
        check(f"{lang}: TXT тоже непустой (>5000 символов)", len(texts()[lang]["txt"]) > 5000)


def test_pdf_summary_has_no_tiny_widow_line() -> None:
    for lang in LANGS:
        lines = block_lines(lang, "pdf", "profile", "experience")
        nonempty = [line.strip() for line in lines if line.strip()]
        check(f"{lang}: summary непустое", bool(nonempty))
        if nonempty:
            words_in_last = nonempty[-1].split()
            check(
                f"{lang}: последняя строка summary без слова-сироты (>=3 слов)",
                len(words_in_last) >= 3,
                repr(nonempty[-1]),
            )


def test_protocol_buffers_unbroken_and_docx_keep_rules() -> None:
    for lang in LANGS:
        raw_pdf_text = gen.subprocess.run(
            ["pdftotext", "-enc", "UTF-8", str(built()[lang]["pdf"]), "-"],
            capture_output=True, text=True, check=True,
        ).stdout
        check(f"{lang}/pdf: Protocol Buffers не разорван переносом строки", "Protocol\nBuffers" not in raw_pdf_text)
        check(f"{lang}/pdf: термин Protocol Buffers есть", "Protocol Buffers" in raw_pdf_text)

        with zipfile.ZipFile(built()[lang]["docx"]) as archive:
            xml = archive.read("word/document.xml").decode("utf-8")
        check(f"{lang}/docx: включён keepNext для заголовков (нет разрыва места работы)", xml.count("<w:keepNext") >= 10, str(xml.count("<w:keepNext")))
        check(f"{lang}/docx: мягкие переносы <w:br/> в двухстрочных заголовках есть", xml.count("<w:br/>") >= 7, str(xml.count("<w:br/>")))

        # И в DOCX строки опыта/образования не имеют краевых разделителей после <w:br/>
        for start_k, end_k in (("experience", "projects"), ("education", "skills")):
            titles_caps = {
                gen.download_section_title(source(), lang, key).upper()
                for key in ("experience", "projects", "education", "skills", "profile")
            }
            for line in block_lines(lang, "docx", start_k, end_k):
                stripped = line.strip()
                if not stripped or stripped.upper() in titles_caps:
                    continue
                check(f"{lang}/docx: строка без ведущего разделителя", not stripped.startswith(("·", "|")), repr(stripped))
                check(f"{lang}/docx: строка без конечного разделителя", not stripped.endswith(("·", "|")), repr(stripped))


def test_pdf_projects_have_one_separator_and_no_widow_tail() -> None:
    data = source()
    for lang in LANGS:
        expected_items = gen.download_projects(data, lang)
        lines = [line for line in block_lines(lang, "pdf", "projects", "education") if line.strip()]
        groups: list[list[str]] = []
        seen_names: list[str] = []
        prefixes = [f"{item['name']}: " for item in expected_items]
        for line in lines:
            matched = [idx for idx, p in enumerate(prefixes) if line.startswith(p)]
            if matched:
                eq(f"{lang}: новый проект в исходном порядке ({line[:30]})", matched[0], len(groups))
                seen_names.append(expected_items[matched[0]]["name"])
                groups.append([line])
            else:
                check(f"{lang}: строка проекта принадлежит начатому проекту ({line[:30]})", bool(groups), line)
                if groups:
                    groups[-1].append(line)
        eq(f"{lang}: в PDF ровно ожидаемые проекты без потерь", seen_names, [item["name"] for item in expected_items])
        for name, group in zip(seen_names, groups):
            joined = " ".join(group)
            eq(f"{lang} проект {name}: ровно одно ': ' после имени (нет второго двоеточия)", joined.count(": "), 1)
            if len(group) > 1:
                last = group[-1].strip()
                check(
                    f"{lang} проект {name}: последняя строка не из 1 слова ({last!r})",
                    len(last.split()) >= 2,
                    last,
                )
                check(
                    f"{lang} проект {name}: последняя строка не одна пометка в скобках ({last!r})",
                    re.fullmatch(r"\([^)]*\)", last) is None,
                    last,
                )


def test_min_scale_preserves_min_font_size() -> None:
    typography = gen.DOWNLOAD_STYLES["typography"]
    for lang in LANGS:
        min_scale = gen.DOWNLOAD_STYLES["layout"]["minScale"][lang]
        for key in ("body", "bullet", "contact"):
            effective_pt = typography[key]["fontSize"] * min_scale
            check(
                f"{lang}: даже на minScale {min_scale} стиль {key} не ниже 9.5pt (получено {effective_pt:.2f}pt)",
                effective_pt >= 9.5,
                str(effective_pt),
            )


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
    print(f"URL, типографика строк и паритет выгрузок: все проверки прошли ({len(funcs)} функций, 6 файлов)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
