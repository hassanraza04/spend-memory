import { describe, expect, it } from "vitest";

import { mergeWorkspaceState, toWorkspaceHref, withDefaultMonthRange, workspaceStateFrom, workspaceViewFrom } from "./url-state";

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
    expect(workspaceStateFrom(new URLSearchParams("view=this-month&q=legacy"), "this-month")).toEqual({
      query: "legacy",
    });
  });

  it("does not apply an old unscoped filter to a different destination tab", () => {
    const params = new URLSearchParams("view=this-month&q=metro&selected=row-7&after=2026-08-01");

    expect(workspaceStateFrom(params, "all-activity")).toEqual({});
    expect(workspaceStateFrom(params, "people-places")).toEqual({});
    expect(workspaceStateFrom(params, "data")).toEqual({});
  });

  it("falls back to This month for the retired Patterns view", () => {
    expect(workspaceViewFrom(new URLSearchParams("view=patterns"))).toBe("this-month");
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
