"""Generates 30 workflow-based Java + Selenide + JUnit 5 UI integration tests
for an unseen Java web application (10 workflows x 3 prompt styles P1/P2/P3)
to evaluate frozen ESA-Repair transfer without any hardcoded project rules.
Uses 100% Python stdlib.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import pathlib
import re
import urllib.request

from esa_repair.llm_client import _resolve_api_config, _strip_fences


DEFAULT_BANK_WORKFLOWS = [
    (
        "BANK-WF01",
        "Landing & Registration Navigation",
        "Open the banking application home/login page, verify the page loads, navigate to the customer registration/signup page, and verify registration form inputs are visible.",
        "The login/home page displays banking branding or login inputs, and navigating to registration reveals username/email/password fields.",
    ),
    (
        "BANK-WF02",
        "New Customer Registration",
        "Open registration page, enter valid customer details (name, username, password, email), submit the registration form, and verify confirmation or redirect to login.",
        "Submitting a valid registration form succeeds without a 4xx/5xx error and displays registration confirmation or login screen.",
    ),
    (
        "BANK-WF03",
        "Customer Login & Dashboard Verification",
        "Open login page, sign in with registered/seeded customer credentials, submit login form, and verify the customer dashboard displays account summary or balance.",
        "Authenticated user lands on dashboard showing account balance, account list, or navigation options (Deposit/Withdraw/Transactions).",
    ),
    (
        "BANK-WF04",
        "Deposit Funds & Balance Update",
        "Log in to customer account, navigate to deposit action, enter a valid deposit amount (e.g., 500), submit the deposit, and verify updated balance or success alert.",
        "Account balance increases or confirmation message confirms the deposit transaction.",
    ),
    (
        "BANK-WF05",
        "Overdraft Withdraw Validation & Transaction History",
        "Log in to customer account, attempt to withdraw an excessive amount exceeding balance (or inspect transaction history page), submit, and verify validation error or transaction table.",
        "Overdraft withdrawal is rejected with an error message or transaction history displays recorded entries.",
    ),
    (
        "BANK-WF06",
        "Invalid Login Credentials Error Handling",
        "Open login page, enter an invalid username and wrong password, submit the form, and verify that login is rejected and user remains unauthenticated with an error message or login form still shown.",
        "Unauthenticated user does not reach dashboard and receives login failure feedback or remains on the login page.",
    ),
    (
        "BANK-WF07",
        "Create / Open Bank Account Flow",
        "Log in to customer account, open the create-account / new-account form or page if present, submit valid account details, and verify the account list or confirmation updates.",
        "New account creation completes without server error and displays confirmation or account summary.",
    ),
    (
        "BANK-WF08",
        "Valid Withdrawal & Balance Decrement",
        "Log in to customer account, deposit sufficient funds first (e.g., 500), then navigate to withdraw, withdraw a smaller valid amount (e.g., 100), and verify success feedback or updated balance.",
        "Valid withdrawal succeeds without error and balance reflects the net change.",
    ),
    (
        "BANK-WF09",
        "Account Details & Transaction History Inspection",
        "Log in to customer account, open transaction history / account details view, and verify transaction entries or table headers are rendered properly.",
        "Transaction history view loads cleanly (HTTP 200) and displays recorded transactions or empty-state table.",
    ),
    (
        "BANK-WF10",
        "Authenticated Logout & Session Protection",
        "Log in to customer account, trigger logout / sign-out action, and verify redirect to login/home screen and that protected dashboard routes require re-authentication.",
        "After logout, the user is redirected away from dashboard and cannot access protected pages without logging in again.",
    ),
]

DEFAULT_LIBRARY_WORKFLOWS = [
    (
        "LIB-WF01",
        "Home / Books Catalog Landing Page",
        "Open the library application home page, verify the page loads cleanly (HTTP 200), and verify navigation links and books/catalog headings are visible.",
        "The library home/books listing renders with navigation links (Books, Authors, Categories, Publishers) and no server error.",
    ),
    (
        "LIB-WF02",
        "View All Books Listing",
        "Open the books listing page, inspect the books table/cards, and verify seeded books or table headers (Title/ISBN/Actions) are displayed.",
        "Books table or list renders properly with expected column headers or book entries.",
    ),
    (
        "LIB-WF03",
        "Navigate to Add Book Form",
        "Open the books page, click the Add Book / Create Book button or link, and verify the book creation form inputs (name/isbn/description) are visible.",
        "Clicking Add Book opens the new book form with required input fields.",
    ),
    (
        "LIB-WF04",
        "Add a New Book & Verify in Catalog",
        "Open the Add Book form, fill in valid book title/name, serial/ISBN, and description, submit the form, and verify the new book appears in the books list.",
        "Submitted book is saved without error and appears on the books catalog page.",
    ),
    (
        "LIB-WF05",
        "View Book Details Page",
        "Open the books list, click on a book title or View/Details action for an existing book, and verify book detail attributes are rendered.",
        "Book details view opens and shows full metadata for the selected book.",
    ),
    (
        "LIB-WF06",
        "Search Books by Keyword",
        "Open the library catalog/books page, enter a search keyword in the search input, submit the search, and verify matching results or empty-search feedback.",
        "Search query filters displayed books or returns a valid search results view.",
    ),
    (
        "LIB-WF07",
        "Authors Directory Navigation & Add Author",
        "Navigate to Authors listing, open the Add Author form, enter a valid author name and description, submit, and verify the author appears in the authors list.",
        "Author creation succeeds and the newly added author is displayed in the authors table.",
    ),
    (
        "LIB-WF08",
        "Categories Directory Navigation & Add Category",
        "Navigate to Categories listing, open the Add Category form, enter a valid category name, submit, and verify the category appears in the categories list.",
        "Category creation succeeds and the new category appears in the categories view.",
    ),
    (
        "LIB-WF09",
        "Publishers Directory Navigation & Add Publisher",
        "Navigate to Publishers listing, open the Add Publisher form, enter a valid publisher name, submit, and verify the publisher appears in the publishers list.",
        "Publisher creation succeeds and the new publisher is displayed in the publishers view.",
    ),
    (
        "LIB-WF10",
        "Edit Existing Book Metadata & Save",
        "Open the books list, select an existing book's Edit/Update link, modify the book title or description, submit the update, and verify the updated value persists.",
        "Updating an existing book saves without error and renders the updated text.",
    ),
]


def call_gen(prompt: str, model: str) -> str:
    api_key, base_url = _resolve_api_config()
    payload = json.dumps({
        "model": model,
        "temperature": 0.2,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Generate a complete Java JUnit 5 + Selenide UI integration test class. "
                    "Return ONLY valid Java code inside a single ```java block."
                ),
            },
            {"role": "user", "content": prompt},
        ],
    }).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "ESA-Repair-Gen/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=90.0) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return _strip_fences(data["choices"][0]["message"]["content"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default="SpringBankApp")
    ap.add_argument("--domain", choices=["bank", "library"], default="bank")
    ap.add_argument("--base-url", default="http://localhost:8080")
    ap.add_argument("--artifacts", default="", help="Optional artifacts JSON for P2/P3 context")
    ap.add_argument("--model", default=os.environ.get("EGFS_LLM_MODEL", "deepseek-chat"))
    ap.add_argument("--out", default="data/UNSEEN_BANK_TESTS.csv")
    args = ap.parse_args()

    workflows = DEFAULT_LIBRARY_WORKFLOWS if args.domain == "library" else DEFAULT_BANK_WORKFLOWS

    routes_hint = ""
    if args.artifacts and pathlib.Path(args.artifacts).exists():
        art = json.loads(pathlib.Path(args.artifacts).read_text(encoding="utf-8"))
        routes_hint = (
            f"Discovered routes: {art.get('routes', [])[:25]}\n"
            f"Discovered input names: {art.get('input_names', [])[:25]}\n"
        )

    rows = []
    idx = 0
    total = len(workflows) * 3
    for wf_id, wf_name, steps, oracle in workflows:
        for ptype in ("P1", "P2", "P3"):
            idx += 1
            cls_name = f"{re.sub(r'[^A-Za-z0-9_]', '_', wf_id)}_{ptype}_IT"
            if ptype == "P1":
                prompt = (
                    f"Target web app: {args.project} at {args.base_url}\n"
                    f"Class name: {cls_name} (package com.example.unseen)\n"
                    f"Workflow ({wf_id} - {wf_name}): {steps}\n"
                    "Use JUnit 5 (@Test) and Selenide ($ / open / Configuration)."
                )
            elif ptype == "P2":
                prompt = (
                    f"Target web app: {args.project} at {args.base_url}\n"
                    f"Class name: {cls_name} (package com.example.unseen)\n"
                    f"{routes_hint}"
                    f"Workflow ({wf_id} - {wf_name}): {steps}\n"
                    "Use JUnit 5 (@Test) and Selenide ($ / open / Configuration)."
                )
            else:
                prompt = (
                    f"Target web app: {args.project} at {args.base_url}\n"
                    f"Class name: {cls_name} (package com.example.unseen)\n"
                    f"{routes_hint}"
                    f"Workflow ({wf_id} - {wf_name}): {steps}\n"
                    f"Expected verification oracle: {oracle}\n"
                    "Use JUnit 5 (@Test) and Selenide ($ / open / Configuration)."
                )

            print(f"[{idx}/{total}] Generating {cls_name}...", flush=True)
            code = call_gen(prompt, args.model)
            rows.append({
                "record_id": f"{args.project}_{wf_id}_{ptype}_DeepSeek_V01",
                "project": args.project,
                "workflow_id": wf_id,
                "model_provider": "DeepSeek",
                "prompt_type": ptype,
                "variant_norm": "V1",
                "generated_code_text": code,
            })

    out_p = pathlib.Path(args.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    with out_p.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"Generated {len(rows)} unseen-project tests -> {out_p}")


if __name__ == "__main__":
    main()
