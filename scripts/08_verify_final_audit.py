"""Final $0.00 forensic verification for v4 results:
1) Verifies all B3/B4 G1 rejection rows directly from per_test CSVs.
2) Audits all 65 PetClinic B4 mutant log files (26 kills vs 39 clean passes) + prints exact failure attribution.
3) Records SHA-256 checksums + ISO timestamps for frozen v4 code & unseen LibrarySystem evaluation.
"""
from __future__ import annotations

import csv
import datetime
import hashlib
import json
import pathlib


def main() -> None:
    per_test_files = [
        "results/mve_petclinic_v4/mve_b0_b4_per_test.csv",
        "results/mve_jpetstore_v4/mve_b0_b4_per_test.csv",
        "results/unseen_library_v4/mve_b0_b4_per_test.csv",
    ]
    print("=== 1. CONFIRMED G1 REJECTIONS (B3 & B4) ===")
    for fp in per_test_files:
        with pathlib.Path(fp).open("r", encoding="utf-8-sig", newline="") as fh:
            for r in csv.DictReader(fh):
                if r["mode"] in ("B3", "B4") and r["rejected_by_gate"] == "1":
                    print(f"  {r['mode']} | {r['project']:16s} | {r['record_id']:40s} | reasons={r['g1_reasons']}")

    print("\n=== 2. PETCLINIC B4 MUTANT LOG ATTRIBUTION (ALL 65 RUNS) ===")
    kills = []
    clean_passes = 0
    kws = ("Tests run:", "Element not found", "Element should", "AssertionFailedError", "expected:", "ClinicPortalBroken", "StaffDirectoryBroken", "disabled")
    for p in sorted(pathlib.Path("results/seeded_faults_petclinic_v4/logs").glob("*/B4/*.log")):
        txt = p.read_text(encoding="utf-8", errors="ignore")
        if "Tests run: 1, Failures: 0, Errors: 0" in txt:
            clean_passes += 1
        else:
            hits = [l.strip() for l in txt.splitlines() if any(k in l for k in kws)]
            kills.append((p.parent.parent.name, p.name, " | ".join(hits[:3])))

    print(f"  Total B4 mutant logs={clean_passes + len(kills)} | Kills={len(kills)} | CleanPasses={clean_passes}")
    for mut, fname, reason in kills:
        print(f"  KILL: {mut:26s} | {fname:45s} | {reason[:200]}")

    print("\n=== 3. FROZEN V4 PROVENANCE (SHA-256 + TIMESTAMP) ===")
    prov = {}
    targets = sorted(
        list(pathlib.Path("esa_repair").glob("*.py"))
        + [
            pathlib.Path("03_run_petclinic_seeded_faults.py"),
            pathlib.Path("04_generate_unseen_tests.py"),
            pathlib.Path("05_summarize_and_stats.py"),
            pathlib.Path("06_audit_discordant_and_quality.py"),
            pathlib.Path("artifacts/LibrarySystem.json"),
            pathlib.Path("data/UNSEEN_LIBRARY_TESTS_30.csv"),
            pathlib.Path("results/unseen_library_v4/mve_b0_b4_summary.csv"),
        ]
    )
    for t in targets:
        if not t.exists():
            continue
        st = t.stat()
        ts = datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        h = hashlib.sha256(t.read_bytes()).hexdigest()
        key = t.as_posix()
        prov[key] = {"sha256": h, "modified": ts, "bytes": st.st_size}
        print(f"  {ts} | {h[:16]}... | {key}")

    out_p = pathlib.Path("results/v4_combined_summary/FROZEN_V4_PROVENANCE.json")
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(prov, indent=2), encoding="utf-8")
    print(f"\nSaved -> {out_p}")


if __name__ == "__main__":
    main()
