import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, test, vi } from "vitest";
import * as api from "../src/api";
import ContactsPage from "../src/pages/ContactsPage";

test("renders contacts from api", async () => {
  vi.spyOn(api, "getContacts").mockResolvedValue({
    items: [
      {
        id: 1,
        primary_name: "张三",
        aliases: [],
        tags: [],
        follow_cycle_days: 30,
        last_contact_at: null,
      },
    ],
    total: 1,
  });
  render(
    <MemoryRouter>
      <ContactsPage />
    </MemoryRouter>
  );
  expect(await screen.findByText("张三")).toBeInTheDocument();
});

test("shows empty hint when list is empty", async () => {
  vi.spyOn(api, "getContacts").mockResolvedValue({ items: [], total: 0 });
  render(
    <MemoryRouter>
      <ContactsPage />
    </MemoryRouter>
  );
  expect(await screen.findByText("还没有联系人，去导入聊天记录吧")).toBeInTheDocument();
});
