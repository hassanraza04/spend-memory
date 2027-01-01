import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ApiClient } from "../lib/api";
import { CategoryEditor } from "./category-editor";

describe("CategoryEditor", () => {
  it("creates a category and applies it only to the selected transaction ids", async () => {
    const create = vi.spyOn(ApiClient.prototype, "createCategory").mockResolvedValue({ category_id: "food", label: "Food" });
    const assign = vi.spyOn(ApiClient.prototype, "setTransactionCategory").mockResolvedValue({ status: "saved" });
    const onSaved = vi.fn();
    render(<CategoryEditor transactionIds={["one", "two"]} onSaved={onSaved} />);

    fireEvent.change(screen.getByLabelText("New category name"), { target: { value: "Food" } });
    fireEvent.click(screen.getByRole("button", { name: "Create and apply category" }));

    await waitFor(() => expect(assign).toHaveBeenCalledTimes(2));
    expect(create).toHaveBeenCalledWith("Food");
    expect(assign).toHaveBeenNthCalledWith(1, "one", "food");
    expect(assign).toHaveBeenNthCalledWith(2, "two", "food");
    expect(onSaved).toHaveBeenCalledWith("Food");
  });
});
