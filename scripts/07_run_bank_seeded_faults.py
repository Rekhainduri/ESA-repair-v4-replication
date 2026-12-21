"""Automated $0.00 Seeded-Fault Validation on unseen SpringBankApp accepted_tests.
Temporarily applies 5 realistic UI/route/form mutations to target/classes/templates/
(requires SpringBankApp started with --spring.thymeleaf.cache=false) and always restores originals.
Uses 100% Python stdlib and persists raw Maven/Surefire logs per mutant/mode/test.
"""
from __future__ import annotations

import argparse
import csv
import pathlib
import re
import urllib.request
from collections import defaultdict

from esa_repair.diagnostics import run_mvn_test


def find_template(tpl_root: pathlib.Path, filename: str) -> pathlib.Path | None:
    p = tpl_root / filename
    if p.exists():
        return p
    matches = list(tpl_root.rglob(pathlib.Path(filename).name))
    return matches[0] if matches else None


def verify_live_contains(url: str, needle: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=5.0) as resp:
            return needle in resp.read().decode("utf-8", errors="replace")
    except Exception:
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bank-dir", required=True)
    ap.add_argument("--accepted-dir", default="results/unseen_bank_v3/accepted_tests")
    ap.add_argument("--harness", default="maven_harness")
    ap.add_argument("--out", default="results/seeded_faults_bank_v3")
    args = ap.parse_args()

    bank_dir = pathlib.Path(args.bank_dir).resolve()
    tpl_root = bank_dir / "target" / "classes" / "templates"
    if not tpl_root.exists():
        raise RuntimeError(f"Templates dir not found: {tpl_root}. Start SpringBankApp with mvn spring-boot:run first.")

    accepted_root = pathlib.Path(args.accepted_dir).resolve()
    harness_dir = pathlib.Path(args.harness).resolve()
    out_dir = pathlib.Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    # 5 realistic banking UI/auth/route mutations built strictly from SpringBankApp templates
    mutants = [
        {
            "id": "BM1_BrokenLoginHeading",
            "file": "login.html",
            "url": "http://localhost:8080/login",
            "pattern": r"<h3[^>]*>\s*<strong>\s*Login\s*</strong>\s*</h3>",
            "replace": '<h3 class="panel-title"><strong>SignInPortalBroken</strong></h3>',
            "verify_marker": "SignInPortalBroken",
        },
        {
            "id": "BM2_BrokenLoginFormAction",
            "file": "login.html",
            "url": "http://localhost:8080/login",
            "pattern": r'action="/login"',
            "replace": 'action="/login_broken"',
            "verify_marker": "/login_broken",
            "alt_pattern": r'th:action="@\{/login\}"',
            "alt_replace": 'th:action="@{/login_broken}"',
        },
        {
            "id": "BM3_BrokenRegisterFormAction",
            "file": "register.html",
            "url": "http://localhost:8080/register",
            "pattern": r'th:action="@\{/register\}"',
            "replace": 'th:action="@{/register_broken}"',
            "verify_marker": "/register_broken",
        },
        {
            "id": "BM4_BrokenDepositNavLink",
            "file": "fragments/after-login.html",
            "url": "",  # Auth-protected fragment; cache-disabled verified via BM1-BM3 first
            "pattern": r'href="/deposit/transactions"',
            "replace": 'href="/deposit/transactions_broken"',
            "verify_marker": "",
        },
        {
            "id": "BM5_BrokenLogoutLink",
            "file": "fragments/after-login.html",
            "url": "",  # Auth-protected fragment
            "pattern": r'th:href="@\{/logout\}"',
            "replace": 'th:href="@{/logout_broken}"',
            "verify_marker": "",
        },
    ]

    modes = sorted([p.name for p in accepted_root.iterdir() if p.is_dir() and not p.name.startswith(".")])
    rows = []
    cache_verified = False

    for m in mutants:
        tpl_path = find_template(tpl_root, m["file"])
        if not tpl_path:
            print(f"[SKIP] Template not found: {m['file']}")
            continue

        orig_text = tpl_path.read_text(encoding="utf-8")
        try:
            mut_text, n_sub = re.subn(m["pattern"], m["replace"], orig_text, count=1, flags=re.IGNORECASE | re.DOTALL)
            if n_sub == 0 and m.get("alt_pattern"):
                mut_text, n_sub = re.subn(m["alt_pattern"], m["alt_replace"], orig_text, count=1, flags=re.IGNORECASE | re.DOTALL)
            if n_sub == 0:
                print(f"[SKIP] Pattern not found in {tpl_path}")
                continue
            tpl_path.write_text(mut_text, encoding="utf-8")

            if m["url"] and m["verify_marker"]:
                if not verify_live_contains(m["url"], m["verify_marker"]):
                    print(
                        f"[WARNING] Live server did not reflect {m['id']}! "
                        "Restart SpringBankApp with --spring.thymeleaf.cache=false added to run arguments."
                    )
                    continue
                cache_verified = True
            elif not cache_verified:
                print(f"[SKIP] Skipping {m['id']} because Thymeleaf live-reload was not verified.")
                continue

            print(f"\n=== Evaluating Bank Mutant {m['id']} ===", flush=True)
            for mode in modes:
                test_dir = accepted_root / mode / "SpringBankApp"
                if not test_dir.exists():
                    continue
                java_files = sorted(test_dir.glob("*.java"))
                killed_count = 0
                for jf in java_files:
                    code = jf.read_text(encoding="utf-8")
                    log_p = out_dir / "logs" / m["id"] / mode / f"{jf.stem}.log"
                    res = run_mvn_test(harness_dir, code, fallback_class=jf.stem, reruns=1, save_log_path=log_p)
                    if not (res.compiled and res.passed_run1):
                        killed_count += 1
                rows.append({
                    "mutant_id": m["id"],
                    "mode": mode,
                    "suite_size": len(java_files),
                    "killed_by_tests": killed_count,
                    "mutant_detected": int(killed_count > 0),
                })
                print(f"  mode={mode}: {killed_count}/{len(java_files)} tests detected {m['id']}", flush=True)
        finally:
            tpl_path.write_text(orig_text, encoding="utf-8")

    if rows:
        with (out_dir / "seeded_faults_per_mutant.csv").open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)

        by_mode = defaultdict(list)
        for r in rows:
            by_mode[r["mode"]].append(r)
        sum_rows = []
        for mode in modes:
            grp = by_mode.get(mode, [])
            if not grp:
                continue
            mut_n = len(grp)
            det_n = sum(r["mutant_detected"] for r in grp)
            sum_rows.append({
                "mode": mode,
                "mutants_tested": mut_n,
                "mutants_detected": det_n,
                "suite_detection_pct": round(100.0 * det_n / mut_n, 2),
                "total_test_kills": sum(r["killed_by_tests"] for r in grp),
            })
        with (out_dir / "seeded_faults_summary.csv").open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(sum_rows[0].keys()))
            w.writeheader()
            w.writerows(sum_rows)
        print("\n=== SPRINGBANKAPP SEEDED FAULT SUMMARY ===")
        for s in sum_rows:
            print(s)


if __name__ == "__main__":
    main()
