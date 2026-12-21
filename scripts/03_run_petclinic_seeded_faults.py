"""Automated $0.00 Seeded-Fault Validation on Spring PetClinic accepted_tests.
Temporarily applies 5 realistic UI/workflow mutations to target/classes/templates/
(with --spring.thymeleaf.cache=false) and always restores originals in finally.
"""
from __future__ import annotations

import argparse
import csv
import pathlib
import re
import shutil
import urllib.request
from collections import defaultdict

from esa_repair.diagnostics import run_mvn_test


def find_template(tpl_root: pathlib.Path, filename: str) -> pathlib.Path | None:
    matches = list(tpl_root.rglob(filename))
    return matches[0] if matches else None


def verify_live_contains(url: str, needle: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=5.0) as resp:
            return needle in resp.read().decode("utf-8", errors="replace")
    except Exception:
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--petclinic-dir", required=True)
    ap.add_argument("--accepted-dir", default="results/mve_petclinic_v2/accepted_tests")
    ap.add_argument("--harness", default="maven_harness")
    ap.add_argument("--out", default="results/seeded_faults_petclinic")
    args = ap.parse_args()

    pet_dir = pathlib.Path(args.petclinic_dir).resolve()
    tpl_root = pet_dir / "target" / "classes" / "templates"
    if not tpl_root.exists():
        raise RuntimeError(f"Templates dir not found: {tpl_root}. Start PetClinic with mvn spring-boot:run first.")

    accepted_root = pathlib.Path(args.accepted_dir).resolve()
    harness_dir = pathlib.Path(args.harness).resolve()
    out_dir = pathlib.Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    # 5 realistic UI/workflow defects (all return HTTP 200 so tests must assert/locate UI state)
    mutants = [
        {
            "id": "M1_BrokenWelcomeHeading",
            "file": "welcome.html",
            "url": "http://localhost:8080/",
            "pattern": r"<h2[^>]*>.*?</h2>",
            "replace": "<h2>ClinicPortalBroken</h2>",
            "verify_marker": "ClinicPortalBroken",
        },
        {
            "id": "M2_BrokenFindOwnersRoute",
            "file": "layout.html",
            "url": "http://localhost:8080/",
            "pattern": r"/owners/find",
            "replace": "/owners/search_broken",
            "verify_marker": "/owners/search_broken",
        },
        {
            "id": "M3_BrokenVetsNavLink",
            "file": "layout.html",
            "url": "http://localhost:8080/",
            "pattern": r"/vets\.html",
            "replace": "/vets_broken.html",
            "verify_marker": "/vets_broken.html",
        },
        {
            "id": "M4_BrokenFindOwnersButton",
            "file": "findOwners.html",
            "url": "http://localhost:8080/owners/find",
            "pattern": r'type="submit"',
            "replace": 'type="button" disabled',
            "verify_marker": 'type="button" disabled',
        },
        {
            "id": "M5_BrokenVetsHeading",
            "file": "vetList.html",
            "url": "http://localhost:8080/vets.html",
            "pattern": r"<h2[^>]*>.*?</h2>",
            "replace": "<h2>StaffDirectoryBroken</h2>",
            "verify_marker": "StaffDirectoryBroken",
        },
    ]

    # Collect accepted tests per mode
    modes = sorted([p.name for p in accepted_root.iterdir() if p.is_dir()])
    rows = []

    for m in mutants:
        tpl_path = find_template(tpl_root, m["file"])
        if not tpl_path:
            print(f"[SKIP] Template not found: {m['file']}")
            continue

        orig_text = tpl_path.read_text(encoding="utf-8")
        try:
            mut_text, n_sub = re.subn(m["pattern"], m["replace"], orig_text, count=1, flags=re.IGNORECASE | re.DOTALL)
            if n_sub == 0:
                print(f"[SKIP] Pattern '{m['pattern']}' not found in {tpl_path}")
                continue
            tpl_path.write_text(mut_text, encoding="utf-8")

            if not verify_live_contains(m["url"], m["verify_marker"]):
                print(
                    f"[WARNING] Live server did not reflect {m['id']}! "
                    "Make sure PetClinic was started with: "
                    "mvn spring-boot:run -Dspring-boot.run.arguments=--spring.thymeleaf.cache=false"
                )
                continue

            print(f"\n=== Evaluating Mutant {m['id']} ===", flush=True)
            for mode in modes:
                test_dir = accepted_root / mode / "Spring_PetClinic"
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
        print("\n=== SEEDED FAULT SUMMARY ===")
        for s in sum_rows:
            print(s)


if __name__ == "__main__":
    main()
