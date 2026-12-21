"""Zero-dependency summary & paired statistical analyzer for Path A v3 experiments.
Uses 100% Python 3.11 standard library (math.comb exact binomial McNemar).
Computes:
  1) Per-project and pooled (N_total & N_initially_failing where B0 valid_pass == 0)
  2) Context-gate fallback rates & G1 structural-gate rejection counts
  3) Paired two-sided exact McNemar p-values across B1, B2, B3, B4, B3_no_gate, B4_no_gate
"""
from __future__ import annotations

import argparse
import csv
import math
import pathlib
from collections import defaultdict
from typing import Dict, List, Tuple


CANONICAL_ORDER = ["B0", "B1", "B2", "B3", "B3_no_gate", "B4", "B4_no_gate", "B4_no_slice"]


def exact_mcnemar_p(b: int, c: int) -> float:
    """Two-sided exact binomial test on discordant pairs (b, c)."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    p_tail = sum(math.comb(n, i) for i in range(0, k + 1)) / (2 ** n)
    return min(1.0, 2.0 * p_tail)


def summarize_group(rows: List[dict], failing_keys: set) -> dict:
    n = len(rows)
    comp = sum(int(r["compiled"]) for r in rows)
    plaus = sum(int(r["plausible_pass"]) for r in rows)
    valid = sum(int(r["valid_pass"]) for r in rows)
    rej = sum(int(r["rejected_by_gate"]) for r in rows)
    flaky = sum(int(r["flaky"]) for r in rows)

    fail_rows = [r for r in rows if (r["project"], r["record_id"]) in failing_keys]
    n_fail = len(fail_rows)
    rec_fail = sum(int(r["valid_pass"]) for r in fail_rows)
    plaus_fail = sum(int(r["plausible_pass"]) for r in fail_rows)

    gate_fallbacks = sum(1 for r in rows if "FALLBACK_" in r.get("context_gate", ""))
    is_paired = any(r.get("paired_from", "") for r in rows)
    tot_tok = sum(int(r["total_tokens"]) for r in rows)
    tot_cost = sum(float(r["cost_usd"]) for r in rows)
    avg_sec = sum(float(r["wall_sec"]) for r in rows) / n if n else 0.0

    return {
        "total_n": n,
        "compiled_n": comp,
        "compile_pct": round(100.0 * comp / n, 2) if n else 0.0,
        "plausible_pass_n": plaus,
        "plausible_pct": round(100.0 * plaus / n, 2) if n else 0.0,
        "valid_pass_n": valid,
        "valid_pct": round(100.0 * valid / n, 2) if n else 0.0,
        "initially_failing_n": n_fail,
        "recovered_failing_n": rec_fail,
        "recovered_failing_pct": round(100.0 * rec_fail / n_fail, 2) if n_fail else 0.0,
        "plausible_failing_n": plaus_fail,
        "rejected_by_g1_n": rej,
        "flaky_n": flaky,
        "context_gate_fallbacks": gate_fallbacks,
        "cost_basis": "paired_reused_parent_inference" if is_paired else "direct_measured",
        "avg_tokens": round(tot_tok / n, 2) if n else 0.0,
        "total_cost_usd": round(tot_cost, 6),
        "avg_wall_sec": round(avg_sec, 2),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--dirs",
        nargs="+",
        required=True,
        help="Result directories containing mve_b0_b4_per_test.csv",
    )
    ap.add_argument("--out", default="results/v3_combined_summary")
    args = ap.parse_args()

    all_rows: List[dict] = []
    for d in args.dirs:
        csv_p = pathlib.Path(d) / "mve_b0_b4_per_test.csv"
        if not csv_p.exists():
            print(f"[WARN] Missing: {csv_p}")
            continue
        with csv_p.open("r", encoding="utf-8-sig", newline="") as fh:
            for r in csv.DictReader(fh):
                all_rows.append(r)

    if not all_rows:
        raise RuntimeError("No records found across provided --dirs.")

    # Initially failing tests defined strictly by B0 baseline (valid_pass == 0)
    failing_keys = {
        (r["project"], r["record_id"])
        for r in all_rows
        if r["mode"] == "B0" and int(r["valid_pass"]) == 0
    }
    all_keys = {(r["project"], r["record_id"]) for r in all_rows}
    projects = sorted({r["project"] for r in all_rows})
    modes_present = list({r["mode"] for r in all_rows})
    modes = [m for m in CANONICAL_ORDER if m in modes_present] + [
        m for m in sorted(modes_present) if m not in CANONICAL_ORDER
    ]

    out_dir = pathlib.Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1) Per-project summary
    per_proj_rows: List[dict] = []
    print("\n=== PER-PROJECT SUMMARY ===")
    for proj in projects:
        p_fail_keys = {k for k in failing_keys if k[0] == proj}
        print(f"\n-- Project: {proj} (initially failing: {len(p_fail_keys)}) --")
        for m in modes:
            sub = [r for r in all_rows if r["project"] == proj and r["mode"] == m]
            if not sub:
                continue
            s = {"project": proj, "mode": m}
            s.update(summarize_group(sub, p_fail_keys))
            per_proj_rows.append(s)
            cost_lbl = "Reused(paired)" if s["cost_basis"] != "direct_measured" else f"${s['total_cost_usd']:.4f}"
            print(
                f"  {m:11s} | Comp {s['compiled_n']:2d}/{s['total_n']} ({s['compile_pct']:5.1f}%) | "
                f"Valid {s['valid_pass_n']:2d}/{s['total_n']} ({s['valid_pct']:5.1f}%) | "
                f"RecovFail {s['recovered_failing_n']:2d}/{s['initially_failing_n']} ({s['recovered_failing_pct']:5.1f}%) | "
                f"G1Rej {s['rejected_by_g1_n']} | CtxGateFB {s['context_gate_fallbacks']:2d} | {cost_lbl}"
            )

    # 2) Pooled summary
    pooled_rows: List[dict] = []
    print(f"\n=== POOLED SUMMARY (Total={len(all_keys)}, Initially Failing={len(failing_keys)}) ===")
    for m in modes:
        sub = [r for r in all_rows if r["mode"] == m]
        if not sub:
            continue
        s = {"project": "POOLED_ALL", "mode": m}
        s.update(summarize_group(sub, failing_keys))
        pooled_rows.append(s)
        cost_lbl = "Reused(paired)" if s["cost_basis"] != "direct_measured" else f"${s['total_cost_usd']:.4f}"
        print(
            f"  {m:11s} | Comp {s['compiled_n']:2d}/{s['total_n']} ({s['compile_pct']:5.1f}%) | "
            f"Valid {s['valid_pass_n']:2d}/{s['total_n']} ({s['valid_pct']:5.1f}%) | "
            f"RecovFail {s['recovered_failing_n']:2d}/{s['initially_failing_n']} ({s['recovered_failing_pct']:5.1f}%) | "
            f"G1Rej {s['rejected_by_g1_n']} | CtxGateFB {s['context_gate_fallbacks']:2d} | {cost_lbl}"
        )

    # 3) Paired Exact McNemar comparisons on pooled cohort
    by_mode_key: Dict[Tuple[str, str, str], int] = {
        (r["mode"], r["project"], r["record_id"]): int(r["valid_pass"]) for r in all_rows
    }
    pairs_to_test = [
        ("B4", "B0"),
        ("B4", "B1"),
        ("B4", "B2"),
        ("B4", "B3"),
        ("B3", "B2"),
        ("B4", "B4_no_gate"),
        ("B3", "B3_no_gate"),
    ]
    stat_rows: List[dict] = []
    print("\n=== PAIRED EXACT McNEMAR TESTS (Two-Sided, valid_pass) ===")
    for m1, m2 in pairs_to_test:
        if m1 not in modes_present or m2 not in modes_present:
            continue
        for scope_name, key_set in [("ALL", all_keys), ("INIT_FAILING", failing_keys)]:
            a_win = 0  # m1=1, m2=0
            b_win = 0  # m1=0, m2=1
            both_1 = 0
            both_0 = 0
            for proj, rid in key_set:
                v1 = by_mode_key.get((m1, proj, rid))
                v2 = by_mode_key.get((m2, proj, rid))
                if v1 is None or v2 is None:
                    continue
                if v1 == 1 and v2 == 0:
                    a_win += 1
                elif v1 == 0 and v2 == 1:
                    b_win += 1
                elif v1 == 1 and v2 == 1:
                    both_1 += 1
                else:
                    both_0 += 1
            p_val = exact_mcnemar_p(a_win, b_win)
            stat_rows.append({
                "scope": scope_name,
                "comparison": f"{m1}_vs_{m2}",
                "m1_only": a_win,
                "m2_only": b_win,
                "both_pass": both_1,
                "both_fail": both_0,
                "exact_mcnemar_p": round(p_val, 6),
            })
            print(
                f"  [{scope_name:12s}] {m1:10s} vs {m2:10s} | "
                f"{m1}_only={a_win:2d}, {m2}_only={b_win:2d}, both1={both_1:2d}, both0={both_0:2d} | p={p_val:.6f}"
            )

    for fname, data in [
        ("per_project_summary.csv", per_proj_rows),
        ("pooled_summary.csv", pooled_rows),
        ("mcnemar_stats.csv", stat_rows),
    ]:
        if data:
            with (out_dir / fname).open("w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=list(data[0].keys()))
                w.writeheader()
                w.writerows(data)
    print(f"\nSaved combined summaries & exact statistics -> {out_dir}")


if __name__ == "__main__":
    main()
