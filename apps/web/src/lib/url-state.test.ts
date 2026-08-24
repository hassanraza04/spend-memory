import { describe, expect, it } from "vitest";

import { mergeWorkspaceState, toWorkspaceHref, withDefaultMonthRange, workspaceStateFrom } from "./url-state";

describe("workspace URL state", () => {
  it("keeps each view's state isolated while retaining legacy links", () => {
    const params = new URLSearchParams(
      "view=all-activity&all-activity_after=2026-08-01&all-activity_before=2026-09-01&all-activity_q=ali",
    );

    expect(workspaceStateFrom(params, "all-activity")).toEqual({
      after: "2026-08-01", before: "2026-09-01", query: "ali",
    });
    expect(workspaceStateFrom(params, "people-places")).toEqual({});
    expect(toWorkspaceHref({ query: "Ali" }, "people-places")).toBe(
      "?view=people-places&people-places_q=Ali",
    );
    expect(workspaceStateFrom(new URLSearchParams("q=legacy"), "patterns")).toEqual({
      query: "legacy",
    });
  });

  it("keeps the active range while replacing a filter and clearing a selection", () => {
    expect(mergeWorkspaceState(
      { after: "2026-08-01", before: "2026-09-01", query: "Rina", selected: "row-1" },
      { query: "Ali", selected: undefined },
    )).toEqual({ after: "2026-08-01", before: "2026-09-01", query: "Ali" });
  });

  it("uses the current calendar month when a range is absent", () => {
    expect(withDefaultMonthRange({}, new Date(2026, 7, 3))).toEqual({ after: "2026-08-01", before: "2026-09-01" });
  });
});
