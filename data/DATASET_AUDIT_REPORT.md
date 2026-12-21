# Phase 1: Dataset Forensics & Integrity Audit Report

> **Epistemic Status**: All execution outcome labels in the inspected CSV files are classified as **HISTORICAL LABELS** (`label_provenance = HISTORICAL_UNVERIFIED_ON_CURRENT_HOST`). No original compiler/runtime logs, workflow specification files, target application Maven repositories, or JDK/Maven/Chrome runtimes are present in this host workspace. Fresh live re-execution on Indu's workstation is required before treating any outcome as verified experimental evidence.

## 1. Workspace Asset Inventory Summary
- Total cataloged files in `DATASET_INVENTORY.csv` (excluding caches/temp demo runs): **70**
- Asset counts by type:
  - `egfs_repair_code`: 20
  - `egfs_repair_example_test`: 18
  - `prior_audit_output`: 8
  - `export_bundle_asset`: 5
  - `offline_batch_output`: 4
  - `colab_output_asset`: 3
  - `historical_dataset_csv`: 3
  - `archive_zip`: 2
  - `colab_notebook`: 2
  - `egfs_repair_catalog_or_report`: 1
  - `other_.toml`: 1
  - `other_.md`: 1
  - `other_.txt`: 1
  - `standalone_script`: 1

### Missing Primary Research Assets (Critical Gaps Observed in This Workspace)
1. **Original workflow specification files** (140 workflow text/JSON definitions): **NOT FOUND** in workspace (only `workflow_id` strings exist in the CSVs).
2. **Original compiler & runtime execution logs**: **NOT FOUND** in workspace (only derived categorical labels exist in the CSVs).
3. **Original target web application repositories (`pom.xml` + source + HTML/DOM)** for BookStore, JPetStore 6, Spring PetClinic, and HelpDeskApp: **NOT FOUND** in workspace.
4. **Indu's historical Python repair scripts** (`ProgressiveStage1`, runtime repair scripts): **NOT FOUND** in workspace.
5. **Live execution toolchain (`javac`, `mvn`, Chrome, Node/Playwright/Cypress)**: **NOT INSTALLED** on this host (Python 3.13.7 only).

## 2. Historical CSV Cross-File Integrity Checks
- `objective1_binary_full_training_dataset.csv`: **3069** rows, **3069** unique `record_id`s (SHA-256 in `DATASET_INVENTORY.csv`).
- `objective1_failure_taxonomy_training_dataset.csv`: **2562** rows — **2562/2562** (`100%`) match `record_id`s in `binary_full`; label mismatches between the two files: **0**.
- `objective1_binary_balanced_1014_training_dataset.csv`: **1014** rows — **1014/1014** match `binary_full`. **Contamination finding**: contains post-repair `Corrected Success` rows, non-protocol prompts (`P4`, `P8`), extra variants (`V4`–`V7`), and `167` missing-source rows with all-zero static features. **Must be excluded from all future experiments.**
- Internal consistency in `binary_full`: `binary_label==1` with non-null `failure_taxonomy_label`: **0**; `binary_label==0` with null `failure_taxonomy_label`: **0**.
- Duplicate checks in `binary_full`: duplicate `record_id` = **0**; duplicate `(project, workflow, LLM, prompt, variant)` cell keys = **61**; exact identical non-empty Java source code hashes = **2**.
- Historical label values under `binary_label==1` (Success): `{'Passed': 441, 'Corrected Success': 63, 'Correct Integration Workflow Test': 3}` (note `63` post-repair `Corrected Success` rows mixed into raw binary_full!).
- Historical label values under `binary_label==0` (Failure): `{'Runtime / Locator Error': 1223, 'Compilation Error': 802, 'Runtime / Driver Error': 435, 'Unclassified Failure': 48, 'Runtime_or_Semantic_Error': 28, 'Project-Compatibility Error': 20, 'Environment Error - Application Not Running': 4, 'Semantic Mismatch': 2}` (note `4` `Environment Error - Application Not Running` rows!).

## 3. Transparent Sequential Inclusion / Exclusion Report (`INCLUSION_EXCLUSION_REPORT.csv`)

| Step | Criterion | Excluded | Remaining | Hist. Pass | Hist. Fail |
| :--- | :--- | ---: | ---: | ---: | ---: |
| `S0_Raw` | Raw objective1_binary_full_training_dataset.csv | 0 | **3069** | 507 | 2562 |
| `E1_NonProtocolPrompt` | Exclude prompt_type not in {P1, P2, P3} (removes P4, P8) | 67 | **3002** | 446 | 2556 |
| `E2_NonProtocolVariant` | Exclude variant not in {V1, V2, V3} (removes V4-V7) | 219 | **2783** | 303 | 2480 |
| `E3_PostRepairOrRerun` | Exclude _R1/_Rn rerun suffix and 'Corrected Success' post-repair labels | 57 | **2726** | 288 | 2438 |
| `E4_MissingSourceCode` | Exclude missing or empty generated_code_text (unverifiable / unrepairable) | 25 | **2701** | 271 | 2430 |
| `E5_DuplicateCellKey` | Exclude duplicate (project, workflow_id, model_provider, prompt_type, variant) rows | 10 | **2691** | 271 | 2420 |
| `E6_AppNotRunning` | Exclude 'Environment Error - Application Not Running' (invalid execution harness state) | 0 | **2691** | 271 | 2420 |

> **Resulting Eligible Experimental Dataset (`EXPERIMENTAL_DATASET.csv`)**: **2691** unique, protocol-aligned (`P1`–`P3`, `V1`–`V3`), pre-repair original LLM-generated Java test files with verified non-empty source code and SHA-256 hashes (natural distribution preserved without artificial balancing).

## 4. Natural Distribution of Eligible Experimental Dataset (Historical Labels)

### By Project
| Project | Unique Workflows | Eligible Tests | Historical Pass | Historical Fail | Historical Pass % |
| :--- | ---: | ---: | ---: | ---: | ---: |
| BookStore | 30 | 566 | 0 | 566 | 0.00% |
| HelpDeskApp | 30 | 635 | 97 | 538 | 15.28% |
| JPetStore 6 | 30 | 803 | 74 | 729 | 9.22% |
| Spring PetClinic | 30 | 687 | 100 | 587 | 14.56% |

### By LLM Provider
| LLM Provider | Eligible Tests | Historical Pass | Historical Pass % |
| :--- | ---: | ---: | ---: |
| Claude | 550 | 98 | 17.82% |
| DeepSeek | 1078 | 83 | 7.70% |
| OpenAI | 1063 | 90 | 8.47% |

### By Prompt Strategy
| Prompt | Eligible Tests | Historical Pass | Historical Pass % |
| :--- | ---: | ---: | ---: |
| P1 | 955 | 85 | 8.90% |
| P2 | 901 | 104 | 11.54% |
| P3 | 835 | 82 | 9.82% |

### Historical Failure Taxonomy Among Eligible Failing Tests
| Historical Failure Category | Count |
| :--- | ---: |
| Runtime / Locator Error | 1171 |
| Compilation Error | 754 |
| Runtime / Driver Error | 427 |
| Unclassified Failure | 48 |
| Project-Compatibility Error | 18 |
| Semantic Mismatch | 2 |
