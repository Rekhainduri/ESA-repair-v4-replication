"""Controlled B0-B4 + Ablation experiment harness (100% Python stdlib — zero third-party DLLs)."""
from __future__ import annotations

import argparse
import csv
import json
import os
import pathlib
import sys
import time
from collections import defaultdict
from typing import Dict, List

from .diagnostics import run_mvn_test
from .evidence_slicer import build_evidence_slice
from .invariants import check_g1_invariants
from .llm_client import call_llm_repair
from .models import ProjectArtifacts
from .operators import apply_compile_operators, apply_driver_operators, apply_locator_route_operators


csv.field_size_limit(min(sys.maxsize, 10_000_000))

DEFAULT_BASE_URLS = {
    "BookStore": "http://localhost:8084",
    "HelpDeskApp": "http://localhost:8083",
    "JPetStore 6": "http://localhost:8080/jpetstore",
    "Spring PetClinic": "http://localhost:8080",
    "SpringBankApp": "http://localhost:8080",
}


def load_artifacts(artifacts_dir: pathlib.Path | None, project: str) -> ProjectArtifacts:
    base_url = DEFAULT_BASE_URLS.get(project, "http://localhost:8080")
    if artifacts_dir and artifacts_dir.exists():
        slug = project.replace(" ", "_")
        cand = artifacts_dir / f"{slug}.json"
        if not cand.exists():
            # Fallback match ignoring spaces/underscores
            for jf in artifacts_dir.glob("*.json"):
                if jf.stem.replace("_", "").lower() == slug.replace("_", "").lower():
                    cand = jf
                    break
        if cand.exists():
            d = json.loads(cand.read_text(encoding="utf-8"))
            cov = d.get("coverage_metrics", {}) if isinstance(d.get("coverage_metrics"), dict) else {}
            return ProjectArtifacts(
                project=d.get("project", project),
                base_url=d.get("base_url", base_url),
                routes=d.get("routes", []),
                element_ids=d.get("element_ids", []),
                input_names=d.get("input_names", []),
                button_texts=d.get("button_texts", []),
                css_selectors=d.get("css_selectors", []),
                html_snippets=d.get("html_snippets", {}),
                extraction_sec=float(d.get("extraction_sec", 0.0)),
                auth_redirect_count=int(cov.get("auth_redirect_count", d.get("auth_redirect_count", 0))),
                auth_gated_routes=list(cov.get("auth_gated_routes", d.get("auth_gated_routes", []))),
            )
    return ProjectArtifacts(project=project, base_url=base_url)


def run_single(
    row: dict,
    mode: str,
    harness_dir: pathlib.Path,
    artifacts: ProjectArtifacts,
    budget: int,
    reruns: int,
    llm_model: str,
    save_dir: pathlib.Path,
    logs_dir: pathlib.Path,
    cand_dir: pathlib.Path,
) -> tuple[dict, str]:
    rec_id = str(row["record_id"])
    proj = str(row["project"])
    proj_slug = proj.replace(" ", "_")
    orig_code = str(row["generated_code_text"])
    current_code = orig_code

    t_start = time.perf_counter()
    total_prompt_tok = 0
    total_comp_tok = 0
    total_cost = 0.0
    llm_calls = 0
    operators_used: List[str] = []
    gate_statuses: List[str] = []

    res = run_mvn_test(
        harness_dir,
        current_code,
        fallback_class=rec_id,
        reruns=reruns,
        save_log_path=logs_dir / mode / f"{rec_id}_init.log",
    )
    init_layer = res.failure_layer

    if mode != "B0" and res.failure_layer not in ("PASS", "APP_COMPAT", "AMBIGUOUS"):
        # Tier 1: Deterministic-first pass (0 LLM API cost)
        if mode in ("B1", "B4", "B4_no_slice", "B4_no_gate"):
            pre_t1_code, pre_t1_res = current_code, res
            for step in range(1, 3):
                if res.failure_layer in ("PASS", "APP_COMPAT", "AMBIGUOUS"):
                    break
                cand = current_code
                ops: List[str] = []
                if res.failure_layer == "COMPILATION":
                    cand, ops = apply_compile_operators(current_code, res.compile_log, class_hint=rec_id)
                elif res.failure_layer == "DRIVER":
                    cand, ops = apply_driver_operators(current_code, artifacts.base_url)
                elif res.failure_layer == "LOCATOR_ROUTE":
                    cand, ops = apply_locator_route_operators(current_code, artifacts)

                if ops and cand != current_code:
                    current_code = cand
                    operators_used.extend(ops)
                    res = run_mvn_test(
                        harness_dir,
                        current_code,
                        fallback_class=rec_id,
                        reruns=reruns,
                        save_log_path=logs_dir / mode / f"{rec_id}_t1_{step}.log",
                    )
                else:
                    break
            # Revert incomplete Tier-1 edits if compilation remained broken (or broke) before Tier-2 LLM
            if mode != "B1" and current_code != pre_t1_code and not res.compiled:
                current_code, res = pre_t1_code, pre_t1_res
                operators_used.append("T1_Revert_CompileFail")

        # Tier 2: Bounded LLM escalation (up to `budget` LLM calls)
        if mode in ("B2", "B3", "B4", "B4_no_slice", "B4_no_gate"):
            for attempt in range(1, budget + 1):
                if res.failure_layer in ("PASS", "APP_COMPAT", "AMBIGUOUS"):
                    break
                use_ctx = mode in ("B3", "B4", "B4_no_slice", "B4_no_gate")
                use_slice = mode != "B4_no_slice"
                use_gate = mode in ("B4", "B4_no_slice", "B4_no_gate")
                ev, gate_status = build_evidence_slice(
                    res.failure_layer,
                    res,
                    artifacts if use_ctx else None,
                    test_code=current_code,
                    use_slicing=use_slice,
                    use_context_gate=use_gate,
                    attempt=attempt,
                )
                gate_statuses.append(gate_status)
                cand_llm, pt, ct, cost, _ = call_llm_repair(current_code, ev, model=llm_model, temperature=0.0)
                llm_calls += 1
                total_prompt_tok += pt
                total_comp_tok += ct
                total_cost += cost
                if cand_llm and cand_llm != current_code:
                    current_code = cand_llm
                    operators_used.append(f"LLM_Attempt{attempt}")
                    res = run_mvn_test(
                        harness_dir,
                        current_code,
                        fallback_class=rec_id,
                        reruns=reruns,
                        save_log_path=logs_dir / mode / f"{rec_id}_llm_{attempt}.log",
                    )
                else:
                    break

    plausible_pass = bool(res.compiled and res.passed_run1 and res.passed_run2)
    inv = check_g1_invariants(orig_code, current_code)
    enforce_gate = mode != "B4_no_gate" and mode != "B0"
    valid_pass = plausible_pass and (inv.valid if enforce_gate else True)
    rejected_by_gate = plausible_pass and (not inv.valid)

    # Always persist final candidate patch & final execution log for full auditability
    cand_file = cand_dir / mode / proj_slug / f"{rec_id}.java"
    cand_file.parent.mkdir(parents=True, exist_ok=True)
    cand_file.write_text(current_code, encoding="utf-8")

    final_log_file = logs_dir / mode / f"{rec_id}_final.log"
    final_log_file.parent.mkdir(parents=True, exist_ok=True)
    final_log_file.write_text(
        f"=== RECORD: {rec_id} | MODE: {mode} | INITIAL: {init_layer} | FINAL: {res.failure_layer} ===\n\n"
        f"=== COMPILE LOG ===\n{res.compile_log}\n\n=== RUNTIME LOG ===\n{res.runtime_log}\n",
        encoding="utf-8",
    )

    if valid_pass:
        out_file = save_dir / mode / proj_slug / f"{rec_id}.java"
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text(current_code, encoding="utf-8")

    rec = {
        "record_id": rec_id,
        "project": proj,
        "mode": mode,
        "initial_layer": init_layer,
        "final_layer": res.failure_layer,
        "compiled": int(res.compiled),
        "passed_run1": int(res.passed_run1),
        "passed_run2": int(res.passed_run2),
        "flaky": int(res.flaky),
        "plausible_pass": int(plausible_pass),
        "g1_valid": int(inv.valid),
        "g1_reasons": ";".join(inv.reasons),
        "rejected_by_gate": int(rejected_by_gate),
        "valid_pass": int(valid_pass),
        "diff_ratio": inv.diff_ratio,
        "context_gate": ";".join(gate_statuses) if gate_statuses else "NONE",
        "paired_from": "",
        "operators": ";".join(operators_used),
        "llm_calls": llm_calls,
        "total_tokens": total_prompt_tok + total_comp_tok,
        "cost_usd": round(total_cost, 6),
        "wall_sec": round(time.perf_counter() - t_start, 3),
    }
    return rec, current_code


def _write_csv(path: pathlib.Path, rows: List[dict]) -> None:
    if not rows:
        return
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--harness", default="maven_harness")
    ap.add_argument("--artifacts-dir", default="artifacts")
    ap.add_argument("--modes", nargs="+", default=["B0", "B1", "B2", "B3", "B4"])
    ap.add_argument("--projects", nargs="*", default=None, help="Optional subset of project names")
    ap.add_argument("--budget", type=int, default=2)
    ap.add_argument("--reruns", type=int, default=2)
    ap.add_argument("--model", default=os.environ.get("EGFS_LLM_MODEL", "gpt-4o-mini"))
    ap.add_argument("--out", default="results/mve_b0_b4")
    args = ap.parse_args()

    with pathlib.Path(args.manifest).open("r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    if args.projects:
        allowed = set(args.projects)
        rows = [r for r in rows if r["project"] in allowed]

    harness_dir = pathlib.Path(args.harness).resolve()
    art_dir = pathlib.Path(args.artifacts_dir).resolve()
    out_dir = pathlib.Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    accepted_dir = out_dir / "accepted_tests"
    logs_dir = out_dir / "logs"
    cand_dir = out_dir / "candidates"

    art_cache: Dict[str, ProjectArtifacts] = {
        p: load_artifacts(art_dir, p) for p in sorted({r["project"] for r in rows})
    }

    per_test_csv = out_dir / "mve_b0_b4_per_test.csv"
    records: List[dict] = []
    done_keys = set()
    if per_test_csv.exists():
        with per_test_csv.open("r", encoding="utf-8-sig", newline="") as fh:
            for existing in csv.DictReader(fh):
                # Cast numeric fields back to int/float so summary math works on resumed runs
                for ik in ("compiled", "passed_run1", "passed_run2", "flaky", "plausible_pass", "g1_valid", "rejected_by_gate", "valid_pass", "llm_calls", "total_tokens"):
                    existing[ik] = int(existing[ik])
                for fk in ("diff_ratio", "cost_usd", "wall_sec"):
                    existing[fk] = float(existing[fk])
                existing.setdefault("context_gate", "NONE")
                existing.setdefault("paired_from", "")
                records.append(existing)
                done_keys.add((existing["mode"], existing["record_id"]))
        if done_keys:
            print(f"Resuming: loaded {len(done_keys)} completed test records from {per_test_csv}", flush=True)

    # Avoid duplicate LLM calls if user explicitly lists *_no_gate alongside B3/B4
    effective_modes: List[str] = []
    for m in args.modes:
        if m == "B3_no_gate" and "B3" in args.modes:
            continue
        if m == "B4_no_gate" and "B4" in args.modes:
            continue
        effective_modes.append(m)

    total_jobs = len(effective_modes) * len(rows)
    done = 0
    for mode in effective_modes:
        for row in rows:
            done += 1
            proj = str(row["project"])
            proj_slug = proj.replace(" ", "_")
            rec_id = str(row["record_id"])
            if (mode, rec_id) in done_keys:
                print(f"[{done}/{total_jobs}] SKIP (already done) mode={mode} id={rec_id}", flush=True)
                continue
            print(f"[{done}/{total_jobs}] mode={mode} project={proj} id={rec_id}", flush=True)
            rec, final_code = run_single(
                row=row,
                mode=mode,
                harness_dir=harness_dir,
                artifacts=art_cache[proj],
                budget=args.budget,
                reruns=args.reruns,
                llm_model=args.model,
                save_dir=accepted_dir,
                logs_dir=logs_dir,
                cand_dir=cand_dir,
            )
            records.append(rec)
            done_keys.add((mode, rec_id))

            # Deterministic 100%-paired No-Gate ablation from exact same candidate patch (0 extra LLM calls)
            if mode in ("B3", "B4"):
                ng_mode = f"{mode}_no_gate"
                if (ng_mode, rec_id) not in done_keys:
                    ng_rec = dict(rec)
                    ng_rec["mode"] = ng_mode
                    ng_rec["valid_pass"] = rec["plausible_pass"]
                    ng_rec["rejected_by_gate"] = 0
                    ng_rec["paired_from"] = mode
                    ng_rec["llm_calls"] = 0
                    ng_rec["total_tokens"] = 0
                    ng_rec["cost_usd"] = 0.0
                    ng_rec["wall_sec"] = 0.0
                    records.append(ng_rec)
                    done_keys.add((ng_mode, rec_id))
                    if ng_rec["valid_pass"] == 1:
                        ng_file = accepted_dir / ng_mode / proj_slug / f"{rec_id}.java"
                        ng_file.parent.mkdir(parents=True, exist_ok=True)
                        ng_file.write_text(final_code, encoding="utf-8")

            _write_csv(per_test_csv, records)

    _write_csv(per_test_csv, records)

    by_mode = defaultdict(list)
    for r in records:
        by_mode[r["mode"]].append(r)

    canonical_order = ["B0", "B1", "B2", "B3", "B3_no_gate", "B4", "B4_no_gate", "B4_no_slice"]
    present_modes = [m for m in canonical_order if m in by_mode] + [
        m for m in sorted(by_mode.keys()) if m not in canonical_order
    ]

    summary_rows: List[dict] = []
    for mode in present_modes:
        grp = by_mode.get(mode, [])
        if not grp:
            continue
        n = len(grp)
        comp_n = sum(r["compiled"] for r in grp)
        plaus_n = sum(r["plausible_pass"] for r in grp)
        valid_n = sum(r["valid_pass"] for r in grp)
        rej_n = sum(r["rejected_by_gate"] for r in grp)
        flaky_n = sum(r["flaky"] for r in grp)
        gate_fb = sum(1 for r in grp if "FALLBACK_" in str(r.get("context_gate", "")))
        avg_tok = round(sum(r["total_tokens"] for r in grp) / n, 2)
        tot_cost = round(sum(r["cost_usd"] for r in grp), 6)
        avg_sec = round(sum(r["wall_sec"] for r in grp) / n, 2)
        summary_rows.append({
            "mode": mode,
            "total": n,
            "compiled_n": comp_n,
            "compile_pct": round(100.0 * comp_n / n, 2),
            "plausible_pass_n": plaus_n,
            "plausible_pct": round(100.0 * plaus_n / n, 2),
            "valid_pass_n": valid_n,
            "valid_pct": round(100.0 * valid_n / n, 2),
            "rejected_by_g1_n": rej_n,
            "flaky_n": flaky_n,
            "context_gate_fallbacks": gate_fb,
            "avg_tokens": avg_tok,
            "total_cost_usd": tot_cost,
            "avg_wall_sec": avg_sec,
        })

    _write_csv(out_dir / "mve_b0_b4_summary.csv", summary_rows)
    print("\n=== SUMMARY ===")
    for s in summary_rows:
        print(s)


if __name__ == "__main__":
    main()
