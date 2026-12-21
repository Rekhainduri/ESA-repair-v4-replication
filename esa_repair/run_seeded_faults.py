"""Seeded-fault / mutation validation for accepted repaired test suites (100% Python stdlib)."""
from __future__ import annotations

import argparse
import csv
import json
import pathlib
import re
from collections import defaultdict

from .diagnostics import run_mvn_test


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--accepted-dir", required=True, help="results/mve_b0_b4/accepted_tests")
    ap.add_argument("--mutants-config", required=True, help="JSON list of {project, mutant_id, description, base_url}")
    ap.add_argument("--harness", default="maven_harness")
    ap.add_argument("--out", default="results/seeded_faults")
    args = ap.parse_args()

    accepted_root = pathlib.Path(args.accepted_dir)
    harness_dir = pathlib.Path(args.harness).resolve()
    out_dir = pathlib.Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    mutants = json.loads(pathlib.Path(args.mutants_config).read_text(encoding="utf-8"))
    rows = []

    for m in mutants:
        proj = m["project"]
        proj_slug = proj.replace(" ", "_")
        mutant_id = m["mutant_id"]
        mutant_url = m["base_url"]
        input(f"\nStart mutant '{mutant_id}' ({m.get('description', '')}) at {mutant_url} and press ENTER to evaluate...")

        for mode_dir in sorted([p for p in accepted_root.iterdir() if p.is_dir()]):
            mode = mode_dir.name
            test_dir = mode_dir / proj_slug
            if not test_dir.exists():
                continue
            java_files = sorted(test_dir.glob("*.java"))
            killed = False
            killing_tests = []
            for jf in java_files:
                code = jf.read_text(encoding="utf-8")
                code_mut = re.sub(
                    r'Configuration\.baseUrl\s*=\s*"[^"]*"\s*;',
                    f'Configuration.baseUrl = "{mutant_url}";',
                    code,
                )
                res = run_mvn_test(harness_dir, code_mut, fallback_class=jf.stem, reruns=1)
                if not res.passed_run1:
                    killed = True
                    killing_tests.append(jf.stem)
            rows.append({
                "project": proj,
                "mutant_id": mutant_id,
                "mode": mode,
                "tests_evaluated": len(java_files),
                "killed": int(killed),
                "killing_tests_count": len(killing_tests),
            })

    if rows:
        with (out_dir / "seeded_faults_per_mutant.csv").open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)

        by_mode = defaultdict(list)
        for r in rows:
            by_mode[r["mode"]].append(r)
        sum_rows = []
        for mode, grp in sorted(by_mode.items()):
            mut_n = len(grp)
            kill_n = sum(r["killed"] for r in grp)
            sum_rows.append({
                "mode": mode,
                "mutants": mut_n,
                "killed": kill_n,
                "detection_rate_pct": round(100.0 * kill_n / mut_n, 2),
            })
        with (out_dir / "seeded_faults_summary.csv").open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(sum_rows[0].keys()))
            w.writeheader()
            w.writerows(sum_rows)
        for s in sum_rows:
            print(s)


if __name__ == "__main__":
    main()
