"""$0.00 Root-Cause Taxonomy Audit of the 61 Initially Failing Tests Unrecovered by B4 (v4).
Reads existing v4 per_test CSVs + B4 final logs + B4 candidate code only (zero LLM calls / zero runs).
"""
from __future__ import annotations

import argparse
import csv
import pathlib
import re
from collections import Counter
from typing import Dict, List


def classify_unrecovered(row: dict, log_txt: str, code_txt: str) -> tuple[str, str]:
    if row["rejected_by_gate"] == "1":
        return "1_Blocked_By_G1_Guardrail", row.get("g1_reasons", "")

    final_layer = row["final_layer"]
    low_log = log_txt.lower()

    if final_layer == "COMPILATION":
        return "7_Residual_Compilation", "Failed javac compilation"
    if final_layer in ("APP_COMPAT", "AMBIGUOUS"):
        return "7_AppCompat_Or_Ambiguous", final_layer

    # Check if Selenide failed on AssertionFailedError / Element should / expected:
    if final_layer == "ASSERTION" or "assertionfailederror" in low_log or "element should" in low_log or "list size mismatch" in low_log:
        # Distinguish empty table/precondition vs text/title assertion mismatch
        if any(k in low_log for k in ("0 rows", "at least one", "no owner", "collection:", "seeded")):
            return "2_Precondition_Or_Empty_DB_State", _first_err(log_txt)
        return "5_Oracle_Text_Or_State_Mismatch", _first_err(log_txt)

    # Element not found / Timeout on LOCATOR_ROUTE
    m_el = re.search(r"Element not found \{([^}]+)\}", log_txt)
    if m_el:
        sel = m_el.group(1)
        # Precondition / authenticated or entity-ID state prerequisites
        if any(k in sel.lower() for k in ("signon", "sign off", "logout", "/owners/1", "/book/1", "/edit", "visits/new", "shipTo", "order.")):
            return "2_Precondition_Or_MultiPage_State", f"Element not found {{{sel}}}"
        # Multi-step navigation failure inside JPetStore / PetClinic / Library flows
        if any(k in sel for k in ("By.linkText", "Angelfish", "FI-SW-01", "#Catalog", "#Content", "#lastName", "add-owner", "Perform", "Add Owner")):
            return "3_PostNavigation_DOM_Or_Route_Mismatch", f"Element not found {{{sel}}}"
        return "4_Selector_Or_FormInput_Mismatch", f"Element not found {{{sel}}}"

    if "timeoutexception" in low_log or "timeout:" in low_log:
        return "6_Sync_Timeout_Or_Redirect_Wait", _first_err(log_txt)

    return "7_Other_Runtime_Failure", _first_err(log_txt)


def _first_err(log_txt: str) -> str:
    kws = ("Element not found", "Element should", "AssertionFailedError", "expected:", "List size mismatch", "TimeoutException")
    for line in log_txt.splitlines():
        if any(k in line for k in kws):
            return line.strip()[:180]
    return "(see log)"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--dirs",
        nargs="+",
        default=["results/mve_petclinic_v4", "results/mve_jpetstore_v4", "results/unseen_library_v4"],
    )
    ap.add_argument("--out", default="results/v4_combined_summary/unrecovered_61_taxonomy.csv")
    args = ap.parse_args()

    out_rows: List[dict] = []
    by_cat = Counter()
    by_proj_cat = Counter()
    total_init_fail = 0

    for d in args.dirs:
        dp = pathlib.Path(d)
        pcsv = dp / "mve_b0_b4_per_test.csv"
        rows = list(csv.DictReader(pcsv.open("r", encoding="utf-8-sig", newline="")))
        b0_fail_ids = {r["record_id"] for r in rows if r["mode"] == "B0" and r["valid_pass"] == "0"}
        total_init_fail += len(b0_fail_ids)

        for r in rows:
            if r["mode"] != "B4" or r["record_id"] not in b0_fail_ids or r["valid_pass"] == "1":
                continue
            rid = r["record_id"]
            proj = r["project"]
            log_p = dp / "logs" / "B4" / f"{rid}_final.log"
            cand_p = dp / "candidates" / "B4" / proj.replace(" ", "_") / f"{rid}.java"
            log_txt = log_p.read_text(encoding="utf-8", errors="ignore") if log_p.exists() else ""
            code_txt = cand_p.read_text(encoding="utf-8", errors="ignore") if cand_p.exists() else ""
            cat, detail = classify_unrecovered(r, log_txt, code_txt)
            by_cat[cat] += 1
            by_proj_cat[(proj, cat)] += 1
            out_rows.append({
                "project": proj,
                "record_id": rid,
                "initial_layer": r["initial_layer"],
                "final_layer": r["final_layer"],
                "root_cause_category": cat,
                "detail": detail,
            })

    print(f"=== AUDIT OF UNRECOVERED FAILING TESTS (B4 valid_pass=0): {len(out_rows)}/{total_init_fail} ===")
    for cat, cnt in sorted(by_cat.items()):
        pct = round(100.0 * cnt / len(out_rows), 1) if out_rows else 0.0
        print(f"  {cat:40s} : {cnt:2d} ({pct:4.1f}%)")

    print("\n=== BY PROJECT ===")
    for (proj, cat), cnt in sorted(by_proj_cat.items()):
        print(f"  {proj:18s} | {cat:40s} : {cnt:2d}")

    out_p = pathlib.Path(args.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    if out_rows:
        with out_p.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(out_rows[0].keys()))
            w.writeheader()
            w.writerows(out_rows)
        print(f"\nSaved -> {out_p}")


if __name__ == "__main__":
    main()
