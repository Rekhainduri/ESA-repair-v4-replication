"""Phase 1: Non-Destructive Dataset Forensics & Integrity Audit.

Generates inside ./data (relative to repository root):
  - DATASET_INVENTORY.csv
  - INCLUSION_EXCLUSION_REPORT.csv
  - VERIFIED_SOURCE_MANIFEST.csv
  - EXPERIMENTAL_DATASET.csv
  - DATASET_AUDIT_REPORT.md
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd

SCRATCH_ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = SCRATCH_ROOT / "data"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


def classify_asset(p: Path) -> str:
    parts = {x.lower() for x in p.parts}
    ext = p.suffix.lower()
    if "datasets" in parts and ext == ".csv":
        return "historical_dataset_csv"
    if "egfs-repair" in parts and ext == ".py":
        return "egfs_repair_code"
    if "egfs-repair" in parts and ext in (".java", ".ts", ".js"):
        return "egfs_repair_example_test"
    if "egfs-repair" in parts and ext == ".json":
        return "egfs_repair_catalog_or_report"
    if "share_with_indu" in parts:
        return "export_bundle_asset"
    if "colab_results" in parts:
        return "colab_output_asset"
    if "repaired_failures_output" in parts:
        return "offline_batch_output"
    if "dataset_audit_results" in parts:
        return "prior_audit_output"
    if ext == ".ipynb":
        return "colab_notebook"
    if ext == ".py":
        return "standalone_script"
    if ext == ".zip":
        return "archive_zip"
    if ext == ".log":
        return "execution_log"
    return f"other_{ext or 'noext'}"


# ---------------------------------------------------------------------------
# 1. FULL WORKSPACE ASSET INVENTORY WITH SHA-256 CHECKSUMS
# ---------------------------------------------------------------------------
SKIP_DIRS = {"__pycache__", ".git", "test_colab_csv_out", "test_colab_scripts_out", "demo_output", "demo_output_all_frameworks", "research_redesign"}
inventory_rows: List[Dict[str, Any]] = []

for p in sorted(SCRATCH_ROOT.rglob("*")):
    if not p.is_file():
        continue
    rel = p.relative_to(SCRATCH_ROOT)
    if any(part in SKIP_DIRS for part in rel.parts):
        continue
    # Skip thousands of individual extracted files inside colab_results subdirectory to keep inventory readable, record count separately
    if "Corrected Summary Scripts -Second Time" in rel.parts:
        continue
    if p.suffix.lower() not in (".csv", ".xlsx", ".java", ".ts", ".js", ".py", ".ipynb", ".json", ".md", ".zip", ".log", ".toml", ".txt"):
        continue
    inventory_rows.append({
        "relative_path": rel.as_posix(),
        "asset_type": classify_asset(p),
        "extension": p.suffix.lower(),
        "size_bytes": p.stat().st_size,
        "sha256": sha256_file(p),
    })

inv_df = pd.DataFrame(inventory_rows)
inv_df.to_csv(OUT_DIR / "DATASET_INVENTORY.csv", index=False)

# ---------------------------------------------------------------------------
# 2. DEEP FORENSICS ON THE THREE HISTORICAL CSV FILES
# ---------------------------------------------------------------------------
DATA_DIR = SCRATCH_ROOT / "datasets"
df_full = pd.read_csv(DATA_DIR / "objective1_binary_full_training_dataset.csv", low_memory=False)
df_fail = pd.read_csv(DATA_DIR / "objective1_failure_taxonomy_training_dataset.csv", low_memory=False)
df_bal = pd.read_csv(DATA_DIR / "objective1_binary_balanced_1014_training_dataset.csv", low_memory=False)


def norm_variant(v: Any) -> str:
    m = re.search(r"(\d+)", str(v))
    return f"V{int(m.group(1))}" if m else str(v).strip()


# Check cross-file overlaps & label consistency
set_full = set(df_full["record_id"].astype(str))
set_fail = set(df_fail["record_id"].astype(str))
set_bal = set(df_bal["record_id"].astype(str))

fail_in_full = len(set_fail & set_full)
bal_in_full = len(set_bal & set_full)

# Verify exact label agreement between binary_full and failure_taxonomy on shared record_ids
merged_ff = df_fail[["record_id", "original_final_label", "binary_label", "failure_taxonomy_label"]].merge(
    df_full[["record_id", "original_final_label", "binary_label", "failure_taxonomy_label"]],
    on="record_id",
    suffixes=("_failcsv", "_fullcsv"),
)
label_mismatches_ff = (
    (merged_ff["original_final_label_failcsv"].fillna("") != merged_ff["original_final_label_fullcsv"].fillna(""))
    | (merged_ff["failure_taxonomy_label_failcsv"].fillna("") != merged_ff["failure_taxonomy_label_fullcsv"].fillna(""))
).sum()

# Check internal consistency inside binary_full
df = df_full.copy()
df["variant_norm"] = df["variant"].apply(norm_variant)
df["has_r_suffix"] = df["record_id"].astype(str).str.contains(r"_R\d+$", regex=True)
df["is_corrected_success"] = df["original_final_label"].astype(str).str.strip().isin(["Corrected Success"])
df["is_protocol_prompt"] = df["prompt_type"].isin(["P1", "P2", "P3"])
df["is_protocol_variant"] = df["variant_norm"].isin(["V1", "V2", "V3"])
df["has_nonempty_code"] = df["generated_code_text"].notna() & (df["generated_code_text"].astype(str).str.strip().str.len() > 0)
df["code_sha256"] = df["generated_code_text"].apply(lambda x: sha256_text(str(x)) if pd.notna(x) and str(x).strip() else "")

# Check internal binary_label vs original_final_label / failure_taxonomy_label consistency
inconsistent_success_has_failtax = ((df["binary_label"] == 1) & df["failure_taxonomy_label"].notna()).sum()
inconsistent_fail_no_failtax = ((df["binary_label"] == 0) & df["failure_taxonomy_label"].isna()).sum()
pass_label_set = df.loc[df["binary_label"] == 1, "original_final_label"].value_counts().to_dict()
fail_label_set = df.loc[df["binary_label"] == 0, "original_final_label"].value_counts().to_dict()

# Duplicate detection
dup_record_ids = int(df["record_id"].duplicated().sum())
# Key tuple duplicates: (project, workflow_id, model_provider, prompt_type, variant_norm)
df["cell_key"] = (
    df["project"].astype(str) + "|" + df["workflow_id"].astype(str) + "|"
    + df["model_provider"].astype(str) + "|" + df["prompt_type"].astype(str) + "|" + df["variant_norm"].astype(str)
)
dup_cell_keys_all = int(df["cell_key"].duplicated().sum())

# Exact identical Java source duplicates (excluding empty)
nonempty_hashes = df.loc[df["has_nonempty_code"], "code_sha256"]
exact_code_dups = int(nonempty_hashes.duplicated().sum())

# ---------------------------------------------------------------------------
# 3. TRANSPARENT SEQUENTIAL INCLUSION / EXCLUSION CRITERIA (NO TARGET COUNT!)
# ---------------------------------------------------------------------------
# Criteria applied strictly in order to establish an uncontaminated pre-repair experimental dataset:
#   E1: Non-protocol prompt strategy (prompt_type not in {P1, P2, P3})
#   E2: Non-protocol generation variant (variant_norm not in {V1, V2, V3})
#   E3: Post-repair / rerun record (_R1/_Rn record_id suffix or original_final_label == 'Corrected Success')
#   E4: Missing or empty generated Java source code (cannot be compiled, inspected, or repaired)
#   E5: Duplicate (project, workflow_id, model_provider, prompt_type, variant_norm) cell key (keep first deterministic original)
#   E6: Environment-not-running error ('Environment Error - Application Not Running' — test not actually evaluated against app)

ie_rows = []
remaining = df.copy()
ie_rows.append({"step": "S0_Raw", "criterion": "Raw objective1_binary_full_training_dataset.csv", "excluded_n": 0, "remaining_n": len(remaining), "remaining_success": int((remaining["binary_label"] == 1).sum()), "remaining_failure": int((remaining["binary_label"] == 0).sum())})

def apply_filter(step_id: str, desc: str, keep_mask: pd.Series):
    global remaining
    before = len(remaining)
    remaining = remaining[keep_mask].copy()
    excluded = before - len(remaining)
    ie_rows.append({
        "step": step_id,
        "criterion": desc,
        "excluded_n": excluded,
        "remaining_n": len(remaining),
        "remaining_success": int((remaining["binary_label"] == 1).sum()),
        "remaining_failure": int((remaining["binary_label"] == 0).sum()),
    })

apply_filter("E1_NonProtocolPrompt", "Exclude prompt_type not in {P1, P2, P3} (removes P4, P8)", remaining["is_protocol_prompt"])
apply_filter("E2_NonProtocolVariant", "Exclude variant not in {V1, V2, V3} (removes V4-V7)", remaining["is_protocol_variant"])
apply_filter("E3_PostRepairOrRerun", "Exclude _R1/_Rn rerun suffix and 'Corrected Success' post-repair labels", (~remaining["has_r_suffix"]) & (~remaining["is_corrected_success"]))
apply_filter("E4_MissingSourceCode", "Exclude missing or empty generated_code_text (unverifiable / unrepairable)", remaining["has_nonempty_code"])
apply_filter("E5_DuplicateCellKey", "Exclude duplicate (project, workflow_id, model_provider, prompt_type, variant) rows", ~remaining["cell_key"].duplicated(keep="first"))
apply_filter("E6_AppNotRunning", "Exclude 'Environment Error - Application Not Running' (invalid execution harness state)", remaining["original_final_label"] != "Environment Error - Application Not Running")

ie_df = pd.DataFrame(ie_rows)
ie_df.to_csv(OUT_DIR / "INCLUSION_EXCLUSION_REPORT.csv", index=False)

# Mark label provenance explicitly as HISTORICAL (not yet freshly re-executed on this machine)
remaining["label_provenance"] = "HISTORICAL_UNVERIFIED_ON_CURRENT_HOST"
remaining["workflow_spec_file_present_in_workspace"] = False
remaining["original_execution_log_present_in_workspace"] = False

# Save EXPERIMENTAL_DATASET.csv (metadata + static features + historical labels + source hash, non-destructive)
exp_cols = [
    "record_id", "project", "workflow_id", "model_provider", "prompt_type", "variant_norm",
    "generated_test_code_path", "code_sha256", "code_char_length", "code_line_count",
    "assertion_count", "ui_open_count", "click_count", "setvalue_count", "sendkeys_count",
    "selector_id_count", "selector_xpath_count", "selector_css_count", "text_assertion_count",
    "selenide_usage_count", "selenium_usage_count", "junit_usage_count",
    "original_final_label", "binary_label", "binary_label_name", "failure_taxonomy_label",
    "label_provenance", "generated_code_text",
]
remaining[exp_cols].to_csv(OUT_DIR / "EXPERIMENTAL_DATASET.csv", index=False)

# Save VERIFIED_SOURCE_MANIFEST.csv (one row per eligible original Java test with SHA-256 & syntax indicators)
manifest_rows = []
for _, r in remaining.iterrows():
    txt = str(r["generated_code_text"])
    m_pkg = re.search(r"^\s*package\s+([\w.]+)\s*;", txt, flags=re.M)
    m_cls = re.search(r"\bpublic\s+class\s+([A-Za-z_]\w*)\b", txt)
    manifest_rows.append({
        "record_id": r["record_id"],
        "project": r["project"],
        "workflow_id": r["workflow_id"],
        "model_provider": r["model_provider"],
        "prompt_type": r["prompt_type"],
        "variant": r["variant_norm"],
        "code_sha256": r["code_sha256"],
        "char_length": len(txt),
        "line_count": len(txt.splitlines()),
        "java_package": m_pkg.group(1) if m_pkg else "",
        "java_public_class": m_cls.group(1) if m_cls else "",
        "historical_binary_label": r["binary_label_name"],
        "historical_failure_category": r["failure_taxonomy_label"] if pd.notna(r["failure_taxonomy_label"]) else "None",
        "label_provenance": "HISTORICAL",
    })
pd.DataFrame(manifest_rows).to_csv(OUT_DIR / "VERIFIED_SOURCE_MANIFEST.csv", index=False)

# Check per-project, per-LLM, per-prompt distribution on EXPERIMENTAL_DATASET
dist_proj = remaining.groupby("project").agg(
    workflows=("workflow_id", "nunique"),
    eligible_tests=("record_id", "count"),
    hist_pass=("binary_label", "sum"),
    hist_fail=("binary_label", lambda s: (s == 0).sum()),
).reset_index()
dist_proj["hist_pass_pct"] = (dist_proj["hist_pass"] / dist_proj["eligible_tests"] * 100).round(2)

dist_llm = remaining.groupby("model_provider").agg(
    eligible_tests=("record_id", "count"),
    hist_pass=("binary_label", "sum"),
).reset_index()
dist_llm["hist_pass_pct"] = (dist_llm["hist_pass"] / dist_llm["eligible_tests"] * 100).round(2)

dist_prompt = remaining.groupby("prompt_type").agg(
    eligible_tests=("record_id", "count"),
    hist_pass=("binary_label", "sum"),
).reset_index()
dist_prompt["hist_pass_pct"] = (dist_prompt["hist_pass"] / dist_prompt["eligible_tests"] * 100).round(2)

hist_tax = remaining.loc[remaining["binary_label"] == 0, "failure_taxonomy_label"].value_counts()

# Write comprehensive Phase 1 DATASET_AUDIT_REPORT.md
md = [
    "# Phase 1: Dataset Forensics & Integrity Audit Report",
    "",
    "> **Epistemic Status**: All execution outcome labels in the inspected CSV files are classified as **HISTORICAL LABELS** (`label_provenance = HISTORICAL_UNVERIFIED_ON_CURRENT_HOST`). No original compiler/runtime logs, workflow specification files, target application Maven repositories, or JDK/Maven/Chrome runtimes are present in this host workspace. Fresh live re-execution on Indu's workstation is required before treating any outcome as verified experimental evidence.",
    "",
    "## 1. Workspace Asset Inventory Summary",
    f"- Total cataloged files in `DATASET_INVENTORY.csv` (excluding caches/temp demo runs): **{len(inv_df)}**",
    "- Asset counts by type:",
]
for atype, cnt in inv_df["asset_type"].value_counts().items():
    md.append(f"  - `{atype}`: {cnt}")

md.extend([
    "",
    "### Missing Primary Research Assets (Critical Gaps Observed in This Workspace)",
    "1. **Original workflow specification files** (140 workflow text/JSON definitions): **NOT FOUND** in workspace (only `workflow_id` strings exist in the CSVs).",
    "2. **Original compiler & runtime execution logs**: **NOT FOUND** in workspace (only derived categorical labels exist in the CSVs).",
    "3. **Original target web application repositories (`pom.xml` + source + HTML/DOM)** for BookStore, JPetStore 6, Spring PetClinic, and HelpDeskApp: **NOT FOUND** in workspace.",
    "4. **Indu's historical Python repair scripts** (`ProgressiveStage1`, runtime repair scripts): **NOT FOUND** in workspace.",
    "5. **Live execution toolchain (`javac`, `mvn`, Chrome, Node/Playwright/Cypress)**: **NOT INSTALLED** on this host (Python 3.13.7 only).",
    "",
    "## 2. Historical CSV Cross-File Integrity Checks",
    f"- `objective1_binary_full_training_dataset.csv`: **{len(df_full)}** rows, **{df_full['record_id'].nunique()}** unique `record_id`s (SHA-256 in `DATASET_INVENTORY.csv`).",
    f"- `objective1_failure_taxonomy_training_dataset.csv`: **{len(df_fail)}** rows — **{fail_in_full}/{len(df_fail)}** (`100%`) match `record_id`s in `binary_full`; label mismatches between the two files: **{label_mismatches_ff}**.",
    f"- `objective1_binary_balanced_1014_training_dataset.csv`: **{len(df_bal)}** rows — **{bal_in_full}/{len(df_bal)}** match `binary_full`. **Contamination finding**: contains post-repair `Corrected Success` rows, non-protocol prompts (`P4`, `P8`), extra variants (`V4`–`V7`), and `167` missing-source rows with all-zero static features. **Must be excluded from all future experiments.**",
    f"- Internal consistency in `binary_full`: `binary_label==1` with non-null `failure_taxonomy_label`: **{inconsistent_success_has_failtax}**; `binary_label==0` with null `failure_taxonomy_label`: **{inconsistent_fail_no_failtax}**.",
    f"- Duplicate checks in `binary_full`: duplicate `record_id` = **{dup_record_ids}**; duplicate `(project, workflow, LLM, prompt, variant)` cell keys = **{dup_cell_keys_all}**; exact identical non-empty Java source code hashes = **{exact_code_dups}**.",
    f"- Historical label values under `binary_label==1` (Success): `{pass_label_set}` (note `63` post-repair `Corrected Success` rows mixed into raw binary_full!).",
    f"- Historical label values under `binary_label==0` (Failure): `{fail_label_set}` (note `4` `Environment Error - Application Not Running` rows!).",
    "",
    "## 3. Transparent Sequential Inclusion / Exclusion Report (`INCLUSION_EXCLUSION_REPORT.csv`)",
    "",
    "| Step | Criterion | Excluded | Remaining | Hist. Pass | Hist. Fail |",
    "| :--- | :--- | ---: | ---: | ---: | ---: |",
])
for _, r in ie_df.iterrows():
    md.append(f"| `{r['step']}` | {r['criterion']} | {r['excluded_n']} | **{r['remaining_n']}** | {r['remaining_success']} | {r['remaining_failure']} |")

md.extend([
    "",
    f"> **Resulting Eligible Experimental Dataset (`EXPERIMENTAL_DATASET.csv`)**: **{len(remaining)}** unique, protocol-aligned (`P1`–`P3`, `V1`–`V3`), pre-repair original LLM-generated Java test files with verified non-empty source code and SHA-256 hashes (natural distribution preserved without artificial balancing).",
    "",
    "## 4. Natural Distribution of Eligible Experimental Dataset (Historical Labels)",
    "",
    "### By Project",
    "| Project | Unique Workflows | Eligible Tests | Historical Pass | Historical Fail | Historical Pass % |",
    "| :--- | ---: | ---: | ---: | ---: | ---: |",
])
for _, r in dist_proj.iterrows():
    md.append(f"| {r['project']} | {r['workflows']} | {r['eligible_tests']} | {r['hist_pass']} | {r['hist_fail']} | {r['hist_pass_pct']:.2f}% |")

md.extend([
    "",
    "### By LLM Provider",
    "| LLM Provider | Eligible Tests | Historical Pass | Historical Pass % |",
    "| :--- | ---: | ---: | ---: |",
])
for _, r in dist_llm.iterrows():
    md.append(f"| {r['model_provider']} | {r['eligible_tests']} | {r['hist_pass']} | {r['hist_pass_pct']:.2f}% |")

md.extend([
    "",
    "### By Prompt Strategy",
    "| Prompt | Eligible Tests | Historical Pass | Historical Pass % |",
    "| :--- | ---: | ---: | ---: |",
])
for _, r in dist_prompt.iterrows():
    md.append(f"| {r['prompt_type']} | {r['eligible_tests']} | {r['hist_pass']} | {r['hist_pass_pct']:.2f}% |")

md.extend([
    "",
    "### Historical Failure Taxonomy Among Eligible Failing Tests",
    "| Historical Failure Category | Count |",
    "| :--- | ---: |",
])
for cat, cnt in hist_tax.items():
    md.append(f"| {cat} | {cnt} |")

(OUT_DIR / "DATASET_AUDIT_REPORT.md").write_text("\n".join(md) + "\n", encoding="utf-8")

print("=== PHASE 1 FORENSICS COMPLETE ===")
print(ie_df.to_string(index=False))
print(f"\nExact duplicate cell keys removed in E5: {ie_rows[5]['excluded_n']}")
print(f"Files written to: {OUT_DIR}")
