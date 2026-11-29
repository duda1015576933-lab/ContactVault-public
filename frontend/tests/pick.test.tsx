import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, test, vi } from "vitest";
import * as api from "../src/api";
import PickPage from "../src/pages/PickPage";

afterEach(() => vi.restoreAllMocks());

test("selects contacts and stars them in bulk", async () => {
  vi.spyOn(api, "getContacts").mockResolvedValue({
    items: [
      { id: 1, primary_name: "甲", aliases: [], tags: [], follow_cycle_days: null, message_count: 900 },
      { id: 2, primary_name: "乙", aliases: [], tags: [], follow_cycle_days: null, message_count: 100 },
    ],
    total: 2,
  });
  const bulk = vi.spyOn(api, "starBulk").mockResolvedValue({ ok: true, count: 1 });
  render(
    <MemoryRouter>
      <PickPage />
    </MemoryRouter>
  );
  const box = await screen.findByRole("checkbox", { name: /甲/ });
  fireEvent.click(box);
  fireEvent.click(screen.getByRole("button", { name: /星标这 1 个人/ }));
  expect(bulk).toHaveBeenCalledWith([1], true);
});

test("disables save when nothing selected", async () => {
  vi.spyOn(api, "getContacts").mockResolvedValue({
    items: [{ id: 1, primary_name: "甲", aliases: [], tags: [], follow_cycle_days: null }],
    total: 1,
  });
  render(
    <MemoryRouter>
      <PickPage />
    </MemoryRouter>
  );
  const button = await screen.findByRole("button", { name: /星标这 0 个人/ });
  expect(button.hasAttribute("disabled")).toBe(true);
});

test("bulk sets relation for selected contacts", async () => {
  vi.spyOn(api, "getContacts").mockResolvedValue({
    items: [{ id: 1, primary_name: "甲", aliases: [], tags: [], follow_cycle_days: null }],
    total: 1,
  });
  const relationBulk = vi
    .spyOn(api, "setRelationBulk")
    .mockResolvedValue({ ok: true, count: 1 });
  render(
    <MemoryRouter>
      <PickPage />
    </MemoryRouter>
  );
  fireEvent.click(await screen.findByRole("checkbox", { name: /甲/ }));
  fireEvent.change(screen.getByLabelText("批量关系"), { target: { value: "family" } });
  fireEvent.click(screen.getByRole("button", { name: "应用到已选" }));
  expect(relationBulk).toHaveBeenCalledWith([1], "family");
});
