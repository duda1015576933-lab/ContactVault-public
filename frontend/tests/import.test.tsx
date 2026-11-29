import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, test, vi } from "vitest";
import * as api from "../src/api";
import ImportPage from "../src/pages/ImportPage";

test("preview shows mapping then commits", async () => {
  vi.spyOn(api, "previewImport").mockResolvedValue({
    kind: "csv",
    total_rows: 2,
    sample: [],
    warnings: [],
    mapping: { ts: "时间", sender: "发送人", text: "内容" },
    contact_guess: "张三",
  });
  vi.spyOn(api, "commitImport").mockResolvedValue({
    source_id: 1,
    contact_id: 1,
    created_contact: true,
    inserted: 2,
    skipped: 0,
  });
  render(
    <MemoryRouter>
      <ImportPage />
    </MemoryRouter>
  );
  fireEvent.change(screen.getByLabelText("文件路径"), { target: { value: "C:/chat.csv" } });
  fireEvent.click(screen.getByText("预览"));
  expect(await screen.findByText("共 2 条")).toBeInTheDocument();
  fireEvent.click(screen.getByText("确认导入"));
  expect(await screen.findByText("已导入 2 条，新建联系人 1 个")).toBeInTheDocument();
});