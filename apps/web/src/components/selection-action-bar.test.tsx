import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { SelectionActionBar } from "./selection-action-bar";

describe("SelectionActionBar", () => {
  it("keeps actions disabled until exact activity is selected", () => {
    render(<SelectionActionBar selectedCount={0} categories={[]} onAssignCategory={vi.fn()} onGroup={vi.fn()} onExclude={vi.fn()} onClear={vi.fn()} />);

    expect(screen.getByRole("button", { name: "Assign category" })).toHaveProperty("disabled", true);
    expect(screen.getByRole("button", { name: "Group selected" })).toHaveProperty("disabled", true);
    expect(screen.getByRole("button", { name: "Exclude selected" })).toHaveProperty("disabled", true);
  });

  it("applies a category only after the user chooses one", () => {
    const onAssignCategory = vi.fn();
    render(<SelectionActionBar selectedCount={2} categories={[{ category_id: "food", label: "Food", lens: [] }]} onAssignCategory={onAssignCategory} onGroup={vi.fn()} onExclude={vi.fn()} onClear={vi.fn()} />);

    fireEvent.change(screen.getByLabelText("Category for selected activity"), { target: { value: "food" } });
    fireEvent.click(screen.getByRole("button", { name: "Assign category" }));

    expect(onAssignCategory).toHaveBeenCalledTimes(1);
    expect(onAssignCategory).toHaveBeenCalledWith("food");
  });
});
