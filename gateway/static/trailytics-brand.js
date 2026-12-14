(() => {
  "use strict";

  const BRAND_NAME = "Trailytics";
  const BRAND_TITLE = "Trailytics | AI Observability & Evaluations";
  const VENDOR_TEXT_RE = /\b(Arize\s+Phoenix|Phoenix|Arize)\b/g;
  const HIDE_HREF_RE = /(arize\.com|github\.com\/arize-ai|docs\.arize\.com|slack|discord)/i;
  const HIDE_LABEL_RE = /(arize\s*docs|feedback|slack|discord|github)/i;
  const HIDE_PXI_RE = /\b(ask\s*pxi|pxi)\b/i;
  const SKIP_TAGS = new Set(["PRE", "CODE", "INPUT", "TEXTAREA", "SCRIPT", "STYLE"]);

  let isApplying = false;

  function rebrandTitle() {
    if (!document.title || /arize|phoenix/i.test(document.title)) {
      document.title = document.title
        ? document.title.replace(VENDOR_TEXT_RE, BRAND_NAME)
        : BRAND_TITLE;
    }
  }

  function hideVendorLinks(root) {
    const scope = root instanceof Element ? root : document;
    const candidates = scope.querySelectorAll("a, button");
    for (const el of candidates) {
      if (el.dataset.trailyticsHidden === "true") continue;
      const href = el.getAttribute("href") || "";
      const aria = el.getAttribute("aria-label") || "";
      const title = el.getAttribute("title") || "";
      const text = (el.textContent || "").trim();
      if (
        (href && HIDE_HREF_RE.test(href)) ||
        (aria && (HIDE_LABEL_RE.test(aria) || HIDE_PXI_RE.test(aria))) ||
        (title && (HIDE_LABEL_RE.test(title) || HIDE_PXI_RE.test(title))) ||
        (text && HIDE_PXI_RE.test(text))
      ) {
        el.style.setProperty("display", "none", "important");
        el.dataset.trailyticsHidden = "true";
      }
    }
  }

  function replaceTopBrandLockup() {
    const selectors = [
      'nav a[href="/"]',
      'header a[href="/"]',
      'aside a[href="/"]',
      '[data-testid="nav-brand"]',
      'a[aria-label*="Phoenix" i]',
      'a[aria-label*="Arize" i]',
    ];
    for (const sel of selectors) {
      const target = document.querySelector(sel);
      if (!target || target.dataset.trailyticsBranded === "true") continue;
      const hasSvgOrImg = target.querySelector("svg, img") || /arize|phoenix/i.test(target.textContent || "");
      if (!hasSvgOrImg) continue;

      target.dataset.trailyticsBranded = "true";
      target.setAttribute("aria-label", BRAND_NAME);
      target.innerHTML =
        '<span class="trailytics-brand-lockup" data-trailytics-branded="true">' +
        '<img src="/_trailytics/trailytics-logo.svg" alt="Trailytics" class="trailytics-brand-logo" />' +
        "</span>";
    }
  }

  function shouldSkipTextNode(node) {
    let parent = node.parentElement;
    while (parent) {
      if (SKIP_TAGS.has(parent.tagName)) return true;
      if (parent.dataset && parent.dataset.trailyticsBranded === "true") return true;
      parent = parent.parentElement;
    }
    return false;
  }

  function rebrandTextNodes(root) {
    if (!root) return;
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    const nodes = [];
    let current = walker.nextNode();
    while (current) {
      if (!shouldSkipTextNode(current) && VENDOR_TEXT_RE.test(current.nodeValue || "")) {
        nodes.push(current);
      }
      VENDOR_TEXT_RE.lastIndex = 0;
      current = walker.nextNode();
    }
    for (const textNode of nodes) {
      textNode.nodeValue = (textNode.nodeValue || "").replace(VENDOR_TEXT_RE, BRAND_NAME);
    }
  }

  function applyBranding() {
    if (isApplying) return;
    isApplying = true;
    try {
      rebrandTitle();
      if (document.body) {
        hideVendorLinks(document.body);
        replaceTopBrandLockup();
        rebrandTextNodes(document.body);
      }
    } finally {
      isApplying = false;
    }
  }

  function startObserver() {
    applyBranding();
    if (!document.body) return;
    const observer = new MutationObserver(() => {
      applyBranding();
    });
    observer.observe(document.body, {
      childList: true,
      subtree: true,
      characterData: true,
    });

    const titleEl = document.querySelector("title");
    if (titleEl) {
      const titleObserver = new MutationObserver(() => {
        rebrandTitle();
      });
      titleObserver.observe(titleEl, { childList: true, characterData: true, subtree: true });
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", startObserver, { once: true });
  } else {
    startObserver();
  }
})();
