"""Confidence-gated, progressive failure-specific evidence slicing (v4, 100% stdlib)."""
from __future__ import annotations

import re
from typing import List, Tuple

from .models import ExecutionResult, ProjectArtifacts


MISSING_SEL_RE = re.compile(r"Element not found \{([^}]+)\}")


def _extract_error_lines(log: str, max_lines: int = 30) -> str:
    lines = [
        l for l in log.splitlines()
        if any(
            k in l
            for k in (
                "[ERROR]",
                "Exception",
                "Error",
                "error:",
                "Caused by",
                "Element not found",
                "Timeout",
                "Element should",
                "expected:",
                "List size mismatch",
            )
        )
    ]
    if not lines:
        lines = log.splitlines()[-max_lines:]
    return "\n".join(lines[:max_lines])


def _filter_relevant_items(items: List[str], tokens: set, limit: int) -> List[str]:
    if not items:
        return []
    scored = []
    for it in items:
        il = it.lower()
        sc = sum(1 for t in tokens if len(t) >= 3 and t in il)
        scored.append((-sc, len(it), it))
    scored.sort()
    return [it for _, _, it in scored[:limit]]


def _rank_snippets(test_code: str, error_log: str, snippets: dict, top_k: int = 2) -> Tuple[List[Tuple[str, str]], int]:
    tokens = set(re.findall(r"[a-zA-Z0-9_/-]{3,}", (test_code + "\n" + error_log).lower()))
    url_hints = set(re.findall(r"['\"](/[a-zA-Z0-9_./-]*)['\"]", test_code.lower()))
    scored = []
    for k, v in snippets.items():
        kl = k.lower()
        vl = v.lower()
        score = 0
        if kl.startswith("live:"):
            score += 6
        for u in url_hints:
            seg = u.strip("/").split("/")[0]
            if u in kl or (seg and len(seg) >= 3 and seg in kl):
                score += 12
            if u in vl or (seg and len(seg) >= 3 and seg in vl):
                score += 5
        for tok in tokens:
            if len(tok) >= 4 and tok in kl:
                score += 3
            elif len(tok) >= 5 and tok in vl:
                score += 1
        scored.append((score, k, v))
    scored.sort(key=lambda x: (-x[0], 0 if x[1].startswith("LIVE:") else 1, x[1]))
    top_score = scored[0][0] if scored else 0
    return [(k, v) for _, k, v in scored[:top_k]], top_score


def assess_context_confidence(test_code: str, error_log: str, artifacts: ProjectArtifacts | None) -> Tuple[bool, str]:
    """Selective context gate: suppress misleading context when app uses unauthenticated
    redirects on target routes or when extracted snippets have low specificity.
    """
    if not artifacts:
        return False, "NO_ARTIFACTS"

    auth_redirects = int(getattr(artifacts, "auth_redirect_count", 0))
    auth_routes = set(getattr(artifacts, "auth_gated_routes", []))
    url_hints = set(re.findall(r"open\s*\(\s*['\"](/[^'\"]*)['\"]\s*\)", test_code))
    _, top_score = _rank_snippets(test_code, error_log, artifacts.html_snippets, top_k=2)

    if auth_redirects > 0:
        for u in url_hints:
            if u in auth_routes or (u not in ("/", "/login", "/register") and not any(u in k for k in artifacts.html_snippets if k.startswith("LIVE:"))):
                return False, f"FALLBACK_AUTH_GATED({u})"
        if top_score < 12 and any(k in test_code.lower() for k in ("deposit", "withdraw", "dashboard", "account", "transfer")):
            return False, "FALLBACK_LOW_COVERAGE_AUTH"

    if not artifacts.routes and not artifacts.html_snippets:
        return False, "FALLBACK_EMPTY_ARTIFACTS"

    if top_score < 8 and not url_hints:
        return False, f"FALLBACK_LOW_SPECIFICITY(score={top_score})"

    return True, f"HIGH_CONFIDENCE(score={top_score})"


def build_evidence_slice(
    layer: str,
    exec_res: ExecutionResult,
    artifacts: ProjectArtifacts | None,
    test_code: str = "",
    use_slicing: bool = True,
    use_context_gate: bool = False,
    attempt: int = 1,
) -> Tuple[str, str]:
    """Returns (evidence_text, context_gate_status)."""
    if not use_slicing:
        art_txt = ""
        if artifacts:
            art_txt = (
                f"Routes: {artifacts.routes[:60]}\n"
                f"IDs: {artifacts.element_ids[:60]}\n"
                f"InputNames: {artifacts.input_names[:60]}\n"
                f"ButtonTexts: {artifacts.button_texts[:40]}\n"
            )
        txt = (
            f"=== COMPILE LOG ===\n{exec_res.compile_log[-3000:]}\n"
            f"=== RUNTIME LOG ===\n{exec_res.runtime_log[-3000:]}\n"
            f"=== PROJECT ARTIFACTS ===\n{art_txt}"
        )
        return txt, "NO_SLICING"

    parts: List[str] = [f"Failure Layer: {layer}"]
    gate_status = "LOG_ONLY"

    if layer == "COMPILATION":
        parts.append("Relevant Compiler Errors:\n" + _extract_error_lines(exec_res.compile_log, 25))
        parts.append(
            "Allowed Test Libraries (from pom.xml): JUnit 5 (org.junit.jupiter.api.*), "
            "Selenide 7.9.3 (com.codeborne.selenide.*), Selenium 4.19.1, AssertJ 3.26.3."
        )
        return "\n\n".join(parts), "COMPILE_SLICE"

    if layer == "DRIVER":
        parts.append("Relevant Driver Errors:\n" + _extract_error_lines(exec_res.runtime_log, 20))
        if artifacts:
            parts.append(
                f"Target baseUrl: {artifacts.base_url} | Use Configuration.headless = true; "
                "do NOT hardcode local chromedriver.exe paths."
            )
            gate_status = "DRIVER_SLICE"
        return "\n\n".join(parts), gate_status

    if layer in ("LOCATOR_ROUTE", "ASSERTION"):
        err_lines = _extract_error_lines(exec_res.runtime_log, 25)
        parts.append("Relevant Runtime Errors:\n" + err_lines)

        # Actionable failure-pattern diagnostics (100% general Selenide/Selenium hints)
        if "By.linkText:" in err_lines:
            parts.append(
                "Diagnostic Hint: By.linkText failed because navigation may use image links (<a><img></a>), "
                "<area alt=...>, or substring text; match by a[href*='...'] or partial text/alt."
            )
        if any(bad in test_code + err_lines for bad in (":contains(", ":last", ":first", "[0]")):
            parts.append(
                "Diagnostic Hint: Standard CSS does NOT support jQuery :contains(), :last, :first, or trailing [0]; "
                "use $$(\"selector\").findBy(Condition.text(...)), :last-child, :first-child, or $$(\"...\").get(0)."
            )

        is_pure_assertion = layer == "ASSERTION" and not MISSING_SEL_RE.search(err_lines)
        include_ctx = bool(artifacts) and (not is_pure_assertion or attempt > 1)
        if include_ctx and artifacts and use_context_gate:
            include_ctx, gate_status = assess_context_confidence(test_code, err_lines, artifacts)
        elif include_ctx and artifacts:
            gate_status = "UNCONDITIONAL_APP_SLICE"

        if include_ctx and artifacts:
            query_tokens = set(re.findall(r"[a-zA-Z0-9_-]{3,}", (test_code + "\n" + err_lines).lower()))
            # Progressive compactness on Attempt 1 in B4 to avoid over-prompting / token bloat
            item_lim = 20 if (use_context_gate and attempt == 1) else 35
            snip_k = 1 if (use_context_gate and attempt == 1) else 2
            snip_chars = 1600 if (use_context_gate and attempt == 1) else 2000

            parts.append(f"Target baseUrl: {artifacts.base_url}")
            parts.append("Relevant Routes: " + ", ".join(_filter_relevant_items(artifacts.routes, query_tokens, item_lim)))
            parts.append("Relevant IDs: " + ", ".join(_filter_relevant_items(artifacts.element_ids, query_tokens, item_lim)))
            parts.append("Relevant Input Names: " + ", ".join(_filter_relevant_items(artifacts.input_names, query_tokens, item_lim)))
            parts.append("Relevant Buttons/Links: " + ", ".join(_filter_relevant_items(artifacts.button_texts, query_tokens, item_lim)))
            if artifacts.html_snippets:
                ranked, _ = _rank_snippets(test_code, err_lines, artifacts.html_snippets, top_k=snip_k)
                for sk, sv in ranked:
                    parts.append(f"Matched DOM/Template ({sk}):\n{sv[:snip_chars]}")

        if layer == "ASSERTION":
            parts.append(
                "Constraint: Preserve all workflow actions and assertions; align expected text/tag or wait timing "
                "strictly against the observed page/error without weakening assertions into generic fallback chains."
            )
        return "\n\n".join(parts), gate_status

    parts.append("Relevant Execution Log:\n" + _extract_error_lines(exec_res.runtime_log or exec_res.compile_log, 25))
    return "\n\n".join(parts), gate_status
