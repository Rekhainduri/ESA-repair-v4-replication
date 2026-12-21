"""$0.00 Stratified Manual-Validation Exporter for the 61 Unrecovered B4 Failures.
Selects a ~33% stratified sample (20 cases across all categories and 3 projects) and extracts
exact source-code context + full error trace from existing v4 files (zero Maven/LLM runs).
"""
from __future__ import annotations

import csv
import pathlib
import random
from collections import defaultdict
from typing import Dict, List


DIR_MAP = {
    "Spring PetClinic": pathlib.Path("results/mve_petclinic_v4"),
    "JPetStore 6": pathlib.Path("results/mve_jpetstore_v4"),
    "LibrarySystem": pathlib.Path("results/unseen_library_v4"),
}


def extract_error_excerpt(log_txt: str, max_lines: int = 12) -> str:
    kws = (
        "<<< FAILURE!",
        "<<< ERROR!",
        "Element not found",
        "Element should",
        "AssertionFailedError",
        "expected:",
        "List size mismatch",
        "TimeoutException",
        "Caused by:",
        "[ERROR] ",
    )
    lines = [l.rstrip() for l in log_txt.splitlines() if any(k in l for k in kws)]
    return "\n".join(lines[:max_lines]) if lines else "\n".join(log_txt.splitlines()[-max_lines:])


def extract_code_excerpt(code_txt: str, max_lines: int = 45) -> str:
    lines = code_txt.splitlines()
    # Start near @Test if present so reviewer sees the actual test workflow body cleanly
    start = 0
    for i, l in enumerate(lines):
        if "@Test" in l:
            start = max(0, i - 1)
            break
    numbered = [f"{idx+1:3d}: {lines[idx]}" for idx in range(start, min(len(lines), start + max_lines))]
    return "\n".join(numbered)


def main() -> None:
    tax_path = pathlib.Path("results/v4_combined_summary/unrecovered_61_taxonomy.csv")
    rows = list(csv.DictReader(tax_path.open("r", encoding="utf-8-sig", newline="")))

    # Deterministic stratified sampling across root_cause_category (~33% => 20 cases)
    rng = random.Random(42)
    by_cat: Dict[str, List[dict]] = defaultdict(list)
    for r in rows:
        by_cat[r["root_cause_category"]].append(r)

    sampled: List[dict] = []
    for cat in sorted(by_cat.keys()):
        grp = sorted(by_cat[cat], key=lambda x: (x["project"], x["record_id"]))
        k = max(1, round(len(grp) * 20 / max(1, len(rows))))
        k = min(k, len(grp))
        picks = rng.sample(grp, k) if k < len(grp) else grp
        sampled.extend(sorted(picks, key=lambda x: (x["project"], x["record_id"])))

    out_csv = pathlib.Path("results/v4_combined_summary/manual_taxonomy_validation_sample.csv")
    out_md = pathlib.Path("results/v4_combined_summary/manual_taxonomy_validation_sample.md")

    csv_rows = []
    md_parts = [
        "# Stratified Manual Validation Sample of Unrecovered B4 Failures\n",
        f"Total unrecovered: {len(rows)} | Stratified sample size: {len(sampled)} (`seed=42`)\n",
        "Instructions for two independent reviewers: inspect the Workflow ID, execution error trace, "
        "and repaired `B4` test code excerpt below, then record `Reviewer1_Category`, `Reviewer2_Category`, "
        "and `Agree_With_Auto (Y/N)`.\n",
    ]

    for idx, r in enumerate(sampled, 1):
        proj = r["project"]
        rid = r["record_id"]
        dp = DIR_MAP[proj]
        log_p = dp / "logs" / "B4" / f"{rid}_final.log"
        cand_p = dp / "candidates" / "B4" / proj.replace(" ", "_") / f"{rid}.java"
        log_txt = log_p.read_text(encoding="utf-8", errors="ignore") if log_p.exists() else ""
        code_txt = cand_p.read_text(encoding="utf-8", errors="ignore") if cand_p.exists() else ""

        err_ex = extract_error_excerpt(log_txt)
        code_ex = extract_code_excerpt(code_txt)

        csv_rows.append({
            "sample_no": idx,
            "project": proj,
            "record_id": rid,
            "initial_layer": r["initial_layer"],
            "final_layer": r["final_layer"],
            "auto_category": r["root_cause_category"],
            "auto_detail": r["detail"],
            "reviewer1_category": "",
            "reviewer2_category": "",
            "notes": "",
        })

        md_parts.append(
            f"\n---\n## Case {idx}: {proj} :: `{rid}`\n"
            f"- **Layers:** `{r['initial_layer']}` -> `{r['final_layer']}`\n"
            f"- **Automated Category:** `{r['root_cause_category']}`\n"
            f"- **Log Error Excerpt:**\n```text\n{err_ex}\n```\n"
            f"- **Candidate Java (`B4`) Excerpt:**\n```java\n{code_ex}\n```\n"
        )
        print(f"[{idx:2d}/{len(sampled)}] {proj:16s} | {rid:40s} | auto={r['root_cause_category']}")
        print(f"       err -> {err_ex.splitlines()[0][:140] if err_ex else '(none)'}")

    with out_csv.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(csv_rows[0].keys()))
        w.writeheader()
        w.writerows(csv_rows)
    out_md.write_text("\n".join(md_parts), encoding="utf-8")
    print(f"\nSaved {len(sampled)}-case validation worksheet -> {out_csv} & {out_md}")


if __name__ == "__main__":
    main()
