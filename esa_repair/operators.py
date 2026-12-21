"""Tier-1 deterministic failure-specific repair operators v4 (high precision only).
Eliminates low-yield blind import injection (C3) when javac doesn't cite missing symbols,
removes risky low-cutoff route guessing (L1), and adds universal CSS/Selenide syntax repairs (S1-S3).
"""
from __future__ import annotations

import difflib
import re
from typing import List, Tuple

from .models import ProjectArtifacts


FENCE_RE = re.compile(r"^```[a-zA-Z]*\s*\n|\n```\s*$", re.MULTILINE)
URL_OPEN_RE = re.compile(r'open\s*\(\s*["\'](/[^"\']*)["\']\s*\)')
SELECTOR_RE = re.compile(r'\$\s*\(\s*["\']([#.][^"\']+|\[name=[\'"]([^\'"]+)[\'"]\])["\']\s*\)')


def apply_compile_operators(code: str, compile_log: str, class_hint: str | None = None) -> Tuple[str, List[str]]:
    applied: List[str] = []
    out = code

    # C1: Strip markdown fences
    if "```" in out:
        cleaned = FENCE_RE.sub("", out).strip()
        if cleaned != out:
            out = cleaned
            applied.append("C1_StripMarkdownFences")

    # C2: Normalize JUnit 4 -> JUnit 5 imports & annotations
    junit4_replacements = [
        ("import org.junit.Test;", "import org.junit.jupiter.api.Test;"),
        ("import org.junit.Before;", "import org.junit.jupiter.api.BeforeEach;"),
        ("import org.junit.BeforeClass;", "import org.junit.jupiter.api.BeforeAll;"),
        ("import org.junit.After;", "import org.junit.jupiter.api.AfterEach;"),
        ("import org.junit.AfterClass;", "import org.junit.jupiter.api.AfterAll;"),
        ("import org.junit.Assert;", "import org.junit.jupiter.api.Assertions;"),
        ("import static org.junit.Assert.", "import static org.junit.jupiter.api.Assertions."),
        ("@BeforeClass", "@BeforeAll"),
        ("@AfterClass", "@AfterAll"),
        (r"@Before\b", "@BeforeEach"),
        (r"@After\b", "@AfterEach"),
    ]
    before_c2 = out
    for old, new in junit4_replacements:
        if old.endswith(r"\b"):
            out = re.sub(old, new, out)
        else:
            out = out.replace(old, new)
    if out != before_c2:
        applied.append("C2_JUnit4ToJUnit5")

    # C3 (High-Precision): Only inject imports explicitly cited in javac "cannot find symbol"
    missing_syms = set(re.findall(r"symbol:\s*(?:class|variable|method)\s+([A-Za-z0-9_]+)", compile_log))
    if missing_syms or "does not exist" in compile_log:
        symbol_map = {
            "Configuration": "import com.codeborne.selenide.Configuration;",
            "SelenideElement": "import com.codeborne.selenide.SelenideElement;",
            "ElementsCollection": "import com.codeborne.selenide.ElementsCollection;",
            "WebDriverRunner": "import com.codeborne.selenide.WebDriverRunner;",
            "WebDriverManager": "import io.github.bonigarcia.wdm.WebDriverManager;",
            "Condition": "import com.codeborne.selenide.Condition;",
            "CollectionCondition": "import com.codeborne.selenide.CollectionCondition;",
            "By": "import org.openqa.selenium.By;",
            "Keys": "import org.openqa.selenium.Keys;",
            "Assertions": "import org.junit.jupiter.api.Assertions;",
            "Test": "import org.junit.jupiter.api.Test;",
            "BeforeAll": "import org.junit.jupiter.api.BeforeAll;",
            "BeforeEach": "import org.junit.jupiter.api.BeforeEach;",
            "AfterEach": "import org.junit.jupiter.api.AfterEach;",
            "Selenide": "import static com.codeborne.selenide.Selenide.*;",
            "Duration": "import java.time.Duration;",
        }
        needed_imports = []
        for sym, imp in symbol_map.items():
            if sym in missing_syms and imp not in out:
                needed_imports.append(imp)
        if ("$" in missing_syms or "open" in missing_syms) and "import static com.codeborne.selenide.Selenide.*;" not in out:
            needed_imports.append("import static com.codeborne.selenide.Selenide.*;")
        if any(s in missing_syms for s in ("visible", "exist", "text", "exactText", "value")) and "import static com.codeborne.selenide.Condition.*;" not in out:
            needed_imports.append("import static com.codeborne.selenide.Condition.*;")
        if any(s in missing_syms for s in ("assertEquals", "assertTrue", "assertFalse", "assertNotNull")) and "org.junit.jupiter.api.Assertions" not in out:
            needed_imports.append("import static org.junit.jupiter.api.Assertions.*;")
        if "assertThat" in missing_syms and "org.assertj.core.api.Assertions" not in out:
            needed_imports.append("import static org.assertj.core.api.Assertions.assertThat;")

        if needed_imports:
            dedup = list(dict.fromkeys(needed_imports))
            insert_block = "\n".join(dedup) + "\n"
            pkg_m = re.search(r"^(package\s+[^;]+;\s*\n)", out, re.MULTILINE)
            if pkg_m:
                idx = pkg_m.end()
                out = out[:idx] + "\n" + insert_block + out[idx:]
            else:
                out = insert_block + out
            applied.append("C3_SymbolTargetedImports")

    # C4: Remove duplicate import lines
    seen_imp = set()
    new_lines = []
    dup_removed = False
    for line in out.splitlines():
        s = line.strip()
        if s.startswith("import ") and s.endswith(";"):
            if s in seen_imp:
                dup_removed = True
                continue
            seen_imp.add(s)
        new_lines.append(line)
    if dup_removed:
        out = "\n".join(new_lines)
        applied.append("C4_DeduplicateImports")

    # C5: Ensure public class declaration
    if not re.search(r"\bpublic\s+class\s+", out) and re.search(r"\bclass\s+[A-Za-z_]", out):
        out = re.sub(r"\bclass\s+([A-Za-z_][A-Za-z0-9_]*)", r"public class \1", out, count=1)
        applied.append("C5_EnsurePublicClass")

    # C6: Common Selenide/Assert compatibility fixes
    before_c6 = out
    out = out.replace("Condition.be(", "Condition.visible")
    out = out.replace("CollectionCollectionCondition.", "CollectionCondition.")
    if "CollectionCondition" in out and "import com.codeborne.selenide.CollectionCondition;" not in out:
        out = re.sub(
            r"^(package\s+[^;]+;\s*\n)",
            r"\1\nimport com.codeborne.selenide.CollectionCondition;\n",
            out,
            count=1,
            flags=re.MULTILINE,
        )
    out = re.sub(r"\.shouldHaveSize\s*\(\s*([^)]+)\s*\)", r".shouldHave(CollectionCondition.size(\1))", out)
    out = re.sub(r'(?<!\$)\$\(\s*("[^"]+")\s*\)\.findBy\s*\(', r"$$(\1).findBy(", out)
    if out != before_c6:
        applied.append("C6_ApiAndAssertFix")

    return out, applied


def apply_driver_operators(code: str, base_url: str) -> Tuple[str, List[str]]:
    applied: List[str] = []
    out = code

    # D1: Strip hardcoded driver binary paths
    cleaned, n1 = re.subn(
        r'System\.setProperty\(\s*"webdriver\.chrome\.driver"\s*,\s*"[^"]*"\s*\)\s*;',
        "// D1: normalized driver resolution via Selenium Manager",
        out,
    )
    if n1 > 0:
        out = cleaned
        applied.append("D1_StripHardcodedDriverPath")

    # D2: Enforce headless=true & project baseUrl
    before_d2 = out
    out = re.sub(r"Configuration\.headless\s*=\s*false\s*;", "Configuration.headless = true;", out)
    if base_url:
        out = re.sub(
            r'Configuration\.baseUrl\s*=\s*"[^"]*"\s*;',
            f'Configuration.baseUrl = "{base_url}";',
            out,
        )
    if out != before_d2:
        applied.append("D2_NormalizeHeadlessAndBaseUrl")

    return out, applied


def apply_locator_route_operators(code: str, artifacts: ProjectArtifacts) -> Tuple[str, List[str]]:
    applied: List[str] = []
    out = code

    # S1: Fix illegal jQuery pseudo-selectors (:last, :first) inside Selenide CSS strings
    before_s1 = out
    out = re.sub(r'\$(\$\s*\(\s*"[^"]*):last(")', r"\1:last-child\2", out)
    out = re.sub(r'\$(\s*\(\s*"[^"]*):last(")', r"\1:last-child\2", out)
    out = re.sub(r'\$(\$\s*\(\s*"[^"]*):first(")', r"\1:first-child\2", out)
    out = re.sub(r'\$(\s*\(\s*"[^"]*):first(")', r"\1:first-child\2", out)
    if out != before_s1:
        applied.append("S1_FixCssPseudoSelector")

    # S2: Fix illegal trailing [0] / [1] index inside $("selector[N]") -> $$("selector").get(N)
    before_s2 = out
    out = re.sub(
        r'(?<!\$)\$\(\s*"([^"\[]+(?:\[[^\]]+\])*)\[(\d+)\]"\s*\)',
        r'$$("\1").get(\2)',
        out,
    )
    if out != before_s2:
        applied.append("S2_FixSelectorIndexToCollectionGet")

    # S3: Fix illegal jQuery :contains('txt') in $("tag:contains('txt')") -> $$("tag").findBy(Condition.text("txt"))
    before_s3 = out
    out = re.sub(
        r'(?<!\$)\$\(\s*"([A-Za-z0-9_.#*\-\[\]=]+):contains\(\s*\'([^\']+)\'\s*\)"\s*\)',
        r'$$("\1").findBy(Condition.text("\2"))',
        out,
    )
    if out != before_s3:
        if "import com.codeborne.selenide.Condition;" not in out:
            out = re.sub(
                r"^(package\s+[^;]+;\s*\n)",
                r"\1\nimport com.codeborne.selenide.Condition;\n",
                out,
                count=1,
                flags=re.MULTILINE,
            )
        applied.append("S3_FixJQueryContainsToSelenide")

    # L2 (High precision >= 0.86): Only snap near-exact typo IDs/names; avoid low-cutoff route guessing
    if artifacts.element_ids or artifacts.input_names:
        def _replace_sel(m):
            full_sel = m.group(1)
            if full_sel.startswith("#"):
                raw_id = full_sel[1:]
                if raw_id not in artifacts.element_ids:
                    best = difflib.get_close_matches(raw_id, artifacts.element_ids, n=1, cutoff=0.86)
                    if best:
                        applied.append(f"L2_IdMap(#{raw_id}->#{best[0]})")
                        return f'$("#{best[0]}")'
            elif m.group(2):
                raw_name = m.group(2)
                if raw_name not in artifacts.input_names:
                    best = difflib.get_close_matches(raw_name, artifacts.input_names, n=1, cutoff=0.86)
                    if best:
                        applied.append(f"L2_NameMap({raw_name}->{best[0]})")
                        return f'$("[name=\'{best[0]}\']")'
            return m.group(0)
        out = SELECTOR_RE.sub(_replace_sel, out)

    return out, list(dict.fromkeys(applied))
