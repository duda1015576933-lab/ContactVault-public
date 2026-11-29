import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, test, vi } from "vitest";
import * as api from "../src/api";
import SearchPage from "../src/pages/SearchPage";

afterEach(() => vi.restoreAllMocks());

test("switches to facts mode and lists hits", async () => {
  vi.spyOn(api, "searchMessages").mockResolvedValue({ items: [], total: 0, has_more: false });
  const facts = vi.spyOn(api, "searchFacts").mockResolvedValue({
    items: [
      {
        id: 1,
        contact_id: 3,
        contact_name: "阿强",
        field: "活动偏好",
        value: "周末爬山",
        quote: "周末去爬山吗",
        observed_at: "2026-01-01T10:00:00",
        confidence: 0.9,
      },
    ],
    total: 1,
    has_more: false,
  });
  render(
    <MemoryRouter>
      <SearchPage />
    </MemoryRouter>
  );
  fireEvent.change(screen.getByLabelText("搜索"), { target: { value: "爬山" } });
  fireEvent.click(screen.getByRole("button", { name: "搜索" }));
  const factsTab = await screen.findByRole("button", { name: "画像要点" });
  fireEvent.click(factsTab);
  expect(await screen.findByText("阿强")).toBeTruthy();
  expect(document.querySelector(".fact-hit__value")?.textContent).toBe("周末爬山");
  expect(facts).toHaveBeenCalled();
});

test("shows hint when neither keyword nor field", async () => {
  render(
    <MemoryRouter>
      <SearchPage />
    </MemoryRouter>
  );
  const button = await screen.findByRole("button", { name: "搜索" });
  fireEvent.click(button);
  expect(await screen.findByText(/请输入/)).toBeTruthy();
});
