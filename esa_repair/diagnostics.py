"""Live Maven compile + double-execution runner, failure-layer classifier, and raw log saver."""
from __future__ import annotations

import os
import pathlib
import re
import shutil
import subprocess
import time
from typing import List, Tuple

from .models import ExecutionResult


PACKAGE_RE = re.compile(r"^\s*package\s+([a-zA-Z0-9_.]+)\s*;", re.MULTILINE)
PUBLIC_CLASS_RE = re.compile(r"\bpublic\s+class\s+([A-Za-z_][A-Za-z0-9_]*)\b")
ANY_CLASS_RE = re.compile(r"\bclass\s+([A-Za-z_][A-Za-z0-9_]*)\b")


def classify_runtime_failure(log: str) -> str:
    low = log.lower()
    if any(k in low for k in (
        "err_connection_refused",
        "connection refused",
        "http status 500",
        "internal server error",
        "whitelabel error page",
    )):
        return "APP_COMPAT"

    if any(k in low for k in (
        "sessionnotcreatedexception",
        "no such driver",
        "illegalstateexception: the path to the driver",
        "unable to obtain",
        "failed to start browser",
        "unknown error: cannot find chrome",
        "unable to find driver executable",
        "chromedriver.exe",
    )):
        return "DRIVER"

    if any(k in low for k in (
        "element not found",
        "elementnotfound",
        "nosuchelementexception",
        "elementnotinteractableexception",
        "staleelementreferenceexception",
        "elementclickinterceptedexception",
        "invalidselectorexception",
        "timeoutexception",
        "404",
        "not found",
    )):
        return "LOCATOR_ROUTE"

    if any(k in low for k in (
        "assertionerror",
        "assertionfailederror",
        "elementshould",
        "element should",
        "shouldhave",
        "expected:",
        "comparisonfailure",
        "org.opentest4j",
    )):
        return "ASSERTION"

    if "webdriverexception" in low:
        return "DRIVER"

    return "AMBIGUOUS"


def _prepare_harness_test(harness_dir: pathlib.Path, code: str, fallback_class: str) -> Tuple[pathlib.Path, str]:
    test_root = harness_dir / "src" / "test" / "java"
    if test_root.exists():
        shutil.rmtree(test_root)
    test_root.mkdir(parents=True, exist_ok=True)

    pkg_m = PACKAGE_RE.search(code)
    pkg = pkg_m.group(1) if pkg_m else ""
    cls_m = PUBLIC_CLASS_RE.search(code) or ANY_CLASS_RE.search(code)
    safe_fallback = re.sub(r"[^A-Za-z0-9_]", "_", fallback_class)
    cls_name = cls_m.group(1) if cls_m else safe_fallback

    target_dir = test_root / pathlib.Path(*pkg.split(".")) if pkg else test_root
    target_dir.mkdir(parents=True, exist_ok=True)
    target_file = target_dir / f"{cls_name}.java"
    target_file.write_text(code, encoding="utf-8")
    fqcn = f"{pkg}.{cls_name}" if pkg else cls_name
    return target_file, fqcn


def _read_surefire_report(harness_dir: pathlib.Path, fqcn: str) -> str:
    rep_dir = harness_dir / "target" / "surefire-reports"
    if not rep_dir.exists():
        return ""
    exact = rep_dir / f"{fqcn}.txt"
    if exact.exists():
        return exact.read_text(encoding="utf-8", errors="replace")[:6000]
    parts = []
    for p in sorted(rep_dir.glob("*.txt")):
        parts.append(p.read_text(encoding="utf-8", errors="replace")[:3000])
    return "\n".join(parts)[:6000]


def run_mvn_test(
    harness_dir: pathlib.Path,
    code: str,
    fallback_class: str = "GeneratedTest_IT",
    reruns: int = 2,
    timeout_sec: int = 120,
    save_log_path: pathlib.Path | None = None,
) -> ExecutionResult:
    t0 = time.perf_counter()
    _, fqcn = _prepare_harness_test(harness_dir, code, fallback_class)
    mvn_bin = shutil.which("mvn.cmd") or shutil.which("mvn") or "mvn"

    # Stage 1: compile check
    try:
        comp = subprocess.run(
            [mvn_bin, "-B", "test-compile"],
            cwd=str(harness_dir),
            capture_output=True,
            text=True,
            timeout=timeout_sec,
        )
        comp_log = (comp.stdout or "") + "\n" + (comp.stderr or "")
    except subprocess.TimeoutExpired as exc:
        comp_log = f"COMPILE TIMEOUT: {exc}"
        if save_log_path:
            save_log_path.parent.mkdir(parents=True, exist_ok=True)
            save_log_path.write_text(f"=== COMPILE ===\n{comp_log}\n", encoding="utf-8")
        return ExecutionResult(False, False, False, False, "COMPILATION", comp_log, "", round(time.perf_counter() - t0, 3))

    if comp.returncode != 0:
        if save_log_path:
            save_log_path.parent.mkdir(parents=True, exist_ok=True)
            save_log_path.write_text(f"=== COMPILE FAILED ===\n{comp_log}\n", encoding="utf-8")
        return ExecutionResult(False, False, False, False, "COMPILATION", comp_log, "", round(time.perf_counter() - t0, 3))

    # Stage 2: runtime execution (up to `reruns` times)
    run_logs = []
    outcomes = []
    rep_dir = harness_dir / "target" / "surefire-reports"
    chrome_drv = os.environ.get("EGFS_CHROME_DRIVER", "").strip()
    mvn_cmd: List[str] = [mvn_bin, "-B", "test", f"-Dtest={fqcn}", "-Dsurefire.failIfNoSpecifiedTests=false"]
    if chrome_drv:
        mvn_cmd.append(f"-DargLine=-Dwebdriver.chrome.driver={chrome_drv}")

    for idx in range(max(1, reruns)):
        if rep_dir.exists():
            shutil.rmtree(rep_dir, ignore_errors=True)
        try:
            res = subprocess.run(
                mvn_cmd,
                cwd=str(harness_dir),
                capture_output=True,
                text=True,
                timeout=timeout_sec,
            )
            sf_report = _read_surefire_report(harness_dir, fqcn)
            log = (
                f"=== RUN {idx + 1} SUREFIRE REPORT ===\n{sf_report}\n"
                f"=== RUN {idx + 1} MAVEN STDOUT/STDERR ===\n{(res.stdout or '')}\n{(res.stderr or '')}"
            )
            run_logs.append(log)
            no_tests = "Tests run: 0" in log
            outcomes.append(res.returncode == 0 and not no_tests)
        except subprocess.TimeoutExpired as exc:
            run_logs.append(f"=== RUN {idx + 1} TIMEOUT ===\n{exc}")
            outcomes.append(False)

    p1 = outcomes[0]
    p2 = outcomes[1] if len(outcomes) > 1 else p1
    flaky = p1 != p2
    combined_log = "\n".join(run_logs)
    layer = "PASS" if (p1 and p2) else classify_runtime_failure(combined_log)

    if save_log_path:
        save_log_path.parent.mkdir(parents=True, exist_ok=True)
        save_log_path.write_text(
            f"=== FINAL LAYER: {layer} | COMPILED: True | RUN1: {p1} | RUN2: {p2} ===\n"
            f"{combined_log}\n",
            encoding="utf-8",
        )

    return ExecutionResult(
        compiled=True,
        passed_run1=p1,
        passed_run2=p2,
        flaky=flaky,
        failure_layer=layer,
        compile_log=comp_log,
        runtime_log=combined_log,
        elapsed_sec=round(time.perf_counter() - t0, 3),
    )
