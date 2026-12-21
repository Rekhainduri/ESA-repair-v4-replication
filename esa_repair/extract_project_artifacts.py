"""Automated project-artifact extractor v4: skips build/Tomcat target dirs, strips EL noise,
extracts Spring + Stripes/JSP routes, cleans HTML bodies, and fixes subpath live probing.
Uses 100% Python 3.11 standard library.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import time
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from typing import Dict, List, Set


SKIP_DIRS = {"target", "build", "node_modules", ".git", ".mvn", "dist", "out", "__pycache__"}

ROUTE_RE = re.compile(
    r'@(?:RequestMapping|GetMapping|PostMapping|PutMapping|DeleteMapping|UrlBinding)\s*\(\s*(?:value\s*=\s*)?["\']([^"\']+)["\']'
)
STRIPES_LINK_RE = re.compile(
    r'<stripes:(?:link|form)[^>]+(?:beanclass|action)\s*=\s*["\']([^"\']+)["\']',
    re.IGNORECASE,
)
STRIP_NOISE_RE = re.compile(
    r"<head\b[^>]*>.*?</head>|<script\b[^>]*>.*?</script>|<style\b[^>]*>.*?</style>|<!--.*?-->|<%--.*?--%>",
    re.IGNORECASE | re.DOTALL,
)
EL_EXPR_RE = re.compile(r"\$\{[^}]*\}|@\{[^}]*\}|#\{[^}]*\}|<%.*?%>")


def _clean_route(raw: str) -> str:
    s = raw.strip()
    if not s:
        return ""
    s = re.sub(r";jsessionid=[^?]+", "", s)
    s = s.split("?")[0].strip()
    # Ignore raw EL template variables or external URLs or static asset files
    if EL_EXPR_RE.search(s) or s.startswith(("http://", "https://", "mailto:", "javascript:", "#")):
        return ""
    if s.lower().endswith((".css", ".js", ".png", ".jpg", ".gif", ".ico", ".svg", ".woff", ".woff2", ".txt")):
        return ""
    return s


def _clean_html_snippet(raw: str, max_chars: int = 2400) -> str:
    body_only = STRIP_NOISE_RE.sub(" ", raw)
    # Collapse excessive blank lines while keeping structure readable
    lines = [l.rstrip() for l in body_only.splitlines() if l.strip()]
    return "\n".join(lines)[:max_chars]


class _DomCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.element_ids: Set[str] = set()
        self.input_names: Set[str] = set()
        self.routes: Set[str] = set()
        self.raw_hrefs: Set[str] = set()
        self.button_texts: Set[str] = set()
        self._capture_text = False
        self._buf: List[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if attr_map.get("id") and not EL_EXPR_RE.search(attr_map["id"]):
            self.element_ids.add(attr_map["id"].strip())
        if attr_map.get("name") and not EL_EXPR_RE.search(attr_map["name"]):
            self.input_names.add(attr_map["name"].strip())
        if t in ("a", "form", "area"):
            href = attr_map.get("href") or attr_map.get("action") or ""
            if href and not href.startswith(("#", "javascript:", "mailto:")) and not EL_EXPR_RE.search(href):
                clean_full = re.sub(r";jsessionid=[^?]+", "", href).strip()
                self.raw_hrefs.add(clean_full)
                cr = _clean_route(clean_full)
                if cr:
                    self.routes.add(cr)
        if t in ("img", "area", "input") and attr_map.get("alt"):
            alt = attr_map["alt"].strip()
            if alt and not EL_EXPR_RE.search(alt):
                self.button_texts.add(f"[alt]{alt[:40]}")
        if t in ("button", "a"):
            self._capture_text = True
            self._buf = []

    def handle_data(self, data: str) -> None:
        if self._capture_text:
            self._buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in ("button", "a") and self._capture_text:
            txt = " ".join("".join(self._buf).split())
            if txt and not EL_EXPR_RE.search(txt):
                self.button_texts.add(txt[:60])
            self._capture_text = False
            self._buf = []


def _parse_html(raw: str, collector: _DomCollector) -> None:
    try:
        collector.feed(raw)
        collector.close()
    except Exception:
        pass


def _is_skipped(path: pathlib.Path, app_dir: pathlib.Path) -> bool:
    try:
        rel_parts = path.relative_to(app_dir).parts
    except ValueError:
        rel_parts = path.parts
    return any(p.lower() in SKIP_DIRS for p in rel_parts[:-1])


def extract_from_app_dir(app_dir: pathlib.Path, project: str, base_url: str, live_probe: bool = True) -> dict:
    t0 = time.perf_counter()
    routes: Set[str] = set()
    collector = _DomCollector()
    html_snippets: Dict[str, str] = {}
    static_templates = 0
    auth_redirect_count = 0
    auth_gated_routes: List[str] = []
    live_pages_captured = 0

    if app_dir.exists():
        for jf in app_dir.rglob("*.java"):
            if _is_skipped(jf, app_dir) or "test" in [p.lower() for p in jf.parts]:
                continue
            txt = jf.read_text(encoding="utf-8", errors="replace")
            for m in ROUTE_RE.finditer(txt):
                r = m.group(1).strip()
                if r.startswith("/") and not EL_EXPR_RE.search(r):
                    routes.add(r)

        for ext in ("*.html", "*.htm", "*.jsp", "*.jspx"):
            for hf in app_dir.rglob(ext):
                if _is_skipped(hf, app_dir):
                    continue
                static_templates += 1
                raw = hf.read_text(encoding="utf-8", errors="replace")
                _parse_html(raw, collector)
                for sm in STRIPES_LINK_RE.finditer(raw):
                    sr = sm.group(1).strip()
                    if sr and not EL_EXPR_RE.search(sr):
                        routes.add(sr)
                rel = hf.relative_to(app_dir).as_posix()
                cleaned = _clean_html_snippet(raw, max_chars=2200)
                if cleaned:
                    html_snippets[rel] = cleaned

    routes |= collector.routes

    if live_probe and base_url:
        split_base = urllib.parse.urlsplit(base_url.rstrip("/"))
        base_host = f"{split_base.scheme}://{split_base.netloc}"
        base_path = split_base.path.rstrip("/")
        base_slash = base_host + base_path + "/"
        visited: Set[str] = set()
        queue: List[str] = [base_slash]

        # Seed queue properly preserving subpath (e.g. /jpetstore)
        for r in sorted(routes)[:20]:
            if r.startswith("/"):
                full_p = r if (not base_path or r.startswith(base_path + "/") or r == base_path) else f"{base_path}{r}"
                target = base_host + full_p
            else:
                target = urllib.parse.urljoin(base_slash, r)
            if target not in queue:
                queue.append(target)

        idx = 0
        while idx < len(queue) and len(visited) < 30:
            url = queue[idx]
            idx += 1
            if url in visited or not url.startswith(base_host):
                continue
            visited.add(url)
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "ESA-Repair-Extractor/2.0"})
                with urllib.request.urlopen(req, timeout=5.0) as resp:
                    final_url = resp.geturl()
                    final_split = urllib.parse.urlsplit(final_url)
                    final_path = (final_split.path or "/") + (f"?{final_split.query}" if final_split.query else "")
                    req_path = urllib.parse.urlsplit(url).path or "/"
                    if ("login" in final_path.lower() or "signin" in final_path.lower()) and (
                        "login" not in req_path.lower() and "signin" not in req_path.lower()
                    ):
                        auth_redirect_count += 1
                        auth_gated_routes.append(req_path)
                    ctype = resp.headers.get("Content-Type", "")
                    if resp.status < 400 and ("html" in ctype.lower() or not ctype):
                        body = resp.read().decode("utf-8", errors="replace")
                        before_hrefs = set(collector.raw_hrefs)
                        _parse_html(body, collector)
                        cleaned_live = _clean_html_snippet(body, max_chars=2600)
                        if cleaned_live:
                            html_snippets[f"LIVE:{final_path}"] = cleaned_live
                        live_pages_captured += 1
                        for new_h in sorted(collector.raw_hrefs - before_hrefs):
                            nxt = urllib.parse.urljoin(final_url, new_h)
                            if nxt.startswith(base_host) and nxt not in visited and nxt not in queue:
                                queue.append(nxt)
            except Exception:
                pass
        routes |= collector.routes

    css_selectors = sorted({f"#{i}" for i in collector.element_ids} | {f"[name='{n}']" for n in collector.input_names})
    elapsed = round(time.perf_counter() - t0, 3)
    completeness = (
        "partial_auth_gated"
        if auth_redirect_count > 0
        else ("low_coverage" if len(routes) < 3 and live_pages_captured < 2 else "complete")
    )
    return {
        "project": project,
        "base_url": base_url,
        "routes": sorted(routes),
        "element_ids": sorted(collector.element_ids),
        "input_names": sorted(collector.input_names),
        "button_texts": sorted(collector.button_texts),
        "css_selectors": css_selectors,
        "html_snippets": html_snippets,
        "extraction_sec": elapsed,
        "coverage_metrics": {
            "static_templates": static_templates,
            "live_pages_captured": live_pages_captured,
            "auth_redirect_count": auth_redirect_count,
            "auth_gated_routes": sorted(set(auth_gated_routes)),
            "context_completeness": completeness,
        },
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--app-dir", required=True)
    ap.add_argument("--url", required=True)
    ap.add_argument("--no-live", action="store_true")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    data = extract_from_app_dir(pathlib.Path(args.app_dir), args.project, args.url, not args.no_live)
    out_p = pathlib.Path(args.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(data, indent=2), encoding="utf-8")
    cm = data["coverage_metrics"]
    print(
        f"Extracted {len(data['routes'])} routes, {len(data['element_ids'])} IDs, "
        f"{len(data['input_names'])} names | live_pages={cm['live_pages_captured']} "
        f"auth_redirects={cm['auth_redirect_count']} status={cm['context_completeness']} "
        f"in {data['extraction_sec']}s -> {out_p}"
    )


if __name__ == "__main__":
    main()
