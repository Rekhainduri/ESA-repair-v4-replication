"""$0.00 Diagnostic Audit of B2 vs B3 vs B4 Discordant Pairs, Context-Gate Fallbacks,
Tier-1 Operator Impact, Exact Error/Diff Traces, and Accepted Patch Quality (100% Python stdlib).
"""
from __future__ import annotations

import argparse
import csv
import difflib
import pathlib
import re
from collections import Counter, defaultdict
from typing import Dict, List, Tuple


ERROR_KW = (
    "Element not found",
    "Element should",
    "AssertionFailedError",
    "expected:",
    "[ERROR] /",
    "cannot find symbol",
    "NoSuchElementException",
    "Timeout",
    "ComparisonFailure",
)


def extract_key_error(log_text: str, max_lines: int = 8) -> str:
    hits = [l.strip() for l in log_text.splitlines() if any(k in l for k in ERROR_KW)]
    return " | ".join(hits[:max_lines]) if hits else "(no matched error line)"


def find_java(base_dir: pathlib.Path, sub: str, mode: str, proj: str, rid: str) -> str:
    p = base_dir / sub / mode / proj.replace(" ", "_") / f"{rid}.java"
    return p.read_text(encoding="utf-8", errors="ignore") if p.exists() else ""


def count_signals(code: str) -> Tuple[int, int, List[str]]:
    asserts = len(re.findall(r"\bassert\w*\s*\(|\.should\w*\s*\(", code))
    actions = len(re.findall(r"\.(?:click|setValue|sendKeys|selectOption|submit|pressEnter)\s*\(", code))
    urls = re.findall(r"open\s*\(\s*['\"]([^'\"]+)['\"]", code)
    return asserts, actions, urls[:4]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--dirs",
        nargs="+",
        required=True,
        help="Result directories (e.g. results/mve_petclinic_v3 results/mve_jpetstore_v3 results/unseen_bank_v3)",
    )
    ap.add_argument("--out", default="results/v3_combined_summary")
    args = ap.parse_args()

    by_key_mode: Dict[Tuple[str, str], Dict[str, dict]] = defaultdict(dict)
    dir_map: Dict[str, pathlib.Path] = {}
    for d in args.dirs:
        dp = pathlib.Path(d)
        p = dp / "mve_b0_b4_per_test.csv"
        if not p.exists():
            continue
        with p.open("r", encoding="utf-8-sig", newline="") as fh:
            for r in csv.DictReader(fh):
                by_key_mode[(r["project"], r["record_id"])][r["mode"]] = r
                dir_map[r["project"]] = dp

    out_dir = pathlib.Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1) Discordant tests among B2, B3, B4
    disc_rows: List[dict] = []
    print("=== 1. DISCORDANT TESTS ACROSS B2 / B3 / B4 ===")
    for (proj, rid), mdict in sorted(by_key_mode.items()):
        v0 = int(mdict["B0"]["valid_pass"]) if "B0" in mdict else 0
        v1 = int(mdict["B1"]["valid_pass"]) if "B1" in mdict else 0
        v2 = int(mdict["B2"]["valid_pass"]) if "B2" in mdict else 0
        v3 = int(mdict["B3"]["valid_pass"]) if "B3" in mdict else 0
        v4 = int(mdict["B4"]["valid_pass"]) if "B4" in mdict else 0
        if len({v2, v3, v4}) > 1 or mdict.get("B3", {}).get("rejected_by_gate") == "1" or mdict.get("B4", {}).get("rejected_by_gate") == "1":
            row = {
                "project": proj,
                "record_id": rid,
                "init_layer": mdict["B0"]["initial_layer"] if "B0" in mdict else "",
                "B0": v0,
                "B1": v1,
                "B2": v2,
                "B3": v3,
                "B4": v4,
                "B2_final": mdict.get("B2", {}).get("final_layer", ""),
                "B3_final": mdict.get("B3", {}).get("final_layer", ""),
                "B4_final": mdict.get("B4", {}).get("final_layer", ""),
                "B3_g1": mdict.get("B3", {}).get("g1_reasons", ""),
                "B4_g1": mdict.get("B4", {}).get("g1_reasons", ""),
                "B4_gate": mdict.get("B4", {}).get("context_gate", ""),
                "B4_ops": mdict.get("B4", {}).get("operators", ""),
            }
            disc_rows.append(row)
            print(
                f"  {proj:16s} | {rid:42s} | init={row['init_layer']:13s} | "
                f"B2={v2}({row['B2_final'][:4]}) B3={v3}({row['B3_final'][:4]}) B4={v4}({row['B4_final'][:4]}) | "
                f"Gate={row['B4_gate']} | Ops={row['B4_ops']}"
            )
            if row["B3_g1"] or row["B4_g1"]:
                print(f"      -> G1 Rejection Reasons: B3=[{row['B3_g1']}] B4=[{row['B4_g1']}]")

    # 2) Tier-1 operator outcomes in B4
    print("\n=== 2. TIER-1 DETERMINISTIC OPERATOR USAGE (B4) ===")
    t1_ops = Counter()
    for (_, _), mdict in sorted(by_key_mode.items()):
        for o in mdict.get("B4", {}).get("operators", "").split(";"):
            if o and not o.startswith("LLM_"):
                t1_ops[o] += 1
    for op, cnt in t1_ops.most_common():
        print(f"  {op:28s}: {cnt}")

    # 3) Discordant error-line + patch-diff root causes
    print("\n=== 3. DISCORDANT ERROR & PATCH-DIFF ROOT CAUSES ===")
    for row in disc_rows:
        proj, rid = row["project"], row["record_id"]
        dp = dir_map[proj]
        orig = find_java(dp, "candidates", "B0", proj, rid)
        print(f"\n--- {proj} :: {rid} (init={row['init_layer']}) ---")
        for m in ("B2", "B3", "B4"):
            log_p = dp / "logs" / m / f"{rid}_final.log"
            err_txt = extract_key_error(log_p.read_text(encoding="utf-8", errors="ignore")) if log_p.exists() else "(no log)"
            cand = find_java(dp, "candidates", m, proj, rid)
            changed = []
            if orig and cand:
                for dl in difflib.unified_diff(orig.splitlines(), cand.splitlines(), lineterm="", n=0):
                    if dl.startswith(("+", "-")) and not dl.startswith(("+++", "---")):
                        changed.append(dl[:120])
            print(f"  [{m} valid={row[m]} final={row[m+'_final']}] err: {err_txt[:260]}")
            if changed:
                print(f"      diff ({len(changed)} lines): " + " // ".join(changed[:8]))

    # 4) Accepted patch workflow-intent structural audit (B2, B3, B4)
    print("\n=== 4. ACCEPTED PATCH WORKFLOW-SIGNAL AUDIT ===")
    qual_rows: List[dict] = []
    for (proj, rid), mdict in sorted(by_key_mode.items()):
        dp = dir_map[proj]
        orig = find_java(dp, "candidates", "B0", proj, rid)
        o_ass, o_act, o_urls = count_signals(orig)
        for m in ("B2", "B3", "B4"):
            r = mdict.get(m, {})
            if int(r.get("valid_pass", 0)) != 1:
                continue
            cand = find_java(dp, "accepted_tests", m, proj, rid)
            c_ass, c_act, c_urls = count_signals(cand)
            qual_rows.append({
                "project": proj,
                "record_id": rid,
                "mode": m,
                "init_layer": mdict["B0"]["initial_layer"],
                "diff_ratio": r.get("diff_ratio", ""),
                "orig_asserts": o_ass,
                "new_asserts": c_ass,
                "orig_actions": o_act,
                "new_actions": c_act,
                "orig_urls": ";".join(o_urls),
                "new_urls": ";".join(c_urls),
            })

    for m in ("B2", "B3", "B4"):
        sub = [q for q in qual_rows if q["mode"] == m]
        if sub:
            avg_d = sum(float(q["diff_ratio"]) for q in sub) / len(sub)
            avg_a = sum(q["new_asserts"] for q in sub) / len(sub)
            avg_c = sum(q["new_actions"] for q in sub) / len(sub)
            kept_all_act = sum(1 for q in sub if q["new_actions"] >= q["orig_actions"])
            print(
                f"  {m}: valid={len(sub)} | avg_diff={avg_d:.3f} | "
                f"avg_asserts={avg_a:.1f} | avg_actions={avg_c:.1f} | kept>=orig_actions={kept_all_act}/{len(sub)}"
            )

    if disc_rows:
        out_csv = out_dir / "discordant_audit.csv"
        with out_csv.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(disc_rows[0].keys()))
            w.writeheader()
            w.writerows(disc_rows)
        print(f"\nSaved -> {out_csv}")
    if qual_rows:
        q_csv = out_dir / "accepted_quality_audit.csv"
        with q_csv.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(qual_rows[0].keys()))
            w.writeheader()
            w.writerows(qual_rows)
        print(f"Saved -> {q_csv}")


if __name__ == "__main__":
    main()
