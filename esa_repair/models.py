from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class ExecutionResult:
    compiled: bool
    passed_run1: bool
    passed_run2: bool
    flaky: bool
    failure_layer: str  # PASS | COMPILATION | DRIVER | LOCATOR_ROUTE | ASSERTION | APP_COMPAT | AMBIGUOUS
    compile_log: str = ""
    runtime_log: str = ""
    elapsed_sec: float = 0.0


@dataclass
class InvariantResult:
    valid: bool
    reasons: List[str] = field(default_factory=list)
    orig_tests: int = 0
    new_tests: int = 0
    orig_assertions: int = 0
    new_assertions: int = 0
    orig_actions: int = 0
    new_actions: int = 0
    diff_ratio: float = 0.0


@dataclass
class ProjectArtifacts:
    project: str
    base_url: str
    routes: List[str] = field(default_factory=list)
    element_ids: List[str] = field(default_factory=list)
    input_names: List[str] = field(default_factory=list)
    button_texts: List[str] = field(default_factory=list)
    css_selectors: List[str] = field(default_factory=list)
    html_snippets: Dict[str, str] = field(default_factory=dict)
    extraction_sec: float = 0.0
    auth_redirect_count: int = 0
    auth_gated_routes: List[str] = field(default_factory=list)
