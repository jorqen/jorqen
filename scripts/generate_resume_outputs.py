#!/usr/bin/env python3
"""Generate downloadable resume files from one YAML source."""

from __future__ import annotations

import argparse
import copy
from calendar import monthrange
from datetime import date
from functools import lru_cache
import html
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import quote, urljoin, urlsplit

try:
    from scripts.download_constants import FORBIDDEN_DOWNLOAD_CHARS
except ModuleNotFoundError:  # прямой запуск `python scripts/generate_resume_outputs.py`
    from download_constants import FORBIDDEN_DOWNLOAD_CHARS

try:
    from babel.dates import format_date  # pyright: ignore[reportMissingImports] — зависимость опциональна, импорт под try/except
except ImportError as exc:  # pragma: no cover - handled at runtime for local setup clarity.
    raise SystemExit(
        "Missing date formatting dependency. Install Babel or run through scripts/build_resume_formats.sh."
    ) from exc

try:
    import yaml
except ImportError as exc:  # pragma: no cover - handled at runtime for local setup clarity.
    raise SystemExit(
        "Missing YAML dependency. Install PyYAML or run through scripts/build_resume_formats.sh."
    ) from exc

try:
    import jsonschema
except ImportError as exc:  # pragma: no cover - handled at runtime for local setup clarity.
    raise SystemExit(
        "Missing JSON Schema dependency. Install jsonschema or run through scripts/build_resume_formats.sh."
    ) from exc

try:
    from jinja2 import Environment, FileSystemLoader, select_autoescape
    from markupsafe import Markup
except ImportError as exc:  # pragma: no cover - handled at runtime for local setup clarity.
    raise SystemExit(
        "Missing HTML templating dependency. Install Jinja2 or run through scripts/build_resume_formats.sh."
    ) from exc

try:
    from docx import Document  # pyright: ignore[reportMissingImports] — зависимость опциональна, импорт под try/except
    from docx.enum.style import WD_STYLE_TYPE  # pyright: ignore[reportMissingImports] — зависимость опциональна, импорт под try/except
    from docx.enum.text import WD_LINE_SPACING  # pyright: ignore[reportMissingImports] — зависимость опциональна, импорт под try/except
    from docx.oxml import OxmlElement  # pyright: ignore[reportMissingImports] — зависимость опциональна, импорт под try/except
    from docx.oxml.ns import qn  # pyright: ignore[reportMissingImports] — зависимость опциональна, импорт под try/except
    from docx.shared import Inches, Mm, Pt, RGBColor  # pyright: ignore[reportMissingImports] — зависимость опциональна, импорт под try/except
except ImportError as exc:  # pragma: no cover - handled at runtime for local setup clarity.
    raise SystemExit(
        "Missing DOCX dependencies. Install python-docx or run through scripts/build_resume_formats.sh."
    ) from exc

try:
    from weasyprint import HTML  # pyright: ignore[reportMissingImports] — зависимость опциональна, импорт под try/except
except ImportError as exc:  # pragma: no cover - handled at runtime for local setup clarity.
    raise SystemExit(
        "Missing PDF dependencies. Install WeasyPrint or run through scripts/build_resume_formats.sh."
    ) from exc

ROOT = Path(__file__).resolve().parents[1]
MEDIA_ROOT = ROOT / "assets/media"
TEMPLATE_ROOT = ROOT / "scripts/templates"
PUBLIC_ASSET_ROOT = "../assets"
PUBLIC_MEDIA_ROOT = f"{PUBLIC_ASSET_ROOT}/media"
LANGUAGE_PATH_TEMPLATE = "/{lang}/"
DOWNLOAD_PATH_TEMPLATE = "/{lang}/{file}"
SITE_COVER_IMAGE_TEMPLATE = "/assets/og-cover-{lang}.jpg"
YANDEX_METRIKA_ID = "109268996"
YANDEX_METRIKA_ORIGIN = "https://mc.yandex.ru"
RESPONSIVE_IMAGE_DIR_NAME = "generated"
RESPONSIVE_IMAGE_WIDTHS = (480, 720, 1080)
RESPONSIVE_IMAGE_FORMATS = ("avif", "webp")
RESPONSIVE_SOURCE_EXTENSIONS = (".jpg", ".jpeg", ".png")
HERO_PRELOAD_WIDTH = RESPONSIVE_IMAGE_WIDTHS[1]
HERO_PRELOAD_FORMAT = RESPONSIVE_IMAGE_FORMATS[0]
# Ключи в localStorage. Каждый читают несколько разных мест (встроенный в <head>
# скрипт, app.js, корневой резолвер языка), поэтому они живут здесь, а не своей
# копией в каждом: разъехавшийся ключ молча теряет выбор посетителя.
THEME_STORAGE_KEY = "jorqen.theme"
LANGUAGE_STORAGE_KEY = "jorqen.language"
# Контактные иконки с разными светлым и тёмным рисунками (логотипы компаний
# переключаются чистым CSS в `render_company_icon`).
THEMED_MEDIA_FILES = {
    "github.svg",
}

# Одноцветные иконки интерфейса. Раньше каждая лежала ДВАЖДЫ — в `light/`
# и `dark/`, — и отличались копии ровно одним значением `stroke`; менял их
# на лету JS. Двадцать файлов на десять рисунков, лишний список в данных
# страницы и двадцать четыре отдельных запроса за картинками.
#
# Теперь рисунок один, цвет ему задаёт страница через `currentColor`, и для
# этого он вставляется в разметку ИНЛАЙНОМ: у `<img>` свой документ, и `color`
# страницы внутрь него не проникает. Побочно: тема к ним применяется без JS
# вообще, а запросов за иконками не остаётся ни одного.
INLINE_ICONS = {
    "briefcase.svg",
    "code.svg",
    "contact.svg",
    "download.svg",
    "education.svg",
    "external-link.svg",
    "layers.svg",
    "location.svg",
    "moon.svg",
    "spark.svg",
    "star.svg",
    "sun.svg",
}

DOWNLOAD_STYLES = {
    "colors": {
        "accent": "1D5FD1",
        "text": "0F1F36",
        "muted": "526581",
    },
    "typography": {
        "title": {"fontSize": 25.0, "lineHeight": 29.0},
        "headline": {"fontSize": 12.2, "lineHeight": 15.0},
        "contact": {"fontSize": 10.8, "lineHeight": 13.8},
        "summary": {"fontSize": 11.0, "lineHeight": 14.8},
        "section": {"fontSize": 12.8, "lineHeight": 15.2},
        "company": {"fontSize": 11.8, "lineHeight": 14.6},
        "body": {"fontSize": 11.0, "lineHeight": 14.5},
        "bullet": {"fontSize": 10.8, "lineHeight": 14.2},
    },
    "layout": {
        "pageMargin": 0.45,
        "maxPages": 2,
        "scaleSearchIterations": 12,
        "scaleSafetyMargin": 0.003,
        "minScale": {
            "en": 0.88,
            "ru": 0.88,
        },
        "maxScale": {
            "en": 1.16,
            "ru": 1.12,
        },
        "docxScaleAdjustment": {
            "en": 1.0,
            "ru": 1.0,
        },
    },
    "spacing": {
        "titleAfter": 3.0,
        "contactAfter": 3.0,
        "headlineAfter": 4.6,
        "sectionBefore": 8.5,
        "sectionAfter": 3.2,
        "entryBefore": 8.0,
        "entryHeaderAfter": 2.2,
        "paragraphAfter": 3.0,
        "bulletAfter": 2.3,
        "skillAfter": 1.6,
    },
}
DOWNLOAD_DOCX_FONT_NAME = "Arial"
DOWNLOAD_PDF_FONT_FAMILY = "ResumeDownloadSans"

DOWNLOAD_SECTION_SOURCE_KEYS = {
    "profile": "strengths",
    "experience": "experience",
    "projects": "projects",
    "education": "education",
    "skills": "skills",
}

def localized_tree(value: Any, lang: str, languages: list[str]) -> Any:
    if isinstance(value, dict) and set(value.keys()).issubset(set(languages)) and set(value.keys()) & set(languages):
        missing = [code for code in languages if code not in value]
        if missing:
            raise ValueError(f"Localized value has no translation for {lang}: missing {missing}")
        return value[lang]
    if isinstance(value, dict):
        return {key: localized_tree(item, lang, languages) for key, item in value.items()}
    if isinstance(value, list):
        return [localized_tree(item, lang, languages) for item in value]
    return value


def load_yaml_mapping(path: Path, *, empty_ok: bool = False) -> dict[str, Any]:
    """YAML, который обязан быть словарём верхнего уровня.

    Имя обещало mapping, а отдавалось что угодно: пустой файл давал None,
    список — список, и падало это уже у потребителя, не называя ни файла, ни
    беды. `empty_ok` — для накладки: «файл завёл, содержимое потом» законно и
    означает «накладки нет», а вот список или скаляр — по-прежнему ошибка.
    """
    value = yaml.safe_load(path.read_text(encoding="utf-8"))
    if value is None and empty_ok:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"{path}: ожидался словарь верхнего уровня, "
                         f"а файл дал {type(value).__name__}")
    return value


def html_attr(value: Any) -> str:
    return html.escape(str(value), quote=True)


def html_text(value: Any) -> str:
    return html.escape(str(value))


def slug_file_stem(file_name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", Path(file_name).stem.lower()).strip("-")


def public_media_path(file_name: str) -> str:
    return f"{PUBLIC_MEDIA_ROOT}/{file_name}"


def site_runtime_config() -> dict[str, Any]:
    return {
        "media": {
            "responsive": {
                "directory": RESPONSIVE_IMAGE_DIR_NAME,
                "widths": list(RESPONSIVE_IMAGE_WIDTHS),
                "formats": list(RESPONSIVE_IMAGE_FORMATS),
                "sourceExtensions": [extension.removeprefix(".") for extension in RESPONSIVE_SOURCE_EXTENSIONS],
            },
            "themedFiles": sorted(THEMED_MEDIA_FILES),
        },
        "themeStorageKey": THEME_STORAGE_KEY,
        "languageStorageKey": LANGUAGE_STORAGE_KEY,
    }


def theme_preload_script() -> str:
    """Ставит data-theme до первой отрисовки — иначе тёмная страница мигает светлым.

    Тот же выбор, что и в app.js: сохранённая тема, иначе системная. Хранилище
    бывает запрещено настройками браузера, и тогда падать нельзя — тема просто
    останется системной.
    """
    key = json.dumps(THEME_STORAGE_KEY)
    return (
        "(function(){document.documentElement.classList.remove('no-js');"
        "document.documentElement.classList.add('js');var s=null;try{"
        f"s=localStorage.getItem({key});"
        "}catch(e){}"
        'var t=(s==="light"||s==="dark")?s:'
        '(matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light");'
        'document.documentElement.setAttribute("data-theme",t);'
        "})();"
    )


def analytics_runtime_config() -> dict[str, str]:
    return {
        "yandexMetrikaId": YANDEX_METRIKA_ID,
        "yandexMetrikaOrigin": YANDEX_METRIKA_ORIGIN,
    }


def runtime_page_data(source: dict[str, Any], lang: str) -> dict[str, Any]:
    return {
        "lang": lang,
        "languages": source["languages"],
        "site": {
            **source["site"],
            **site_runtime_config(),
        },
        "analytics": analytics_runtime_config(),
        "theme": localized_tree(source["siteUi"]["theme"], lang, source["languages"]),
    }


def responsive_variant_path(file_name: str, width: int, extension: str) -> str:
    return f"{PUBLIC_MEDIA_ROOT}/{RESPONSIVE_IMAGE_DIR_NAME}/{slug_file_stem(file_name)}-{width}.{extension}"


def responsive_srcset(file_name: str, extension: str) -> str:
    return ", ".join(
        f"{responsive_variant_path(file_name, width, extension)} {width}w"
        for width in RESPONSIVE_IMAGE_WIDTHS
    )


def relative_public_path(path: str, depth: int = 1) -> str:
    prefix = "../" * depth
    return f"{prefix}{path.lstrip('/')}"


def supports_responsive_variants(file_name: str | None) -> bool:
    return bool(file_name) and Path(str(file_name)).suffix.lower() in RESPONSIVE_SOURCE_EXTENSIONS


def responsive_picture_html(
    file_name: str,
    *,
    css_class: str,
    alt: str,
    sizes: str,
    loading: str = "lazy",
    fetchpriority: str | None = None,
    image_id: str | None = None,
    style: str | None = None,
) -> str:
    image_attributes = [
        f'class="{html_attr(css_class)}"',
        f'src="{html_attr(public_media_path(file_name))}"',
        f'alt="{html_attr(alt)}"',
        f'sizes="{html_attr(sizes)}"',
        'decoding="async"',
    ]
    if image_id:
        image_attributes.insert(0, f'id="{html_attr(image_id)}"')
    if loading:
        image_attributes.append(f'loading="{html_attr(loading)}"')
    if fetchpriority:
        image_attributes.append(f'fetchpriority="{html_attr(fetchpriority)}"')
    if style:
        image_attributes.append(f'style="{html_attr(style)}"')

    if supports_responsive_variants(file_name):
        sources = "\n".join(
            f'                <source type="image/{extension}" '
            f'srcset="{html_attr(responsive_srcset(file_name, extension))}" '
            f'sizes="{html_attr(sizes)}" />'
            for extension in RESPONSIVE_IMAGE_FORMATS
        )
        return (
            "              <picture>\n"
            f"{sources}\n"
            f"                <img {' '.join(image_attributes)} />\n"
            "              </picture>"
        )

    return f"              <img {' '.join(image_attributes)} />"


def absolute_site_url(source: dict[str, Any], path: str = "/") -> str:
    base = str(source["site"]["url"]).rstrip("/") + "/"
    return urljoin(base, path.lstrip("/"))


def format_site_path(template: str, **values: str) -> str:
    encoded_values = {key: quote(str(value), safe="") for key, value in values.items()}
    path = template.format(**encoded_values)
    return path if path.startswith("/") else f"/{path}"


def page_path(lang: str) -> str:
    return format_site_path(LANGUAGE_PATH_TEMPLATE, lang=lang)


def download_path(lang: str, file_name: str) -> str:
    return format_site_path(DOWNLOAD_PATH_TEMPLATE, lang=lang, file=file_name)


def page_url(source: dict[str, Any], lang: str) -> str:
    return absolute_site_url(source, page_path(lang))


def site_host(source: dict[str, Any]) -> str:
    return urlsplit(str(source["site"]["url"])).netloc


def collect_photo_file_names(source: dict[str, Any]) -> list[str]:
    files: list[str] = []
    photo = source.get("person", {}).get("photo", {})
    if photo.get("src"):
        files.append(photo["src"])
    # Растровые иллюстрации карточек опыта и проектов (`media.src`) тоже должны
    # получать AVIF/WebP-варианты и переживать очистку `generated/`. Векторные
    # SVG сюда не попадают: браузеру достаточно исходного файла.
    for section_key in ("experience", "projects"):
        for item in source.get(section_key, {}).get("items", []):
            media = item.get("media") or {}
            if isinstance(media.get("src"), str):
                files.append(media["src"])
    return sorted(set(files))


def image_magick_command() -> list[str] | None:
    magick = shutil.which("magick")
    if magick:
        return [magick]
    convert = shutil.which("convert")
    if convert:
        return [convert]
    return None


def generate_responsive_media(source: dict[str, Any]) -> None:
    command = image_magick_command()
    photo_files = [
        file_name
        for file_name in collect_photo_file_names(source)
        if supports_responsive_variants(file_name)
    ]
    if not photo_files:
        return
    if not command:
        raise RuntimeError("ImageMagick is required to generate AVIF/WebP responsive photo variants.")

    output_dir = MEDIA_ROOT / RESPONSIVE_IMAGE_DIR_NAME
    output_dir.mkdir(parents=True, exist_ok=True)
    expected_outputs: set[Path] = set()
    for file_name in photo_files:
        source_path = MEDIA_ROOT / file_name
        if not source_path.exists():
            raise RuntimeError(f"Referenced photo asset does not exist: {source_path.relative_to(ROOT)}")
        for width in RESPONSIVE_IMAGE_WIDTHS:
            for extension in RESPONSIVE_IMAGE_FORMATS:
                output_path = output_dir / f"{slug_file_stem(file_name)}-{width}.{extension}"
                expected_outputs.add(output_path)
                if output_path.exists() and output_path.stat().st_mtime >= source_path.stat().st_mtime:
                    continue
                quality = "52" if extension == "avif" else "82"
                subprocess.run(
                    [
                        *command,
                        str(source_path),
                        "-auto-orient",
                        "-resize",
                        f"{width}x>",
                        "-strip",
                        "-quality",
                        quality,
                        str(output_path),
                    ],
                    check=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    text=True,
                )
    for existing in output_dir.iterdir():
        if existing.is_file() and existing.suffix.lower().removeprefix(".") in RESPONSIVE_IMAGE_FORMATS:
            if existing not in expected_outputs:
                existing.unlink()


def hex_color(value: str) -> str:
    return str(value).strip().removeprefix("#").upper()


def rgb_color(hex_value: str) -> RGBColor:
    color = hex_color(hex_value)
    return RGBColor(
        int(color[0:2], 16),
        int(color[2:4], 16),
        int(color[4:6], 16),
    )


def parse_resume_date(value: str, *, upper_bound: bool) -> date:
    parts = value.split("-")
    year = int(parts[0])
    if len(parts) == 1:
        month = 12 if upper_bound else 1
        day = 31 if upper_bound else 1
        return date(year, month, day)
    month = int(parts[1])
    day = monthrange(year, month)[1] if upper_bound else 1
    return date(year, month, day)


def months_between(start_date: date, end_date: date) -> int:
    months = (end_date.year - start_date.year) * 12 + (end_date.month - start_date.month)
    if end_date.day < start_date.day:
        months -= 1
    return max(months, 0)


def format_duration_label(total_months: int, lang: str) -> str:
    years, months = divmod(total_months, 12)
    parts: list[str] = []
    if years:
        if lang == "ru":
            parts.append(f"{years} г.")
        else:
            parts.append(f"{years} {'yr' if years == 1 else 'yrs'}")
    if months or not parts:
        if lang == "ru":
            parts.append(f"{months} мес.")
        else:
            parts.append(f"{months} {'mo' if months == 1 else 'mos'}")
    return " ".join(parts)


def experience_duration(item: dict[str, Any], lang: str) -> str:
    end_date = parse_resume_date(item["endDate"], upper_bound=True) if item.get("endDate") else date.today()
    start_date = parse_resume_date(item["startDate"], upper_bound=False)
    return format_duration_label(months_between(start_date, end_date), lang)


def contact_value(contact: dict[str, str]) -> str:
    return str(contact["value"]).strip()


def is_web_url(value: str) -> bool:
    parsed = urlsplit(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def is_email_address(value: str) -> bool:
    local, separator, domain = value.partition("@")
    return (
        bool(local and separator and domain)
        and "." in domain
        and not any(character.isspace() for character in value)
    )


def is_phone_number(value: str) -> bool:
    """Похоже на телефон: плюс, потом только цифры и разделители, цифр 7 и больше."""
    return bool(re.fullmatch(r"\+[\d\s()\-]{6,}", value)) and sum(c.isdigit() for c in value) >= 7


def contact_href(contact: dict[str, str]) -> str | None:
    value = contact_value(contact)
    if is_web_url(value):
        return value
    if is_email_address(value):
        return f"mailto:{value}"
    if is_phone_number(value):
        # Без пробелов и скобок: `tel:` их допускает, но часть читателей — нет.
        return "tel:" + re.sub(r"[^\d+]", "", value)
    return None


def display_url(value: str) -> str:
    """Адрес без схемы `https://` и финального слэша — для печати и текста ссылок."""
    return value.removeprefix("https://").removeprefix("http://").rstrip("/")


def contact_link_text(contact: dict[str, str], *, shorten_web_urls: bool = True) -> str:
    value = contact_value(contact)
    if shorten_web_urls and is_web_url(value):
        return display_url(value)
    return value


def is_safe_media_file_name(file_name: str) -> bool:
    path = Path(file_name)
    return not path.is_absolute() and path.name == file_name and ".." not in path.parts


def media_source(file_name: str) -> Path:
    if not is_safe_media_file_name(file_name):
        return MEDIA_ROOT / "__invalid_media_reference__"
    for path in (MEDIA_ROOT / file_name, MEDIA_ROOT / "light" / file_name, MEDIA_ROOT / "dark" / file_name):
        if path.exists():
            return path
    return MEDIA_ROOT / file_name


def download_section_title(source: dict[str, Any], lang: str, key: str) -> str:
    """Название раздела в файле: `downloadTitle`, а если его нет — сайтовый `title`.

    Разведены они потому, что аудитории разные. Парсер опознаёт раздел по
    слову в заголовке, и словарь у него короткий: разбор открытого парсера
    резюме (21.08.2026) требует, чтобы заголовок содержал корень
    experience / education / skill / project / summary. «Professional Profile»
    над обычным summary в этот словарь не попадает, а «Профессиональный опыт»
    — не то, что ищет русский парсер, привыкший к «Опыту работы». На сайте же
    человеку показываются прежние названия, и заводить им вторую копию текста
    ради этого не нужно: оба живут в одном `resume.yaml`.
    """
    section = source[DOWNLOAD_SECTION_SOURCE_KEYS[key]]
    title = section.get("downloadTitle") or section["title"]
    return localized_tree(title, lang, source["languages"])




def download_skill_group_segments(groups: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """Навыки для ВЫГРУЗОК: сжатый `downloadItems`, если группа его задала.

    Полный сайтовый список в два листа при читаемом кегле не влезает, а ключевые
    слова ATS терять нельзя — поэтому сжатие решает владелец в YAML, а не
    обрезка по счётчику здесь.
    """
    return [
        (group["title"], ", ".join(group.get("downloadItems") or group["items"]))
        for group in groups
    ]


def download_summary(profile: dict[str, Any]) -> str:
    return profile.get("downloadSummary") or profile["summary"]


def download_highlights(item: dict[str, Any]) -> list[str]:
    return item.get("downloadHighlights") or item["highlights"]


def format_resume_date(value: str, lang: str) -> str:
    parts = value.split("-")
    if len(parts) == 1:
        return parts[0]
    pattern = "LLL y" if lang == "ru" else "MMM y"
    return format_date(parse_resume_date(value, upper_bound=False), pattern, locale=lang)


def format_period(item: dict[str, Any], labels: dict[str, str], lang: str) -> str:
    start = format_resume_date(item["startDate"], lang)
    end_date = item.get("endDate")
    end = format_resume_date(end_date, lang) if end_date else labels["present"]
    return f"{start} - {end}"


def resume_date_upper_bound(value: str | None) -> date | None:
    if value is None:
        return None
    return parse_resume_date(value, upper_bound=True)


def is_expected_education(item: dict[str, Any]) -> bool:
    # Дата окончания может отсутствовать («по настоящее время»): сравнение с None
    # уронило бы сборку сайта, поэтому отсутствие даты — это «не ожидается».
    end = resume_date_upper_bound(item["endDate"])
    return end is not None and end > date.today()


def format_education_period(item: dict[str, Any], labels: dict[str, str], lang: str) -> str:
    start = format_resume_date(item["startDate"], lang)
    end_date = format_resume_date(item["endDate"], lang)
    text = f"{start} - {end_date}"
    return f"{text} · {labels['expectedGraduation']}" if is_expected_education(item) else text


def experience_location_values(item: dict[str, Any]) -> list[str]:
    return [value for value in (item.get("location"),) if value]


def experience_meta_parts(item: dict[str, Any], lang: str) -> list[str]:
    """Мета после периода: длительность, локация и домен сайта (без пустых значений)."""
    return [
        part
        for part in (
            experience_duration(item, lang),
            *experience_location_values(item),
            *download_site_url(item),
        )
        if part
    ]


def experience_header_meta(item: dict[str, Any], labels: dict[str, str], lang: str) -> str:
    """Хвост заголовка для TXT/DOCX: `даты · длительность · локация · домен`."""
    parts = [format_period(item, labels, lang), *experience_meta_parts(item, lang)]
    return " · ".join(part for part in parts if part)


def experience_header_text(item: dict[str, Any], labels: dict[str, str], lang: str) -> str:
    """Заголовок места работы для ВЫГРУЗОК — всё, кроме названия компании.

    Формат: `Должность | даты · длительность · локация · сайт компании`.
    Локация и адрес сайта идут текстом общего заголовка, чтобы парсер не отрывал
    их от записи. На сайте период и локация выводятся своей строкой `timeline-meta`.
    """
    return f"{item['role']} | {experience_header_meta(item, labels, lang)}"




def download_site_url(item: dict[str, Any]) -> list[str]:
    """Домен сайта работодателя или вуза ВИДИМЫМ текстом без `https://`.

    Адрес остаётся в тексте для парсера (аннотации `/URI` парсер не читает),
    а сама гиперссылка на названии компании или вуза ведёт на полный URL.
    """
    url = item.get("url")
    return [display_url(url)] if url else []


def project_download_text(item: dict[str, Any]) -> str:
    """Текст после `Имя: ` в выгрузках: downloadLine и пометка `note` (например, private repo)."""
    line = item.get("downloadLine") or item["summary"]
    note = item.get("note")
    clean_note = ""
    if note:
        first_word = note.split()[0]
        clean_note = note if (first_word.isupper() and len(first_word) > 1) else (note[:1].lower() + note[1:])
    return f"{line} ({clean_note})" if clean_note else line


def project_download_line(item: dict[str, Any]) -> str:
    """Одна строка проекта для TXT: `Название: downloadLine` (+ `note`, если задан)."""
    return f"{item['name']}: {project_download_text(item)}"


def download_projects(source: dict[str, Any], lang: str) -> list[dict[str, Any]]:
    """Проекты для ВЫГРУЗОК: без помеченных `skipDownloads`.

    Два листа при читаемом кегле вмещают не все проекты, поэтому часть
    остаётся только на сайте.
    """
    return [
        item
        for item in section(source, "projects", lang)["items"]
        if not item.get("skipDownloads")
    ]


def education_degree_text(item: dict[str, Any]) -> str:
    parts = [part for part in [item["degree"], *download_site_url(item)] if part]
    return " · ".join(parts)


def education_period_text(item: dict[str, Any], labels: dict[str, str], lang: str) -> str:
    period = f"{format_resume_date(item['startDate'], lang)} - {format_resume_date(item['endDate'], lang)}"
    if is_expected_education(item):
        period = f"{period} · {labels['expectedGraduation']}"
    return period


def education_header_text(item: dict[str, Any], labels: dict[str, str], lang: str) -> str:
    """Запись об образовании для TXT/DOCX: `период | степень · домен вуза`.

    В PDF заголовок выводится двумя строками из `download_view_model`
    (`periodLine` + `degreeLine`), чтобы перенос не рвал сепараторы.
    """
    period = education_period_text(item, labels, lang)
    return f"{period} | {education_degree_text(item)}"


def download_file_names(source: dict[str, Any]) -> dict[str, str]:
    file_base_name = resume_file_base_name(source)
    return {
        "pdf": f"{file_base_name}.pdf",
        "docx": f"{file_base_name}.docx",
        "txt": f"{file_base_name}.txt",
    }


def resume_file_base_name(source: dict[str, Any]) -> str:
    lang = source.get("defaultLanguage", source["languages"][0])
    localized_name = localized_tree(source["person"]["name"], lang, source["languages"])
    return "_".join(localized_name.split())


def schema_error_path(error: Any) -> str:
    path = "/".join(str(part) for part in error.absolute_path)
    return f"/{path}" if path else "/"


def validate_json_schema(source: dict[str, Any], schema: dict[str, Any]) -> None:
    validator = jsonschema.Draft7Validator(schema, format_checker=jsonschema.FormatChecker())
    errors = sorted(validator.iter_errors(source), key=lambda item: list(item.absolute_path))
    if errors:
        error = errors[0]
        raise ValueError(f"Schema validation failed at {schema_error_path(error)}: {error.message}")


def validate_date_order(items: list[dict[str, Any]], path: str) -> None:
    for index, item in enumerate(items):
        end_date = item.get("endDate")
        if not end_date:
            continue
        if parse_resume_date(end_date, upper_bound=True) < parse_resume_date(item["startDate"], upper_bound=False):
            raise ValueError(f"Schema custom validation failed at {path}/{index}: endDate must be >= startDate.")


def validate_experience_sorting(source: dict[str, Any]) -> None:
    starts = [item["startDate"] for item in source["experience"]["items"]]
    if starts != sorted(starts, reverse=True):
        raise ValueError("Schema custom validation failed at /experience/items: items must be sorted by startDate descending.")


def walk_values(value: Any) -> Any:
    yield value
    if isinstance(value, dict):
        for item in value.values():
            yield from walk_values(item)
    elif isinstance(value, list):
        for item in value:
            yield from walk_values(item)


def validate_localized_values(source: dict[str, Any]) -> None:
    languages = set(source["languages"])
    for value in walk_values(source):
        if isinstance(value, dict) and languages.intersection(value.keys()):
            if set(value.keys()) != languages:
                raise ValueError("Schema custom validation failed: localized maps must cover all configured languages.")


def collect_asset_paths(value: Any) -> list[str]:
    paths: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {"icon", "src"} and isinstance(item, str):
                paths.append(item)
            else:
                paths.extend(collect_asset_paths(item))
    elif isinstance(value, list):
        for item in value:
            paths.extend(collect_asset_paths(item))
    return paths


def validate_asset_paths(source: dict[str, Any]) -> None:
    for asset in sorted(set(collect_asset_paths(source))):
        if not media_source(asset).exists():
            raise ValueError(f"Schema custom validation failed: asset does not exist under assets/media: {asset}")


def validate_custom_schema_rules(source: dict[str, Any], schema: dict[str, Any]) -> None:
    rules = {item.get("rule") for item in schema.get("x-jorqenCustomValidations", [])}
    if "sortedByStartDateDescending" in rules:
        validate_experience_sorting(source)
    if "endDateGreaterThanOrEqualStartDate" in rules:
        validate_date_order(source["experience"]["items"], "/experience/items")
        validate_date_order(source["education"]["items"], "/education/items")
    if "localizedValuesMustCoverConfiguredLanguages" in rules:
        validate_localized_values(source)
    if "assetPathMustExistUnderAssetsMedia" in rules:
        validate_asset_paths(source)


def validate_download_text_rules(source: dict[str, Any]) -> None:
    """Поля, которые реально идут в PDF/DOCX/TXT, не несут запрещённых символов и двойных `:`.

    Сайтовые `summary`/`highlights` сюда не входят: на сайте типографское тире
    разрешено. Проверяются сжатые `download*` (или их fallback, если они не заданы).
    """
    problems: list[str] = []

    def inspect(label: str, value: Any, *, single_line: bool = False) -> None:
        if not isinstance(value, str):
            return
        found = sorted({f"U+{ord(ch):04X}" for ch in value if ch in FORBIDDEN_DOWNLOAD_CHARS})
        if found:
            problems.append(f"{label}: forbidden characters {', '.join(found)}")
        if single_line and ("\n" in value or "\r" in value):
            problems.append(f"{label}: must be a single line")

    for lang in source["languages"]:
        profile = person(source, lang)
        inspect(f"{lang} person.name", profile.get("name"), single_line=True)
        inspect(f"{lang} person.role", profile.get("role"), single_line=True)
        inspect(f"{lang} person.downloadSummary", download_summary(profile), single_line=True)
        for key in ("profile", "experience", "projects", "education", "skills"):
            inspect(f"{lang} section title {key}", download_section_title(source, lang, key), single_line=True)
        for fact in source["person"]["facts"]:
            inspect(f"{lang} person.fact", localized_tree(fact["value"], lang, source["languages"]))
        for item in experience_items(source, lang):
            inspect(f"{lang} experience {item.get('role')}", item.get("role"), single_line=True)
            inspect(f"{lang} experience location", item.get("location"), single_line=True)
            inspect(f"{lang} experience company", localized_tree(item["company"], lang, source["languages"]))
            inspect(f"{lang} experience downloadSummary", download_summary(item), single_line=True)
            for index, bullet in enumerate(download_highlights(item)):
                inspect(f"{lang} experience bullet #{index}", bullet, single_line=True)
        for item in section(source, "education", lang)["items"]:
            inspect(f"{lang} education institution", item.get("institution"), single_line=True)
            inspect(f"{lang} education degree", item.get("degree"), single_line=True)
        for item in download_projects(source, lang):
            line = item.get("downloadLine") or item.get("summary")
            project_label = item.get("name") or item.get("repo") or "project"
            if item.get("name") is not None:
                inspect(f"{lang} project {project_label} name", localized_tree(item["name"], lang, source["languages"]), single_line=True)
            inspect(f"{lang} project {project_label} line", line, single_line=True)
            if item.get("note") is not None:
                inspect(f"{lang} project {project_label} note", localized_tree(item["note"], lang, source["languages"]))
            if isinstance(line, str) and ": " in line:
                problems.append(f"{lang} project {project_label}: downloadLine must not contain ': ' (generator adds 'Name: ' itself)")
        for group in section(source, "skills", lang)["groups"]:
            inspect(f"{lang} skill group title", group.get("title"))
            for tag in group.get("downloadItems") or group["items"]:
                inspect(f"{lang} skill tag", tag)

    if problems:
        raise ValueError("Download text validation failed:\n  - " + "\n  - ".join(problems))


def validate_web_urls(source: dict[str, Any]) -> None:
    """Проверяет структуру http(s) URL (urlsplit + netloc без пробелов): `format: uri` в jsonschema их пропускает."""
    problems: list[str] = []
    collections = (
        ("experience", source.get("experience", {}).get("items", [])),
        ("projects", source.get("projects", {}).get("items", [])),
        ("education", source.get("education", {}).get("items", [])),
    )
    for label, items in collections:
        for index, item in enumerate(items):
            url = item.get("url")
            if url is None:
                continue
            ok = isinstance(url, str) and not any(ch.isspace() for ch in url)
            if ok:
                parsed = urlsplit(url)
                ok = parsed.scheme in {"http", "https"} and bool(parsed.hostname) and bool(parsed.netloc)
            if not ok:
                problems.append(f"{label}[{index}].url is not a valid http(s) URL with host: {url!r}")
    if problems:
        raise ValueError("URL validation failed:\n  - " + "\n  - ".join(problems))


def validate_source(data_path: Path, source: dict[str, Any]) -> None:
    schema_path = data_path.with_name("resume.schema.yaml")
    if not schema_path.exists():
        raise ValueError(f"Missing schema file: {schema_path}")
    schema = load_yaml_mapping(schema_path)
    validate_json_schema(source, schema)
    validate_custom_schema_rules(source, schema)
    validate_web_urls(source)
    validate_download_text_rules(source)


LOCAL_OVERLAY_NAME = "resume.local.yaml"


def merge_overlay(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    """Наложить накладку на источник (мутация base): словари сливаются вглубь,
    скаляры и списки из накладки заменяют существующие значения."""
    for key, value in overlay.items():
        current = base.get(key)
        if isinstance(current, dict) and isinstance(value, dict):
            merge_overlay(current, value)
        else:
            base[key] = value
    return base


def load_data(path: Path) -> dict[str, Any]:
    """Источник резюме плюс необязательная личная накладка рядом с ним.

    🔴 Накладка нужна ровно для одного: репозиторий ПУБЛИЧНЫЙ (инвариант 4), а
    форма отклика почти любого ATS спрашивает телефон. Класть телефон в
    `resume.yaml` значит опубликовать его на GitHub Pages, не класть — оставить
    поле отклика пустым при каждом отклике.

    Поэтому `resume/resume.local.yaml` (в `.gitignore`) накладывается на
    источник ПЕРЕД проверкой схемой — то есть личная часть подчиняется тем же
    правилам, а не живёт вне их. Единый источник истины не раздваивается:
    накладка не переопределяет то, что уже есть в `resume.yaml`, она дописывает
    то, чего там нет и быть не должно. Файла нет — сборка идёт как раньше;
    файл есть, а содержимого в нём ещё нет — тоже (это «накладки нет», а не
    повод уронить сборку). Не-словарь в накладке — ошибка с именем файла.

    Как владельцу включить телефон:

        # resume/resume.local.yaml
        contacts:
          phone:
            value: "+7 900 000-00-00"
    """
    source = load_yaml_mapping(path)
    overlay_path = path.with_name(LOCAL_OVERLAY_NAME)
    if overlay_path.exists():
        merge_overlay(source, load_yaml_mapping(overlay_path, empty_ok=True))
    validate_source(path, source)
    assert_no_github_text_duplicates(source)
    resolve_github_projects(source)
    validate_source(path, source)
    source["contacts"]["website"]["value"] = source["site"]["url"].rstrip("/")
    return source


def assert_no_github_text_duplicates(source: dict[str, Any]) -> None:
    """В `resume.yaml` рядом с `repo` нельзя писать тексты карточки заново."""
    forbidden = {"name", "summary", "downloadLine", "highlights", "stack", "url"}
    for item in source.get("projects", {}).get("items", []):
        if "repo" in item:
            overlap = sorted(forbidden & set(item))
            if overlap:
                raise ValueError(
                    f"Проект repo={item['repo']} дублирует тексты из GitHub: {', '.join(overlap)}. "
                    "Правь .github/resume-card.json в репозитории и запускай make sync-github."
                )


def resolve_github_projects(source: dict[str, Any]) -> None:
    """Подставляет тексты GitHub-проектов из синхронизированного снимка карточек.

    Источник истины описаний — `.github/resume-card.json` в репозитории на GitHub.
    Функция идемпотентна и не разделяет изменяемые списки между проектами. Тексты
    в исходном YAML запрещены `assert_no_github_text_duplicates` до вызова.
    Приватные репозитории не получают `url`, чтобы рекрутер не уходил в 404.
    """
    items = source.get("projects", {}).get("items", [])
    repo_items = [item for item in items if "repo" in item]
    if not repo_items:
        return
    snapshot_path = ROOT / "resume" / "github_projects.json"
    if not snapshot_path.exists():
        raise ValueError("Нет resume/github_projects.json — выполни make sync-github")
    repos = json.loads(snapshot_path.read_text(encoding="utf-8")).get("repos", {})
    for item in repo_items:
        slug = item["repo"]
        entry = repos.get(slug)
        if entry is None:
            raise ValueError(f"Для repo {slug} нет записи в github_projects.json — выполни make sync-github")
        card = entry["card"]
        item["name"] = card["name"]
        item["summary"] = copy.deepcopy(card["summary"])
        item["downloadLine"] = copy.deepcopy(card["downloadLine"])
        item["highlights"] = copy.deepcopy(card["highlights"])
        item["stack"] = list(card["stack"])
        if entry.get("private"):
            item.pop("url", None)
        else:
            item["url"] = entry["htmlUrl"]


def contact_keys(source: dict[str, Any]) -> list[str]:
    return list(source["contacts"].keys())


def fact_value(source: dict[str, Any], key: str, lang: str) -> str | None:
    """Значение факта по опознавательному ключу — или None, если факта нет.

    Место жительства и формат работы спрашивает почти каждая форма отклика, а
    в файлах их не было вовсе: `person.facts` показывались только на сайте.
    Берутся они отсюда, а не из отдельного поля, чтобы значение осталось в
    одном месте.
    """
    for item in source["person"]["facts"]:
        if item.get("key") == key:
            return localized_tree(item["value"], lang, source["languages"])
    return None


def contact(source: dict[str, Any], key: str, lang: str) -> dict[str, str]:
    return localized_tree(source["contacts"][key], lang, source["languages"])


def person(source: dict[str, Any], lang: str) -> dict[str, Any]:
    return localized_tree(source["person"], lang, source["languages"])


def labels(source: dict[str, Any], lang: str) -> dict[str, str]:
    return localized_tree(source["resumeLabels"], lang, source["languages"])


def section(source: dict[str, Any], key: str, lang: str) -> dict[str, Any]:
    return localized_tree(source[key], lang, source["languages"])


def experience_items(source: dict[str, Any], lang: str) -> list[dict[str, Any]]:
    """Места работы для ВЫГРУЗОК: без помеченных `skipDownloads` (вторая вкладка опыта на сайте)."""
    return sorted(
        [
            item
            for item in section(source, "experience", lang)["items"]
            if not item.get("skipDownloads")
        ],
        # `or date.min`: запись без даты начала иначе роняет сортировку сравнением
        # с None. Без даты — в конец списка (сортировка обратная).
        key=lambda item: resume_date_upper_bound(item["startDate"]) or date.min,
        reverse=True,
    )


def contact_parts(source: dict[str, Any], lang: str) -> list[str]:
    return [
        contact_link_text(contact(source, key, lang), shorten_web_urls=True)
        for key in contact_keys(source)
    ]


def download_profile_facts(source: dict[str, Any], lang: str) -> list[str]:
    """Строки под контактами: где живёт и в каком формате готов работать.

    Отдельными строками, а не через `|` в общем ряду: место жительства — то
    поле, которое форма отклика ищет самостоятельной строкой рядом с
    контактами.
    """
    return [value for value in (fact_value(source, "location", lang),
                                fact_value(source, "format", lang)) if value]


def add_txt_line(lines: list[str], text: str = "") -> None:
    if text:
        lines.extend(str(text).splitlines())
    else:
        lines.append("")


def generate_txt(source: dict[str, Any], lang: str, output_path: Path) -> None:
    profile = person(source, lang)
    label_values = labels(source, lang)
    education = section(source, "education", lang)
    skills = section(source, "skills", lang)
    lines: list[str] = []

    lines.append(profile["name"])
    lines.append("=" * len(profile["name"]))
    lines.append(" | ".join(contact_parts(source, lang)))
    for fact_line in download_profile_facts(source, lang):
        lines.append(fact_line)
    add_txt_line(lines)
    add_txt_line(lines, profile["role"])

    add_txt_line(lines)
    lines.append(download_section_title(source, lang, "profile"))
    lines.append("-" * len(download_section_title(source, lang, "profile")))
    add_txt_line(lines, download_summary(profile))

    add_txt_line(lines)
    lines.append(download_section_title(source, lang, "experience"))
    lines.append("-" * len(download_section_title(source, lang, "experience")))
    for item in experience_items(source, lang):
        add_txt_line(lines)
        # Адрес сайта компании стоит в самом заголовке (см. download_site_url),
        # отдельной подписанной строки больше нет: три формата обязаны совпадать.
        lines.append(f"{item['company']} | {experience_header_text(item, label_values, lang)}")
        add_txt_line(lines, download_summary(item))
        for bullet in download_highlights(item):
            for index, bullet_line in enumerate(str(bullet).splitlines()):
                prefix = "- " if index == 0 else "  "
                lines.append(f"{prefix}{bullet_line}")

    add_txt_line(lines)
    lines.append(download_section_title(source, lang, "projects"))
    lines.append("-" * len(download_section_title(source, lang, "projects")))
    for item in download_projects(source, lang):
        lines.append(project_download_line(item))

    add_txt_line(lines)
    lines.append(download_section_title(source, lang, "education"))
    lines.append("-" * len(download_section_title(source, lang, "education")))
    for item in education["items"]:
        add_txt_line(lines)
        lines.append(f"{item['institution']} | {education_header_text(item, label_values, lang)}")

    add_txt_line(lines)
    lines.append(download_section_title(source, lang, "skills"))
    lines.append("-" * len(download_section_title(source, lang, "skills")))
    for title, values in download_skill_group_segments(skills["groups"]):
        lines.append(f"{title}: {values}")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def add_hyperlink(paragraph: Any, text: str, url: str, color_hex: str, bold: bool = False) -> None:
    part = paragraph.part
    relationship_id = part.relate_to(
        url,
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        is_external=True,
    )
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), relationship_id)

    run = OxmlElement("w:r")
    properties = OxmlElement("w:rPr")
    fonts = OxmlElement("w:rFonts")
    for attribute in ("ascii", "hAnsi", "eastAsia", "cs"):
        fonts.set(qn(f"w:{attribute}"), "Arial")
    color = OxmlElement("w:color")
    color.set(qn("w:val"), color_hex)
    underline = OxmlElement("w:u")
    underline.set(qn("w:val"), "none")
    properties.append(fonts)
    properties.append(color)
    properties.append(underline)
    if bold:
        properties.append(OxmlElement("w:b"))
    run.append(properties)
    text_node = OxmlElement("w:t")
    text_node.text = text
    run.append(text_node)
    hyperlink.append(run)
    paragraph._p.append(hyperlink)  # noqa: SLF001 - python-docx exposes no public hyperlink writer.


def docx_paragraph_style(styles: Any, name: str) -> Any:
    try:
        return styles[name]
    except KeyError:
        return styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)


def set_docx_style_font_family(style: Any, font_name: str) -> None:
    properties = style._element.get_or_add_rPr()  # noqa: SLF001
    fonts = properties.rFonts
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        properties.append(fonts)
    for attribute in ("ascii", "hAnsi", "eastAsia", "cs"):
        fonts.set(qn(f"w:{attribute}"), font_name)


def set_docx_style_widow_control(style: Any, enabled: bool = False) -> None:
    paragraph_properties = style._element.get_or_add_pPr()  # noqa: SLF001
    widow_control = paragraph_properties.find(qn("w:widowControl"))
    if widow_control is None:
        widow_control = OxmlElement("w:widowControl")
        paragraph_properties.append(widow_control)
    widow_control.set(qn("w:val"), "1" if enabled else "0")


def configure_docx_paragraph_style(
    styles: Any,
    name: str,
    font_name: str,
    font_size: float,
    color: RGBColor,
    *,
    bold: bool = False,
    alignment: Any = None,
    keep_with_next: bool = False,
    keep_together: bool = False,
    line_spacing: float = 12,
    space_before: float = 0,
    space_after: float = 0,
    left_indent: float | None = None,
    first_line_indent: float | None = None,
) -> None:
    style = docx_paragraph_style(styles, name)
    style.font.name = font_name
    set_docx_style_font_family(style, font_name)
    style.font.size = Pt(font_size)
    style.font.bold = bold
    style.font.color.rgb = color
    style.paragraph_format.alignment = alignment
    style.paragraph_format.keep_with_next = keep_with_next
    style.paragraph_format.keep_together = keep_together
    style.paragraph_format.space_before = Pt(space_before)
    style.paragraph_format.space_after = Pt(space_after)
    style.paragraph_format.line_spacing = Pt(line_spacing)
    style.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    set_docx_style_widow_control(style, enabled=False)
    if left_indent is not None:
        style.paragraph_format.left_indent = Inches(left_indent)
    if first_line_indent is not None:
        style.paragraph_format.first_line_indent = Inches(first_line_indent)


def scaled_typography(download_style: dict[str, Any], scale: float) -> dict[str, dict[str, float]]:
    return {
        key: {
            "fontSize": values["fontSize"] * scale,
            "lineHeight": values["lineHeight"] * scale,
        }
        for key, values in download_style["typography"].items()
    }


# `docx.Document` — фабрика, а не класс: в аннотации она значит «функция»,
# и проверка типов на этом спотыкалась. Тип документа живёт отдельно.
def configure_docx(document: Any, download_style: dict[str, Any], scale: float) -> None:
    style_colors = download_style["colors"]
    typography = scaled_typography(download_style, scale)
    spacing = download_style["spacing"]
    layout = download_style["layout"]
    section = document.sections[0]
    section.page_width = Mm(210)
    section.page_height = Mm(297)
    page_margin = Inches(layout["pageMargin"])
    section.top_margin = page_margin
    section.bottom_margin = page_margin
    section.left_margin = page_margin
    section.right_margin = page_margin
    section.header_distance = Inches(0)
    section.footer_distance = Inches(0)

    font_name = DOWNLOAD_DOCX_FONT_NAME
    styles = document.styles
    normal = styles["Normal"]
    normal.font.name = font_name
    set_docx_style_font_family(normal, font_name)
    normal.font.size = Pt(typography["body"]["fontSize"])
    normal.font.color.rgb = rgb_color(style_colors["text"])
    normal.paragraph_format.space_after = Pt(0)
    normal.paragraph_format.line_spacing = Pt(typography["body"]["lineHeight"])
    normal.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    set_docx_style_widow_control(normal, enabled=False)

    configure_docx_paragraph_style(
        styles,
        "ResumeTitle",
        font_name,
        typography["title"]["fontSize"],
        rgb_color(style_colors["text"]),
        bold=True,
        line_spacing=typography["title"]["lineHeight"],
        space_after=spacing["titleAfter"],
    )
    configure_docx_paragraph_style(
        styles,
        "ResumeHeadline",
        font_name,
        typography["headline"]["fontSize"],
        rgb_color(style_colors["text"]),
        bold=True,
        line_spacing=typography["headline"]["lineHeight"],
        space_after=spacing["headlineAfter"],
    )
    configure_docx_paragraph_style(
        styles,
        "ResumeContact",
        font_name,
        typography["contact"]["fontSize"],
        rgb_color(style_colors["muted"]),
        line_spacing=typography["contact"]["lineHeight"],
        space_after=spacing["contactAfter"],
    )
    configure_docx_paragraph_style(
        styles,
        "ResumeSummary",
        font_name,
        typography["summary"]["fontSize"],
        rgb_color(style_colors["text"]),
        line_spacing=typography["summary"]["lineHeight"],
        space_after=0,
    )
    configure_docx_paragraph_style(
        styles,
        "ResumeSection",
        font_name,
        typography["section"]["fontSize"],
        rgb_color(style_colors["accent"]),
        bold=True,
        keep_with_next=True,
        line_spacing=typography["section"]["lineHeight"],
        space_before=spacing["sectionBefore"],
        space_after=spacing["sectionAfter"],
    )
    configure_docx_paragraph_style(
        styles,
        "ResumeCompany",
        font_name,
        typography["company"]["fontSize"],
        rgb_color(style_colors["text"]),
        bold=True,
        keep_with_next=True,
        line_spacing=typography["company"]["lineHeight"],
        space_before=spacing["entryBefore"],
        space_after=spacing["entryHeaderAfter"],
    )
    configure_docx_paragraph_style(
        styles,
        "ResumeBody",
        font_name,
        typography["body"]["fontSize"],
        rgb_color(style_colors["text"]),
        line_spacing=typography["body"]["lineHeight"],
        space_after=spacing["paragraphAfter"],
    )
    configure_docx_paragraph_style(
        styles,
        "ResumeSkill",
        font_name,
        typography["body"]["fontSize"],
        rgb_color(style_colors["text"]),
        line_spacing=typography["body"]["lineHeight"],
        space_after=spacing["skillAfter"],
    )
    configure_docx_paragraph_style(
        styles,
        "ResumeBullet",
        font_name,
        typography["bullet"]["fontSize"],
        rgb_color(style_colors["text"]),
        line_spacing=typography["bullet"]["lineHeight"],
        space_after=spacing["bulletAfter"],
        left_indent=0.17,
        first_line_indent=-0.11,
    )


def docx_contact_line(
    paragraph: Any,
    source: dict[str, Any],
    lang: str,
    accent_color: str,
) -> None:
    for index, key in enumerate(contact_keys(source)):
        contact_value_for_lang = contact(source, key, lang)
        if index:
            paragraph.add_run("  |  ")
        # На печати адрес без `https://` (домен и путь, как на сайте), а сама
        # гиперссылка (`href`) сохраняет полный URL со схемой.
        text = contact_link_text(contact_value_for_lang, shorten_web_urls=True)
        href = contact_href(contact_value_for_lang)
        if href:
            add_hyperlink(paragraph, text, href, accent_color)
        else:
            paragraph.add_run(text)


def generate_docx(source: dict[str, Any], lang: str, output_path: Path, scale: float) -> None:
    profile = person(source, lang)
    label_values = labels(source, lang)
    education = section(source, "education", lang)
    skills = section(source, "skills", lang)
    download_style = DOWNLOAD_STYLES
    style_colors = download_style["colors"]
    document = Document()
    configure_docx(document, download_style, scale)
    document.core_properties.title = f"{profile['name']} | {profile['headline']}"
    document.core_properties.author = profile["name"]
    document.core_properties.comments = "generated by scripts/generate_resume_outputs.py"

    document.add_paragraph(profile["name"], style="ResumeTitle")
    contact_paragraph = document.add_paragraph(style="ResumeContact")
    docx_contact_line(
        contact_paragraph,
        source,
        lang,
        style_colors["accent"],
    )
    for fact_line in download_profile_facts(source, lang):
        document.add_paragraph(fact_line, style="ResumeContact")
    document.add_paragraph(profile["role"], style="ResumeHeadline")

    document.add_paragraph(download_section_title(source, lang, "profile").upper(), style="ResumeSection")
    document.add_paragraph(download_summary(profile), style="ResumeBody")

    document.add_paragraph(download_section_title(source, lang, "experience").upper(), style="ResumeSection")
    for item in experience_items(source, lang):
        header = document.add_paragraph(style="ResumeCompany")
        header.paragraph_format.keep_with_next = True
        header.paragraph_format.keep_together = True
        if item.get("url"):
            add_hyperlink(header, item["company"], item["url"], style_colors["accent"], bold=True)
        else:
            company_run = header.add_run(item["company"])
            company_run.bold = True
        header.add_run(f" | {item['role']} | ").bold = True
        muted_rgb = rgb_color(style_colors["muted"])
        meta_pt = DOWNLOAD_STYLES["typography"]["contact"]["fontSize"] * scale
        period_run = header.add_run(format_period(item, label_values, lang))
        period_run.bold = False
        period_run.font.size = Pt(meta_pt)
        period_run.font.color.rgb = muted_rgb
        header.add_run().add_break()
        meta_run = header.add_run(" · ".join(experience_meta_parts(item, lang)))
        meta_run.bold = False
        meta_run.font.size = Pt(meta_pt)
        meta_run.font.color.rgb = muted_rgb

        summary_paragraph = document.add_paragraph(download_summary(item), style="ResumeBody")
        summary_paragraph.paragraph_format.keep_with_next = True
        summary_paragraph.paragraph_format.keep_together = True
        bullets = download_highlights(item)
        for index, bullet in enumerate(bullets):
            bullet_paragraph = document.add_paragraph(f"• {bullet}", style="ResumeBullet")
            bullet_paragraph.paragraph_format.keep_together = True
            bullet_paragraph.paragraph_format.keep_with_next = index < len(bullets) - 1

    document.add_paragraph(download_section_title(source, lang, "projects").upper(), style="ResumeSection")
    for item in download_projects(source, lang):
        paragraph = document.add_paragraph(style="ResumeBody")
        if item.get("url"):
            add_hyperlink(paragraph, item["name"], item["url"], style_colors["accent"], bold=True)
        else:
            paragraph.add_run(item["name"]).bold = True
        paragraph.paragraph_format.keep_together = True
        paragraph.add_run(f": {project_download_text(item)}")

    document.add_paragraph(download_section_title(source, lang, "education").upper(), style="ResumeSection")
    for item in education["items"]:
        paragraph = document.add_paragraph(style="ResumeBody")
        if item.get("url"):
            add_hyperlink(paragraph, item["institution"], item["url"], style_colors["accent"], bold=True)
        else:
            paragraph.add_run(item["institution"]).bold = True
        paragraph.paragraph_format.keep_together = True
        period_run = paragraph.add_run(f" | {education_period_text(item, label_values, lang)}")
        period_run.bold = False
        paragraph.add_run().add_break()
        paragraph.add_run(education_degree_text(item))

    document.add_paragraph(download_section_title(source, lang, "skills").upper(), style="ResumeSection")
    for title, values in download_skill_group_segments(skills["groups"]):
        skills_paragraph = document.add_paragraph(style="ResumeSkill")
        skills_paragraph.add_run(f"{title}: ").bold = True
        skills_paragraph.add_run(values)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(output_path))


def find_font(candidates: list[str]) -> Path | None:
    for candidate in candidates:
        path = Path(candidate)
        if path.exists():
            return path
    fc_match = shutil.which("fc-match")
    if fc_match:
        # fc-match всегда возвращает какой-нибудь шрифт (например DejaVu вместо Arial),
        # поэтому проверяем реальное имя семейства в ответе, а не только код возврата.
        for family in ("Liberation Sans", "DejaVu Sans"):
            result = subprocess.run(
                [fc_match, "-f", "%{file}\n%{family}", family],
                check=False,
                text=True,
                capture_output=True,
            )
            lines = result.stdout.splitlines()
            if result.returncode == 0 and len(lines) >= 2 and family.lower() in lines[1].lower():
                path = Path(lines[0].strip())
                if path.exists():
                    return path
    return None


def env_font_path(name: str) -> Path | None:
    value = os.environ.get(name)
    if not value:
        return None
    path = Path(value).expanduser()
    if not path.exists():
        raise RuntimeError(f"{name} points to a missing font file: {path}")
    return path


@lru_cache(maxsize=1)
def download_font_paths() -> dict[str, str | None]:
    """Пути к шрифту выгрузок. Порядок — от метрик Arial к чему угодно.

    🔴 Порядок здесь решает, влезет ли резюме в две страницы, а расхождение
    между машиной и сборкой ломает деплой МОЛЧА — до тех пор, пока не упрётся в
    потолок страниц. Ровно это и случилось: с 10.08.2026 GitHub Pages падал на
    «Generated RU PDF has 3 pages at minimum scale 0.72», хотя локально всё
    собиралось. Причина — один отсутствующий путь: пакет `fonts-liberation`
    кладёт шрифты в `truetype/liberation/`, а `fonts-liberation2` — в
    `liberation2/`; в списке был только второй, поэтому на раннере Liberation
    не находился и брался DejaVu Sans. DejaVu заметно шире Arial, и русский
    текст переставал помещаться.

    Liberation Sans метрически совместим с Arial — именно поэтому он идёт
    сразу за ним и раньше DejaVu: подмена не меняет вёрстку. DejaVu остаётся
    последним запасом, чтобы сборка не падала вовсе там, где больше ничего нет.
    """
    regular = env_font_path("RESUME_DOWNLOAD_FONT_REGULAR") or find_font([
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/Library/Fonts/Arial.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
        "/usr/share/fonts/liberation-sans/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/Library/Fonts/Arial Unicode.ttf",
    ])
    bold = env_font_path("RESUME_DOWNLOAD_FONT_BOLD") or find_font([
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/Library/Fonts/Arial Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
        "/usr/share/fonts/liberation-sans/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]) or regular
    # Какой шрифт взят — печатаем всегда. Неназванный выбор и был тем, что
    # позволило расхождению прожить девятнадцать дней.
    print(f"Download font: {regular} (bold: {bold})")
    return {
        "regular": regular.resolve().as_uri() if regular else None,
        "bold": bold.resolve().as_uri() if bold else None,
    }


def download_contacts(source: dict[str, Any], lang: str) -> list[dict[str, Any]]:
    items = []
    for key in contact_keys(source):
        contact_value_for_lang = contact(source, key, lang)
        items.append({
            "key": key,
            "text": contact_link_text(contact_value_for_lang, shorten_web_urls=True),
            "href": contact_href(contact_value_for_lang),
        })
    return items


def download_view_model(source: dict[str, Any], lang: str) -> dict[str, Any]:
    profile = person(source, lang)
    label_values = labels(source, lang)
    education = section(source, "education", lang)
    skills = section(source, "skills", lang)
    return {
        "title": f"{profile['name']} | {profile['headline']}",
        "profile": profile,
        "contacts": download_contacts(source, lang),
        "facts": download_profile_facts(source, lang),
        "sections": {
            "profile": {
                "title": download_section_title(source, lang, "profile"),
                "summary": download_summary(profile),
            },
            "experience": {
                "title": download_section_title(source, lang, "experience"),
                "items": [
                    {
                        "company": item["company"],
                        "url": item.get("url"),
                        "iconUri": media_source(item["icon"]).resolve().as_uri() if item.get("icon") else "",
                        "role": item["role"],
                        "period": format_period(item, label_values, lang),
                        "metaTail": " · ".join(experience_meta_parts(item, lang)),
                        "summary": download_summary(item),
                        "highlights": download_highlights(item),
                    }
                    for item in experience_items(source, lang)
                ],
            },
            "projects": {
                "title": download_section_title(source, lang, "projects"),
                "items": [
                    {
                        "name": item["name"],
                        "line": project_download_text(item),
                        "url": item.get("url"),
                    }
                    for item in download_projects(source, lang)
                ],
            },
            "education": {
                "title": download_section_title(source, lang, "education"),
                "items": [
                    {
                        "institution": item["institution"],
                        "url": item.get("url"),
                        "iconUri": media_source(item["icon"]).resolve().as_uri() if item.get("icon") else "",
                        "periodLine": education_period_text(item, label_values, lang),
                        "degreeLine": education_degree_text(item),
                    }
                    for item in education["items"]
                ],
            },
            "skills": {
                "title": download_section_title(source, lang, "skills"),
                "groups": [
                    {"title": title, "values": values}
                    for title, values in download_skill_group_segments(skills["groups"])
                ],
            },
        },
    }


def render_download_html(source: dict[str, Any], lang: str, scale: float) -> str:
    return render_template(
        "resume_download.html.j2",
        lang=lang,
        model=download_view_model(source, lang),
        colors=DOWNLOAD_STYLES["colors"],
        typography=scaled_typography(DOWNLOAD_STYLES, scale),
        layout=DOWNLOAD_STYLES["layout"],
        spacing=DOWNLOAD_STYLES["spacing"],
        font_family=DOWNLOAD_PDF_FONT_FAMILY,
        font_paths=download_font_paths(),
    )


def render_download_pdf_document(source: dict[str, Any], lang: str, scale: float) -> Any:
    return HTML(
        string=render_download_html(source, lang, scale),
        base_url=str(ROOT),
    ).render()


def resolve_download_pdf(source: dict[str, Any], lang: str) -> tuple[float, Any]:
    layout = DOWNLOAD_STYLES["layout"]
    min_scale = layout["minScale"].get(lang, 0.78)
    max_scale = layout["maxScale"].get(lang, 1.2)
    max_pages = layout["maxPages"]

    min_document = render_download_pdf_document(source, lang, min_scale)
    if len(min_document.pages) > max_pages:
        # Причину называем здесь же: почти всегда это не «текста стало больше»,
        # а другой шрифт (см. `download_font_paths`). Без этой подсказки ошибка
        # девятнадцать дней читалась как «резюме разрослось».
        fonts = download_font_paths()
        raise RuntimeError(
            f"Generated {lang.upper()} PDF has {len(min_document.pages)} pages at "
            f"minimum scale {min_scale:.2f}; target is {max_pages} pages. "
            f"Font in use: {fonts['regular']}. If this is not an Arial-metric "
            f"font (Arial, Liberation Sans), the layout will differ from the "
            f"reference build — install fonts-liberation or set "
            f"RESUME_DOWNLOAD_FONT_REGULAR/BOLD."
        )

    max_document = render_download_pdf_document(source, lang, max_scale)
    if len(max_document.pages) <= max_pages:
        return max_scale, max_document

    lower = min_scale
    upper = max_scale
    best_scale = min_scale
    for _ in range(layout["scaleSearchIterations"]):
        scale = round((lower + upper) / 2, 4)
        document = render_download_pdf_document(source, lang, scale)
        if len(document.pages) <= max_pages:
            lower = scale
            best_scale = scale
        else:
            upper = scale

    scale = max(min_scale, round(best_scale - layout["scaleSafetyMargin"], 4))
    document = render_download_pdf_document(source, lang, scale)
    while len(document.pages) > max_pages and scale > min_scale:
        scale = max(min_scale, round(scale - layout["scaleSafetyMargin"], 4))
        document = render_download_pdf_document(source, lang, scale)
    return scale, document


def generate_pdf(source: dict[str, Any], lang: str, output_path: Path) -> float:
    """Собрать PDF выгрузки. Возвращает подобранный масштаб.

    `pdf_tags=True` — не косметика. Без него PDF это набор кусков текста с
    координатами: порядок чтения и роли блоков («заголовок», «пункт списка»)
    извлекатель домысливает по зазорам, и ровно на этом домысле уже рвался
    заголовок места работы. Тегированный файл несёт дерево структуры явно, и
    парсеры на PDFBox читают именно его. Замер 21.08.2026: до правки `pdfinfo`
    отвечал `Tagged: no` на обоих файлах; после — `Tagged: yes`, а извлечённый
    текст, число страниц и размер не изменились.

    Опция появилась в WeasyPrint 61 (в `.venv` и в CI ставится последняя).
    Сторож — `scripts/test_resume_ats.py::test_generated_pdf_is_tagged`.
    """
    scale, document = resolve_download_pdf(source, lang)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    document.write_pdf(str(output_path), pdf_tags=True)
    return scale


def link_target_attributes(href: str | None) -> str:
    if not href:
        return ""
    if href.startswith(("mailto:", "tel:")):
        return ""
    return ' target="_blank" rel="noopener noreferrer"'


_SVG_OPEN_RE = re.compile(r"<svg\b")


def inline_icon(file_name: str, css_class: str = "") -> str:
    """Одноцветная иконка прямо в разметке — чтобы работал `currentColor`.

    Через `<img>` не выйдет: у картинки свой документ, и `color` страницы
    внутрь него не проникает. Иконка всегда декоративная: рядом с ней стоит
    текст, который её и называет, поэтому `aria-hidden` и `focusable="false"`
    (в IE/Edge старых версий svg попадал в обход по Tab).
    """
    body = (MEDIA_ROOT / file_name).read_text(encoding="utf-8").strip()
    attrs = ' aria-hidden="true" focusable="false"'
    if css_class:
        attrs += f' class="{html_attr(css_class)}"'
    return _SVG_OPEN_RE.sub(f"<svg{attrs}", body, count=1)


def render_icon(
    file_name: str,
    css_class: str = "",
    *,
    theme: str = "light",
    alt: str = "",
    hidden: bool = True,
) -> str:
    if file_name in INLINE_ICONS:
        return inline_icon(file_name, css_class)
    class_attr = f' class="{html_attr(css_class)}"' if css_class else ""
    aria = ' aria-hidden="true"' if hidden else ""
    data_media = f' data-media="{html_attr(file_name)}"' if file_name in THEMED_MEDIA_FILES else ""
    themed_prefix = f"{theme}/" if data_media else ""
    return (
        f'<img src="{html_attr(public_media_path(themed_prefix + file_name))}"{data_media}'
        f'{class_attr} alt="{html_attr(alt)}"{aria} />'
    )


def render_panel_icon(file_name: str) -> str:
    return f'<span class="panel-icon">{render_icon(file_name)}</span>'


def render_language_switch(source: dict[str, Any], lang: str) -> str:
    links = []
    for item_lang in source["languages"]:
        active = ' class="active"' if item_lang == lang else ""
        # Это ссылка, а не кнопка: aria-pressed на <a> недопустим, текущую
        # страницу в наборе ссылок помечают через aria-current.
        current = ' aria-current="page"' if item_lang == lang else ""
        path = relative_public_path(page_path(item_lang))
        links.append(
            f'<a href="{html_attr(path)}" hreflang="{html_attr(item_lang)}" data-lang-switch="{html_attr(item_lang)}" '
            f'data-lang-switch-url="{html_attr(path)}"{current}{active}>'
            f"{html_text(item_lang.upper())}</a>"
        )
    return "\n          ".join(links)


SITE_CONTACT_LABELS = {
    "linkedin": "LinkedIn",
    "github": "GitHub",
    "telegram": "Telegram",
}


def render_contact_link(key: str, contact_data: dict[str, str], theme: str = "light") -> str:
    href = contact_href(contact_data) or ""
    label = SITE_CONTACT_LABELS.get(key) or contact_link_text(contact_data)
    value = contact_value(contact_data)
    target = link_target_attributes(href)
    return (
        f'<a id="hero-{html_attr(key)}" class="action-link" href="{html_attr(href)}"{target} '
        f'title="{html_attr(value)}" data-analytics-contact="true" '
        f'data-analytics-label="{html_attr(key.title())}" data-analytics-section="contacts">'
        f'{render_icon(contact_data.get("icon", ""), theme=theme) if contact_data.get("icon") else ""}'
        f"<span>{html_text(label)}</span></a>"
    )


def render_facts(items: list[dict[str, Any]]) -> str:
    cards = []
    for item in items:
        lines = [
            '<article class="fact-item">',
            '  <div class="fact-heading">',
            f'    {render_icon(item["icon"], css_class="fact-icon")}',
            f'    <p class="fact-label">{html_text(item["label"])}</p>',
            "  </div>",
            '  <p class="fact-value">',
        ]
        value_lines = [line.strip() for line in str(item["value"]).splitlines() if line.strip()]
        if len(value_lines) > 1:
            lines.extend(f'    <span class="fact-value-line">{html_text(line)}</span>' for line in value_lines)
        else:
            lines.append(f"    {html_text(item['value'])}")
        lines.extend(["  </p>", "</article>"])
        cards.append("\n".join(lines))
    return "\n          ".join(cards)


def render_stack(items: list[str], css_class: str = "stack-chip") -> str:
    return "".join(f'<span class="{css_class}">{html_text(item)}</span>' for item in items)


_UID_SEQ = 0


def next_uid(prefix: str) -> str:
    global _UID_SEQ
    _UID_SEQ += 1
    return f"{prefix}-{_UID_SEQ}"


CHEVRON_SVG = (
    '<svg viewBox="0 0 20 20" width="18" height="18" fill="none" aria-hidden="true">'
    '<path d="m5 7.5 5 5 5-5" stroke="currentColor" stroke-width="1.8" '
    'stroke-linecap="round" stroke-linejoin="round"/></svg>'
)


def link_label_with_icon(text: str, link_icon_html: str) -> str:
    """Текст ссылки + иконка: последнее слово и иконка в одном nowrap `.link-tail`."""
    stripped = text.strip()
    if " " in stripped:
        head, tail = stripped.rsplit(" ", 1)
        return f"{html_text(head)} <span class=\"link-tail\">{html_text(tail)}{link_icon_html}</span>"
    return f'<span class="link-tail">{html_text(stripped)}{link_icon_html}</span>'


def render_company_icon(file_name: str | None) -> str:
    """Логотип без белой плашки: прозрачный фон, при наличии — вариант для тёмной темы.

    Подмена светлого/тёмного варианта делается чистым CSS через `data-theme`
    на `<html>`: срабатывает до первой отрисовки (тему ставит скрипт в `<head>`),
    без мигания и без JS. В PDF уходит базовый файл `item["icon"]`.
    """
    if not file_name:
        return ""
    light_src = public_media_path(file_name)
    if (MEDIA_ROOT / "dark" / file_name).exists():
        return (
            f'<span class="company-logo">'
            f'<img class="company-icon company-icon-light" src="{html_attr(light_src)}" alt="" aria-hidden="true" />'
            f'<img class="company-icon company-icon-dark" src="{html_attr(public_media_path("dark/" + file_name))}" alt="" aria-hidden="true" />'
            f'</span>'
        )
    return f'<img class="company-icon" src="{html_attr(light_src)}" alt="" aria-hidden="true" />'


def render_expand(
    content_html: str,
    *,
    label: str,
    context_name: str,
    css_class: str = "",
    peek: int = 84,
) -> str:
    """Раскрытие без прямоугольной кнопки: замутнённый край контента и стрелка.

    Без JS весь текст виден сразу (CSS `html:not(.js)` отключает обрезку и прячет
    кнопку), поэтому контент доступен парсерам и скринридерам. С JS высотой
    управляет `app.js` (`setupExpands`) с прерываемой WAAPI-анимацией.
    """
    uid = next_uid("expand")
    aria_label = f"{context_name}: {label}" if context_name else label
    classes = f"expand {css_class}".strip()
    return (
        f'<div class="{html_attr(classes)}" data-expand data-peek="{peek}">'
        f'<div class="expand-viewport">'
        f'<div class="expand-body" id="{uid}" role="region" aria-label="{html_attr(aria_label)}">'
        f'<div class="expand-inner">{content_html}</div></div>'
        f'<div class="expand-frost" aria-hidden="true"></div>'
        f'</div>'
        f'<button type="button" class="expand-toggle" aria-expanded="false" '
        f'aria-controls="{uid}" aria-label="{html_attr(aria_label)}">'
        f'<span class="expand-arrow" aria-hidden="true">{CHEVRON_SVG}</span>'
        f'</button></div>'
    )


def render_tabs(panels: list[tuple[str, str]], *, label: str, css_class: str = "") -> str:
    """Вкладки по ARIA APG с прогрессивным улучшением: без JS видны все панели."""
    uid = next_uid("tabs")
    buttons: list[str] = []
    panel_blocks: list[str] = []
    for index, (tab_label, inner_html) in enumerate(panels):
        active = index == 0
        selected = "true" if active else "false"
        tab_index = "0" if active else "-1"
        buttons.append(
            f'<button type="button" class="tab-button" role="tab" '
            f'id="{uid}-tab-{index}" aria-controls="{uid}-panel-{index}" '
            f'aria-selected="{selected}" tabindex="{tab_index}">{html_text(tab_label)}</button>'
        )
        panel_blocks.append(
            f'<div class="tab-panel" role="tabpanel" id="{uid}-panel-{index}" '
            f'aria-labelledby="{uid}-tab-{index}">'
            f'<h3 class="tab-panel-heading">{html_text(tab_label)}</h3>'
            f'{inner_html}</div>'
        )
    classes = f"tabs {css_class}".strip()
    return (
        f'<div class="{html_attr(classes)}" data-tabs>'
        f'<div class="tab-list" role="tablist" aria-label="{html_attr(label)}">'
        f'{"".join(buttons)}</div>'
        f'{"".join(panel_blocks)}</div>'
    )


def render_experience(section_data: dict[str, Any], labels_data: dict[str, str], lang: str) -> str:
    """Сайт: основной опыт и дополнительный опыт разделены однозначными вкладками."""
    ordered = sorted(
        section_data["items"],
        key=lambda value: resume_date_upper_bound(value["startDate"]) or date.min,
        reverse=True,
    )
    main_items = [item for item in ordered if not item.get("skipDownloads")]
    extra_items = [item for item in ordered if item.get("skipDownloads")]
    details_label = section_data.get("detailsLabel") or "Details"
    link_icon = render_icon("external-link.svg", css_class="link-icon")

    def ul_lines(values: list[str]) -> str:
        body = "\n".join(f"          <li>{html_text(b)}</li>" for b in values)
        return f'<ul class="timeline-list">\n{body}\n        </ul>'

    def article_html(item: dict[str, Any], *, compact: bool) -> str:
        company_name = item["company"]
        company_icon = render_company_icon(item.get("icon"))
        if item.get("url"):
            company_html = (
                f'<a class="company-link" href="{html_attr(item["url"])}" target="_blank" '
                f'rel="noopener noreferrer">{company_icon}'
                f'<span class="company-link-text">{link_label_with_icon(company_name, link_icon)}</span></a>'
            )
        else:
            company_html = (
                f'<span class="company-heading">{company_icon}'
                f'<span class="company-static">{html_text(company_name)}</span></span>'
            )

        bullets = item["highlights"]
        visible = bullets if compact else bullets[:4]
        rest = [] if compact else bullets[4:]
        highlights_block = ul_lines(visible)
        if rest:
            highlights_block += render_expand(
                ul_lines(rest),
                label=details_label,
                context_name=f"{company_name} {item['role']}",
                css_class="experience-expand",
            )

        meta_line = f'{format_period(item, labels_data, lang)} · {item["location"]}'
        return f"""<article class="timeline-item">
        <div class="timeline-company-row">
          <div class="timeline-company-main">{company_html}</div>
        </div>
        <h3 class="timeline-role">{html_text(item["role"])}</h3>
        <p class="timeline-meta">{html_text(meta_line)}</p>
        <p class="timeline-intro">{html_text(item["summary"])}</p>
        {highlights_block}
        <div class="stack-list">{render_stack(item["stack"])}</div>
      </article>"""

    main_timeline = '<div class="timeline">' + "\n      ".join(
        article_html(item, compact=False) for item in main_items
    ) + "</div>"
    if not extra_items:
        return main_timeline
    extra_lead = section_data.get("extraTabLead") or ""
    extra_panel = (
        f'<p class="tab-lead">{html_text(extra_lead)}</p>' if extra_lead else ""
    ) + '<div class="timeline">' + "\n      ".join(
        article_html(item, compact=True) for item in extra_items
    ) + "</div>"
    return render_tabs(
        [
            (section_data["mainTabLabel"], main_timeline),
            (section_data["extraTabLabel"], extra_panel),
        ],
        label=section_data["title"],
        css_class="experience-tabs",
    )


def estimate_project_weight(item: dict[str, Any]) -> float:
    """Оценка относительной высоты карточки для баланса колонок (без браузера)."""
    weight = 160.0 + len(str(item.get("summary", ""))) * 0.08
    weight += sum(len(str(b)) for b in item.get("highlights", [])) * 0.05
    weight += sum(len(str(s)) for s in item.get("stack", [])) * 0.35
    if item.get("media"):
        weight += 310.0
    return weight


def partition_project_columns(items: list[dict[str, Any]], columns: int = 2) -> list[list[dict[str, Any]]]:
    """Детерминированный LPT-баланс карточек по столбцам (наименьшая сумма весов растёт последней)."""
    buckets: list[list[dict[str, Any]]] = [[] for _ in range(columns)]
    loads = [0.0] * columns
    indexed = sorted(
        enumerate(items),
        key=lambda pair: (-estimate_project_weight(pair[1]), pair[0]),
    )
    for original_index, item in indexed:
        target = min(range(columns), key=lambda c: (loads[c], c))
        buckets[target].append(item)
        loads[target] += estimate_project_weight(item)
    # Порядок внутри колонки — исходный (стабильное чтение сверху вниз)
    for bucket in buckets:
        bucket.sort(key=lambda it: next(i for i, orig in enumerate(items) if orig is it))
    return buckets


def render_projects(section_data: dict[str, Any]) -> str:
    """Карточки «Моих проектов» в двух сбалансированных столбцах: весь текст виден сразу."""
    link_icon = render_icon("external-link.svg", css_class="link-icon")
    site_items = [item for item in section_data["items"] if not item.get("downloadOnly")]
    columns = partition_project_columns(site_items, columns=2)

    def card_html(item: dict[str, Any]) -> str:
        name = item["name"]
        meta_parts = []
        if item.get("period"):
            meta_parts.append(html_text(item["period"]))
        if item.get("note"):
            meta_parts.append(html_text(item["note"]))
        period = f'<p class="project-meta">{" · ".join(meta_parts)}</p>' if meta_parts else ""

        if item.get("url"):
            name_block = (
                f'<h3 class="project-name"><a class="project-title-link" '
                f'href="{html_attr(item["url"])}" target="_blank" rel="noopener noreferrer" '
                f'data-analytics-goal="project_click" data-analytics-section="projects">'
                f'{link_label_with_icon(name, link_icon)}</a></h3>'
            )
        else:
            name_block = f'<h3 class="project-name">{html_text(name)}</h3>'

        highlights = item.get("highlights", [])
        highlights_block = (
            '<ul class="project-highlights">\n'
            + "\n".join(f"          <li>{html_text(bullet)}</li>" for bullet in highlights)
            + "\n        </ul>"
            if highlights
            else ""
        )
        media = item.get("media")
        thumb_html = ""
        if media:
            picture = responsive_picture_html(
                media["src"],
                css_class="project-media-thumb-img",
                alt=media["alt"],
                sizes="(max-width: 760px) 92vw, 470px",
            )
            full_src = public_media_path(media["src"])
            thumb_html = (
                f'<a class="project-media-thumb" href="{html_attr(full_src)}" target="_blank" '
                f'rel="noopener" aria-label="{html_attr(media["alt"])}" title="{html_attr(media["alt"])}">'
                f'{picture}</a>'
            )

        return f"""<article class="project-card">
        {name_block}
        {period}
        <p class="project-summary">{html_text(item["summary"])}</p>
        {highlights_block}
        {thumb_html}
        <div class="stack-list">{render_stack(item["stack"])}</div>
      </article>"""

    col_blocks = [
        '<div class="projects-col">\n' + "\n".join(card_html(item) for item in col) + "\n</div>"
        for col in columns
        if col
    ]
    return "\n      ".join(col_blocks)


def render_education(section_data: dict[str, Any], labels_data: dict[str, str], lang: str) -> str:
    """На сайте ступени одного вуза собираются в одну карточку с общей шапкой-ссылкой."""
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for item in section_data["items"]:
        key = (str(item["institution"]), str(item.get("url") or ""), str(item.get("icon") or ""))
        groups.setdefault(key, []).append(item)

    link_icon = render_icon("external-link.svg", css_class="link-icon")
    cards = []
    for group_items in groups.values():
        first = group_items[0]
        icon = render_company_icon(first.get("icon"))
        institution_name = first["institution"]
        if first.get("url"):
            heading_inner = (
                f'<a class="company-link" href="{html_attr(first["url"])}" target="_blank" '
                f'rel="noopener noreferrer">{icon}'
                f'<span class="company-link-text">{link_label_with_icon(institution_name, link_icon)}</span></a>'
            )
        else:
            heading_inner = (
                f'<span class="company-heading">{icon}'
                f'<span class="company-static">{html_text(institution_name)}</span></span>'
            )
        programs = "\n".join(
            f"""<li class="education-program">
          <p class="education-degree">{html_text(item["degree"])}</p>
          <p class="education-meta">{html_text(format_education_period(item, labels_data, lang))}</p>
        </li>"""
            for item in group_items
        )
        cards.append(
            f"""<article class="education-item">
        <h3 class="education-heading">{heading_inner}</h3>
        <ul class="education-programs">
        {programs}
        </ul>
      </article>"""
        )
    return "\n      ".join(cards)


def render_strengths(cards: list[dict[str, str]]) -> str:
    return "\n          ".join(
        f'<article class="strength-card"><h3>{html_text(card["title"])}</h3><p>{html_text(card["body"])}</p></article>'
        for card in cards
    )


def is_spoken_skill_group(title: str) -> bool:
    lowered = title.lower()
    return "spoken" in lowered or "разговорн" in lowered


def render_skills(groups: list[dict[str, Any]]) -> str:
    cards = []
    for group in groups:
        items = "".join(f'<span class="skill-item">{html_text(item)}</span>' for item in group["items"])
        css_class = "skill-card skill-card-wide" if is_spoken_skill_group(str(group["title"])) else "skill-card"
        cards.append(
            f'<article class="{css_class}"><h3>{html_text(group["title"])}</h3>'
            f'<div class="skill-items">{items}</div></article>'
        )
    return "\n          ".join(cards)


def render_preferences(preferences: dict[str, Any]) -> str:
    panels = []
    for group in preferences["groups"]:
        lis = "\n".join(f"<li>{html_text(item)}</li>" for item in group["items"])
        panels.append((group["label"], f'<ul class="preferences-list">\n{lis}\n</ul>'))
    return render_tabs(panels, label=preferences["title"], css_class="preferences-tabs")


def render_metrics(metrics: list[dict[str, Any]]) -> str:
    items = "".join(
        f'<div class="metric"><span class="metric-value">{html_text(item["value"])}</span>'
        f'<span class="metric-label">{html_text(item["label"])}</span></div>'
        for item in metrics
    )
    return items


def render_resume_actions(source: dict[str, Any], lang: str) -> str:
    file_names = download_file_names(source)
    labels_data = localized_tree(source["siteUi"]["resumeDownloads"]["labels"], lang, source["languages"])
    return f"""<a id="resume-pdf" class="resume-button resume-button-primary" href="{html_attr(download_path(lang, file_names['pdf']))}" download="{html_attr(file_names['pdf'])}" data-analytics-goal="resume_download_click" data-analytics-label="PDF resume" data-analytics-section="resume">
          {render_icon("download.svg")}
          <span>{html_text(labels_data["pdf"])}</span>
        </a>
        <a id="resume-docx" class="resume-button" href="{html_attr(download_path(lang, file_names['docx']))}" download="{html_attr(file_names['docx'])}" data-analytics-goal="resume_download_click" data-analytics-label="DOCX resume" data-analytics-section="resume">
          <span>{html_text(labels_data["docx"])}</span>
        </a>
        <a id="resume-txt" class="resume-button" href="{html_attr(download_path(lang, file_names['txt']))}" download="{html_attr(file_names['txt'])}" data-analytics-goal="resume_download_click" data-analytics-label="TXT resume" data-analytics-section="resume">
          <span>{html_text(labels_data["txt"])}</span>
        </a>"""


def json_ld_knows_about(data: dict[str, Any]) -> list[str]:
    """Ключевые навыки для `knowsAbout` — то, что читает и поиск, и LLM-парсер.

    Берутся группы навыков, кроме разговорных языков («Spoken languages» /
    «Разговорные языки» — группа Programming Languages при этом сохраняется).
    Пояснения в скобках убираются, чтобы список оставался набором ключевых слов.
    """
    keywords: list[str] = []
    for group in data["skills"]["groups"]:
        if is_spoken_skill_group(str(group["title"])):
            continue
        for item in group["items"]:
            keyword = re.sub(r"\s*\([^)]*\)", "", item).strip()
            if keyword and keyword not in keywords:
                keywords.append(keyword)
    return keywords


def json_ld(source: dict[str, Any], data: dict[str, Any], lang: str, canonical_url: str) -> str:
    contacts = data["contacts"]
    same_as = [
        contact_value(contacts[key])
        for key in ("linkedin", "github", "telegram", "website")
        if key in contacts and is_web_url(contact_value(contacts[key]))
    ]
    person_id = f"{canonical_url}#person"
    person_node = {
        "@type": "Person",
        "@id": person_id,
        "name": data["person"]["name"],
        "jobTitle": data["person"]["headline"],
        "description": data["person"]["role"],
        "url": contact_value(contacts["website"]),
        "email": contact_value(contacts["email"]),
        "image": absolute_site_url(source, public_media_path(data["person"]["photo"]["src"])),
        "sameAs": same_as,
        "knowsAbout": json_ld_knows_about(data),
    }
    profile_node = {
        "@type": "ProfilePage",
        "@id": f"{canonical_url}#profile",
        "url": canonical_url,
        "name": f"{data['person']['name']} | {data['person']['headline']}",
        "inLanguage": lang,
        "about": {"@id": person_id},
        "mainEntity": {"@id": person_id},
    }
    return json.dumps({"@context": "https://schema.org", "@graph": [person_node, profile_node]}, ensure_ascii=False)


def script_json(value: str) -> str:
    return value.replace("<", "\\u003C").replace("</", "<\\/")


def safe_html(value: str) -> Markup:
    return Markup(value)


# Токены, которые нельзя разрывать переносом строки: слова с дефисом внутри и
# адреса. Дефис — потому, что перенос по нему НЕОБРАТИМ для читателя-парсера:
# извлекатель PDF считает висячий дефис знаком переноса и склеивает половинки
# («Telegram-оповещения» → «telegramоповещения», «AI-assisted» → «aiassisted»).
# Адрес — потому, что `overflow-wrap: break-word` рвёт его в любом месте, и в
# тексте вместо ссылки остаются два огрызка.
_UNBREAKABLE_TOKEN = re.compile(
    r"\S*(?:[0-9A-Za-zА-Яа-яЁё][-/][0-9A-Za-zА-Яа-яЁё]|https?://)\S*"
)


def keep_token_whole(value: Any) -> Markup:
    """Обернуть неразрывные токены в `<span class="nobreak">`.

    Почему так, а не иначе. `word-break: keep-all` в WeasyPrint 69.0 перенос по
    дефису НЕ убирает (проверено 21.08.2026). Неразрывный дефис U+2011 убирает,
    но вносит не-ASCII символ ровно в тот текст, ради машинной читаемости
    которого всё и делается. Переписать конкретные фразы — лечение одного
    случая: замер показал, что после первой же правки вёрстки склеек стало не
    одна, а четыре, потому что точка переноса сдвинулась. Общий механизм —
    единственное, что закрывает класс, а не случай.
    """
    escaped = html.escape(str(value))
    wrapped = _UNBREAKABLE_TOKEN.sub(
        lambda match: f'<span class="nobreak">{match.group(0)}</span>', escaped)
    wrapped = wrapped.replace("Protocol Buffers", '<span class="nobreak">Protocol Buffers</span>')
    wrapped = re.sub(r"\([^()]*(?:repository|репозиторий)\)", r'<span class="nobreak">\g<0></span>', wrapped)
    return Markup(wrapped)


@lru_cache(maxsize=1)
def template_environment() -> Environment:
    environment = Environment(
        loader=FileSystemLoader(TEMPLATE_ROOT),
        autoescape=select_autoescape(("html", "j2")),
        keep_trailing_newline=True,
    )
    environment.filters["nobreak"] = keep_token_whole
    return environment


def render_template(template_name: str, **context: Any) -> str:
    return template_environment().get_template(template_name).render(**context)


def alternate_links_html(source: dict[str, Any]) -> str:
    links = [
        f'    <link rel="alternate" hreflang="{item_lang}" href="{html_attr(page_url(source, item_lang))}" />'
        for item_lang in source["languages"]
    ]
    links.append(
        f'    <link rel="alternate" hreflang="x-default" href="{html_attr(page_url(source, source["defaultLanguage"]))}" />'
    )
    return "\n".join(links)


def generate_root_resolver_html(source: dict[str, Any]) -> str:
    default_lang = source["defaultLanguage"]
    data = localized_tree(source, default_lang, source["languages"])
    title = f"{data['person']['name']} - {data['siteUi']['navResume']}"
    og_title = f"{data['person']['name']} | {data['person']['headline']}"
    page_paths = {lang: relative_public_path(page_path(lang), depth=0) for lang in source["languages"]}
    language_links = [{"code": lang.upper(), "path": page_paths[lang]} for lang in source["languages"]]
    return render_template(
        "root_resolver.html.j2",
        default_lang=default_lang,
        description=data["person"]["role"],
        og_title=og_title,
        site_host=site_host(source),
        root_url=absolute_site_url(source, "/"),
        cover_url=absolute_site_url(source, cover_image_path(default_lang)),
        canonical_url=page_url(source, default_lang),
        alternate_links=safe_html(alternate_links_html(source)),
        title=title,
        pages_json=safe_html(script_json(json.dumps(page_paths, ensure_ascii=False, sort_keys=True))),
        default_lang_json=safe_html(script_json(json.dumps(default_lang))),
        language_storage_key_json=safe_html(script_json(json.dumps(LANGUAGE_STORAGE_KEY))),
        default_path=page_paths[default_lang],
        language_links=language_links,
    )


def cover_image_path(lang: str) -> str:
    return SITE_COVER_IMAGE_TEMPLATE.format(lang=lang)


def generate_sitemap_xml(source: dict[str, Any]) -> str:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
        'xmlns:xhtml="http://www.w3.org/1999/xhtml">',
    ]
    alternates = "\n".join(
        f'      <xhtml:link rel="alternate" hreflang="{html_attr(lang)}" href="{html_attr(page_url(source, lang))}"/>'
        for lang in source["languages"]
    ) + f'\n      <xhtml:link rel="alternate" hreflang="x-default" href="{html_attr(page_url(source, source["defaultLanguage"]))}"/>'
    for lang in source["languages"]:
        lines.append("  <url>")
        lines.append(f"    <loc>{html_text(page_url(source, lang))}</loc>")
        lines.append(alternates)
        lines.append("  </url>")
    lines.append("</urlset>")
    return "\n".join(lines) + "\n"


def generate_robots_txt(source: dict[str, Any]) -> str:
    return (
        "User-agent: *\n"
        "Allow: /\n"
        f"Sitemap: {absolute_site_url(source, '/sitemap.xml')}\n"
    )


def generate_site_html(source: dict[str, Any], lang: str) -> str:
    global _UID_SEQ
    _UID_SEQ = 0
    data = localized_tree(source, lang, source["languages"])
    site_ui = source["siteUi"]
    profile = data["person"]
    labels_data = data["resumeLabels"]
    title = f"{profile['name']} | {profile['headline']}"
    canonical_url = page_url(source, lang)
    cover_url = absolute_site_url(source, cover_image_path(lang))
    theme_labels = localized_tree(site_ui["theme"], lang, source["languages"])
    description = profile["role"]
    og_locale = "ru_RU" if lang == "ru" else "en_US"
    hero_style = ""
    if profile["photo"].get("position"):
        hero_style += f"object-position: {profile['photo']['position']};"
    if profile["photo"].get("filter"):
        hero_style += f"--photo-filter: {profile['photo']['filter']};"
    hero_sizes = "(max-width: 420px) 64px, (max-width: 900px) 84px, 192px"
    footer_text = localized_tree(site_ui["footer"], lang, source["languages"]).replace(
        "{year}", str(date.today().year)
    ).replace("{name}", profile["name"])
    contact_links = "\n              ".join(
        render_contact_link(key, data["contacts"][key])
        for key in ("email", "linkedin", "github", "telegram")
    )

    def nav_label(key: str) -> str:
        return localized_tree(site_ui[key], lang, source["languages"])

    return render_template(
        "resume_page.html.j2",
        lang=lang,
        canonical_path=page_path(lang),
        description=description,
        canonical_url=canonical_url,
        alternate_links=safe_html(alternate_links_html(source)),
        cover_url=cover_url,
        hero_preload_href=responsive_variant_path(
            profile["photo"]["src"],
            HERO_PRELOAD_WIDTH,
            HERO_PRELOAD_FORMAT,
        ),
        hero_preload_srcset=responsive_srcset(
            profile["photo"]["src"],
            HERO_PRELOAD_FORMAT,
        ),
        hero_sizes=hero_sizes,
        og_locale=og_locale,
        site_host=site_host(source),
        title=title,
        json_ld_json=safe_html(script_json(json_ld(source, data, lang, canonical_url))),
        embedded_resume_data_json=safe_html(
            script_json(
                json.dumps(runtime_page_data(source, lang), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            )
        ),
        yandex_metrika_id=YANDEX_METRIKA_ID,
        yandex_metrika_origin=YANDEX_METRIKA_ORIGIN,
        theme_preload_script=safe_html(theme_preload_script()),
        lang_switcher_label=localized_tree(site_ui["langSwitcherLabel"], lang, source["languages"]),
        language_switch=safe_html(render_language_switch(source, lang)),
        nav_label=localized_tree(site_ui["navLabel"], lang, source["languages"]),
        skip_to_content=localized_tree(site_ui["skipToContent"], lang, source["languages"]),
        brand_name=profile["name"],
        nav_projects=nav_label("navProjects"),
        nav_experience=nav_label("navExperience"),
        nav_education=nav_label("navEducation"),
        nav_skills=nav_label("navSkills"),
        nav_about=nav_label("navAbout"),
        resume_downloads_title=localized_tree(site_ui["resumeDownloads"]["title"], lang, source["languages"]),
        experience_title=data["experience"]["title"],
        education_title=data["education"]["title"],
        strengths_title=data["strengths"]["title"],
        skills_title=data["skills"]["title"],
        theme_switcher_label=theme_labels["switcherLabel"],
        theme_to_light=theme_labels["toLight"],
        theme_to_dark=theme_labels["toDark"],
        sun_icon=safe_html(render_icon("sun.svg")),
        moon_icon=safe_html(render_icon("moon.svg")),
        headline=profile["headline"],
        person_name=profile["name"],
        role=profile["role"],
        summary=profile["summary"],
        metrics=safe_html(render_metrics(profile.get("metrics", []))),
        contact_links=safe_html(contact_links),
        hero_photo=safe_html(
            responsive_picture_html(
                profile["photo"]["src"],
                css_class="hero-photo",
                alt=profile["photo"]["caption"],
                sizes=hero_sizes,
                loading="eager",
                fetchpriority="high",
                image_id="hero-photo",
                style=hero_style or None,
            )
        ),
        facts=safe_html(render_facts(profile["facts"])),
        resume_actions=safe_html(render_resume_actions(source, lang)),
        briefcase_panel_icon=safe_html(render_panel_icon("briefcase.svg")),
        experience_items=safe_html(render_experience(data["experience"], labels_data, lang)),
        code_panel_icon=safe_html(render_panel_icon("code.svg")),
        projects_title=data["projects"]["title"],
        projects_subtitle=data["projects"]["subtitle"],
        projects_profile_url=contact_value(contact(source, "github", lang)) if "github" in source["contacts"] else "",
        projects_repo_label=data["projects"].get("repoLabel", "GitHub"),
        external_link_icon=safe_html(render_icon("external-link.svg", css_class="link-icon")),
        projects_items=safe_html(render_projects(data["projects"])),
        education_panel_icon=safe_html(render_panel_icon("education.svg")),
        education_subtitle=data["education"]["subtitle"],
        education_items=safe_html(render_education(data["education"], labels_data, lang)),
        star_panel_icon=safe_html(render_panel_icon("star.svg")),
        strengths_subtitle=data["strengths"]["subtitle"],
        strengths_cards=safe_html(render_strengths(data["strengths"]["cards"])),
        layers_panel_icon=safe_html(render_panel_icon("layers.svg")),
        skills_groups=safe_html(render_skills(data["skills"]["groups"])),
        preferences_title=data["preferences"]["title"],
        preferences_block=safe_html(render_preferences(data["preferences"])),
        footer_text=footer_text,
    )


def write_static_site(source: dict[str, Any], output_root: Path) -> None:
    output_root.mkdir(parents=True, exist_ok=True)
    (output_root / "index.html").write_text(generate_root_resolver_html(source), encoding="utf-8")
    (output_root / "sitemap.xml").write_text(generate_sitemap_xml(source), encoding="utf-8")
    (output_root / "robots.txt").write_text(generate_robots_txt(source), encoding="utf-8")
    for lang in source["languages"]:
        lang_dir = output_root / lang
        lang_dir.mkdir(parents=True, exist_ok=True)
        (lang_dir / "index.html").write_text(generate_site_html(source, lang), encoding="utf-8")


def generate_outputs(
    source: dict[str, Any],
    output_root: Path,
) -> None:
    generate_responsive_media(source)
    write_static_site(source, output_root)
    file_names = download_file_names(source)
    for lang in source["languages"]:
        lang_dir = output_root / lang
        generate_txt(source, lang, lang_dir / file_names["txt"])
        download_scale = generate_pdf(source, lang, lang_dir / file_names["pdf"])
        docx_scale = download_scale * DOWNLOAD_STYLES["layout"]["docxScaleAdjustment"].get(lang, 1.0)
        generate_docx(source, lang, lang_dir / file_names["docx"], docx_scale)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "resume/resume.yaml")
    parser.add_argument("--output-root", type=Path, default=ROOT)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    data = load_data(args.data)
    generate_outputs(data, args.output_root)
    print("Resume outputs generated successfully.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # pragma: no cover - keeps CI/local failures readable.
        print(f"Resume generation failed: {exc}", file=sys.stderr)
        raise
