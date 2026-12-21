"""G1 Automated Intent-Preserving Acceptance Gate.
Rejects 'plausible' exit-code-0 patches that delete @Test methods, drop/weaken
assertions, replace interactive clicks/inputs with passive checks, or swallow errors.
"""
from __future__ import annotations

import difflib
import re
from typing import List

from .models import InvariantResult


TEST_ANNOT_RE = re.compile(r"@Test\b")
ASSERT_CALL_RE = re.compile(
    r"\b(?:assertEquals|assertTrue|assertFalse|assertNotNull|assertThat|shouldHave|shouldContain|shouldBe|shouldNotBe)\s*\("
)
STRICT_TEXT_ASSERT_RE = re.compile(r"\.(?:shouldHave|shouldContain)\s*\(\s*(?:text|exactText|value|attribute)\s*\(")
PASSIVE_VISIBLE_RE = re.compile(r"\.shouldBe\s*\(\s*(?:Condition\.)?(?:visible|exist)\s*\)")
INTERACTIVE_ACTION_RE = re.compile(r"\.(?:click|setValue|sendKeys|selectOption|submit|pressEnter)\s*\(")
EMPTY_CATCH_RE = re.compile(r"catch\s*\([^)]+\)\s*\{\s*(?://[^\n]*)?\s*\}")
VACUOUS_ASSERT_RE = re.compile(r"\bassertTrue\s*\(\s*true\s*\)|Assertions\.assertTrue\s*\(\s*true\s*\)")


def check_g1_invariants(orig_code: str, repaired_code: str, max_diff_ratio: float = 0.75) -> InvariantResult:
    reasons: List[str] = []

    orig_tests = len(TEST_ANNOT_RE.findall(orig_code))
    new_tests = len(TEST_ANNOT_RE.findall(repaired_code))
    if orig_tests > 0 and new_tests < orig_tests:
        reasons.append(f"DeletedTestMethod({orig_tests}->{new_tests})")

    orig_asserts = len(ASSERT_CALL_RE.findall(orig_code))
    new_asserts = len(ASSERT_CALL_RE.findall(repaired_code))
    if orig_asserts > 0 and new_asserts < orig_asserts:
        reasons.append(f"DroppedAssertion({orig_asserts}->{new_asserts})")

    orig_strict = len(STRICT_TEXT_ASSERT_RE.findall(orig_code))
    new_strict = len(STRICT_TEXT_ASSERT_RE.findall(repaired_code))
    if orig_strict > 0 and new_strict < orig_strict:
        reasons.append(f"WeakenedTextAssertion({orig_strict}->{new_strict})")

    orig_actions = len(INTERACTIVE_ACTION_RE.findall(orig_code))
    new_actions = len(INTERACTIVE_ACTION_RE.findall(repaired_code))
    if orig_actions > 0 and new_actions < orig_actions:
        reasons.append(f"DroppedInteractiveAction({orig_actions}->{new_actions})")

    # Detect replacing click/input with extra passive visibility check
    orig_vis = len(PASSIVE_VISIBLE_RE.findall(orig_code))
    new_vis = len(PASSIVE_VISIBLE_RE.findall(repaired_code))
    if new_actions < orig_actions and new_vis > orig_vis:
        reasons.append("ActionReplacedByPassiveVisibility")

    if VACUOUS_ASSERT_RE.search(repaired_code) and not VACUOUS_ASSERT_RE.search(orig_code):
        reasons.append("InsertedVacuousAssertion")

    if EMPTY_CATCH_RE.search(repaired_code) and not EMPTY_CATCH_RE.search(orig_code):
        reasons.append("InsertedEmptyCatchBlock")

    # Detect overly broad fallback boolean selector chains introduced to bypass checks (e.g. ...exists() || $("button[type='submit']").exists())
    orig_exists_or = len(re.findall(r"\|\|\s*\$\([^)]+\)\.exists\(\)", orig_code))
    new_exists_or = len(re.findall(r"\|\|\s*\$\([^)]+\)\.exists\(\)", repaired_code))
    if new_exists_or - orig_exists_or >= 2 and (
        'button[type=\'submit\']' in repaired_code or 'button[type="submit"]' in repaired_code or '$("body")' in repaired_code
    ):
        reasons.append("WeakBroadFallbackSelectorChain")

    sim = difflib.SequenceMatcher(None, orig_code.splitlines(), repaired_code.splitlines()).ratio()
    diff_ratio = round(1.0 - sim, 4)
    if diff_ratio > max_diff_ratio:
        reasons.append(f"ExcessiveRewrite({diff_ratio:.2f}>{max_diff_ratio:.2f})")

    return InvariantResult(
        valid=(len(reasons) == 0),
        reasons=reasons,
        orig_tests=orig_tests,
        new_tests=new_tests,
        orig_assertions=orig_asserts,
        new_assertions=new_asserts,
        orig_actions=orig_actions,
        new_actions=new_actions,
        diff_ratio=diff_ratio,
    )
