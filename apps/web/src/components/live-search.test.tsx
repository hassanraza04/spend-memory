import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { LiveSearch } from "./live-search";

describe("LiveSearch", () => {
  afterEach(() => vi.useRealTimers());

  it("updates its tab shortly after each keypress", () => {
    vi.useFakeTimers();
    const onSearch = vi.fn();
    render(<LiveSearch label="Search people and places" onSearch={onSearch} value="met" />);

    fireEvent.change(screen.getByLabelText("Search people and places"), { target: { value: "metro" } });
    vi.advanceTimersByTime(249);
    expect(onSearch).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);

    expect(onSearch).toHaveBeenCalledWith("metro");
  });
});
