"use client";

import { useEffect, useRef, useState } from "react";

import { AppShell } from "../components/app-shell";
import { CounterpartyEditor } from "../components/counterparty-editor";
import { FirstRun } from "../components/first-run";
import { MerchantView } from "../components/merchant-view";
import { MonthOverview } from "../components/month-overview";
import { RecurringView } from "../components/recurring-view";
import { ReviewView } from "../components/review-view";
import { ComparisonView } from "../components/comparison-view";
import { DataView } from "../components/data-view";
import { SourcePanel } from "../components/source-panel";
import { TransactionLedger } from "../components/transaction-ledger";
import { ApiClient, ApiClientError, localErrorMessage, type MonthlyInsights, type Page as ApiPage, type PeoplePlace, type PeriodExplanation, type RecurringCandidate, type ReviewCandidate, type Transaction, type WorkspaceContext, type WorkspaceLens } from "../lib/api";
import { mergeWorkspaceState, toWorkspaceHref, workspaceStateFrom, workspaceViewFrom, type WorkspaceState, type WorkspaceView } from "../lib/url-state";

const api = new ApiClient();
const demoWorkspaceKey = "spend-memory-demo-workspace";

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
  const [hasWorkspace, setHasWorkspace] = useState<boolean | null>(null);
  const [selected, setSelected] = useState<Transaction | null>(null);
  const [groupIds, setGroupIds] = useState<string[]>([]);
  const [peoplePlaces, setPeoplePlaces] = useState<PeoplePlace[]>([]);
  const [recurring, setRecurring] = useState<RecurringCandidate[]>([]);
  const [review, setReview] = useState<ReviewCandidate[]>([]);
  const [peoplePlacesError, setPeoplePlacesError] = useState<string>();
  const [recurringError, setRecurringError] = useState<string>();
  const [reviewError, setReviewError] = useState<string>();
  const [comparisonError, setComparisonError] = useState<{ key: string; message: string; missingPrevious: boolean }>();
  const [comparison, setComparison] = useState<{ key: string; value: PeriodExplanation }>();
  const [activityRevision, setActivityRevision] = useState(0);
  const [contextRevision, setContextRevision] = useState(0);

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
    const load = state.query
      ? Promise.all([api.searchTransactions({ ...scope, query: state.query }), workspace]).then(([result, all]) => ({ page: { items: result.items, total: result.total, limit: result.limit, offset: result.offset }, lens: { lens: result.lens, trend: [] }, hasWorkspace: all.total > 0 }))
      : Promise.all([api.listTransactions(scope), api.getLens(scope), workspace]).then(([page, nextLens, all]) => ({ page, lens: nextLens, hasWorkspace: all.total > 0 }));
    void load.then((result) => { if (current && loadId === activityLoad.current) { setTransactions(result.page); setLens(result.lens); setHasWorkspace(result.hasWorkspace); } }).catch(() => { if (current && loadId === activityLoad.current) { setTransactions(null); setLens(null); setHasWorkspace(false); } });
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
    if (!hasWorkspace) return;
    let current = true;
    if (view === "people-places") void api.listPeoplePlaces(peoplePlacesScope(state)).then((nextPeoplePlaces) => { if (current) { setPeoplePlaces(nextPeoplePlaces.items); setPeoplePlacesError(undefined); } }).catch((error) => { if (current) setPeoplePlacesError(localErrorMessage(error, "People and places could not be loaded from the local record.")); });
    if (view === "patterns") {
      void api.listRecurring(peoplePlacesScope(state)).then((nextRecurring) => { if (current) { setRecurring(nextRecurring.items); setRecurringError(undefined); } }).catch((error) => { if (current) setRecurringError(localErrorMessage(error, "Recurring data could not be loaded.")); });
      void api.listReview(peoplePlacesScope(state)).then((nextReview) => { if (current) { setReview(nextReview.items); setReviewError(undefined); } }).catch((error) => { if (current) setReviewError(localErrorMessage(error, "Review data could not be loaded.")); });
    }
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
    setView(nextView);
    setState(next);
    setContextReady(nextView !== "this-month" || Boolean(next.after || next.before));
  }

  function select(transaction: Transaction) {
    changeScope({ selected: transaction.transaction_id });
    setSelected(transaction);
  }

  function toggleGrouping(transactionId: string) {
    setGroupIds((ids) => ids.includes(transactionId) ? ids.filter((id) => id !== transactionId) : [...ids, transactionId]);
  }

  function refreshWorkspaceContext() {
    setContextReady(false);
    setContextRevision((value) => value + 1);
  }

  async function correctMerchant(merchantId: string, descriptor: string) {
    await api.correctMerchant(merchantId, descriptor);
    setActivityRevision((value) => value + 1);
  }

  async function excludeFromInsights(transactionId: string) {
    await api.setTransactionInsightState(transactionId, "excluded");
    setActivityRevision((value) => value + 1);
  }

  function leaveDemoWorkspace() {
    try {
      window.localStorage.removeItem(demoWorkspaceKey);
    } catch {
      // Local storage can be unavailable in private browsing.
    }
    activityLoad.current += 1;
    setContextReady(false);
    setHasWorkspace(false);
  }

  const hasRecord = hasWorkspace === true && transactions !== null && lens !== null;
  const activeSelected = selected ?? (state.selected ? transactions?.items.find((transaction) => transaction.transaction_id === state.selected) ?? null : null);
  const currentComparisonScope = comparisonScope(state, workspaceContext);
  const currentComparisonKey = JSON.stringify(currentComparisonScope);
  const currentComparisonError = comparisonError?.key === currentComparisonKey ? comparisonError : undefined;
  const scope = scopeHeading(state);
  const comparisonView = <ComparisonView accounts={workspaceContext?.accounts ?? []} account={state.account} currency={state.currency} scope={scope} hasWorkspace={hasWorkspace === true} hasPreviousPeriod={Object.keys(currentComparisonScope).length > 0 && !currentComparisonError?.missingPrevious} comparison={comparison?.key === currentComparisonKey ? comparison.value : undefined} loadError={currentComparisonError?.message} onScopeChange={changeScope} />;
  return (
    <AppShell onNavigate={navigateToView}>
      {view === "data" && hasWorkspace !== false ? <DataView scope={apiScope(state)} onSearch={(query) => changeScope({ query, offset: undefined, selected: undefined })} onDeleted={leaveDemoWorkspace} /> : view === "compare" && hasWorkspace === false ? comparisonView : hasWorkspace === null ? <section className="record-view" aria-busy="true"><p className="eyebrow">Loading local record</p><h1>Opening your activity</h1></section> : !hasRecord ? <FirstRun ready onReady={refreshWorkspaceContext} /> : <>
        {view === "this-month" && <MonthOverview lens={lens} monthly={monthly} state={state} scope={scope} />}
        {view === "all-activity" && <section className="view-intro"><p className="eyebrow">Your private record</p><h1>All activity</h1><p className="scope-note">Scope: {scope}</p><p className="intro">Search a person, account, place, or anything else you remember.</p></section>}
        {view === "people-places" && <MerchantView scope={scope} flows={lens.lens} peoplePlaces={peoplePlaces} query={state.query} onSearch={(query) => changeScope({ query, offset: undefined, selected: undefined })} onShowActivity={(patch) => changeScope(patch, "all-activity")} loadError={peoplePlacesError} />}
        {view === "patterns" && <><RecurringView scope={scope} recurring={recurring} query={state.query} onSearch={(query) => changeScope({ query, offset: undefined, selected: undefined })} loadError={recurringError} /><ReviewView review={review} loadError={reviewError} onExclude={excludeFromInsights} /></>}
        {view === "compare" && comparisonView}
        {(view === "this-month" || view === "all-activity") && <TransactionLedger page={transactions} lens={lens} state={state} onScopeChange={changeScope} onSelect={select} selectedForGrouping={groupIds} onToggleGrouping={toggleGrouping} />}
        {(view === "this-month" || view === "all-activity") && activeSelected && <SourcePanel key={activeSelected.transaction_id} transaction={activeSelected} onCorrectMerchant={correctMerchant} onClose={() => { setSelected(null); changeScope({ selected: undefined }); }} />}
        {groupIds.length > 0 && <CounterpartyEditor transactionIds={groupIds} descriptor={groupIds.length === 1 ? activeSelected?.description ?? "" : ""} onSaved={() => setActivityRevision((value) => value + 1)} />}
      </>}
    </AppShell>
  );
}
