# Foundation and Insights Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make Spend Memory a dependable local investigation tool with useful demo data, independent live search, actionable review, detailed monthly insights, and UBL PDF support.

**Architecture:** Trusted monetary facts stay immutable. A reversible local insight-state annotation filters the shared trusted-row query. Server endpoints deliver all financial totals and monthly data. Every tab owns its URL state. UBL support uses the existing explicit parser registry.

**Tech Stack:** FastAPI, Pydantic, DuckDB, dbt, Python pytest, Next.js, TypeScript, React Testing Library, Playwright, Docker Compose.

## Global Constraints

- Never commit, log, screenshot, export, or use real statement content in a fixture.
- Money stays as deterministic integer minor units. React formats values only.
- Normal routes use included reconciled rows. Excluded activity is local and restorable.
- New PDF formats use strict parser recognition plus synthetic conformance fixtures.
- Add no chart, UI, or state dependency. Reuse native CSS and installed packages.
- Commit each independently testable unit with a short message and push it.

---

### Task 1: Persist reversible transaction insight state

**Files:**
- Create: apps/api/spend_memory/storage/migrations/0008_transaction_insight_states.sql
- Modify: apps/api/spend_memory/enrichment/repository.py
- Modify: apps/api/spend_memory/api/contracts.py
- Modify: apps/api/spend_memory/api/routes/transactions.py
- Create: apps/api/tests/test_api_insight_states.py

**Interfaces:**
- InsightStateRequest has state: Literal["included", "excluded"] and reason: str | None.
- PATCH /api/v1/transactions/{transaction_id}/insight-state saves an idempotent choice.
- GET /api/v1/excluded-transactions returns only excluded trusted rows.
- EnrichmentRepository gains set_insight_state() and list_search_rows(include_excluded=False).

- [ ] Step 1: Write a failing API test.

    def test_excluding_a_transaction_hides_it_from_normal_activity(tmp_path: Path) -> None:
        client, transaction_id = seeded_client(tmp_path)
        saved = client.patch(
            f"/api/v1/transactions/{transaction_id}/insight-state",
            json={"state": "excluded", "reason": "Personal transfer"},
        )
        assert saved.status_code == 200
        assert client.get("/api/v1/transactions?limit=100").json()["total"] == 0
        excluded = client.get("/api/v1/excluded-transactions?limit=100").json()
        assert excluded["items"][0]["transaction_id"] == str(transaction_id)

- [ ] Step 2: Run the test and observe the expected 404.

    UV_CACHE_DIR=.uv-cache uv run pytest apps/api/tests/test_api_insight_states.py -q

- [ ] Step 3: Create the migration.

    CREATE TABLE transaction_insight_states (
        raw_transaction_id UUID PRIMARY KEY REFERENCES raw_transactions(raw_transaction_id),
        state VARCHAR NOT NULL,
        reason VARCHAR,
        updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT current_timestamp,
        CHECK (state IN ('included', 'excluded')),
        CHECK (reason IS NULL OR length(reason) <= 300)
    );

- [ ] Step 4: Add strict contracts, repository upsert, and both routes. The normal joined trusted-row query must include:

    LEFT JOIN transaction_insight_states AS insight
      ON insight.raw_transaction_id = transactions.raw_transaction_id
    WHERE coalesce(insight.state, 'included') = 'included'

  The excluded endpoint uses the inverse predicate. It must never expose unreconciled rows.

- [ ] Step 5: Run focused and full API tests.

    UV_CACHE_DIR=.uv-cache uv run pytest apps/api/tests/test_api_insight_states.py apps/api/tests/test_api_transactions.py -q
    UV_CACHE_DIR=.uv-cache uv run pytest apps/api/tests -q

- [ ] Step 6: Commit and push.

    git add apps/api/spend_memory/storage/migrations/0008_transaction_insight_states.sql apps/api/spend_memory/enrichment/repository.py apps/api/spend_memory/api/contracts.py apps/api/spend_memory/api/routes/transactions.py apps/api/tests/test_api_insight_states.py
    git commit -m "add insight state"
    git push origin main

### Task 2: Apply insight state to every normal result

**Files:**
- Modify: apps/api/spend_memory/enrichment/repository.py
- Modify: apps/api/spend_memory/api/routes/entities.py
- Modify: apps/api/spend_memory/api/routes/lenses.py
- Modify: apps/api/spend_memory/api/routes/comparison.py
- Modify: apps/api/spend_memory/api/routes/exports.py
- Modify: apps/api/tests/test_api_insight_states.py
- Modify: apps/api/tests/test_api_exports.py

**Interfaces:**
- Lens, entities, recurring, review, comparison, exports, search, and monthly reads use included rows.
- Excluding one duplicate member removes the normal candidate rather than altering source facts.

- [ ] Step 1: Add one failing route-level test.

    def test_excluded_transaction_is_absent_from_every_normal_insight(tmp_path: Path) -> None:
        client, transaction_id = seeded_duplicate_client(tmp_path)
        client.patch(
            f"/api/v1/transactions/{transaction_id}/insight-state",
            json={"state": "excluded"},
        )
        assert client.get("/api/v1/lens").json()["lens"][0]["transaction_count"] == 1
        assert client.get("/api/v1/review?limit=100").json()["items"] == []
        assert str(transaction_id) not in client.get("/api/v1/exports/transactions.csv").text

- [ ] Step 2: Run RED.

    UV_CACHE_DIR=.uv-cache uv run pytest apps/api/tests/test_api_insight_states.py::test_excluded_transaction_is_absent_from_every_normal_insight -q

- [ ] Step 3: Replace direct candidate evidence reads with the shared included-row predicate. Do not regenerate or delete review evidence when a person excludes activity.

- [ ] Step 4: Run tests.

    UV_CACHE_DIR=.uv-cache uv run pytest apps/api/tests/test_api_insight_states.py apps/api/tests/test_api_exports.py apps/api/tests/test_api_lenses.py apps/api/tests/test_api_comparisons.py -q
    UV_CACHE_DIR=.uv-cache uv run pytest apps/api/tests -q

- [ ] Step 5: Commit and push.

    git add apps/api/spend_memory apps/api/tests/test_api_insight_states.py apps/api/tests/test_api_exports.py
    git commit -m "filter excluded insights"
    git push origin main

### Task 3: Make search useful and add monthly insight data

**Files:**
- Modify: apps/api/spend_memory/enrichment/search.py
- Modify: apps/api/spend_memory/enrichment/models.py
- Modify: apps/api/spend_memory/enrichment/repository.py
- Modify: apps/api/spend_memory/api/contracts.py
- Create: apps/api/spend_memory/api/routes/monthly_insights.py
- Modify: apps/api/spend_memory/api/routes/__init__.py
- Modify: apps/api/tests/test_api_search.py
- Create: apps/api/tests/test_api_monthly_insights.py

**Interfaces:**
- GET /api/v1/monthly-insights returns separate currency months with sent, received, net, count, and confirmed categories.
- Search covers source description, normalized description, merchant, category, counterparty, account, and state.

- [ ] Step 1: Add a failing partial resolved-label search test.

    def test_search_matches_a_partial_resolved_merchant_name() -> None:
        row = search_row(description="QKCRT*ONLINE", merchant_name="Quick Cart")
        results = search_transactions([row], SearchQuery(text="quick"))
        assert [result.transaction.raw_transaction_id for result in results] == [row.transaction.raw_transaction_id]

- [ ] Step 2: Run RED.

    UV_CACHE_DIR=.uv-cache uv run pytest apps/api/tests/test_api_search.py::test_search_matches_a_partial_resolved_merchant_name -q

- [ ] Step 3: Refactor scoring to normalize all searchable fields. Score exact match as 1.0, prefix match as 0.95, and use existing token overlap as the fallback. Do not return raw searchable text in ledger results.

- [ ] Step 4: Add a failing monthly endpoint test.

    def test_monthly_insights_returns_category_totals(tmp_path: Path) -> None:
        client = seeded_client(tmp_path)
        response = client.get("/api/v1/monthly-insights?after=2026-01-01&before=2026-03-01")
        assert response.status_code == 200
        assert response.json()["months"][0]["categories"][0]["label"] == "Groceries"

- [ ] Step 5: Build monthly totals in the repository from included trusted rows. The route only serializes those results.

- [ ] Step 6: Run tests, commit, and push.

    UV_CACHE_DIR=.uv-cache uv run pytest apps/api/tests/test_api_search.py apps/api/tests/test_api_monthly_insights.py -q
    git add apps/api/spend_memory apps/api/tests/test_api_search.py apps/api/tests/test_api_monthly_insights.py
    git commit -m "improve insight search"
    git push origin main

### Task 4: Guarantee a useful synthetic demo

**Files:**
- Modify: apps/api/spend_memory/api/dependencies.py
- Modify: apps/api/spend_memory/api/errors.py
- Modify: apps/api/tests/test_api_local_data.py
- Modify: apps/api/tests/test_api_workspace_lifecycle.py

**Interfaces:**
- reset_demo() imports a normal compact canonical CSV, refreshes, then validates insight quality.
- Failure clears the incomplete demo and returns demo_quality_check_failed.

- [ ] Step 1: Write a failing demo contract test.

    def test_demo_reset_meets_the_full_insight_contract(tmp_path: Path) -> None:
        client = TestClient(create_app(tmp_path / "spend-memory.duckdb", tmp_path / "data"))
        assert client.post("/api/v1/demo/reset").status_code == 200
        rows = client.get("/api/v1/transactions?limit=100").json()["items"]
        assert len({row["transaction_date"][:7] for row in rows}) >= 6
        assert all(row["merchant"] or row["counterparty"] for row in rows)
        assert client.get("/api/v1/recurring?limit=100").json()["total"] >= 1
        kinds = {item["kind"] for item in client.get("/api/v1/review?limit=100").json()["items"]}
        assert kinds >= {"duplicate", "unusual_spend"}

- [ ] Step 2: Run RED.

    UV_CACHE_DIR=.uv-cache uv run pytest apps/api/tests/test_api_local_data.py::test_demo_reset_meets_the_full_insight_contract -q

- [ ] Step 3: Expand the synthetic CSV to six consecutive months. Resolve every normal merchant or transfer label with seeded local aliases and categories. Include recurring activity, normal variation, one duplicate, and unusual spending.

- [ ] Step 4: Verify after refresh and clear a failed demo.

    try:
        self._import_seeded_demo()
        self.refresh.refresh()
        self._verify_demo_quality()
    except Exception:
        self.delete()
        raise ValueError("demo_quality_check_failed") from None

- [ ] Step 5: Run, commit, and push.

    UV_CACHE_DIR=.uv-cache uv run pytest apps/api/tests/test_api_local_data.py apps/api/tests/test_api_workspace_lifecycle.py -q
    git add apps/api/spend_memory/api/dependencies.py apps/api/spend_memory/api/errors.py apps/api/tests/test_api_local_data.py apps/api/tests/test_api_workspace_lifecycle.py
    git commit -m "strengthen demo data"
    git push origin main

### Task 5: Add a strict UBL parser

**Files:**
- Create: apps/api/spend_memory/ingestion/parsers/ubl_account_statement.py
- Modify: apps/api/spend_memory/ingestion/parsers/__init__.py
- Modify: apps/api/spend_memory/api/dependencies.py
- Create: sample_data/generator/ubl_account_statement.py
- Create: sample_data/source/ubl_account_statement.pdf
- Create: apps/api/tests/test_ubl_account_statement_parser.py
- Modify: apps/api/tests/test_parser_conformance.py
- Modify: docs/adding-a-parser.md

**Interfaces:**
- UblAccountStatementParser.parser_id is ubl-account-statement-pdf.
- The parser accepts only its stable text-table header and returns source-faithful PKR rows.

- [ ] Step 1: Build a redacted synthetic PDF fixture and a failing parser test.

    def test_parser_joins_wrapped_particulars_and_preserves_debit_credit_columns() -> None:
        rows = UblAccountStatementParser().parse(ubl_statement_pdf_bytes())
        assert [(row.date_text, row.amount_text) for row in rows] == [
            ("01-Jan-2026", "-5000"), ("02-Jan-2026", "12500"),
        ]
        assert "WRAPPED SYNTHETIC DESCRIPTION" in rows[0].description_text
        assert rows[0].source_page == 1

- [ ] Step 2: Run RED.

    UV_CACHE_DIR=.uv-cache uv run pytest apps/api/tests/test_ubl_account_statement_parser.py -q

- [ ] Step 3: Recognize Account Statement plus the repeated DATE, PARTICULARS, DEBIT, CREDIT, and BALANCE header. Parse only dated table rows. Attach wrapped particulars to the preceding row. Ignore opening balance. Reject malformed tables, missing headers, empty amounts, and unavailable text with StatementParserError.

- [ ] Step 4: Register the parser and conformance fixture. Never use the supplied real statement as a test input or fixture.

- [ ] Step 5: Run, commit, and push.

    UV_CACHE_DIR=.uv-cache uv run pytest apps/api/tests/test_ubl_account_statement_parser.py apps/api/tests/test_parser_conformance.py apps/api/tests/test_api_imports.py -q
    git add apps/api/spend_memory/ingestion sample_data apps/api/tests/test_ubl_account_statement_parser.py apps/api/tests/test_parser_conformance.py apps/api/tests/test_api_imports.py docs/adding-a-parser.md
    git commit -m "add ubl parser"
    git push origin main

### Task 6: Isolate tab state and stop onboarding flash

**Files:**
- Modify: apps/web/src/lib/url-state.ts
- Modify: apps/web/src/components/app-shell.tsx
- Modify: apps/web/src/app/page.tsx
- Modify: apps/web/src/app/page.test.tsx
- Modify: apps/web/src/components/app-shell.test.tsx
- Modify: apps/web/tests/e2e/demo.spec.ts

**Interfaces:**
- State is serialized under a view-specific prefix.
- Navigation passes only an explicit destination scope.
- Workspace status has loading, empty, ready, and error states.

- [ ] Step 1: Add failing state-isolation coverage.

    it("does not render onboarding while a loaded workspace changes tabs", async () => {
        renderReadyWorkspace("?view=all-activity&all-activity_q=quick");
        fireEvent.click(screen.getByRole("link", { name: "People & places" }));
        expect(screen.queryByText("Bring in a statement")).toBeNull();
        expect(requestedPaths()).not.toContain(expect.stringMatching(/people-places.*quick/));
    })

- [ ] Step 2: Run RED.

    pnpm --dir apps/web test -- page.test.tsx app-shell.test.tsx url-state.test.ts

- [ ] Step 3: Replace broad shared state with a view-keyed state object. Use Next Link for tab navigation. Keep a ready workspace shell while destination data loads. Do not persist filters in local storage.

- [ ] Step 4: Run, commit, and push.

    pnpm --dir apps/web test -- page.test.tsx app-shell.test.tsx url-state.test.ts
    git add apps/web/src/lib/url-state.ts apps/web/src/components/app-shell.tsx apps/web/src/app/page.tsx apps/web/src/app/page.test.tsx apps/web/src/components/app-shell.test.tsx apps/web/tests/e2e/demo.spec.ts
    git commit -m "isolate tab state"
    git push origin main

### Task 7: Deliver live search, detailed monthly activity, review controls, and restore

**Files:**
- Modify: apps/web/src/lib/api.ts
- Modify: apps/web/src/app/page.tsx
- Modify: apps/web/src/components/filter-controls.tsx
- Create: apps/web/src/components/live-search.tsx
- Modify: apps/web/src/components/month-overview.tsx
- Modify: apps/web/src/components/review-view.tsx
- Modify: apps/web/src/components/data-view.tsx
- Modify: apps/web/src/app/globals.css
- Create: apps/web/src/components/live-search.test.tsx
- Modify: apps/web/src/components/month-overview.test.tsx
- Modify: apps/web/src/components/review-view.test.tsx
- Create: apps/web/tests/e2e/insights.spec.ts

**Interfaces:**
- LiveSearch uses a 180 ms debounce and changes only its owning view.
- ApiClient has getMonthlyInsights(), setInsightState(), and listExcludedTransactions().
- Review actions are transaction-level, including for duplicates.

- [ ] Step 1: Add failing component tests.

    it("emits the latest search value after a short debounce", async () => {
        const onChange = vi.fn()
        render(<LiveSearch value="" onChange={onChange} />)
        fireEvent.change(screen.getByLabelText("Search activity"), { target: { value: "quick" } })
        await waitFor(() => expect(onChange).toHaveBeenLastCalledWith("quick"))
    })

    it("lets a person exclude one transaction in a duplicate candidate", async () => {
        render(<ReviewView review={[duplicate]} transactions={rows} onSetInsightState={onSetInsightState} />)
        fireEvent.click(screen.getByRole("button", { name: "Exclude first matching entry" }))
        expect(onSetInsightState).toHaveBeenCalledWith("transaction-a", "excluded")
    })

- [ ] Step 2: Run RED.

    pnpm --dir apps/web test -- live-search.test.tsx review-view.test.tsx month-overview.test.tsx

- [ ] Step 3: Implement the smallest focused components. Monthly activity displays currency totals, monthly sent and received bars, net, and confirmed category composition. A one-month view has no sparse chart. Data contains an Excluded activity list with Restore. Review opens evidence entries and changes only selected transactions.

- [ ] Step 4: Apply live search to This month, All activity, People and places, Patterns, and Excluded activity. API results, not React, determine every financial total.

- [ ] Step 5: Run unit and browser checks.

    pnpm --dir apps/web test
    pnpm --dir apps/web exec playwright test tests/e2e/demo.spec.ts tests/e2e/insights.spec.ts --reporter=list

- [ ] Step 6: Commit and push.

    git add apps/web/src apps/web/tests/e2e
    git commit -m "improve insights workspace"
    git push origin main

### Task 8: Document and verify the release candidate

**Files:**
- Modify: README.md
- Modify: docs/adding-a-parser.md
- Modify: docs/privacy.md
- Modify: docs/architecture.md

- [ ] Step 1: Document inclusion and restore, local-only UBL support, live search, and demo guarantees. State that UBL support is an explicitly tested layout, not generic PDF support.

- [ ] Step 2: Run full verification.

    make lint
    make test
    pnpm --dir apps/web build
    make e2e

- [ ] Step 3: Verify the diff, commit, and push.

    git diff --check
    git status --short
    git add README.md docs/adding-a-parser.md docs/privacy.md docs/architecture.md
    git commit -m "document insight controls"
    git push origin main

## Plan Self-Review

- Tasks 1 and 2 cover transactional inclusion, exclusion, restore, and all normal calculations.
- Task 3 covers reliable local matching and the API monthly read model.
- Task 4 prevents empty or low-value demos.
- Task 5 adds a private-safe UBL parser and preserves future extension.
- Tasks 6 and 7 cover independent tab state, no onboarding flash, live search, detailed monthly activity, Review actions, and excluded activity restoration.
- Task 8 runs the complete quality gate and documents all changed privacy boundaries.
- The plan has no unresolved markers, open requirements, or real-statement fixtures.
