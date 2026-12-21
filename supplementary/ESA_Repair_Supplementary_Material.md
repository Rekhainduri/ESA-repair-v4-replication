# Supplementary Material — ESA-Repair: Execution-Guided Repair, Failure Characteristics, and Structural Preservation in LLM-Generated Web UI Integration Tests

**Authors:** Induri Sreelakshmi¹, Muktevi Srivenkatesh¹*  
¹ Department of Computer Science, GITAM (Deemed to be University), Visakhapatnam – 530045, Andhra Pradesh, India  
*Corresponding author: Muktevi Srivenkatesh (`smuktevi@gitam.edu`)

---

## S1. Complete ESA-Repair v4 System Architecture

Figure S1 presents the full component-level workflow of `ESA-Repair v4`, including static/live artifact extraction, Maven/Surefire failure-layer routing, Tier-1 operators with compile rollback, confidence-gated progressive slicing, uniform `G1` verification, and the five-mutant PetClinic pilot.

---

## S2. Detailed Literature Comparison Matrix

**Table S1.** Comparison of Verified 2023–2026 Related Studies With This Work

| Study & Year | Target Artifact | Core Mechanism | App / DOM Grounding | Guardrail & Unseen Web App |
| :--- | :--- | :--- | :--- | :--- |
| TestPilot (2024) [4] | JS/TS unit tests | Docs + iterative error feedback | API docs only | Coverage only; no |
| ChatUniTest (2024) [5] | Java unit tests | Rule cleanup + LLM error loop | Focal class | Coverage only; no |
| TestLoter (2025) [7] | Unit tests | Logic synthesis + hierarchical repair | Focal code | Logic check; no |
| HieraTest (2026) [8] | Unit tests | Hierarchical dependency + repair | Call graph | Coverage only; no |
| TaRGET (2025) [12] | Co-evolving Java tests | Fine-tuned LM with SUT diffs | Commit diff | Execution; cross-project diffs |
| TRACE (2025) [13] | Co-evolving unit tests | Agentic call-graph slicing | Focal repo | Execution; cross-project unit |
| SemRepair (2024) [14] | Mobile GUI scripts | Semantic & oracle app-diff repair | App GUI diff | Version replay; app updates |
| TESSARA (2026) [18] | Playwright E2E scripts | Step-aligned 3-tier verification | Live DOM | Semantic check; live generation |
| Putri (2026) [10] | Broken Playwright E2E | Empirical MCP browser repair | Playwright MCP | Manual audit; no |
| Salva (2026) [17] | NL GUI tests | Guarded LLM agent execution | Live GUI | False-pos/neg control; GUI apps |
| **Present Study** | **Java UI tests** | **LOPO audit + ESA-Repair v4** | **Static + live slice** | **Uniform G1 + 5-mutant pilot; `LibrarySystem`** |

---

## S3. Corpus I Curation, Historical Failure Breakdown, and Full ML Audit (`N = 2,691`)

**Table S2.** Sequential Eligibility Filtering of the Curated Pre-Repair Corpus (Corpus I)

| Step | Criterion | Excluded | Remaining | Pass | Fail |
| :--- | :--- | ---: | ---: | ---: | ---: |
| `S0_Raw` | Raw compiled execution log dataset | 0 | 3,069 | 507 | 2,562 |
| `E1_Prompt` | Retain protocol prompts `{P1, P2, P3}` only | 67 | 3,002 | 446 | 2,556 |
| `E2_Variant` | Retain protocol variants `{V1, V2, V3}` only | 219 | 2,783 | 303 | 2,480 |
| `E3_PostRepair` | Remove `_R1` / `Corrected Success` leakage | 57 | 2,726 | 288 | 2,438 |
| `E4_EmptyCode` | Remove missing or empty Java test strings | 25 | 2,701 | 271 | 2,430 |
| `E5_Duplicates` | Remove duplicate `(project, workflow, LLM, prompt, variant)` keys | 10 | **2,691** | **271** | **2,420** |

**Table S3.** Curated Historical Pre-Repair Failure Taxonomy by Application (`N = 2,691`)

| Application | Total | Pass (%) | Total Fail | Locator | Compilation | Driver | Compat | Unclassified | Semantic |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| BookStore | 566 | 0 (0.00%) | 566 | 411 | 155 | 0 | 0 | 0 | 0 |
| HelpDeskApp | 635 | 97 (15.28%) | 538 | 65 | 209 | 264 | 0 | 0 | 0 |
| JPetStore 6 | 803 | 74 (9.22%) | 729 | 207 | 296 | 163 | 18 | 44 | 1 |
| Spring PetClinic | 687 | 100 (14.56%) | 587 | 488 | 94 | 0 | 0 | 4 | 1 |
| **Total** | **2,691** | **271 (10.07%)** | **2,420** | **1,171** | **754** | **427** | **18** | **48** | **2** |

**Table S4.** Binary Pass/Fail Prediction Generalization Across Validation Regimes (`N = 2,691`)

| Regime | Model | Bal. Acc. | Precision | Recall | F1 | ROC-AUC | PR-AUC |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| Within-App 5-Fold CV | MajorityBaseline | 0.5000 | 0.0000 | 0.0000 | 0.0000 | 0.5000 | 0.1008 |
| Within-App 5-Fold CV | LogisticRegression | 0.7038 | 0.1914 | 0.7812 | 0.3069 | 0.7722 | 0.2685 |
| Within-App 5-Fold CV | SVM_RBF | 0.7274 | 0.2184 | 0.7632 | 0.3382 | 0.8116 | 0.3528 |
| Within-App 5-Fold CV | RandomForest | 0.5751 | 0.5110 | 0.1655 | 0.2357 | **0.8182** | 0.3868 |
| Within-App 5-Fold CV | XGBoost | 0.6839 | 0.3485 | 0.4616 | 0.3924 | 0.8130 | 0.3947 |
| LOLO (Unseen LLM) | LogisticRegression | 0.6124 | 0.1903 | 0.5992 | 0.2685 | 0.6990 | 0.2041 |
| LOLO (Unseen LLM) | SVM_RBF | 0.6436 | 0.2118 | 0.6313 | 0.2892 | 0.7211 | 0.2669 |
| LOPO (Unseen App) | MajorityBaseline | 0.6250 | 0.0000 | 0.0000 | 0.0000 | 0.5000 | 0.1302 |
| LOPO (Unseen App) | LogisticRegression | 0.5959 | 0.0993 | 0.2142 | 0.1246 | 0.5640 | 0.1537 |
| LOPO (Unseen App) | SVM_RBF | 0.5294 | 0.0714 | 0.0707 | 0.0692 | 0.4514 | 0.1325 |
| LOPO (Unseen App) | RandomForest | 0.6263 | 0.2500 | 0.0026 | 0.0051 | **0.4567** | 0.1339 |
| LOPO (Unseen App) | XGBoost | 0.6121 | 0.0619 | 0.0194 | 0.0289 | 0.4517 | 0.1259 |

---

## S4. Per-Application Controlled Live Results and PetClinic Seeded-Fault Pilot

**Table S5.** Per-Application Controlled Live Repair Results (`N = 30` per Application)

| Application | Mode | Compiled | Valid Pass (%) | Recov. / Failing (%) | G1 Rej. | Cost (USD) | Avg Wall (s) |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| Spring PetClinic (`28` fail) | `B0` | 26/30 | 2/30 (6.7%) | 0/28 (0.0%) | 0 | \$0.0000 | 25.96 |
| Spring PetClinic (`28` fail) | `B1` | 30/30 | 5/30 (16.7%) | 3/28 (10.7%) | 0 | \$0.0000 | 30.67 |
| Spring PetClinic (`28` fail) | `B2` | 30/30 | **13/30 (43.3%)** | **11/28 (39.3%)** | 0 | \$0.0187 | 64.58 |
| Spring PetClinic (`28` fail) | `B3` | 30/30 | 11/30 (36.7%) | 9/28 (32.1%) | 0 | \$0.0288 | 65.22 |
| Spring PetClinic (`28` fail) | `B4` | 30/30 | **13/30 (43.3%)** | **11/28 (39.3%)** | 0 | \$0.0238 | 65.88 |
| JPetStore 6 (`30` fail) | `B0` | 18/30 | 0/30 (0.0%) | 0/30 (0.0%) | 0 | \$0.0000 | 23.45 |
| JPetStore 6 (`30` fail) | `B1` | 21/30 | 0/30 (0.0%) | 0/30 (0.0%) | 0 | \$0.0000 | 31.65 |
| JPetStore 6 (`30` fail) | `B2` | 30/30 | 4/30 (13.3%) | 4/30 (13.3%) | 0 | \$0.0281 | 82.40 |
| JPetStore 6 (`30` fail) | `B3` | 29/30 | 3/30 (10.0%) | 3/30 (10.0%) | 1 | \$0.0394 | 87.48 |
| JPetStore 6 (`30` fail) | `B4` | 30/30 | **5/30 (16.7%)** | **5/30 (16.7%)** | 1 | \$0.0362 | 93.89 |
| LibrarySystem (`24` fail) | `B0` | 29/30 | 6/30 (20.0%) | 0/24 (0.0%) | 0 | \$0.0000 | 37.19 |
| LibrarySystem (`24` fail) | `B1` | 29/30 | 6/30 (20.0%) | 0/24 (0.0%) | 0 | \$0.0000 | 36.77 |
| LibrarySystem (`24` fail) | `B2` | 29/30 | 7/30 (23.3%) | 1/24 (4.2%) | 0 | \$0.0250 | 97.63 |
| LibrarySystem (`24` fail) | `B3` | 30/30 | **12/30 (40.0%)** | **6/24 (25.0%)** | 1 | \$0.0293 | 94.46 |
| LibrarySystem (`24` fail) | `B4` | 30/30 | 11/30 (36.7%) | 5/24 (20.8%) | 2 | \$0.0275 | 78.23 |
| **Pooled `no_gate` Ablations** | `B3_no_gate` | 89/90 | 28/90 (31.1%) | 20/82 (24.4%) | 0 | Reused | — |
| **Pooled `no_gate` Ablations** | `B4_no_gate` | 90/90 | 32/90 (35.6%) | 24/82 (29.3%) | 0 | Reused | — |

**Table S6.** Live Five-Mutant PetClinic Seeded-Fault Detection Pilot (`65` Executions in `B4`)

| Mode | Accepted Suite Size | Mutants Detected | Detection (%) | Total Test Kills (Not Size-Normalized) | Kills / Test |
| :--- | ---: | ---: | ---: | ---: | ---: |
| `B0` (Raw) | 2 | 3 / 5 | 60.0% | 4 | 2.00 |
| `B1` (Deterministic) | 5 | 5 / 5 | 100.0% | 9 | 1.80 |
| `B2` (Vanilla LLM) | 13 | 5 / 5 | 100.0% | 22 | 1.69 |
| `B3` (Uncond. Slice) | 11 | 5 / 5 | 100.0% | 24 | 2.18 |
| `B4` (ESA-Repair v4) | 13 | 5 / 5 | 100.0% | 26 | 2.00 |

**Table S7.** Functional-Depth Audit of All `21` Newly Recovered `B4` Tests (`B0` Fail → `B4` Valid Pass)

| Project | Test Record ID | Init Layer | Diff | Clicks | Form Inputs | Strict Asserts | Depth Tier |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | :--- |
| Spring PetClinic | `SPC-WF03_P1_Claude_V02` | `COMPILATION` | 0.020 | 2 | 1 | 1 | **Complex** |
| Spring PetClinic | `SPC-WF11_P1_Claude_V03` | `LOCATOR_ROUTE` | 0.054 | 3 | 1 | 1 | **Complex** |
| Spring PetClinic | `SPC-WF13_P3_Claude_V01` | `LOCATOR_ROUTE` | 0.029 | 5 | 2 | 5 | **Complex** |
| Spring PetClinic | `SPC-WF07_P3_DeepSeek_V01` | `ASSERTION` | 0.017 | 3 | 0 | 5 | **Moderate** |
| Spring PetClinic | `SPC-WF18_P2_Claude_V01` | `LOCATOR_ROUTE` | 0.029 | 4 | 0 | 2 | **Moderate** |
| Spring PetClinic | `SPC-WF27_P3_DeepSeek_V02` | `LOCATOR_ROUTE` | 0.019 | 2 | 0 | 7 | **Moderate** |
| Spring PetClinic | `SPC-WF01_P1_DeepSeek_V01` | `LOCATOR_ROUTE` | 0.100 | 0 | 0 | 4 | Trivial |
| Spring PetClinic | `SPC-WF01_P1_OpenAI_V01` | `LOCATOR_ROUTE` | 0.129 | 0 | 0 | 4 | Trivial |
| Spring PetClinic | `SPC-WF01_P2_OpenAI_V02` | `COMPILATION` | 0.154 | 0 | 0 | 6 | Trivial |
| Spring PetClinic | `SPC-WF06_P2_OpenAI_V02` | `LOCATOR_ROUTE` | 0.129 | 2 | 0 | 0 | Trivial |
| Spring PetClinic | `SPC-WF24_P1_Claude_V03` | `COMPILATION` | 0.026 | 1 | 0 | 2 | Trivial |
| JPetStore 6 | `JPS_CLAUDE_P3V3_02432` | `COMPILATION` | 0.060 | 2 | 0 | 2 | **Moderate** |
| JPetStore 6 | `JPS_CLAUDE_P3V3_02447` | `LOCATOR_ROUTE` | 0.020 | 2 | 0 | 2 | **Moderate** |
| JPetStore 6 | `JPS-WF01_P1_OpenAI_V02` | `ASSERTION` | 0.163 | 1 | 0 | 0 | Trivial |
| JPetStore 6 | `JPS-WF01_P2_Claude_V03` | `LOCATOR_ROUTE` | 0.205 | 1 | 0 | 0 | Trivial |
| JPetStore 6 | `JPS-WF01_P2_OpenAI_V02` | `LOCATOR_ROUTE` | 0.152 | 1 | 0 | 0 | Trivial |
| LibrarySystem | `LIB-WF06_P1_DeepSeek_V01` | `LOCATOR_ROUTE` | 0.057 | 3 | 3 | 2 | **Complex** |
| LibrarySystem | `LIB-WF08_P1_DeepSeek_V01` | `ASSERTION` | 0.082 | 2 | 1 | 1 | **Complex** |
| LibrarySystem | `LIB-WF05_P2_DeepSeek_V01` | `ASSERTION` | 0.062 | 2 | 0 | 3 | **Moderate** |
| LibrarySystem | `LIB-WF01_P2_DeepSeek_V01` | `LOCATOR_ROUTE` | 0.044 | 0 | 0 | 7 | Trivial |
| LibrarySystem | `LIB-WF03_P3_DeepSeek_V01` | `LOCATOR_ROUTE` | 0.026 | 2 | 0 | 0 | Trivial |
