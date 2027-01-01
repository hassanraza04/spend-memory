"use client";

import { useEffect, useRef, useState } from "react";

import { AppShell } from "../components/app-shell";
import { CategoryEditor } from "../components/category-editor";
import { CounterpartyEditor } from "../components/counterparty-editor";
import { FirstRun } from "../components/first-run";
import { ImportView } from "../components/import-view";
import { MerchantView } from "../components/merchant-view";
import { MonthOverview } from "../components/month-overview";
import { ComparisonView } from "../components/comparison-view";
import { DataView } from "../components/data-view";
import { RecurringView } from "../components/recurring-view";
import { ReviewView } from "../components/review-view";
import { SourcePanel } from "../components/source-panel";
import { SelectionActionBar } from "../components/selection-action-bar";
import { TransactionLedger } from "../components/transaction-ledger";
import { VerificationNotice, VerificationView } from "../components/verification-view";
import { ApiClient, ApiClientError, localErrorMessage, type Balances, type Category, type HeldRecord, type MonthlyInsights, type Page as ApiPage, type PeoplePlace, type PeriodExplanation, type RecurringCandidate, type ReviewCandidate, type Transaction, type WorkspaceContext, type WorkspaceLens } from "../lib/api";
import { markDemoWorkspace } from "../lib/demo-workspace";
import { mergeWorkspaceState, toWorkspaceHref, workspaceStateFrom, workspaceViewFrom, type WorkspaceState, type WorkspaceView } from "../lib/url-state";

const api = new ApiClient();
const noHeldRecord: HeldRecord = { hasImports: false, statements: [], reviewed: [] };

function apiScope(state: WorkspaceState): Record<string, string | undefined> {
  return { after: state.after, before: state.before, account: state.account, currency: state.currency, direction: state.direction, amount_min_minor: state.amountMinMinor, amount_max_minor: state.amountMaxMinor, merchant: state.merchant, category: state.category, counterparty: state.counterparty, state: state.state, unresolved_group: state.unresolvedGroup, sort: state.sort, order: state.order, limit: state.limit, offset: state.offset, query: state.query };
}

function peoplePlacesScope(state: WorkspaceState): Record<string, string | undefined> {
  return { after: state.after, before: state.before, account: state.account, currency: state.currency, direction: state.direction, amount_min_minor: state.amountMinMinor, amount_max_minor: state.amountMaxMinor, merchant: state.merchant, category: state.category, counterparty: state.counterparty, state: state.state, unresolved_group: state.unresolvedGroup, query: state.query };
}

function comparisonScope(state: WorkspaceState, context?: WorkspaceContext): Record<string, string | undefined> {
  const { after, before, account, currency } = state;
  if (!after || !before || !account || !currency || !context) return {};
  const start = Date.parse(`${after}T00:00:00Z`);
  const end = Date.parse(`${before}T00:00:00Z`);
  if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) return {};
  const startDate = new Date(start);
  const calendarEnd = Date.UTC(startDate.getUTCFullYear(), startDate.getUTCMonth() + 1, 1);
  const beforeStart = new Date(
    startDate.getUTCDate() === 1 && end === calendarEnd
      ? Date.UTC(startDate.getUTCFullYear(), startDate.getUTCMonth() - 1, 1)
      : start - (end - start),
  ).toISOString().slice(0, 10);
  const validPair = context.accounts.some((option) => option.account === account && option.currencies.includes(currency));
  if (!validPair) return {};
  return { before_start: beforeStart, before_end: after, after_start: after, after_end: before, account, currency };
}

function latestCompleteMonthRange(today = new Date()): Pick<WorkspaceState, "after" | "before"> {
  const start = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth() - 1, 1));
  const end = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), 1));
  return { after: start.toISOString().slice(0, 10), before: end.toISOString().slice(0, 10) };
}

function scopeHeading(state: WorkspaceState): string {
  const period = state.after && state.before ? `${state.after} to ${state.before}` : state.after ? `From ${state.after}` : state.before ? `Before ${state.before}` : "All local activity";
  return [period, state.account && `Account: ${state.account}`, state.currency && `Currency: ${state.currency}`, state.direction && `Direction: ${state.direction}`].filter(Boolean).join(" · ");
}

export default function Page() {
  const [view, setView] = useState<WorkspaceView>(() => typeof window === "undefined" ? "this-month" : workspaceViewFrom(new URLSearchParams(window.location.search)));
  const [state, setState] = useState<WorkspaceState>(() => {
    if (typeof window === "undefined") return {};
    const params = new URLSearchParams(window.location.search);
    return workspaceStateFrom(params, workspaceViewFrom(params));
  });
  const stateRef = useRef(state);
  const shouldDefaultScope = useRef(view === "this-month" && !state.after && !state.before);
  const activityLoad = useRef(0);
  const [contextReady, setContextReady] = useState(() => view !== "this-month" || Boolean(state.after || state.before));
  const [workspaceContext, setWorkspaceContext] = useState<WorkspaceContext>();
  const [transactions, setTransactions] = useState<ApiPage<Transaction> | null>(null);
  const [lens, setLens] = useState<WorkspaceLens | null>(null);
  const [monthly, setMonthly] = useState<MonthlyInsights>({ months: [] });
  const [balances, setBalances] = useState<Balances>({ points: [] });
  const [recurring, setRecurring] = useState<RecurringCandidate[]>([]);
  const [review, setReview] = useState<ReviewCandidate[]>([]);
  const [recurringError, setRecurringError] = useState<string>();
  const [reviewError, setReviewError] = useState<string>();
  const [hasWorkspace, setHasWorkspace] = useState<boolean | null>(null);
  const [held, setHeld] = useState<HeldRecord | null>(noHeldRecord);
  const [selected, setSelected] = useState<Transaction | null>(null);
  const [activitySelection, setActivitySelection] = useState<string[]>([]);
  const [groupingSelection, setGroupingSelection] = useState(false);
  const [activityFeedback, setActivityFeedback] = useState("");
  const [categories, setCategories] = useState<Category[]>([]);
  const [peoplePlaces, setPeoplePlaces] = useState<PeoplePlace[]>([]);
  const [peoplePlacesError, setPeoplePlacesError] = useState<string>();
  const [comparisonError, setComparisonError] = useState<{ key: string; message: string; missingPrevious: boolean }>();
  const [comparison, setComparison] = useState<{ key: string; value: PeriodExplanation }>();
  const [activityRevision, setActivityRevision] = useState(0);
  const [contextRevision, setContextRevision] = useState(0);
  const pendingActivitySelection = useRef<string[]>([]);

  useEffect(() => { stateRef.current = state; }, [state]);

  useEffect(() => {
    const syncFromLocation = () => {
      const params = new URLSearchParams(window.location.search);
      const nextView = workspaceViewFrom(params);
      const nextState = workspaceStateFrom(params, nextView);
      shouldDefaultScope.current = nextView === "this-month" && !nextState.after && !nextState.before;
      setSelected(null);
      setView(nextView);
      setState(nextState);
      setContextReady(nextView !== "this-month" || Boolean(nextState.after || nextState.before));
    };
    window.addEventListener("popstate", syncFromLocation);
    return () => window.removeEventListener("popstate", syncFromLocation);
  }, []);

  useEffect(() => {
    if (view !== "this-month" && view !== "compare") {
      queueMicrotask(() => setContextReady(true));
      return;
    }
    if (view === "this-month" && !shouldDefaultScope.current) {
      queueMicrotask(() => setContextReady(true));
      return;
    }
    let current = true;
    void api.getWorkspaceContext().then((context) => {
      if (!current) return;
      setWorkspaceContext(context);
      const currentState = stateRef.current;
      let next = currentState;
      if (view === "this-month" && shouldDefaultScope.current && !currentState.after && !currentState.before && context.latestMonthStart && context.latestMonthEnd) {
        next = { ...next, after: context.latestMonthStart, before: context.latestMonthEnd };
        shouldDefaultScope.current = false;
      }
      if (view === "compare" && !currentState.account && !currentState.currency) {
        const firstPair = context.accounts.find((option) => option.currencies.length);
        if (firstPair) next = { ...next, account: firstPair.account, currency: firstPair.currencies[0] };
      }
      if (view === "compare" && !currentState.after && !currentState.before) {
        next = { ...next, ...latestCompleteMonthRange() };
      }
      if (next !== currentState) {
        window.history.replaceState({}, "", toWorkspaceHref(next, view));
        setState(next);
      }
      setContextReady(true);
    }).catch(() => { if (current) setContextReady(true); });
    return () => { current = false; };
  }, [contextRevision, view]);

  useEffect(() => {
    if (!contextReady) return;
    const loadId = ++activityLoad.current;
    let current = true;
    const scope = apiScope(state);
    const workspace = api.listTransactions({ limit: "1" });
    const heldRecord = api.getHeldRecord().catch(() => null);
    const load = state.query
      ? Promise.all([api.searchTransactions({ ...scope, query: state.query }), workspace, heldRecord]).then(([result, all, nextHeld]) => ({ page: { items: result.items, total: result.total, limit: result.limit, offset: result.offset }, lens: { lens: result.lens, trend: [] }, held: nextHeld, hasWorkspace: all.total > 0 || nextHeld === null || nextHeld.hasImports || nextHeld.statements.length > 0 }))
      : Promise.all([api.listTransactions(scope), api.getLens(scope), workspace, heldRecord]).then(([page, nextLens, all, nextHeld]) => ({ page, lens: nextLens, held: nextHeld, hasWorkspace: all.total > 0 || nextHeld === null || nextHeld.hasImports || nextHeld.statements.length > 0 }));
    void load.then((result) => { if (current && loadId === activityLoad.current) { setTransactions(result.page); setLens(result.lens); setHeld(result.held); setHasWorkspace(result.hasWorkspace); } }).catch(() => { if (current && loadId === activityLoad.current) { setTransactions(null); setLens(null); setHeld(noHeldRecord); setHasWorkspace(false); } });
    return () => { current = false; };
  }, [activityRevision, contextReady, state]);

  useEffect(() => {
    if (!hasWorkspace || view !== "this-month") return;
    let current = true;
    void api.getMonthlyInsights(apiScope(state)).then((result) => {
      if (current) setMonthly(Array.isArray(result.months) ? result : { months: [] });
    }).catch(() => { if (current) setMonthly({ months: [] }); });
    return () => { current = false; };
  }, [activityRevision, hasWorkspace, state, view]);

  useEffect(() => {
    if (!hasWorkspace || view !== "this-month") return;
    let current = true;
    void api.getBalances({ after: state.after, before: state.before, account: state.account, currency: state.currency }).then((result) => {
      if (current) setBalances(Array.isArray(result.points) ? result : { points: [] });
    }).catch(() => { if (current) setBalances({ points: [] }); });
    return () => { current = false; };
  }, [activityRevision, hasWorkspace, state.account, state.after, state.before, state.currency, view]);

  useEffect(() => {
    if (!hasWorkspace || view !== "this-month") return;
    let current = true;
    const scope = apiScope(state);
    void Promise.allSettled([api.listRecurring(scope), api.listReview(scope)]).then(([nextRecurring, nextReview]) => {
      if (!current) return;
      if (nextRecurring.status === "fulfilled") { setRecurring(nextRecurring.value.items.filter((item) => typeof item.candidate_id === "string")); setRecurringError(undefined); } else { setRecurring([]); setRecurringError(localErrorMessage(nextRecurring.reason, "Recurring insights could not be loaded.")); }
      if (nextReview.status === "fulfilled") { setReview(nextReview.value.items.filter((item) => typeof item.candidate_id === "string")); setReviewError(undefined); } else { setReview([]); setReviewError(localErrorMessage(nextReview.reason, "Review insights could not be loaded.")); }
    });
    return () => { current = false; };
  }, [activityRevision, hasWorkspace, state, view]);

  useEffect(() => {
    if (view !== "all-activity" || pendingActivitySelection.current.length === 0) return;
    setActivitySelection(pendingActivitySelection.current);
    pendingActivitySelection.current = [];
  }, [transactions, view]);

  useEffect(() => {
    if (!hasWorkspace || view !== "all-activity") return;
    let current = true;
    void api.listCategories({ limit: "100" }).then((result) => {
      if (current) setCategories(result.items.filter((item) => typeof item.category_id === "string"));
    }).catch(() => { if (current) setCategories([]); });
    return () => { current = false; };
  }, [activityRevision, hasWorkspace, view]);

  useEffect(() => {
    if (!hasWorkspace) return;
    let current = true;
    if (view === "people-places") void api.listPeoplePlaces(peoplePlacesScope(state)).then((nextPeoplePlaces) => { if (current) { setPeoplePlaces(nextPeoplePlaces.items); setPeoplePlacesError(undefined); } }).catch((error) => { if (current) setPeoplePlacesError(localErrorMessage(error, "People and places could not be loaded from the local record.")); });
    const periodScope = comparisonScope(state, workspaceContext);
    const periodKey = JSON.stringify(periodScope);
    if (view === "compare") {
      if (Object.keys(periodScope).length) void api.getComparison(periodScope).then((nextComparison) => { if (current) { setComparison({ key: periodKey, value: nextComparison }); setComparisonError(undefined); } }).catch((error) => { if (current) setComparisonError({ key: periodKey, message: localErrorMessage(error, "Comparison could not be loaded."), missingPrevious: error instanceof ApiClientError && error.code === "comparison_unavailable" }); });
    }
    return () => { current = false; };
  }, [activityRevision, hasWorkspace, state, view, workspaceContext]);

  function changeScope(patch: Partial<WorkspaceState>, nextView = view) {
    const next = mergeWorkspaceState(nextView === view ? state : {}, patch);
    shouldDefaultScope.current = nextView === "this-month" && !next.after && !next.before;
    window.history.pushState({}, "", toWorkspaceHref(next, nextView));
    if (nextView === "all-activity" && Object.keys(patch).some((key) => key !== "selected")) {
      setActivitySelection([]);
      setGroupingSelection(false);
    }
    setSelected(null);
    setView(nextView);
    setState(next);
    setContextReady(nextView !== "this-month" || Boolean(next.after || next.before));
  }

  function navigateToView(nextView: WorkspaceView) {
    const params = new URLSearchParams(window.location.search);
    const next = workspaceStateFrom(params, nextView);
    window.history.pushState({}, "", toWorkspaceHref(next, nextView));
    shouldDefaultScope.current = nextView === "this-month" && !next.after && !next.before;
    setSelected(null);
    setActivitySelection([]);
    setGroupingSelection(false);
    setView(nextView);
    setState(next);
    setContextReady(nextView !== "this-month" || Boolean(next.after || next.before));
  }

  function select(transaction: Transaction) {
    changeScope({ selected: transaction.transaction_id });
    setSelected(transaction);
  }

  function toggleGrouping(transactionId: string) {
    setActivitySelection((ids) => ids.includes(transactionId) ? ids.filter((id) => id !== transactionId) : [...ids, transactionId]);
  }

  function reviewSelectedActivity(transactionIds: string[]) {
    pendingActivitySelection.current = transactionIds;
    changeScope({}, "all-activity");
  }

  async function assignCategory(categoryId: string) {
    if (!activitySelection.length) return;
    await Promise.all(activitySelection.map((transactionId) => api.setTransactionCategory(transactionId, categoryId)));
    setActivitySelection([]);
    setActivityFeedback("Category applied to the selected entries.");
    setActivityRevision((value) => value + 1);
  }

  async function excludeSelected() {
    if (!activitySelection.length) return;
    await Promise.all(activitySelection.map((transactionId) => api.setTransactionInsightState(transactionId, "excluded")));
    setActivitySelection([]);
    setActivityFeedback("Selected entries are excluded from insights.");
    setActivityRevision((value) => value + 1);
  }

  function refreshWorkspaceContext() {
    setContextReady(false);
    setContextRevision((value) => value + 1);
  }

  function refreshAfterImport() {
    setContextRevision((value) => value + 1);
    setActivityRevision((value) => value + 1);
  }

  async function correctMerchant(merchantId: string, descriptor: string) {
    await api.correctMerchant(merchantId, descriptor);
    setActivityRevision((value) => value + 1);
  }

  function leaveDemoWorkspace() {
    markDemoWorkspace(false);
    activityLoad.current += 1;
    setContextReady(false);
    setHeld(noHeldRecord);
    setHasWorkspace(false);
  }

  const hasRecord = hasWorkspace === true && transactions !== null && lens !== null;
  const activeSelected = selected ?? (state.selected ? transactions?.items.find((transaction) => transaction.transaction_id === state.selected) ?? null : null);
  const currentComparisonScope = comparisonScope(state, workspaceContext);
  const currentComparisonKey = JSON.stringify(currentComparisonScope);
  const currentComparisonError = comparisonError?.key === currentComparisonKey ? comparisonError : undefined;
  const scope = scopeHeading(state);
  const heldCount = (held?.statements ?? []).reduce((total, statement) => total + statement.transaction_count, 0);
  const verificationNotice = <VerificationNotice loadFailed={held === null} count={heldCount} href={toWorkspaceHref({}, "needs-review")} onOpen={() => navigateToView("needs-review")} />;
  const comparisonView = <ComparisonView accounts={workspaceContext?.accounts ?? []} account={state.account} currency={state.currency} after={state.after} scope={scope} hasWorkspace={hasWorkspace === true} hasPreviousPeriod={Object.keys(currentComparisonScope).length > 0 && !currentComparisonError?.missingPrevious} comparison={comparison?.key === currentComparisonKey ? comparison.value : undefined} loadError={currentComparisonError?.message} onScopeChange={changeScope} />;
  return (
    <AppShell heldCount={heldCount} onNavigate={navigateToView}>
      {view === "import" ? <>{hasRecord && verificationNotice}<ImportView onImported={refreshAfterImport} onCleared={leaveDemoWorkspace} /></> : view === "data" && hasWorkspace !== false ? <DataView scope={apiScope(state)} onDeleted={leaveDemoWorkspace} /> : view === "compare" && hasWorkspace === false ? comparisonView : hasWorkspace === null ? <section className="record-view" aria-busy="true"><p className="eyebrow">Loading local record</p><h1>Opening your activity</h1></section> : !hasRecord ? <FirstRun ready onReady={refreshWorkspaceContext} /> : <>
        {view === "needs-review" ? <VerificationView held={held} onReviewed={() => setActivityRevision((value) => value + 1)} /> : verificationNotice}
        {view === "this-month" && <MonthOverview lens={lens} monthly={monthly} balances={balances} state={state} scope={scope} insights={<><RecurringView recurring={recurring} loadError={recurringError} /><ReviewView review={review} loadError={reviewError} onReview={reviewSelectedActivity} /></>} />}
        {view === "all-activity" && <section className="view-intro"><p className="eyebrow">Your private record</p><h1>All activity</h1><p className="scope-note">Scope: {scope}</p><p className="intro">Search a person, account, place, or anything else you remember.</p></section>}
        {view === "people-places" && <MerchantView scope={scope} flows={lens.lens} peoplePlaces={peoplePlaces} query={state.query} onSearch={(query) => changeScope({ query, offset: undefined, selected: undefined })} onShowActivity={(patch) => changeScope(patch, "all-activity")} loadError={peoplePlacesError} />}
        {view === "compare" && comparisonView}
        {(view === "this-month" || view === "all-activity") && <TransactionLedger page={transactions} lens={lens} state={state} onScopeChange={changeScope} onSelect={select} selectedForGrouping={view === "all-activity" ? activitySelection : []} onToggleGrouping={view === "all-activity" ? toggleGrouping : undefined} onToggleAll={view === "all-activity" ? (ids) => setActivitySelection((selectedIds) => ids.every((id) => selectedIds.includes(id)) ? selectedIds.filter((id) => !ids.includes(id)) : [...new Set([...selectedIds, ...ids])]) : undefined} />}
        {view === "all-activity" && <SelectionActionBar selectedCount={activitySelection.length} categories={categories} onAssignCategory={(categoryId) => void assignCategory(categoryId)} onGroup={() => setGroupingSelection(true)} onExclude={() => void excludeSelected()} onClear={() => { setActivitySelection([]); setGroupingSelection(false); }} />}
        {view === "all-activity" && activityFeedback && <p className="save-status" role="status">{activityFeedback}</p>}
        {view === "all-activity" && activitySelection.length > 0 && <CategoryEditor transactionIds={activitySelection} onSaved={(label) => { setActivitySelection([]); setActivityFeedback(`${label} applied to the selected entries.`); setActivityRevision((value) => value + 1); }} />}
        {(view === "this-month" || view === "all-activity") && activeSelected && <SourcePanel key={activeSelected.transaction_id} transaction={activeSelected} onCorrectMerchant={correctMerchant} onClose={() => { setSelected(null); changeScope({ selected: undefined }); }} />}
        {view === "all-activity" && groupingSelection && activitySelection.length > 0 && <CounterpartyEditor transactionIds={activitySelection} descriptor={activitySelection.length === 1 ? transactions.items.find((transaction) => transaction.transaction_id === activitySelection[0])?.description ?? "" : ""} onSaved={() => { setActivitySelection([]); setGroupingSelection(false); setActivityFeedback("Selected entries were grouped."); setActivityRevision((value) => value + 1); }} />}
      </>}
    </AppShell>
  );
}
