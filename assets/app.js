const SUPPORTED_THEMES = ["light", "dark"];
const APP_SCRIPT_URL = detectAppScriptUrl();
const SITE_BASE_PATH = detectSiteBasePath(APP_SCRIPT_URL);
const ASSET_ROOT = `${SITE_BASE_PATH.replace(/\/$/, "")}/assets`;
const MEDIA_ROOT = `${ASSET_ROOT}/media`;

let SITE_URL = normalizeSiteUrl(window.location.origin);
let THEMED_MEDIA_FILES = new Set();
// Приходят из данных страницы. Те же ключи читают встроенный в <head> скрипт
// (тема) и корневой резолвер языка, поэтому единственный экземпляр каждого —
// константа в генераторе. Копий здесь быть не должно.
let THEME_STORAGE_KEY = "";
let LANGUAGE_STORAGE_KEY = "";

// Хранилище бывает запрещено настройками браузера, и обращение к нему бросает.
// Раньше это роняло init() и подменяло резюме сообщением об ошибке.
function readStored(key) {
  try {
    return key ? window.localStorage.getItem(key) : null;
  } catch {
    return null;
  }
}

function writeStored(key, value) {
  try {
    if (key) {
      window.localStorage.setItem(key, value);
    }
  } catch {
    // Тема не запомнится — это не повод ломать страницу.
  }
}

function detectAppScriptUrl() {
  if (!(document.currentScript instanceof HTMLScriptElement)) {
    throw new Error("Cannot detect app script URL.");
  }
  return new URL(document.currentScript.src);
}

function detectSiteBasePath(scriptUrl) {
  const marker = "/assets/app.js";
  const markerIndex = scriptUrl.pathname.lastIndexOf(marker);
  if (markerIndex < 0) {
    throw new Error(`App script must be served from ${marker}.`);
  }
  return `${scriptUrl.pathname.slice(0, markerIndex)}/`;
}

function normalizeSiteUrl(value) {
  const url = new URL(String(value || ""), window.location.origin);
  url.hash = "";
  url.search = "";
  return url.href.replace(/\/$/, "");
}

function configureMedia(source) {
  THEMED_MEDIA_FILES = new Set(source.site.media.themedFiles);
}

function configureSite(source) {
  SITE_URL = normalizeSiteUrl(source.site.url);
  THEME_STORAGE_KEY = source.site.themeStorageKey;
  LANGUAGE_STORAGE_KEY = source.site.languageStorageKey;
  configureMedia(source);

  if (window.JorqenAnalytics?.configure) {
    window.JorqenAnalytics.configure({
      siteUrl: SITE_URL,
      yandexMetrikaId: source.analytics.yandexMetrikaId,
      yandexMetrikaOrigin: source.analytics.yandexMetrikaOrigin,
    });
  }
}

function refreshAnalyticsTracking() {
  if (window.JorqenAnalytics?.initPageTracking) {
    window.JorqenAnalytics.initPageTracking();
  }
}

function trackInitialPageView() {
  if (window.JorqenAnalytics?.trackInitialPageView) {
    window.JorqenAnalytics.trackInitialPageView();
  }
}

async function loadPageData() {
  const embeddedData = document.getElementById("resume-data");
  if (!embeddedData?.textContent) {
    throw new Error("Embedded resume data is not available.");
  }
  return JSON.parse(embeddedData.textContent);
}

function mediaPath(fileName, theme = "") {
  return theme && THEMED_MEDIA_FILES.has(fileName)
    ? `${MEDIA_ROOT}/${theme}/${fileName}`
    : `${MEDIA_ROOT}/${fileName}`;
}

function syncStaticThemeIcons(theme) {
  document.querySelectorAll("img[data-media]").forEach((image) => {
    image.src = mediaPath(image.dataset.media, theme);
  });
}

function detectTheme() {
  // Выбор уже сделан встроенным в <head> скриптом — там же, где он должен был
  // случиться, до первой отрисовки. Здесь его только читаем.
  const applied = document.documentElement.getAttribute("data-theme");
  if (SUPPORTED_THEMES.includes(applied)) {
    return applied;
  }

  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

function hasStoredTheme() {
  return SUPPORTED_THEMES.includes(readStored(THEME_STORAGE_KEY));
}

function setTheme(theme, persist = false) {
  if (!SUPPORTED_THEMES.includes(theme)) {
    throw new Error(`Unsupported theme: ${theme}`);
  }
  document.documentElement.setAttribute("data-theme", theme);

  if (persist) {
    writeStored(THEME_STORAGE_KEY, theme);
  }
}

function setThemeButtonsState(theme) {
  document.querySelectorAll("[data-theme-switch]").forEach((button) => {
    const isActive = button.getAttribute("data-theme-switch") === theme;
    button.classList.toggle("active", isActive);
    button.setAttribute("aria-pressed", String(isActive));
  });
}

function updateThemeSwitcher(source, theme) {
  const labels = source.theme;
  const switcher = document.getElementById("theme-switch");

  if (switcher) {
    switcher.setAttribute("aria-label", labels.switcherLabel);
    document.querySelectorAll("[data-theme-switch]").forEach((button) => {
      const buttonTheme = button.getAttribute("data-theme-switch");
      button.setAttribute("aria-label", buttonTheme === "dark" ? labels.toDark : labels.toLight);
    });
  }

  syncStaticThemeIcons(theme);
  setThemeButtonsState(theme);
}

function setupThemeSwitcher(source) {
  document.querySelectorAll("[data-theme-switch]").forEach((button) => {
    button.addEventListener("click", () => {
      const nextTheme = button.getAttribute("data-theme-switch");
      setTheme(nextTheme, true);
      updateThemeSwitcher(source, nextTheme);
    });
  });
}

function setupSystemThemeListener(source) {
  const query = window.matchMedia?.("(prefers-color-scheme: dark)");
  if (!query) {
    return;
  }

  const handleChange = (event) => {
    if (hasStoredTheme()) {
      return;
    }
    const nextTheme = event.matches ? "dark" : "light";
    setTheme(nextTheme);
    updateThemeSwitcher(source, nextTheme);
  };

  if (query.addEventListener) {
    query.addEventListener("change", handleChange);
  } else if (query.addListener) {
    query.addListener(handleChange);
  }
}

function setupLanguagePreference(source) {
  const currentLang = source.lang || document.documentElement.lang;
  document.querySelectorAll("[data-lang-switch]").forEach((link) => {
    const lang = link.getAttribute("data-lang-switch");
    const isActive = lang === currentLang;
    link.classList.toggle("active", isActive);
    // Это ссылка, а не кнопка: текущий язык помечается aria-current.
    if (isActive) {
      link.setAttribute("aria-current", "page");
    } else {
      link.removeAttribute("aria-current");
    }

    link.addEventListener("click", (event) => {
      if (!source.languages.includes(lang)) {
        return;
      }

      writeStored(LANGUAGE_STORAGE_KEY, lang);

      if (!(link instanceof HTMLAnchorElement)) {
        return;
      }

      // Сохраняем секцию, которую человек реально читает сейчас, а не устаревший
      // location.hash, оставшийся от давнего клика по меню после ручного скролла.
      const headerBottom = document.querySelector(".site-header")?.getBoundingClientRect().bottom || 0;
      let currentSection = null;
      if (window.scrollY > 120) {
        let bestDistance = Infinity;
        for (const section of document.querySelectorAll("main > section[id]")) {
          const rect = section.getBoundingClientRect();
          if (rect.bottom <= headerBottom + 16) {
            continue;
          }
          const distance = Math.abs(rect.top - (headerBottom + 16));
          if (distance < bestDistance) {
            bestDistance = distance;
            currentSection = section;
          }
        }
      }
      const targetUrl = new URL(link.href);
      targetUrl.hash = currentSection ? currentSection.id : "";
      targetUrl.search = "";
      if (targetUrl.href === window.location.href) {
        event.preventDefault();
        return;
      }
      link.href = targetUrl.href;
    });
  });
}

function updateHeaderOffset() {
  const header = document.querySelector(".site-header");
  if (!header) {
    return;
  }

  const styles = window.getComputedStyle(header);
  const stickyTop = Number.parseFloat(styles.top) || 0;
  const marginTop = Number.parseFloat(styles.marginTop) || 0;
  const offset = Math.ceil(header.offsetHeight + stickyTop + marginTop + 8);
  document.documentElement.style.setProperty("--header-offset", `${offset}px`);
}

function prefersReducedMotion() {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function setupExpands() {
  document.querySelectorAll("[data-expand]").forEach((expand) => {
    const body = expand.querySelector(".expand-body");
    const inner = expand.querySelector(".expand-inner") || body;
    const toggle = expand.querySelector(".expand-toggle");
    if (!body || !toggle) {
      return;
    }

    const peek = Math.max(32, Number.parseInt(expand.getAttribute("data-peek") || "84", 10) || 84);
    let isOpen = false;
    let activeAnimation = null;

    body.style.height = `${peek}px`;

    function naturalHeight() {
      return inner.getBoundingClientRect().height;
    }

    function setFinalHeight(opening) {
      body.style.height = opening ? "" : `${peek}px`;
    }

    function toggleTo(opening) {
      const animate = !prefersReducedMotion() && typeof body.animate === "function";
      // Важно: замеряем видимую высоту ДО cancel(), пока WAAPI-эффект ещё на элементе.
      const fallbackStart = isOpen ? naturalHeight() : peek;
      const startHeight = body.getBoundingClientRect().height || fallbackStart;

      if (activeAnimation) {
        activeAnimation.cancel();
        activeAnimation = null;
      }

      isOpen = opening;
      expand.classList.toggle("is-open", opening);
      toggle.setAttribute("aria-expanded", String(opening));

      if (!animate) {
        setFinalHeight(opening);
        return;
      }

      body.style.height = `${startHeight}px`;
      const targetHeight = opening ? naturalHeight() : peek;
      if (Math.abs(startHeight - targetHeight) < 1) {
        setFinalHeight(opening);
        return;
      }

      // fill: "both" удерживает конечный кадр до микрозадачи finished.then без мигания.
      const animation = body.animate(
        [{ height: `${startHeight}px` }, { height: `${targetHeight}px` }],
        { duration: 240, easing: "cubic-bezier(0.4, 0, 0.2, 1)", fill: "both" }
      );
      activeAnimation = animation;
      animation.finished.then(() => {
        if (activeAnimation === animation) {
          // Итоговая inline-высота ставится ДО cancel(): снятие fill:"both" не вернёт старую высоту.
          setFinalHeight(opening);
          animation.cancel();
          activeAnimation = null;
        }
      }).catch(() => {});
    }

    toggle.addEventListener("click", () => {
      toggleTo(!isOpen);
    });

    window.addEventListener("resize", () => {
      if (!activeAnimation) {
        setFinalHeight(isOpen);
      }
    });

    // Догрузка SVG/шрифтов меняет внутренний размер: пересчитываем только закрытую высоту,
    // не меняя состояние open/close и не прячась в невидимой вкладке.
    if ("ResizeObserver" in window) {
      const observer = new ResizeObserver(() => {
        if (!isOpen && !activeAnimation && expand.getClientRects().length > 0) {
          body.style.height = `${peek}px`;
        }
      });
      observer.observe(inner);
    }
  });
}

function setupTabs() {
  document.querySelectorAll("[data-tabs]").forEach((tabsRoot) => {
    const tabs = Array.from(tabsRoot.querySelectorAll(':scope > .tab-list > [role="tab"]'));
    const panels = tabs.map((tab) => document.getElementById(tab.getAttribute("aria-controls")));
    if (!tabs.length || panels.some((panel) => !panel)) {
      return;
    }

    let activeIndex = tabs.findIndex((tab) => tab.getAttribute("aria-selected") === "true");
    if (activeIndex < 0) {
      activeIndex = 0;
    }

    function activate(index, moveFocus = false, animate = true) {
      activeIndex = index;
      tabs.forEach((tab, i) => {
        const selected = i === index;
        tab.setAttribute("aria-selected", String(selected));
        tab.tabIndex = selected ? 0 : -1;
        const panel = panels[i];
        panel.hidden = !selected;
        if (selected && animate && !prefersReducedMotion() && typeof panel.animate === "function") {
          panel.animate(
            [{ opacity: 0.2, transform: "translateY(4px)" }, { opacity: 1, transform: "translateY(0)" }],
            { duration: 170, easing: "ease-out" }
          );
        }
      });
      if (moveFocus) {
        tabs[index].focus();
      }
    }

    activate(activeIndex, false, false);

    tabs.forEach((tab, index) => {
      tab.addEventListener("click", () => activate(index));
    });

    const tabList = tabsRoot.querySelector('.tab-list');
    if (tabList) {
      tabList.addEventListener("keydown", (event) => {
        let nextIndex = null;
        if (event.key === "ArrowRight") {
          nextIndex = (activeIndex + 1) % tabs.length;
        } else if (event.key === "ArrowLeft") {
          nextIndex = (activeIndex - 1 + tabs.length) % tabs.length;
        } else if (event.key === "Home") {
          nextIndex = 0;
        } else if (event.key === "End") {
          nextIndex = tabs.length - 1;
        }
        if (nextIndex !== null) {
          event.preventDefault();
          activate(nextIndex, true);
        }
      });
    }
  });
}

function setupNavSpy() {
  const links = Array.from(document.querySelectorAll(".site-nav a[href^='#']"));
  if (!links.length) {
    return;
  }
  const pairs = [];
  links.forEach((link) => {
    const section = document.getElementById(link.getAttribute("href").slice(1));
    if (section) {
      pairs.push({ link, section });
    }
  });

  let ticking = false;
  let lastActive = null;
  function update() {
    ticking = false;
    const header = document.querySelector(".site-header");
    const threshold = (header ? header.getBoundingClientRect().bottom : 0) + 24;
    let current = null;
    pairs.forEach((pair) => {
      if (pair.section.getBoundingClientRect().top <= threshold) {
        current = pair.link;
      }
    });
    // Внизу страницы последний раздел считается активным
    if (window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 8) {
      current = pairs[pairs.length - 1]?.link || current;
    }
    links.forEach((link) => link.classList.toggle("is-active", link === current));

    // На узких экранах меню прокручиваемо: держим активный пункт внутри видимой
    // области самой навигации, не дёргая вертикальный скролл страницы.
    const navEl = document.querySelector(".site-nav");
    if (current && navEl && current !== lastActive) {
      lastActive = current;
      const linkRect = current.getBoundingClientRect();
      const navRect = navEl.getBoundingClientRect();
      if (linkRect.left < navRect.left || linkRect.right > navRect.right) {
        const targetLeft = navEl.scrollLeft + (linkRect.left - navRect.left) - (navEl.clientWidth - linkRect.width) / 2;
        navEl.scrollTo({ left: targetLeft, behavior: prefersReducedMotion() ? "auto" : "smooth" });
      }
    }
  }

  window.addEventListener("scroll", () => {
    if (!ticking) {
      ticking = true;
      window.requestAnimationFrame(update);
    }
  }, { passive: true });
  update();
}

async function init() {
  const source = await loadPageData();
  const theme = detectTheme();

  configureSite(source);
  setupExpands();
  setupTabs();
  setupNavSpy();
  setTheme(theme);
  updateHeaderOffset();
  updateThemeSwitcher(source, theme);
  setupThemeSwitcher(source);
  setupSystemThemeListener(source);
  setupLanguagePreference(source);
  window.addEventListener("resize", updateHeaderOffset);
  window.addEventListener("load", updateHeaderOffset);
  if (document.fonts && document.fonts.ready) {
    document.fonts.ready.then(updateHeaderOffset).catch(() => {});
  }
  refreshAnalyticsTracking();
  trackInitialPageView();
}

function renderInitError(error) {
  // Серверный HTML уже содержит полное резюме. Если JS-инициализация упала,
  // возвращаем no-JS раскладку (все панели и блоки expand открыты), а не
  // заменяем текст рекрутеру технической заглушкой.
  console.error(error);
  document.documentElement.classList.remove("js");
  document.documentElement.classList.add("no-js");
  document.querySelectorAll(".expand-body").forEach((body) => {
    body.style.height = "";
  });
  document.querySelectorAll('[role="tabpanel"][hidden]').forEach((panel) => {
    panel.hidden = false;
  });
  updateHeaderOffset();
}

init().catch(renderInitError);
