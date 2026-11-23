"""Check the app's pages in the engine its window uses, without opening a window.

The window is the Mac's own WebKit, and on an older macOS that is years behind the browser a
page is usually tried in. It ignores CSS it doesn't know without a word, lacks newer
JavaScript, and lays controls out a little differently, so a page that's right in Chrome can
be wrong in the app. This loads the page in a WebKit view that is never put on the screen
and, at the window's usual and smallest sizes, goes through every page and lists:

- anything wider than the page or the box it's in, a title on two lines (`LAYOUT`);
- every rule of the stylesheet this WebKit doesn't understand (`STYLES`);
- every script error, and every request the server failed, on the way.

    uv run spy0dte-app --check                 # every page
    uv run spy0dte-app --check --only Today    # only the pages so named in the sidebar

A page that isn't on the screen is never asked to draw, so the charts stay blank here: this
checks how a page is laid out and whether its script runs, not what's painted. It reads
what the app reads, keeps nothing, and captures nothing of the screen.
"""

from __future__ import annotations

import json
from collections.abc import Callable

# Run in the page before its own script: note every error and every request the server
# failed, and count what's still loading. "The next frame" never comes for a page that isn't
# drawn, so here it means "in a moment", which lets the code waiting for one run.
EARLY = r"""
(() => {
  window.__errors = [];
  addEventListener("error", (e) => __errors.push(
    `${e.message}${e.filename ? ` (${e.filename.split("/").pop()}:${e.lineno})` : ""}`));
  addEventListener("unhandledrejection", (e) => __errors.push(
    String((e.reason && (e.reason.message || e.reason)) || "a promise was rejected")
      .slice(0, 300)));
  window.__loading = 0;
  const loading = (promise) => {
    __loading += 1;
    return promise.finally(() => { __loading -= 1; });
  };
  const realFetch = window.fetch;
  window.fetch = (...a) => loading(realFetch(...a)).then((r) => {
    if (r.status >= 500) {
      __errors.push(`the server answered ${r.status} for ${new URL(r.url).pathname}`);
    }
    return r;
  });
  for (const kind of ["json", "text"]) {
    const real = Response.prototype[kind];
    Response.prototype[kind] = function (...a) { return loading(real.apply(this, a)); };
  }
  window.requestAnimationFrame = (f) => setTimeout(() => f(performance.now()), 16);
  window.cancelAnimationFrame = (id) => clearTimeout(id);
})();
"""

# The pages to go through: the sidebar's, the longest-named strategy's own, the builder,
# the week on a page.
PAGES = r"""
const pages = [...document.querySelectorAll(".nav-item")].map(
  (b) => [b.textContent.trim(), `show(${JSON.stringify(b.dataset.view)})`]);
let longest = "";
try {
  for (const r of (await (await fetch("/api/strategies")).json()).rows) {
    if (r.name.length > longest.length) longest = r.name;
  }
} catch (e) { /* no scoreboard yet */ }
if (longest) pages.push([`Strategy (${longest})`, `show("strategy", ${JSON.stringify(longest)})`]);
pages.push(["New strategy", 'show("builder")']);
pages.push(["The week on a page", "openReport()"]);
return JSON.stringify(pages);
"""

# What doesn't fit on the page now shown.
LAYOUT = r"""
const main = document.getElementById("main"), view = document.querySelector(".view.active");
if (!view) return JSON.stringify(["no page is shown"]);
const edge = main.getBoundingClientRect().right;
const name = (e) => {
  const classes = typeof e.className === "string" ? e.className.trim() : "";
  return e.tagName.toLowerCase() + (e.id ? `#${e.id}` : "") +
    (classes ? `.${classes.split(/\s+/).slice(0, 2).join(".")}` : "");
};
const scrolls = (e) => ["auto", "scroll"].includes(getComputedStyle(e).overflowX);
const found = [], reported = [];
if (main.scrollWidth > main.clientWidth + 1) {
  found.push(`the page scrolls sideways (${main.scrollWidth}px in a space of ${main.clientWidth})`);
}
for (const e of view.querySelectorAll("*")) {
  if (e.closest("svg, canvas") || reported.some((r) => r.contains(e))) continue;
  const r = e.getBoundingClientRect();
  if (!r.width || !r.height) continue;
  let p = e.parentElement, scrolled = false;
  while (p && p !== main) { if (scrolls(p)) { scrolled = true; break; } p = p.parentElement; }
  if (scrolled) continue;  // inside something meant to scroll sideways
  const box = e.parentElement.getBoundingClientRect();
  if (r.right > edge + 1) {
    reported.push(e);
    found.push(`${name(e)} sticks out of the page by ${Math.round(r.right - edge)}px`);
  } else if (r.right > box.right + 1.5 && getComputedStyle(e).position !== "absolute" &&
             getComputedStyle(e.parentElement).overflowX === "visible") {
    reported.push(e);
    const by = Math.round(r.right - box.right);
    found.push(`${name(e)} is ${by}px wider than ${name(e.parentElement)}`);
  }
}
for (const h of view.querySelectorAll(".view-head h1")) {
  const line = parseFloat(getComputedStyle(h).lineHeight) || h.offsetHeight;
  const lines = Math.round(h.offsetHeight / line);
  if (h.offsetHeight > line * 1.5) found.push(`the title "${h.textContent}" takes ${lines} lines`);
}
return JSON.stringify(found);
"""

# What this WebKit doesn't understand of the stylesheet. A selector is tried as a rule of
# its own (one it doesn't know loses the whole rule); a property spelled both with and
# without a prefix in one rule is understood if either is, and one written for another
# engine (-moz-) isn't its to understand; a custom property's value is tried as the kinds of
# value such properties hold.
STYLES = r"""
const sheet = await (await fetch("/app.css", { cache: "no-store" })).text();
const css = sheet.replace(/\/\*[\s\S]*?\*\//g, "");
const split = (text, by) => {  // at `by`, outside quotes and brackets
  const out = [];
  let depth = 0, quote = "", from = 0;
  for (let i = 0; i < text.length; i += 1) {
    const c = text[i];
    if (quote) { if (c === quote) quote = ""; }
    else if (c === '"' || c === "'") quote = c;
    else if (c === "(") depth += 1;
    else if (c === ")") depth -= 1;
    else if (c === by && !depth) { out.push(text.slice(from, i)); from = i + 1; }
  }
  out.push(text.slice(from));
  return out;
};
const kinds = ["color", "background", "width", "box-shadow", "font-family", "font", "transition",
  "filter", "transform", "border", "font-weight", "animation", "z-index", "line-height", "padding"];
const steps = /^(from|to|[\d.]+%)(\s*,\s*(from|to|[\d.]+%))*$/;  // inside @keyframes
const scratch = document.head.appendChild(document.createElement("style")).sheet;
const parses = (selector) => {
  try {
    scratch.insertRule(`${selector} {}`, 0);
    scratch.deleteRule(0);
    return true;
  } catch (e) {
    return false;
  }
};
const bad = new Set();
for (const [, head, body] of css.matchAll(/([^{}]*)\{([^{}]*)\}/g)) {
  const selector = head.trim();
  if (selector && !selector.startsWith("@") && !steps.test(selector) && !parses(selector)) {
    const which = split(selector, ",").map((s) => s.trim()).filter((s) => !parses(s));
    bad.add(`the selector ${which.join(", ") || selector}`);
  }
  // each property, whatever its prefix: what was written, if no spelling of it is understood
  const written = new Map();
  for (const d of split(body, ";")) {
    const at = d.indexOf(":");
    if (at < 0) continue;
    const prop = d.slice(0, at).trim();
    const value = d.slice(at + 1).trim().replace(/\s*!important$/, "");
    if (!prop || !value || /^-(moz|ms|o)-/.test(prop)) continue;
    const custom = prop.startsWith("--");
    const ok = value.includes("var(") ||
      (custom ? kinds.some((k) => CSS.supports(k, value)) : CSS.supports(prop, value));
    const key = custom ? prop : prop.replace(/^-webkit-/, "");
    if (ok) written.set(key, "");
    else if (!written.has(key)) written.set(key, `${prop}: ${value}`);
  }
  for (const text of written.values()) {
    if (text) bad.add(`${text}  (in ${selector.slice(0, 60)})`);
  }
}
for (const [, query] of css.matchAll(/@media([^{]+)\{/g)) {
  if (matchMedia(query.trim()).media === "not all") bad.add(`the media query ${query.trim()}`);
}
for (const [, rule] of css.matchAll(/@([a-z-]+)/g)) {
  if (!["media", "keyframes", "font-face", "supports", "import"].includes(rule)) {
    bad.add(`an @${rule} rule, which this check can't vouch for`);
  }
}
scratch.ownerNode.remove();
return JSON.stringify([...bad]);
"""


class Unavailable(RuntimeError):
    """There's no WebKit to check with (not a Mac), or the page never loaded."""


class Page:
    """The app's page in a WebKit view that is never put on the screen."""

    def __init__(self, url: str, size: tuple[int, int]) -> None:
        try:
            import AppKit
            import Foundation
            import WebKit
        except ImportError as e:
            raise Unavailable("it needs a Mac: the app's window is the Mac's own WebKit") from e
        self._appkit, self._foundation, self._webkit = AppKit, Foundation, WebKit
        app = AppKit.NSApplication.sharedApplication()
        app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyProhibited)  # no Dock icon
        conf = WebKit.WKWebViewConfiguration.alloc().init()
        nothing_kept = WebKit.WKWebsiteDataStore.nonPersistentDataStore()
        conf.setWebsiteDataStore_(nothing_kept)
        conf.userContentController().addUserScript_(
            WebKit.WKUserScript.alloc().initWithSource_injectionTime_forMainFrameOnly_(
                EARLY, WebKit.WKUserScriptInjectionTimeAtDocumentStart, True
            )
        )
        frame = Foundation.NSMakeRect(0, 0, *size)
        self._window = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            frame, AppKit.NSWindowStyleMaskBorderless, AppKit.NSBackingStoreBuffered, False
        )
        self._view = WebKit.WKWebView.alloc().initWithFrame_configuration_(frame, conf)
        self._window.setContentView_(self._view)
        self.engine = str(
            Foundation.NSBundle.bundleForClass_(WebKit.WKWebView)
            .infoDictionary()
            .get("CFBundleVersion", "?")
        )
        target = Foundation.NSURL.URLWithString_(url)
        self._view.loadRequest_(Foundation.NSURLRequest.requestWithURL_(target))
        for _ in range(300):  # until the page is there, with its script
            self.spin(0.1)
            state = self.run(
                "return [location.protocol, document.readyState, typeof show].join(' ')"
            )
            if state.startswith("http") and " complete " in state:
                if not state.endswith("function"):
                    errors = "; ".join(json.loads(self.run("return JSON.stringify(__errors)")))
                    raise Unavailable(
                        f"the page's script didn't start ({errors or 'no error given'})"
                    )
                return
        raise Unavailable(f"the page never loaded from {url}")

    def spin(self, seconds: float) -> None:
        """Let WebKit work for a while."""
        until = self._foundation.NSDate.dateWithTimeIntervalSinceNow_(seconds)
        self._foundation.NSRunLoop.currentRunLoop().runUntilDate_(until)

    def run(self, body: str, limit: float = 30.0):
        """Run the body of a function in the page (it may `await`) and return what it does."""
        got: dict = {}

        def done(value, error) -> None:
            got["value"], got["error"] = value, error

        self._view.callAsyncJavaScript_arguments_inFrame_inContentWorld_completionHandler_(
            body, None, None, self._webkit.WKContentWorld.pageWorld(), done
        )
        waited = 0.0
        while not got and waited < limit:
            self.spin(0.02)
            waited += 0.02
        if not got:
            raise Unavailable("the page stopped answering")
        if got["error"] is not None:
            info = got["error"].userInfo() or {}
            said = info.get("WKJavaScriptExceptionMessage") or got["error"].localizedDescription()
            raise RuntimeError(f"the check's own script failed in the page: {said}")
        return got["value"]

    def resize(self, size: tuple[int, int]) -> None:
        frame = self._foundation.NSMakeRect(0, 0, *size)
        self._window.setContentSize_(frame.size)
        self._view.setFrame_(frame)
        self.spin(0.3)

    def settle(self, quiet: float = 0.5, limit: float = 60.0) -> None:
        """Wait until the page has had nothing loading for a moment."""
        still = waited = 0.0
        while still < quiet and waited < limit:
            self.spin(0.1)
            waited += 0.1
            still = still + 0.1 if self.run("return __loading") == 0 else 0.0

    def errors(self) -> list[str]:
        """The script errors since last asked."""
        return json.loads(self.run("const seen = __errors.splice(0); return JSON.stringify(seen)"))


def check(
    url: str,
    sizes: tuple[tuple[int, int], ...],
    log: Callable[[str], None] = print,
    only: tuple[str, ...] = (),
) -> list[str]:
    """Go through the app's pages at each window size and return what's wrong, a line each:
    [] when all is well. `only` keeps it to the pages whose sidebar names start that way."""
    page = Page(f"{url}?app=1", sizes[0])
    log(f"Checking the app's pages in the Mac's WebKit ({page.engine}), off the screen.")
    page.settle()
    found = [
        f"the stylesheet: this WebKit doesn't understand {x}" for x in json.loads(page.run(STYLES))
    ]
    found += [f"at the start: {e}" for e in page.errors()]
    wanted = tuple(name.lower() for name in only)
    pages = [
        (name, script)
        for name, script in json.loads(page.run(PAGES))
        if not wanted or name.lower().startswith(wanted)
    ]
    for size in sizes:
        page.resize(size)
        where = f"{size[0]} x {size[1]}"
        for name, script in pages:
            page.run(f"{script}; return 1")
            page.settle()
            wrong = json.loads(page.run(LAYOUT)) + page.errors()
            found += [f"{name}, at {where}: {x}" for x in wrong]
        log(f"  {where}: {len(pages)} page{'' if len(pages) == 1 else 's'}")
    return found
