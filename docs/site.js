const THEME_KEY = "mybot-theme";
const meta = document.querySelector('meta[name="color-scheme"]');
const themeToggle = document.getElementById("theme-toggle");

const systemScheme = () => matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
const activeScheme = () => {
  const c = meta?.content;
  return c === "dark" || c === "light" ? c : systemScheme();
};

if (themeToggle && meta) {
  themeToggle.addEventListener("click", () => {
    const target = activeScheme() === "dark" ? "light" : "dark";
    const sys = systemScheme();
    if (target === sys) {
      try { localStorage.removeItem(THEME_KEY); } catch {}
      meta.content = "light dark";
    } else {
      try { localStorage.setItem(THEME_KEY, target); } catch {}
      meta.content = target;
    }
  });

  window.addEventListener("storage", (e) => {
    if (e.key === THEME_KEY) {
      meta.content = e.newValue === "light" || e.newValue === "dark" ? e.newValue : "light dark";
    }
  });
}

// Responsive navigation (inline when fits, popover when narrow)
const header = document.querySelector(".site-header");
const headerInner = header?.querySelector(".header-inner");
const siteMenu = document.getElementById("site-menu");
const menuBtn = header?.querySelector(".menu-button");
const nativePopover = Object.hasOwn(HTMLElement.prototype, "popover");

if (header && headerInner && siteMenu && menuBtn) {
  let lastFailedWidth = 0;
  let measuring = false;

  const isMenuOpen = () =>
    siteMenu.matches(":popover-open") || siteMenu.classList.contains(":popover-open");

  const closeMenu = () => {
    if (nativePopover && siteMenu.hasAttribute("popover")) {
      try { if (siteMenu.matches(":popover-open")) siteMenu.hidePopover(); } catch {}
    } else {
      siteMenu.classList.remove(":popover-open");
      menuBtn.setAttribute("aria-expanded", "false");
    }
  };

  const updateNavLayout = (force = false) => {
    if (measuring) return;
    const currentlyWide = header.classList.contains("is-wide");
    const currentWidth = header.clientWidth;
    if (!force && !currentlyWide && lastFailedWidth && currentWidth <= lastFailedWidth) {
      return;
    }

    measuring = true;
    const wasOpen = isMenuOpen();
    header.classList.add("is-measuring", "is-wide");
    siteMenu.classList.remove(":popover-open");
    siteMenu.removeAttribute("popover");

    const fits = headerInner.scrollWidth <= headerInner.clientWidth;

    if (fits) {
      lastFailedWidth = 0;
      menuBtn.setAttribute("aria-expanded", "false");
    } else {
      lastFailedWidth = currentWidth;
      header.classList.remove("is-wide");
      siteMenu.setAttribute("popover", "auto");
      if (wasOpen) {
        if (nativePopover) {
          try { siteMenu.showPopover(); } catch {}
        } else {
          siteMenu.classList.add(":popover-open");
          menuBtn.setAttribute("aria-expanded", "true");
        }
      }
    }

    requestAnimationFrame(() => {
      header.classList.remove("is-measuring");
      measuring = false;
    });
  };

  if (!nativePopover) {
    menuBtn.setAttribute("aria-expanded", "false");
    menuBtn.addEventListener("click", () => {
      if (header.classList.contains("is-wide")) return;
      const open = siteMenu.classList.toggle(":popover-open");
      menuBtn.setAttribute("aria-expanded", String(open));
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && siteMenu.classList.contains(":popover-open")) {
        closeMenu();
        menuBtn.focus();
      }
    });
    document.addEventListener("click", (e) => {
      if (!header.classList.contains("is-wide") && siteMenu.classList.contains(":popover-open")) {
        if (!siteMenu.contains(e.target) && !menuBtn.contains(e.target)) {
          closeMenu();
        }
      }
    });
  }

  siteMenu.addEventListener("click", (e) => {
    if (e.target.closest("a") && !header.classList.contains("is-wide")) {
      closeMenu();
    }
  });

  const ro = new ResizeObserver(() => updateNavLayout(false));
  ro.observe(header);
  updateNavLayout(true);
  if (document.fonts?.ready) {
    document.fonts.ready.then(() => updateNavLayout(true));
  }
}

// Scrollspy (CSS :target-current + aria-current sync, with IntersectionObserver fallback)
const navLinks = Array.from(document.querySelectorAll('.site-menu a[href^="#"]'));
if (navLinks.length) {
  if (CSS.supports("scroll-target-group: auto")) {
    const syncAriaCurrent = () => {
      const currentLink = document.querySelector(".site-menu a:target-current");
      for (const link of navLinks) {
        link.setAttribute("aria-current", link === currentLink ? "true" : "false");
      }
    };
    requestAnimationFrame(() => requestAnimationFrame(syncAriaCurrent));
    window.addEventListener("load", () => requestAnimationFrame(syncAriaCurrent), { once: true });
    setTimeout(syncAriaCurrent, 120);
    siteMenu?.addEventListener("toggle", syncAriaCurrent);
    document.addEventListener("scrollend", syncAriaCurrent);
    let spyTimer;
    document.addEventListener("scroll", () => {
      clearTimeout(spyTimer);
      spyTimer = setTimeout(syncAriaCurrent, 80);
    }, { passive: true });
  } else {
    const sectionMap = new Map();
    for (const link of navLinks) {
      const id = link.getAttribute("href")?.slice(1);
      const section = id ? document.getElementById(id) : null;
      if (section) sectionMap.set(section, link);
    }
    const visible = new Set();
    const observer = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        if (entry.isIntersecting) visible.add(entry.target);
        else visible.delete(entry.target);
      }
      if (!visible.size) return;
      const activeSection = Array.from(visible).reduce((a, b) =>
        Math.abs(a.getBoundingClientRect().top - 88) < Math.abs(b.getBoundingClientRect().top - 88) ? a : b
      );
      const activeLink = sectionMap.get(activeSection);
      for (const link of navLinks) {
        const isActive = link === activeLink;
        link.classList.toggle("target-current", isActive);
        link.setAttribute("aria-current", isActive ? "true" : "false");
      }
    }, { rootMargin: "-20% 0px -55% 0px", threshold: 0 });
    for (const section of sectionMap.keys()) observer.observe(section);
  }
}

// Scroll-state fallback + focus preservation for back-to-top
const backToTop = document.querySelector(".back-to-top");
const mainHeading = document.getElementById("main-content");
if (backToTop && mainHeading) {
  backToTop.addEventListener("focusout", (event) => {
    if (!event.relatedTarget && getComputedStyle(backToTop).visibility === "hidden") {
      mainHeading.focus({ preventScroll: true });
    }
  });
}

if (!CSS.supports("container-type: scroll-state")) {
  const sentinel = document.querySelector(".scroll-sentinel");
  if (sentinel) {
    document.documentElement.classList.add("has-scroll-observer");
    const sentinelObserver = new IntersectionObserver((entries) => {
      const entry = entries[0];
      if (!entry) return;
      document.documentElement.classList.toggle("is-scrolled", !entry.isIntersecting);
    });
    sentinelObserver.observe(sentinel);
  }
}
