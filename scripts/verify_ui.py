#!/usr/bin/env python3
"""Visual / interaction audit for the BeamMP race-control dashboard.

Fixes the usual pitfalls of the first Gemini draft:
  * never waits for ``networkidle`` (the dashboard polls /api/status every 2 s)
  * logs in through the real username/password form, then proves the session
  * separates expected auth failures (401 before login, polling 401 after
    logout) from real console / HTTP errors
  * audits each viewport independently and exits non-zero on hard failures
  * audits every dashboard tab (Status, Time, Maps, Events, Telemetry, Mods,
    Modules & plugins, Chat, Logs, Config) by calling switchNavTab() in the page,
    so hidden mobile drawer items are never clicked
  * audits accessibility on every tab: duplicate ids (hard), interactive
    elements without an accessible name, form controls without a label,
    clickable non-semantic elements, images without alt, and nav/tab/modal
    semantics (warnings; --strict-a11y promotes them to hard failures)

Run:
    python scripts/verify_ui.py --url http://192.168.1.10:8080
    DASH_PASS=secret python scripts/verify_ui.py --user ladmin
    DASH_PASS=secret python scripts/verify_ui.py --user ladmin --strict-a11y

Dependencies:
    pip install -r scripts/requirements-ui-audit.txt
    python -m playwright install chromium
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

VIEWPORTS = (
    ("1920x1080", 1920, 1080),
    ("1280x800", 1280, 800),
    ("390x844", 390, 844),
)

# Dashboard tabs. Discovered from the DOM after login; this list is only used
# when the dashboard navigation cannot be read (login page, script error, ...).
FALLBACK_TABS = (
    "status",
    "time",
    "maps",
    "events",
    "telemetry",
    "mods",
    "modules",
    "chat",
    "logs",
    "config",
)

# Time granted to a tab's JS / fetch handlers after switchNavTab().
DEFAULT_TAB_SETTLE_MS = 900

# Accessibility findings are warnings by default. These thresholds turn a
# large number of the same problem into a hard failure, which keeps a single
# stray control visible in the report without letting a systemic regression
# pass. --strict-a11y promotes every accessibility warning to a hard failure.
A11Y_MANY_UNNAMED = 10
A11Y_MANY_UNLABELED = 10
A11Y_MANY_CLICKABLE = 15

# Text nodes inside these elements are not user-facing prose.
SKIP_TAGS = (
    "SCRIPT",
    "STYLE",
    "NOSCRIPT",
    "TEMPLATE",
    "SVG",
    "CANVAS",
    "IFRAME",
    "OBJECT",
    "SELECT",
    "OPTION",
    "OPTGROUP",
    "TEXTAREA",
)

# ---------------------------------------------------------------------------
# Browser-side audit. Kept as one self-contained function so it runs inside
# page.evaluate() and does not depend on anything from Python.
# ---------------------------------------------------------------------------
JS_AUDIT = r"""
(args) => {
  "use strict";

  const vw = Number(args.vw) || window.innerWidth;
  const vh = Number(args.vh) || window.innerHeight;
  const summary = {};

  const visible = (el) => {
    if (!el || el.nodeType !== 1) return false;
    const cs = getComputedStyle(el);
    if (cs.display === "none" || cs.visibility === "hidden" || cs.visibility === "collapse") return false;
    if (parseFloat(cs.opacity) === 0) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };

  const intersectsViewport = (el) => {
    if (!visible(el)) return false;
    const r = el.getBoundingClientRect();
    return r.right > 0 && r.left < vw && r.bottom > 0 && r.top < vh;
  };

  const label = (el) => {
    const tag = (el.tagName || "").toLowerCase();
    if (el.id) return tag + "#" + el.id;
    const cls = typeof el.className === "string"
      ? el.className.trim().split(/\s+/).filter(Boolean).slice(0, 2).join(".")
      : "";
    return cls ? tag + "." + cls : tag;
  };

  const textOf = (el) => {
    const tag = (el.tagName || "").toUpperCase();
    let text = "";
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") {
      text = el.value || "";
    } else {
      text = el.innerText || el.textContent || "";
    }
    return String(text).replace(/\s+/g, " ").trim();
  };

  /* ------------------------------------------------------------------ */
  /* 1. Horizontal overflow                                              */
  /* ------------------------------------------------------------------ */
  const docEl = document.documentElement;
  const bodyEl = document.body;
  const scrollWidth = Math.max(
    docEl ? (docEl.scrollWidth || 0) : 0,
    bodyEl ? (bodyEl.scrollWidth || 0) : 0
  );
  const clientWidth = docEl ? (docEl.clientWidth || vw) : vw;
  const overflowBy = Math.max(0, scrollWidth - clientWidth);
  let scrollable = overflowBy > 2;
  try {
    if (bodyEl && getComputedStyle(bodyEl).overflowX === "hidden") scrollable = false;
    if (docEl && getComputedStyle(docEl).overflowX === "hidden") scrollable = false;
  } catch (e) { /* ignore */ }

  const overflowOffenders = [];
  if (overflowBy > 2 && bodyEl) {
    const nodes = bodyEl.querySelectorAll("*");
    for (let i = 0; i < nodes.length && overflowOffenders.length < 10; i += 1) {
      const el = nodes[i];
      if (!visible(el)) continue;
      const r = el.getBoundingClientRect();
      if (r.right > vw + 2 || r.left < -2) {
        overflowOffenders.push({
          element: label(el),
          left: Math.round(r.left),
          right: Math.round(r.right),
          width: Math.round(r.width)
        });
      }
    }
  }

  summary.overflow = {
    viewport_width: vw,
    client_width: clientWidth,
    scroll_width: scrollWidth,
    overflow_by: overflowBy,
    scrollable: scrollable,
    offenders: overflowOffenders
  };

  /* ------------------------------------------------------------------ */
  /* 2. Uppercase headings / buttons                                     */
  /* ------------------------------------------------------------------ */
  const isUppercaseText = (text) => {
    const letters = (text.match(/[A-Za-z\u0400-\u04FF]/g) || []).length;
    return letters >= 2 && text === text.toUpperCase();
  };

  const inspectUppercase = (el) => {
    if (!intersectsViewport(el)) return null;
    const text = textOf(el);
    if (!text) return null;
    const css = getComputedStyle(el).textTransform === "uppercase";
    const raw = isUppercaseText(text);
    if (!css && !raw) return null;
    return {
      element: label(el),
      text: text.slice(0, 80),
      css_text_transform: css,
      text_already_uppercase: raw
    };
  };

  const headingEls = Array.from(document.querySelectorAll("h1, h2"));
  const buttonEls = Array.from(new Set(Array.from(document.querySelectorAll(
    "button, [role='button'], input[type='button'], input[type='submit']"
  ))));

  const uppercaseHeadings = headingEls.map(inspectUppercase).filter(Boolean);
  const uppercaseButtons = buttonEls.map(inspectUppercase).filter(Boolean);

  summary.uppercase = {
    heading_count: uppercaseHeadings.length,
    button_count: uppercaseButtons.length,
    headings: uppercaseHeadings,
    buttons: uppercaseButtons
  };

  /* ------------------------------------------------------------------ */
  /* 3. Solid red / blue buttons                                         */
  /* ------------------------------------------------------------------ */
  const parseColor = (value) => {
    if (!value) return null;
    const text = String(value).trim().toLowerCase();
    if (text === "transparent") return { r: 0, g: 0, b: 0, a: 0 };
    const m = text.match(
      /^rgba?\(\s*([+-]?\d*\.?\d+)[,\s]+([+-]?\d*\.?\d+)[,\s]+([+-]?\d*\.?\d+)(?:\s*[,/]\s*([+-]?\d*\.?\d+)(%)?)?\s*\)$/
    );
    if (!m) return null;
    let alpha = m[4] === undefined ? 1 : parseFloat(m[4]);
    if (m[5] === "%") alpha /= 100;
    return {
      r: parseFloat(m[1]),
      g: parseFloat(m[2]),
      b: parseFloat(m[3]),
      a: Math.max(0, Math.min(1, alpha))
    };
  };

  const rgbToHsl = (r, g, b) => {
    const rr = r / 255;
    const gg = g / 255;
    const bb = b / 255;
    const max = Math.max(rr, gg, bb);
    const min = Math.min(rr, gg, bb);
    const l = (max + min) / 2;
    let h = 0;
    let s = 0;
    if (max !== min) {
      const d = max - min;
      s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
      if (max === rr) h = (gg - bb) / d + (gg < bb ? 6 : 0);
      else if (max === gg) h = (bb - rr) / d + 2;
      else h = (rr - gg) / d + 4;
      h *= 60;
    }
    return { h: h, s: s, l: l };
  };

  let redCount = 0;
  let blueCount = 0;
  const solidSamples = [];

  buttonEls.forEach((el) => {
    if (!intersectsViewport(el)) return;
    const cs = getComputedStyle(el);
    if (cs.backgroundImage && cs.backgroundImage !== "none") return;
    const color = parseColor(cs.backgroundColor);
    if (!color || color.a < 0.85) return;

    const hsl = rgbToHsl(color.r, color.g, color.b);
    let kind = null;
    if (hsl.s >= 0.35 && hsl.l >= 0.12 && hsl.l <= 0.72 && (hsl.h <= 18 || hsl.h >= 342)) {
      kind = "red";
    } else if (hsl.s >= 0.30 && hsl.l >= 0.12 && hsl.l <= 0.78 && hsl.h >= 195 && hsl.h <= 265) {
      kind = "blue";
    }
    if (!kind) return;

    if (kind === "red") redCount += 1;
    else blueCount += 1;

    if (solidSamples.length < 20) {
      solidSamples.push({
        element: label(el),
        kind: kind,
        text: textOf(el).slice(0, 60),
        background: cs.backgroundColor
      });
    }
  });

  summary.solid_buttons = {
    red_count: redCount,
    blue_count: blueCount,
    samples: solidSamples
  };

  /* ------------------------------------------------------------------ */
  /* 4. Stretched single-line inputs (desktop only)                      */
  /* ------------------------------------------------------------------ */
  const stretched = [];
  if (vw >= 1024) {
    const inputs = Array.from(document.querySelectorAll("input, select"));
    inputs.forEach((el) => {
      const tag = (el.tagName || "").toUpperCase();
      const type = String(el.getAttribute("type") || (tag === "SELECT" ? "select" : "text")).toLowerCase();
      if (tag === "INPUT" && [
        "hidden", "checkbox", "radio", "range", "color", "file",
        "button", "submit", "reset", "image"
      ].includes(type)) return;
      if (!intersectsViewport(el)) return;

      const r = el.getBoundingClientRect();
      if (r.width > 720 && r.height <= 60) {
        stretched.push({
          element: label(el),
          type: type,
          width: Math.round(r.width),
          height: Math.round(r.height),
          name: el.getAttribute("name") || "",
          placeholder: String(el.getAttribute("placeholder") || "").slice(0, 60)
        });
      }
    });
  }

  summary.stretched_inputs = {
    threshold_px: 720,
    applies: vw >= 1024,
    count: stretched.length,
    samples: stretched.slice(0, 20)
  };

  /* ------------------------------------------------------------------ */
  /* 5. Basic WCAG contrast for visible text                             */
  /* ------------------------------------------------------------------ */
  const toLinear = (channel) => {
    const c = channel / 255;
    return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
  };
  const luminance = (color) =>
    0.2126 * toLinear(color.r) + 0.7152 * toLinear(color.g) + 0.0722 * toLinear(color.b);
  const contrastRatio = (a, b) => {
    const la = luminance(a);
    const lb = luminance(b);
    const hi = Math.max(la, lb);
    const lo = Math.min(la, lb);
    return (hi + 0.05) / (lo + 0.05);
  };
  const blend = (fg, bg) => {
    const a = fg.a + bg.a * (1 - fg.a);
    if (a <= 0) return { r: 0, g: 0, b: 0, a: 0 };
    return {
      r: (fg.r * fg.a + bg.r * bg.a * (1 - fg.a)) / a,
      g: (fg.g * fg.a + bg.g * bg.a * (1 - fg.a)) / a,
      b: (fg.b * fg.a + bg.b * bg.a * (1 - fg.a)) / a,
      a: a
    };
  };
  const cssRgb = (c) =>
    "rgb(" + Math.round(c.r) + ", " + Math.round(c.g) + ", " + Math.round(c.b) + ")";

  const bgCache = new WeakMap();
  const effectiveBackground = (el) => {
    if (bgCache.has(el)) return bgCache.get(el);

    const chain = [];
    let node = el;
    let uncertain = false;
    while (node && node.nodeType === 1) {
      const cs = getComputedStyle(node);
      if (cs.backgroundImage && cs.backgroundImage !== "none") uncertain = true;
      const color = parseColor(cs.backgroundColor);
      if (color) chain.push(color);
      node = node.parentElement;
    }

    // The browser canvas is white unless an opaque ancestor paints over it.
    let bg = { r: 255, g: 255, b: 255, a: 1 };
    for (let i = chain.length - 1; i >= 0; i -= 1) {
      bg = blend(chain[i], bg);
    }
    const result = { color: bg, uncertain: uncertain };
    bgCache.set(el, result);
    return result;
  };

  const infoCache = new WeakMap();
  const textInfo = (el) => {
    if (infoCache.has(el)) return infoCache.get(el);
    let info = null;
    try {
      const cs = getComputedStyle(el);
      if (cs.display === "none" || cs.visibility === "hidden" || cs.visibility === "collapse") {
        infoCache.set(el, null);
        return null;
      }
      if (el.closest("[aria-hidden='true']")) {
        infoCache.set(el, null);
        return null;
      }
      if (el.closest("button:disabled, input:disabled, select:disabled, textarea:disabled, [disabled], [aria-disabled='true']")) {
        infoCache.set(el, null);
        return null;
      }

      let fg = parseColor(cs.color);
      if (!fg || fg.a <= 0.02) {
        infoCache.set(el, null);
        return null;
      }

      const opacity = parseFloat(cs.opacity);
      if (opacity >= 0 && opacity < 1) {
        fg = { r: fg.r, g: fg.g, b: fg.b, a: fg.a * opacity };
      }

      const background = effectiveBackground(el);
      const flattened = blend(fg, background.color);
      const ratio = contrastRatio(flattened, background.color);
      const fontSize = parseFloat(cs.fontSize) || 14;
      const fontWeight = parseInt(cs.fontWeight, 10) || 400;
      const large = fontSize >= 24 || (fontSize >= 18.66 && fontWeight >= 700);

      info = {
        color: cs.color,
        background: background,
        ratio: ratio,
        font_size: fontSize,
        font_weight: fontWeight,
        threshold: large ? 3.0 : 4.5
      };
    } catch (e) {
      info = null;
    }
    infoCache.set(el, info);
    return info;
  };

  let checkedTextNodes = 0;
  let violationCount = 0;
  let uncertainCount = 0;
  const violationSamples = [];
  const uncertainSamples = [];
  const seen = new Set();
  const skipTags = new Set(args.skipTags);

  if (bodyEl) {
    const walker = document.createTreeWalker(bodyEl, NodeFilter.SHOW_TEXT, {
      acceptNode(node) {
        if (!node.nodeValue || node.nodeValue.trim().length < 2) return NodeFilter.FILTER_REJECT;
        const parent = node.parentElement;
        if (!parent || skipTags.has(parent.tagName)) return NodeFilter.FILTER_REJECT;
        return NodeFilter.FILTER_ACCEPT;
      }
    });

    let node = walker.nextNode();
    while (node && checkedTextNodes < 6000) {
      checkedTextNodes += 1;
      const el = node.parentElement;
      if (el) {
        const info = textInfo(el);
        if (info) {
          const rect = el.getBoundingClientRect();
          if (rect.width >= 2 && rect.height >= 2) {
            if (info.ratio + 0.01 < info.threshold) {
              const text = node.nodeValue.replace(/\s+/g, " ").trim().slice(0, 90);
              if (text) {
                const key = text + "|" + info.ratio.toFixed(2) + "|" + info.color;
                const sample = {
                  text: text,
                  element: label(el),
                  color: info.color,
                  background: cssRgb(info.background.color),
                  font_size: info.font_size,
                  font_weight: info.font_weight,
                  ratio: Math.round(info.ratio * 100) / 100,
                  threshold: info.threshold
                };
                if (info.background.uncertain) {
                  uncertainCount += 1;
                  if (!seen.has("u:" + key) && uncertainSamples.length < 40) {
                    uncertainSamples.push(sample);
                  }
                } else {
                  violationCount += 1;
                  if (!seen.has("c:" + key) && violationSamples.length < 40) {
                    violationSamples.push(sample);
                  }
                }
                seen.add((info.background.uncertain ? "u:" : "c:") + key);
              }
            }
          }
        }
      }
      node = walker.nextNode();
    }
  }

  summary.contrast = {
    checked_text_nodes: checkedTextNodes,
    violation_count: violationCount,
    violations: violationSamples,
    uncertain_count: uncertainCount,
    uncertain_violations: uncertainSamples
  };

  /* ------------------------------------------------------------------ */
  /* 6. Accessibility                                                    */
  /*                                                                    */
  /* Structural checks below (ids, nav, modals, images) inspect the     */
  /* whole document; control/link/click-target checks use visible       */
  /* elements so findings stay attributable to the active tab.          */
  /* ------------------------------------------------------------------ */
  const cssEscape = (value) => {
    if (window.CSS && typeof window.CSS.escape === "function") {
      return window.CSS.escape(String(value));
    }
    return String(value).replace(/["\\]/g, "\\$&");
  };

  const textFromIds = (value) => {
    const ids = String(value || "").trim().split(/\s+/).filter(Boolean);
    const parts = [];
    ids.forEach((id) => {
      const target = document.getElementById(id);
      if (!target) return;
      const text = textOf(target);
      if (text) parts.push(text);
    });
    return parts.join(" ").replace(/\s+/g, " ").trim();
  };

  const nameFromContent = (el) => {
    const text = String(el.innerText || el.textContent || "").replace(/\s+/g, " ").trim();
    if (text) return text;
    const img = el.querySelector("img[alt]");
    if (img) {
      const alt = String(img.getAttribute("alt") || "").trim();
      if (alt) return alt;
    }
    const svgTitle = el.querySelector("svg title, title");
    if (svgTitle) {
      const title = String(svgTitle.textContent || "").trim();
      if (title) return title;
    }
    const labelled = el.querySelector("[aria-label]");
    if (labelled) {
      const aria = String(labelled.getAttribute("aria-label") || "").trim();
      if (aria) return aria;
    }
    return "";
  };

  const accessibleName = (el) => {
    const ariaLabel = String(el.getAttribute("aria-label") || "").trim();
    if (ariaLabel) return ariaLabel;
    const labelledBy = textFromIds(el.getAttribute("aria-labelledby"));
    if (labelledBy) return labelledBy;
    const title = String(el.getAttribute("title") || "").trim();
    if (title) return title;

    const tag = (el.tagName || "").toUpperCase();
    if (tag === "INPUT") {
      const type = String(el.getAttribute("type") || "text").toLowerCase();
      if (type === "image") {
        const alt = String(el.getAttribute("alt") || "").trim();
        if (alt) return alt;
      }
      const value = String(el.getAttribute("value") || "").trim();
      if (value) return value;
      // Browsers give submit/reset inputs a default accessible name.
      if (type === "submit") return "Submit";
      if (type === "reset") return "Reset";
    }
    return nameFromContent(el);
  };

  const a11ySkip = (el) => !!(el && el.closest && el.closest("[aria-hidden='true']"));

  const controlHasLabel = (el) => {
    if (String(el.getAttribute("aria-label") || "").trim()) return true;
    if (textFromIds(el.getAttribute("aria-labelledby"))) return true;
    try {
      if (el.labels && el.labels.length > 0) return true;
    } catch (e) { /* ignore */ }
    if (el.closest && el.closest("label")) return true;
    if (el.id) {
      try {
        if (document.querySelector('label[for="' + cssEscape(el.id) + '"]')) return true;
      } catch (e) { /* ignore invalid id selector */ }
    }
    return false;
  };

  /* 6a. Duplicate ids (hard failure: ids must be unique document-wide). */
  const idBuckets = new Map();
  const idNodes = document.querySelectorAll("[id]");
  for (let i = 0; i < idNodes.length; i += 1) {
    const id = idNodes[i].getAttribute("id");
    if (!id) continue;
    if (!idBuckets.has(id)) idBuckets.set(id, []);
    idBuckets.get(id).push(idNodes[i]);
  }
  const duplicateIds = [];
  idBuckets.forEach((nodes, id) => {
    if (nodes.length < 2) return;
    duplicateIds.push({
      id: id,
      count: nodes.length,
      elements: nodes.slice(0, 5).map((node) => {
        const tag = (node.tagName || "").toLowerCase();
        const cls = typeof node.className === "string"
          ? node.className.trim().split(/\s+/).filter(Boolean).slice(0, 2).join(".")
          : "";
        return cls ? tag + "." + cls : tag;
      })
    });
  });
  duplicateIds.sort((a, b) => b.count - a.count || String(a.id).localeCompare(String(b.id)));

  /* 6b. Interactive elements without an accessible name. */
  const interactiveCandidates = Array.from(document.querySelectorAll(
    "button, [role='button'], a[href], input[type='button'], input[type='submit'], input[type='reset']"
  ));
  let unnamedCount = 0;
  const unnamedSamples = [];
  const unnamedSeen = new Set();
  interactiveCandidates.forEach((el) => {
    if (!visible(el) || a11ySkip(el)) return;
    if (el.disabled || el.getAttribute("aria-disabled") === "true") return;
    if (accessibleName(el)) return;
    unnamedCount += 1;
    const tag = (el.tagName || "").toLowerCase();
    const key = tag + "|" + (el.getAttribute("href") || "") + "|" +
      (el.getAttribute("onclick") || "") + "|" + textOf(el);
    if (unnamedSeen.has(key) || unnamedSamples.length >= 40) return;
    unnamedSeen.add(key);
    unnamedSamples.push({
      element: label(el),
      tag: tag,
      kind: tag === "a" ? "link" : "button",
      href: String(el.getAttribute("href") || "").slice(0, 120),
      onclick: String(el.getAttribute("onclick") || "").slice(0, 80)
    });
  });

  /* 6c. Form controls without label / aria-label / aria-labelledby. */
  const formCandidates = Array.from(document.querySelectorAll("input, select, textarea"));
  let unlabeledCount = 0;
  const unlabeledSamples = [];
  const unlabeledSeen = new Set();
  formCandidates.forEach((el) => {
    const tag = (el.tagName || "").toUpperCase();
    const type = String(el.getAttribute("type") || (tag === "SELECT" ? "select" : "text")).toLowerCase();
    if (tag === "INPUT" && [
      "hidden", "button", "submit", "reset", "image"
    ].includes(type)) return;
    if (!visible(el) || a11ySkip(el)) return;
    if (controlHasLabel(el)) return;
    unlabeledCount += 1;
    const key = label(el) + "|" + String(el.getAttribute("name") || "") + "|" + type;
    if (unlabeledSeen.has(key) || unlabeledSamples.length >= 40) return;
    unlabeledSeen.add(key);
    unlabeledSamples.push({
      element: label(el),
      tag: tag.toLowerCase(),
      type: type,
      name: String(el.getAttribute("name") || ""),
      id: String(el.getAttribute("id") || ""),
      placeholder: String(el.getAttribute("placeholder") || "").slice(0, 60)
    });
  });

  /* 6d. Clickable non-semantic elements ([onclick] without role/tabindex). */
  const interactiveTags = new Set([
    "BUTTON", "A", "INPUT", "SELECT", "TEXTAREA", "SUMMARY", "DETAILS", "LABEL"
  ]);
  const clickCandidates = Array.from(document.querySelectorAll("[onclick]"));
  let clickableCount = 0;
  const clickableSamples = [];
  const clickableSeen = new Set();
  clickCandidates.forEach((el) => {
    const tag = (el.tagName || "").toUpperCase();
    if (interactiveTags.has(tag)) return;
    if (!visible(el) || a11ySkip(el)) return;
    const role = String(el.getAttribute("role") || "").trim();
    const tabindexRaw = el.getAttribute("tabindex");
    const tabindexValue = tabindexRaw === null ? NaN : parseInt(tabindexRaw, 10);
    const focusable = !Number.isNaN(tabindexValue) && tabindexValue >= 0;
    if (role && focusable) return;
    clickableCount += 1;
    const key = label(el) + "|" + (el.getAttribute("onclick") || "");
    if (clickableSeen.has(key) || clickableSamples.length >= 40) return;
    clickableSeen.add(key);
    clickableSamples.push({
      element: label(el),
      tag: tag.toLowerCase(),
      role: role || null,
      tabindex: tabindexRaw,
      onclick: String(el.getAttribute("onclick") || "").slice(0, 100)
    });
  });

  /* 6e. Images without an alt attribute (alt="" is valid for decorative). */
  const imgCandidates = Array.from(document.querySelectorAll("img"));
  let imgMissingAltCount = 0;
  const imgMissingAltSamples = [];
  imgCandidates.forEach((el) => {
    if (a11ySkip(el)) return;
    if (el.hasAttribute("alt")) return;
    imgMissingAltCount += 1;
    if (imgMissingAltSamples.length >= 30) return;
    const rect = el.getBoundingClientRect();
    imgMissingAltSamples.push({
      element: label(el),
      src: String(el.getAttribute("src") || el.getAttribute("data-src") || "").slice(0, 140),
      width: Math.round(rect.width),
      height: Math.round(rect.height),
      visible: visible(el)
    });
  });

  /* 6f. Nav/tab semantics. */
  const navItems = Array.from(document.querySelectorAll(".nav-item"));
  const navNonSemantic = navItems.filter((el) => {
    const tag = (el.tagName || "").toUpperCase();
    return tag !== "BUTTON" && tag !== "A";
  });
  const tabSet = new Set(navItems);
  document.querySelectorAll("[role='tab']").forEach((el) => tabSet.add(el));
  const tabCandidates = Array.from(tabSet);
  const tabsMissingSelected = tabCandidates.filter((el) => !el.hasAttribute("aria-selected"));
  const tabSamples = [];
  navNonSemantic.slice(0, 15).forEach((el) => {
    tabSamples.push({
      element: label(el),
      tag: (el.tagName || "").toLowerCase(),
      issue: "nav-item-not-button-or-link",
      role: el.getAttribute("role") || null,
      aria_selected: el.getAttribute("aria-selected")
    });
  });
  tabsMissingSelected.slice(0, 15).forEach((el) => {
    if (tabSamples.length >= 25) return;
    tabSamples.push({
      element: label(el),
      tag: (el.tagName || "").toLowerCase(),
      issue: "tab-missing-aria-selected",
      role: el.getAttribute("role") || null,
      aria_selected: el.getAttribute("aria-selected")
    });
  });

  /* 6g. Modal containers without role="dialog" (dialog element implies it). */
  const modalCandidates = Array.from(document.querySelectorAll(
    ".modal-overlay, .modal, .modal-card, [role='dialog'], [role='alertdialog'], dialog"
  ));
  const modalRoots = modalCandidates.filter((el) => {
    const topmost = !modalCandidates.some((other) => other !== el && other.contains(el));
    if (!topmost) return false;
    const tag = (el.tagName || "").toUpperCase();
    const role = String(el.getAttribute("role") || "").toLowerCase();
    if (tag === "DIALOG" || role === "dialog" || role === "alertdialog") return false;
    try {
      if (el.querySelector("dialog, [role='dialog'], [role='alertdialog']")) return false;
    } catch (e) { /* ignore */ }
    return true;
  });
  const modalTopmost = modalCandidates.filter((el) =>
    !modalCandidates.some((other) => other !== el && other.contains(el))
  );

  const a11yIssueCount =
    duplicateIds.length + unnamedCount + unlabeledCount + clickableCount +
    imgMissingAltCount + navNonSemantic.length + tabsMissingSelected.length +
    modalRoots.length;

  summary.accessibility = {
    duplicate_ids: {
      count: duplicateIds.length,
      samples: duplicateIds.slice(0, 20)
    },
    unnamed_interactive: {
      count: unnamedCount,
      samples: unnamedSamples
    },
    unlabeled_controls: {
      count: unlabeledCount,
      samples: unlabeledSamples
    },
    clickable_non_semantic: {
      count: clickableCount,
      samples: clickableSamples
    },
    images_missing_alt: {
      count: imgMissingAltCount,
      samples: imgMissingAltSamples
    },
    tabs: {
      nav_item_total: navItems.length,
      nav_items_non_semantic: navNonSemantic.length,
      tabs_total: tabCandidates.length,
      tabs_missing_aria_selected: tabsMissingSelected.length,
      samples: tabSamples
    },
    modals: {
      total: modalTopmost.length,
      missing_role_dialog: modalRoots.length,
      samples: modalRoots.slice(0, 10).map((el) => ({
        element: label(el),
        tag: (el.tagName || "").toLowerCase(),
        role: el.getAttribute("role") || null
      }))
    },
    issue_count: a11yIssueCount
  };

  summary.page = {
    title: document.title,
    url: location.href,
    h1_count: document.querySelectorAll("h1").length,
    h2_count: document.querySelectorAll("h2").length
  };

  return summary;
}
"""


# ---------------------------------------------------------------------------
# Tab discovery / switching. Both run inside page.evaluate().
# ---------------------------------------------------------------------------
JS_COLLECT_TABS = r"""
() => {
  const out = [];
  document.querySelectorAll('.nav-item[data-tab]').forEach((el) => {
    const id = el.getAttribute('data-tab');
    if (id && out.indexOf(id) === -1) out.push(id);
  });
  return out;
}
"""

JS_SWITCH_TAB = r"""
(tabId) => {
  "use strict";

  const activate = () => {
    let method = 'manual';
    try {
      if (typeof switchNavTab === 'function') {
        switchNavTab(tabId);
        method = 'switchNavTab';
      }
    } catch (e) {
      method = 'manual-after-error';
    }
    // The explicit class flips make the audit independent of the function's
    // internal name/markup and also cover a thrown drawer helper.
    document.querySelectorAll('.nav-item').forEach((el) => el.classList.remove('active'));
    document.querySelectorAll('.tab-pane').forEach((el) => el.classList.remove('active'));
    const nav = document.querySelector('.nav-item[data-tab="' + tabId + '"]');
    if (nav) nav.classList.add('active');
    const pane = document.getElementById('pane-' + tabId);
    if (pane) pane.classList.add('active');
    return method;
  };

  const readState = () => {
    const pane = document.getElementById('pane-' + tabId);
    const display = pane ? getComputedStyle(pane).display : null;
    return {
      tab: tabId,
      ok: !!(pane && pane.classList.contains('active') && display !== 'none'),
      pane_active: !!(pane && pane.classList.contains('active')),
      pane_display: display,
      has_switch_fn: (typeof switchNavTab === 'function')
    };
  };

  let method = activate();
  let state = readState();

  // Mobile: switchNavTab normally closes the drawer itself. If it did not
  // activate a pane, open the drawer and retry once. The DOM class flips above
  // mean this still works when the nav item is off-screen or hidden.
  if (!state.ok) {
    try {
      if (typeof setMobileSidebar === 'function') {
        setMobileSidebar(true);
      } else {
        const sb = document.getElementById('mainSidebar');
        const scrim = document.getElementById('sidebarScrim');
        if (sb) sb.classList.add('mobile-open');
        if (scrim) scrim.classList.add('visible');
      }
    } catch (e) { /* ignore */ }
    method = activate() + '+drawer-retry';
    state = readState();
  }

  // Leave the drawer closed for the screenshot.
  try {
    if (typeof closeMobileSidebar === 'function') closeMobileSidebar();
  } catch (e) { /* ignore */ }

  state.method = method;
  return state;
}
"""


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def iso_now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def safe_slug(value: str) -> str:
    """Filesystem-safe, readable fragment for screenshot names."""
    text = "".join(
        char if (char.isalnum() or char in "-_") else "-"
        for char in str(value)
    )
    return text.strip("-") or "screen"


def same_origin(url: str, origin: str) -> bool:
    try:
        a = urlparse(url)
        b = urlparse(origin)
        return (a.scheme, a.netloc) == (b.scheme, b.netloc)
    except Exception:
        return False


def relative_path(url: str, base_path: str) -> str:
    """Return the app-relative path, tolerating a reverse-proxy prefix."""
    try:
        path = urlparse(url).path or "/"
    except Exception:
        return ""
    if base_path and path.startswith(base_path):
        path = path[len(base_path):] or "/"
    return path


def by_viewport(entries, viewport):
    return [
        item for item in entries
        if item.get("viewport") == viewport and item.get("severity") == "hard"
    ]


def entries_for_screen(entries, viewport, screen_id):
    return [
        item for item in entries
        if item.get("viewport") == viewport and item.get("screen") == screen_id
    ]


def a11y_issue_count(accessibility):
    """Total accessibility findings in one checks.accessibility payload."""
    if not isinstance(accessibility, dict):
        return 0
    total = 0
    for key in (
        "duplicate_ids",
        "unnamed_interactive",
        "unlabeled_controls",
        "clickable_non_semantic",
        "images_missing_alt",
    ):
        total += int((accessibility.get(key) or {}).get("count") or 0)
    tabs = accessibility.get("tabs") or {}
    total += int(tabs.get("nav_items_non_semantic") or 0)
    total += int(tabs.get("tabs_missing_aria_selected") or 0)
    modals = accessibility.get("modals") or {}
    total += int(modals.get("missing_role_dialog") or 0)
    return total


def collect_events(state, viewport, screen_id):
    """Raw console/page/HTTP/request events for one tab audit."""
    return {
        "console_errors": entries_for_screen(state["console_errors"], viewport, screen_id),
        "page_errors": entries_for_screen(state["page_errors"], viewport, screen_id),
        "http_errors": entries_for_screen(state["http_errors"], viewport, screen_id),
        "request_failures": entries_for_screen(state["request_failures"], viewport, screen_id),
    }


def collect_tabs(page, timeout_ms):
    """Read the tab ids from .nav-item[data-tab]; fall back to FALLBACK_TABS."""
    try:
        page.wait_for_selector(".nav-item[data-tab]", timeout=min(timeout_ms, 5000))
    except Exception:
        pass

    try:
        ids = page.evaluate(JS_COLLECT_TABS)
    except Exception:
        ids = []

    tabs = []
    for tab_id in ids or []:
        text = str(tab_id or "").strip()
        if text and text not in tabs:
            tabs.append(text)

    if tabs:
        return tabs, "dom"
    return list(FALLBACK_TABS), "fallback"


def switch_tab(page, tab_id):
    """Activate a dashboard tab without depending on nav-item visibility."""
    try:
        info = page.evaluate(JS_SWITCH_TAB, tab_id)
        if isinstance(info, dict):
            return info
    except Exception as exc:
        return {
            "tab": tab_id,
            "ok": False,
            "method": "exception",
            "error": f"{type(exc).__name__}: {exc}",
        }
    return {"tab": tab_id, "ok": False, "method": "unknown"}


def merge_screen_result(result, screen):
    """Copy per-tab failures/warnings into the viewport, de-duplicating."""
    seen_hard = {
        (item.get("kind"), item.get("message"))
        for item in result["hard_failures"]
    }
    for failure in screen["hard_failures"]:
        item = dict(failure)
        item.setdefault("tab", screen.get("tab"))
        item.setdefault("screen", screen.get("tab"))
        key = (item.get("kind"), item.get("message"))
        if key in seen_hard:
            continue
        seen_hard.add(key)
        result["hard_failures"].append(item)

    seen_warn = {
        (item.get("kind"), item.get("message"))
        for item in result["warnings"]
    }
    for warning in screen["warnings"]:
        item = dict(warning)
        item.setdefault("tab", screen.get("tab"))
        item.setdefault("screen", screen.get("tab"))
        key = (item.get("kind"), item.get("message"))
        if key in seen_warn:
            continue
        seen_warn.add(key)
        result["warnings"].append(item)


def add_failure(failures, kind, message, **detail):
    entry = {"kind": kind, "message": message}
    entry.update(detail)
    failures.append(entry)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Audit the BeamMP race-control dashboard with Playwright.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--url",
        default=os.environ.get("DASH_URL", "http://127.0.0.1:8080"),
        help="Dashboard base URL",
    )
    parser.add_argument(
        "--user",
        default="ladmin",
        help="Dashboard username",
    )
    parser.add_argument(
        "--password",
        default=os.environ.get("DASH_PASS"),
        help="Dashboard password (default: DASH_PASS environment variable)",
    )
    parser.add_argument(
        "--out",
        default="artifacts/ui-audit",
        help="Output directory for report.json and screenshots",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=30000,
        help="Playwright timeout in milliseconds",
    )
    parser.add_argument(
        "--settle-ms",
        type=int,
        default=1200,
        help="Short post-load settle time in milliseconds (never networkidle)",
    )
    parser.add_argument(
        "--tab-settle-ms",
        type=int,
        default=DEFAULT_TAB_SETTLE_MS,
        help="Wait after switchNavTab() so the tab's JS/fetch can render",
    )
    parser.add_argument(
        "--logout-wait-ms",
        type=int,
        default=2600,
        help="Time to observe polling 401s after logout",
    )
    parser.add_argument(
        "--headed",
        action="store_true",
        help="Show the browser window",
    )
    parser.add_argument(
        "--keep-session",
        action="store_true",
        help="Do not POST /logout at the end",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Also exit 1 for warnings (uppercase / solid red-blue buttons / external errors)",
    )
    parser.add_argument(
        "--strict-a11y",
        action="store_true",
        help=(
            "Promote accessibility warnings (missing names/labels, clickable "
            "non-semantic elements, alt text, nav/tab/modal semantics) to hard failures"
        ),
    )
    args = parser.parse_args(argv)

    args.url = args.url.rstrip("/")
    if not args.password:
        parser.error("no password supplied: use --password or set DASH_PASS")
    return args


# ---------------------------------------------------------------------------
# Login / logout
# ---------------------------------------------------------------------------
def do_login(page, args, base, base_path, state, shots):
    info = {
        "ok": False,
        "url": "",
        "api_status": None,
        "form_error": None,
        "error": None,
        "duration_ms": 0,
    }
    started = time.monotonic()
    state["phase"] = "login"
    state["viewport"] = None
    state["screen"] = None

    try:
        page.goto(base + "/login", wait_until="domcontentloaded", timeout=args.timeout)
        page.wait_for_selector('input[name="username"]', state="visible", timeout=min(args.timeout, 10000))
        page.fill('input[name="username"]', args.user)
        page.fill('input[name="password"]', args.password)

        # A plain form POST always navigates: success redirects to /, a bad
        # password re-renders /login. Waiting for the navigation avoids a
        # multi-second timeout on wrong credentials.
        with page.expect_navigation(wait_until="domcontentloaded", timeout=min(args.timeout, 15000)):
            page.click('button[type="submit"]')
        page.wait_for_load_state("domcontentloaded", timeout=args.timeout)
        page.wait_for_timeout(300)
        info["url"] = page.url

        if relative_path(page.url, base_path).rstrip("/") == "/login":
            try:
                info["form_error"] = page.locator(".error, [role='alert']").first.inner_text(timeout=1500).strip()
            except Exception:
                pass
            info["error"] = "login form rejected the credentials"
        else:
            response = page.request.get(base + "/api/status", timeout=args.timeout)
            info["api_status"] = response.status
            if response.status == 200:
                try:
                    payload = response.json()
                except Exception:
                    payload = None
                if isinstance(payload, dict) and "online" in payload:
                    info["ok"] = True
                    state["phase"] = "session"
                else:
                    info["error"] = "/api/status returned an unexpected JSON payload"
            else:
                info["error"] = f"/api/status returned HTTP {response.status} after login"

    except Exception as exc:  # Playwright timeout included
        info["error"] = f"{type(exc).__name__}: {exc}"
        try:
            info["form_error"] = page.locator(".error, [role='alert']").first.inner_text(timeout=1500).strip()
        except Exception:
            pass
        try:
            page.screenshot(
                path=str(shots / "login-failed.png"),
                full_page=True,
                animations="disabled",
                caret="hide",
            )
            info["screenshot"] = "screenshots/login-failed.png"
        except Exception:
            pass

    info["duration_ms"] = int((time.monotonic() - started) * 1000)
    return info


def do_logout(context, page, args, base, state):
    info = {
        "attempted": not args.keep_session,
        "ok": False,
        "status": None,
        "session_invalidated": None,
        "error": None,
    }
    if args.keep_session:
        info["ok"] = True
        info["note"] = "skipped by --keep-session"
        return info

    state["phase"] = "logout"
    state["viewport"] = None
    state["screen"] = None
    try:
        response = context.request.post(
            base + "/logout",
            max_redirects=0,
            timeout=args.timeout,
        )
        info["status"] = response.status
        # Flask returns 302; accept any 2xx/3xx that is not an auth error.
        if not (200 <= response.status < 400):
            info["error"] = f"POST /logout returned HTTP {response.status}"

        # Let the open dashboard poll at least once; those 401s are expected.
        page.wait_for_timeout(args.logout_wait_ms)

        check = context.request.get(base + "/api/status", timeout=args.timeout)
        info["session_invalidated"] = check.status == 401
        if not info["session_invalidated"]:
            info["error"] = f"/api/status after logout returned HTTP {check.status}, expected 401"
        info["ok"] = info["error"] is None and info["session_invalidated"]
    except Exception as exc:
        info["error"] = f"{type(exc).__name__}: {exc}"
    return info


# ---------------------------------------------------------------------------
# Per-viewport audit
# ---------------------------------------------------------------------------
def audit_viewport(page, args, base, base_path, state, shots, index, name, width, height, tabs):
    result = {
        "name": name,
        "width": width,
        "height": height,
        "url": "",
        "title": "",
        "screenshots": {},
        "checks": {},
        "tabs": list(tabs),
        "screens": [],
        "error": None,
        "hard_failures": [],
        "warnings": [],
    }

    state["phase"] = "viewport"
    state["viewport"] = name

    try:
        page.set_viewport_size({"width": width, "height": height})
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
        result["hard_failures"].append({
            "kind": "viewport-exception",
            "message": result["error"],
        })
        return result

    for tab_id in tabs:
        screen = {
            "tab": tab_id,
            "name": tab_id,
            "url": "",
            "title": "",
            "screenshots": {},
            "checks": {},
            "switch": {},
            "events": {},
            "settle_ms": args.tab_settle_ms,
            "error": None,
            "hard_failures": [],
            "warnings": [],
        }
        result["screens"].append(screen)
        state["screen"] = tab_id
        session_lost = False

        try:
            # Start each tab from a fresh / so tab state never leaks between
            # audits, then switch with JS instead of clicking a (possibly
            # hidden) mobile drawer item.
            response = page.goto(base + "/", wait_until="domcontentloaded", timeout=args.timeout)
            if response is not None and response.status >= 400:
                screen["hard_failures"].append({
                    "kind": "navigation-http",
                    "message": f"/ returned HTTP {response.status} before tab {tab_id!r}",
                })

            # Short settle only. The dashboard's 2 s poll must keep running.
            page.wait_for_timeout(args.settle_ms)

            if relative_path(page.url, base_path).rstrip("/") == "/login":
                session_lost = True
                screen["error"] = "session was lost and the page redirected to /login"
                screen["hard_failures"].append({
                    "kind": "session-lost",
                    "message": f"dashboard redirected to /login before tab {tab_id!r}",
                })
                result["error"] = screen["error"]
            else:
                screen["switch"] = switch_tab(page, tab_id)
                if not screen["switch"].get("ok"):
                    screen["hard_failures"].append({
                        "kind": "tab-switch",
                        "message": f"could not activate tab {tab_id!r}",
                        "detail": screen["switch"],
                    })

                page.wait_for_timeout(args.tab_settle_ms)

                screen["checks"] = page.evaluate(
                    JS_AUDIT,
                    {"vw": width, "vh": height, "skipTags": list(SKIP_TAGS)},
                )
                screen["url"] = page.url
                screen["title"] = page.title()

                suffix = "" if tab_id == "status" else f"-{safe_slug(tab_id)}"
                viewport_path = shots / f"{index:02d}-{name}{suffix}-viewport.png"
                full_path = shots / f"{index:02d}-{name}{suffix}-full.png"

                try:
                    page.screenshot(
                        path=str(viewport_path),
                        animations="disabled",
                        caret="hide",
                    )
                    screen["screenshots"]["viewport"] = viewport_path.relative_to(shots.parent).as_posix()
                except Exception as exc:
                    screen["warnings"].append({
                        "kind": "screenshot",
                        "message": f"{tab_id} viewport screenshot failed: {exc}",
                    })

                try:
                    page.screenshot(
                        path=str(full_path),
                        full_page=True,
                        animations="disabled",
                        caret="hide",
                    )
                    screen["screenshots"]["full"] = full_path.relative_to(shots.parent).as_posix()
                except Exception as exc:
                    screen["warnings"].append({
                        "kind": "screenshot",
                        "message": f"{tab_id} full-page screenshot failed: {exc}",
                    })

        except Exception as exc:
            screen["error"] = f"{type(exc).__name__}: {exc}"
            screen["hard_failures"].append({
                "kind": "screen-exception",
                "message": f"tab {tab_id!r}: {screen['error']}",
            })
            result["error"] = result["error"] or screen["error"]
            try:
                page.screenshot(
                    path=str(shots / f"{index:02d}-{name}-{safe_slug(tab_id)}-error.png"),
                    animations="disabled",
                    caret="hide",
                )
            except Exception:
                pass

        evaluate_checks(
            screen, state, viewport=name, screen_id=tab_id,
            strict_a11y=args.strict_a11y,
        )
        screen["events"] = collect_events(state, name, tab_id)
        merge_screen_result(result, screen)

        # Keep the legacy viewport fields pointing at the Status tab.
        if tab_id == "status":
            result["checks"] = screen["checks"]
            result["screenshots"] = dict(screen["screenshots"])
            result["url"] = screen["url"] or result["url"]
            result["title"] = screen["title"] or result["title"]

        if session_lost:
            break

    return result


# ---------------------------------------------------------------------------
# Report assembly
# ---------------------------------------------------------------------------
def evaluate_checks(result, state, viewport=None, screen_id=None, strict_a11y=False):
    """Translate raw DOM checks into hard failures / warnings.

    ``screen_id`` also pulls the console/page/HTTP/request events recorded
    while that tab was active, so failures stay attributable per screen.
    ``strict_a11y`` promotes every accessibility warning to a hard failure.
    """
    checks = result.get("checks") or {}
    hard = result["hard_failures"]
    warn = result["warnings"]

    def add_a11y(kind, message, detail, hard_failure=False):
        """Route an accessibility finding, honouring --strict-a11y."""
        entry = {"kind": kind, "message": message, "detail": detail}
        if strict_a11y:
            hard_failure = True
        (hard if hard_failure else warn).append(entry)

    overflow = checks.get("overflow") or {}
    if overflow.get("scrollable") and overflow.get("overflow_by", 0) > 2:
        hard.append({
            "kind": "horizontal-overflow",
            "message": f"page scrolls horizontally by {overflow.get('overflow_by')}px",
            "detail": overflow,
        })

    stretched = checks.get("stretched_inputs") or {}
    if stretched.get("applies") and stretched.get("count", 0) > 0:
        hard.append({
            "kind": "stretched-inputs",
            "message": f"{stretched.get('count')} single-line input(s) wider than {stretched.get('threshold_px')}px",
            "detail": stretched,
        })

    contrast = checks.get("contrast") or {}
    if contrast.get("violation_count", 0) > 0:
        hard.append({
            "kind": "contrast",
            "message": f"{contrast.get('violation_count')} text node(s) below WCAG AA",
            "detail": {
                "violation_count": contrast.get("violation_count"),
                "samples": contrast.get("violations", [])[:15],
            },
        })
    if contrast.get("uncertain_count", 0) > 0:
        warn.append({
            "kind": "contrast-uncertain",
            "message": f"{contrast.get('uncertain_count')} possible contrast issue(s) over image/gradient backgrounds",
            "detail": {
                "count": contrast.get("uncertain_count"),
                "samples": contrast.get("uncertain_violations", [])[:10],
            },
        })

    uppercase = checks.get("uppercase") or {}
    if uppercase.get("heading_count", 0) or uppercase.get("button_count", 0):
        warn.append({
            "kind": "uppercase",
            "message": (
                f"{uppercase.get('heading_count', 0)} uppercase heading(s), "
                f"{uppercase.get('button_count', 0)} uppercase button(s)"
            ),
            "detail": {
                "headings": uppercase.get("headings", [])[:15],
                "buttons": uppercase.get("buttons", [])[:15],
            },
        })

    solid = checks.get("solid_buttons") or {}
    # One primary CTA per screen is the design rule; only warn on excess.
    # Up to two solid red actions are tolerated for a danger zone.
    if solid.get("red_count", 0) > 2 or solid.get("blue_count", 0) > 1:
        warn.append({
            "kind": "solid-red-blue-buttons",
            "message": (
                f"{solid.get('red_count', 0)} solid red button(s), "
                f"{solid.get('blue_count', 0)} solid blue button(s)"
            ),
            "detail": {"samples": solid.get("samples", [])[:20]},
        })

    # Accessibility. Duplicate ids are always a hard failure; the rest are
    # warnings unless they are numerous or --strict-a11y is set.
    accessibility = checks.get("accessibility") or {}

    duplicate_ids = accessibility.get("duplicate_ids") or {}
    if duplicate_ids.get("count", 0) > 0:
        hard.append({
            "kind": "a11y-duplicate-id",
            "message": f"{duplicate_ids.get('count')} duplicate id(s) in the DOM",
            "detail": {
                "count": duplicate_ids.get("count"),
                "samples": duplicate_ids.get("samples", [])[:20],
            },
        })

    unnamed = accessibility.get("unnamed_interactive") or {}
    if unnamed.get("count", 0) > 0:
        add_a11y(
            "a11y-unnamed-interactive",
            (
                f"{unnamed.get('count')} button(s)/link(s) without an "
                "accessible name (text, aria-label or aria-labelledby)"
            ),
            {"count": unnamed.get("count"), "samples": unnamed.get("samples", [])[:20]},
            hard_failure=int(unnamed.get("count") or 0) > A11Y_MANY_UNNAMED,
        )

    unlabeled = accessibility.get("unlabeled_controls") or {}
    if unlabeled.get("count", 0) > 0:
        add_a11y(
            "a11y-unlabeled-control",
            (
                f"{unlabeled.get('count')} form control(s) without "
                "label/aria-label/aria-labelledby"
            ),
            {"count": unlabeled.get("count"), "samples": unlabeled.get("samples", [])[:20]},
            hard_failure=int(unlabeled.get("count") or 0) > A11Y_MANY_UNLABELED,
        )

    clickable = accessibility.get("clickable_non_semantic") or {}
    if clickable.get("count", 0) > 0:
        add_a11y(
            "a11y-clickable-non-semantic",
            (
                f"{clickable.get('count')} clickable element(s) without "
                "role/tabindex (not keyboard accessible)"
            ),
            {"count": clickable.get("count"), "samples": clickable.get("samples", [])[:20]},
            hard_failure=int(clickable.get("count") or 0) > A11Y_MANY_CLICKABLE,
        )

    images = accessibility.get("images_missing_alt") or {}
    if images.get("count", 0) > 0:
        add_a11y(
            "a11y-image-alt",
            f"{images.get('count')} <img> element(s) without an alt attribute",
            {"count": images.get("count"), "samples": images.get("samples", [])[:20]},
        )

    tabs = accessibility.get("tabs") or {}
    if tabs.get("nav_items_non_semantic", 0) or tabs.get("tabs_missing_aria_selected", 0):
        add_a11y(
            "a11y-tab-semantics",
            (
                f"{tabs.get('nav_items_non_semantic', 0)}/{tabs.get('nav_item_total', 0)} "
                "nav item(s) are not button/a; "
                f"{tabs.get('tabs_missing_aria_selected', 0)}/{tabs.get('tabs_total', 0)} "
                'tab(s) lack aria-selected'
            ),
            {
                "nav_item_total": tabs.get("nav_item_total", 0),
                "nav_items_non_semantic": tabs.get("nav_items_non_semantic", 0),
                "tabs_total": tabs.get("tabs_total", 0),
                "tabs_missing_aria_selected": tabs.get("tabs_missing_aria_selected", 0),
                "samples": tabs.get("samples", [])[:25],
            },
        )

    modals = accessibility.get("modals") or {}
    if modals.get("missing_role_dialog", 0) > 0:
        add_a11y(
            "a11y-modal-role",
            (
                f"{modals.get('missing_role_dialog')} modal container(s) without "
                'role="dialog"'
            ),
            {
                "total": modals.get("total", 0),
                "missing_role_dialog": modals.get("missing_role_dialog", 0),
                "samples": modals.get("samples", [])[:10],
            },
        )

    # Console / page / HTTP / request failures collected for this screen.
    if screen_id is not None:
        vp = viewport or result.get("name")
        for entry in entries_for_screen(state["console_errors"], vp, screen_id):
            hard.append({"kind": "console-error", "message": entry.get("text", ""), "detail": entry})
        for entry in entries_for_screen(state["page_errors"], vp, screen_id):
            hard.append({"kind": "page-error", "message": entry.get("message", ""), "detail": entry})
        for entry in entries_for_screen(state["http_errors"], vp, screen_id):
            hard.append({
                "kind": "http-error",
                "message": f"HTTP {entry.get('status')} {entry.get('url')}",
                "detail": entry,
            })
        for entry in entries_for_screen(state["request_failures"], vp, screen_id):
            hard.append({
                "kind": "request-failure",
                "message": f"{entry.get('url')}: {entry.get('failure')}",
                "detail": entry,
            })



# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main(argv=None):
    args = parse_args(argv)

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print(
            "ERROR: Playwright is not installed.\n"
            "  pip install -r scripts/requirements-ui-audit.txt\n"
            "  python -m playwright install chromium",
            file=sys.stderr,
        )
        return 2

    try:
        from importlib.metadata import version as package_version
        playwright_version = package_version("playwright")
    except Exception:
        playwright_version = "unknown"

    base = args.url
    parsed = urlparse(base)
    base_path = parsed.path.rstrip("/")
    base_origin = f"{parsed.scheme}://{parsed.netloc}"
    out_dir = Path(args.out).expanduser().resolve()
    shots = out_dir / "screenshots"
    shots.mkdir(parents=True, exist_ok=True)

    state = {
        "phase": "boot",
        "viewport": None,
        "screen": None,
        "console_errors": [],
        "page_errors": [],
        "http_errors": [],
        "request_failures": [],
        "warnings": [],
        "ignored_console": [],
        "ignored_http": [],
        "ignored_requests": [],
    }
    failures = []
    warnings = []
    report = {
        "schema": "beammp-ui-audit/1",
        "generated_at": iso_now(),
        "base_url": base,
        "user": args.user,
        "playwright_version": playwright_version,
        "viewports_requested": [{"name": n, "width": w, "height": h} for n, w, h in VIEWPORTS],
        "tabs": [],
        "tabs_source": None,
        "login": None,
        "logout": None,
        "viewports": [],
        "summary": {},
        "failures": failures,
        "warnings": warnings,
        "ignored": {},
        "notes": [
            "wait_until=domcontentloaded; the dashboard polls every 2 s, so networkidle is never used",
            "401 responses on /api/* before login and after logout are expected and ignored",
            "contrast is computed from flattened solid backgrounds; gradient/image cases are reported separately",
            "each viewport audits every dashboard tab via switchNavTab(); per-tab data lives in viewports[].screens",
            "accessibility: duplicate ids always fail; missing accessible names/labels, clickable non-semantic elements, alt text, tab and modal semantics are warnings unless numerous or --strict-a11y is set",
        ],
    }

    started = time.monotonic()
    fatal_setup = None
    login_info = None
    logout_info = None

    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(headless=not args.headed)
        except Exception as exc:
            print(f"ERROR: could not launch Chromium: {exc}", file=sys.stderr)
            print("  python -m playwright install chromium", file=sys.stderr)
            return 2

        def on_response(response):
            try:
                status = int(response.status)
            except Exception:
                return
            if status < 400:
                return
            try:
                url = response.url
            except Exception:
                url = ""
            try:
                resource_type = response.request.resource_type
            except Exception:
                resource_type = ""

            phase = state["phase"]
            path = relative_path(url, base_path)
            entry = {
                "status": status,
                "url": url,
                "path": path,
                "resource_type": resource_type,
                "phase": phase,
                "viewport": state["viewport"],
                "screen": state["screen"],
                "origin": "same" if same_origin(url, base_origin) else "external",
            }

            if status == 404 and path.rstrip("/").endswith("/favicon.ico"):
                entry["ignored_reason"] = "favicon 404"
                state["ignored_http"].append(entry)
                return

            if status == 401 and path.startswith("/api/") and phase in ("login", "logout"):
                entry["ignored_reason"] = f"expected auth/polling 401 during {phase}"
                state["ignored_http"].append(entry)
                return

            if not same_origin(url, base_origin):
                entry["severity"] = "warning"
                entry["message"] = f"external resource returned HTTP {status}"
                state["warnings"].append(entry)
                return

            entry["severity"] = "hard"
            state["http_errors"].append(entry)

        def on_console(message):
            try:
                if message.type != "error":
                    return
                text = message.text or ""
            except Exception:
                return

            location = {}
            try:
                location = message.location or {}
            except Exception:
                pass
            location_url = location.get("url") or ""
            phase = state["phase"]
            low = text.lower()

            entry = {
                "text": text,
                "location": location_url,
                "phase": phase,
                "viewport": state["viewport"],
                "screen": state["screen"],
            }

            ignored_reason = None
            if "favicon.ico" in low:
                ignored_reason = "favicon 404"
            elif "resizeobserver loop" in low:
                ignored_reason = "benign ResizeObserver warning"
            elif "net::err_aborted" in low:
                ignored_reason = "navigation aborted a pending request"
            elif phase == "login" and ("401" in text or "unauthorized" in low):
                ignored_reason = "auth 401 before login"
            elif phase == "logout" and ("401" in text or "unauthorized" in low):
                ignored_reason = "polling 401 after logout"
            elif location_url.startswith(("chrome-extension://", "moz-extension://", "devtools://")):
                ignored_reason = "browser extension / devtools message"

            if ignored_reason:
                entry["ignored_reason"] = ignored_reason
                state["ignored_console"].append(entry)
                return

            if location_url and not same_origin(location_url, base_origin):
                entry["severity"] = "warning"
                entry["message"] = "console error from an external resource"
                state["warnings"].append(entry)
                return

            entry["severity"] = "hard"
            state["console_errors"].append(entry)

        def on_page_error(error):
            state["page_errors"].append({
                "message": str(error),
                "phase": state["phase"],
                "viewport": state["viewport"],
                "screen": state["screen"],
                "severity": "hard",
            })

        def on_request_failed(request):
            failure = request.failure or ""
            if "ERR_ABORTED" in str(failure).upper():
                state["ignored_requests"].append({
                    "url": request.url,
                    "failure": failure,
                    "phase": state["phase"],
                    "viewport": state["viewport"],
                    "screen": state["screen"],
                    "ignored_reason": "navigation abort",
                })
                return

            entry = {
                "url": request.url,
                "failure": failure,
                "resource_type": request.resource_type,
                "phase": state["phase"],
                "viewport": state["viewport"],
                "screen": state["screen"],
            }
            if not same_origin(request.url, base_origin):
                entry["severity"] = "warning"
                entry["message"] = "external request failed"
                state["warnings"].append(entry)
                return
            entry["severity"] = "hard"
            state["request_failures"].append(entry)

        try:
            context = browser.new_context(
                viewport={"width": 1280, "height": 800},
                color_scheme="dark",
                reduced_motion="reduce",
                ignore_https_errors=True,
            )
            context.set_default_timeout(args.timeout)
            page = context.new_page()
            page.on("response", on_response)
            page.on("console", on_console)
            page.on("pageerror", on_page_error)
            page.on("requestfailed", on_request_failed)

            try:
                login_info = do_login(page, args, base, base_path, state, shots)
            except Exception as exc:
                fatal_setup = f"login step failed: {type(exc).__name__}: {exc}"
                login_info = {"ok": False, "error": fatal_setup}

            if not login_info.get("ok"):
                add_failure(
                    failures,
                    "login",
                    "could not log in / verify the session",
                    detail=login_info,
                )
                try:
                    page.screenshot(
                        path=str(shots / "login-state.png"),
                        full_page=True,
                        animations="disabled",
                        caret="hide",
                    )
                    login_info["screenshot"] = "screenshots/login-state.png"
                except Exception:
                    pass
            else:
                tabs, tabs_source = collect_tabs(page, args.timeout)
                report["tabs"] = tabs
                report["tabs_source"] = tabs_source

                for index, (name, width, height) in enumerate(VIEWPORTS, start=1):
                    result = audit_viewport(
                        page, args, base, base_path, state, shots,
                        index, name, width, height, tabs,
                    )
                    report["viewports"].append(result)

                logout_info = do_logout(context, page, args, base, state)
                if not logout_info.get("ok"):
                    add_failure(
                        failures,
                        "logout",
                        "logout did not invalidate the session cleanly",
                        detail=logout_info,
                    )

            # Login-phase HTTP / console problems that were not viewport-scoped.
            for entry in state["http_errors"]:
                if entry.get("viewport") is None:
                    add_failure(
                        failures,
                        "http-error",
                        f"HTTP {entry.get('status')} {entry.get('url')}",
                        detail=entry,
                    )
            for entry in state["console_errors"]:
                if entry.get("viewport") is None:
                    add_failure(
                        failures,
                        "console-error",
                        entry.get("text", ""),
                        detail=entry,
                    )
            for entry in state["page_errors"]:
                if entry.get("viewport") is None:
                    add_failure(
                        failures,
                        "page-error",
                        entry.get("message", ""),
                        detail=entry,
                    )
            for entry in state["request_failures"]:
                if entry.get("viewport") is None:
                    add_failure(
                        failures,
                        "request-failure",
                        f"{entry.get('url')}: {entry.get('failure')}",
                        detail=entry,
                    )

        except Exception as exc:
            fatal_setup = f"{type(exc).__name__}: {exc}"
            add_failure(failures, "audit-exception", fatal_setup)
        finally:
            try:
                browser.close()
            except Exception:
                pass

    # Flatten per-viewport hard failures into the top-level list.
    for result in report["viewports"]:
        for failure in result["hard_failures"]:
            detail = dict(failure)
            detail["viewport"] = result["name"]
            failures.append(detail)
        for warning in result["warnings"]:
            warn = dict(warning)
            warn.setdefault("viewport", result["name"])
            warnings.append(warn)

    # Warnings collected directly by event handlers (external resources, etc.).
    for entry in state["warnings"]:
        warnings.append(entry)

    report["login"] = login_info
    report["logout"] = logout_info
    report["ignored"] = {
        "http": state["ignored_http"],
        "console": state["ignored_console"],
        "requests": state["ignored_requests"],
        "note": "auth 401 before login and polling 401 after logout are expected",
    }

    duration_ms = int((time.monotonic() - started) * 1000)
    hard_count = len(failures)
    warning_count = len(warnings)
    a11y_hard_count = sum(
        1 for item in failures if str(item.get("kind") or "").startswith("a11y-")
    )
    a11y_warning_count = sum(
        1 for item in warnings if str(item.get("kind") or "").startswith("a11y-")
    )
    report["summary"] = {
        "status": "fail" if hard_count or (args.strict and warning_count) else "pass",
        "hard_failures": hard_count,
        "warnings": warning_count,
        "viewports_checked": len(report["viewports"]),
        "screens_checked": sum(len(item.get("screens") or []) for item in report["viewports"]),
        "tabs_checked": len(report.get("tabs") or []),
        "duration_ms": duration_ms,
        "strict": bool(args.strict),
        "strict_a11y": bool(args.strict_a11y),
        "accessibility_hard_failures": a11y_hard_count,
        "accessibility_warnings": a11y_warning_count,
        "fatal_setup_error": fatal_setup,
    }

    report_path = out_dir / "report.json"
    try:
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception as exc:
        print(f"ERROR: could not write {report_path}: {exc}", file=sys.stderr)
        return 2

    # Human-readable console summary.
    print(f"[verify-ui] base: {base}")
    if login_info:
        state_label = "ok" if login_info.get("ok") else "FAILED"
        print(f"[verify-ui] login {args.user}: {state_label}")
    if report.get("tabs"):
        print(
            "[verify-ui] tabs ({source}): {tabs}".format(
                source=report.get("tabs_source") or "?",
                tabs=", ".join(report["tabs"]),
            )
        )
    for result in report["viewports"]:
        print(
            "[verify-ui] {name}: screens={screens} hard={hard} warnings={warn}".format(
                name=result["name"],
                screens=len(result.get("screens") or []),
                hard=len(result.get("hard_failures") or []),
                warn=len(result.get("warnings") or []),
            )
        )
        for screen in result.get("screens") or []:
            checks = screen.get("checks") or {}
            overflow = checks.get("overflow") or {}
            uppercase = checks.get("uppercase") or {}
            solid = checks.get("solid_buttons") or {}
            stretched = checks.get("stretched_inputs") or {}
            contrast = checks.get("contrast") or {}
            accessibility = checks.get("accessibility") or {}
            switch = screen.get("switch") or {}
            print(
                "    {tab:<12} switch={switch:<10} overflow={overflow} "
                "upper={uh}/{ub} red={red} blue={blue} stretched={stretched} "
                "contrast={contrast} a11y={a11y} hard={hard} warn={warn}".format(
                    tab=screen.get("tab", "?"),
                    switch="ok" if switch.get("ok") else "FAIL",
                    overflow=overflow.get("overflow_by", "?"),
                    uh=uppercase.get("heading_count", 0),
                    ub=uppercase.get("button_count", 0),
                    red=solid.get("red_count", 0),
                    blue=solid.get("blue_count", 0),
                    stretched=stretched.get("count", 0),
                    contrast=contrast.get("violation_count", 0),
                    a11y=a11y_issue_count(accessibility),
                    hard=len(screen.get("hard_failures") or []),
                    warn=len(screen.get("warnings") or []),
                )
            )

    if failures:
        print(f"[verify-ui] FAIL: {hard_count} hard failure(s)")
        for failure in failures[:12]:
            viewport = failure.get("viewport")
            tab = failure.get("tab")
            prefix_parts = [part for part in (viewport, tab) if part]
            prefix = f"{'/'.join(prefix_parts)}: " if prefix_parts else ""
            print(f"  - {failure.get('kind')}: {prefix}{failure.get('message')}")
        if hard_count > 12:
            print(f"  ... {hard_count - 12} more in report.json")
    else:
        print("[verify-ui] PASS: no hard failures")

    if warning_count:
        print(f"[verify-ui] {warning_count} warning(s) recorded")

    if a11y_hard_count or a11y_warning_count:
        strict_note = " (strict-a11y)" if args.strict_a11y else ""
        print(
            f"[verify-ui] a11y: {a11y_hard_count} hard failure(s), "
            f"{a11y_warning_count} warning(s){strict_note}"
        )

    print(f"[verify-ui] report: {report_path}")
    print(f"[verify-ui] screenshots: {shots}")

    if fatal_setup and not report["viewports"]:
        return 2
    if failures:
        return 1
    if args.strict and warnings:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
