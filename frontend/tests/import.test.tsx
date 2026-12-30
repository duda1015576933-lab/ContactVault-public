import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, test, vi } from "vitest";
import * as api from "../src/api";
import ImportPage from "../src/pages/ImportPage";

test("upload then preview shows mapping then commits", async () => {
  vi.spyOn(api, "uploadImport").mockResolvedValue({
    path: "C:/uploads/chat.csv",
    name: "chat.csv",
    stem: "张三",
    size: 64,
  });
  vi.spyOn(api, "previewImport").mockResolvedValue({
    kind: "csv",
    total_rows: 2,
    sample: [],
    warnings: [],
    mapping: { ts: "时间", sender: "发送人", text: "内容" },
    contact_guess: "张三",
    columns: ["时间", "发送人", "内容"],
  });
  vi.spyOn(api, "lookupContact").mockResolvedValue({ exists: false, contact_id: null });
  vi.spyOn(api, "commitImport").mockResolvedValue({
    source_id: 1,
    contact_id: 1,
    created_contact: true,
    ambiguous_existing: false,
    inserted: 2,
    skipped: 0,
  });
  render(
    <MemoryRouter>
      <ImportPage />
    </MemoryRouter>
  );
  const input = document.querySelector('input[type="file"]') as HTMLInputElement;
  fireEvent.change(input, {
    target: { files: [new File(["时间,发送人,内容\n"], "chat.csv", { type: "text/csv" })] },
  });
  await screen.findByText(/已选择：chat\.csv/);
  fireEvent.click(screen.getByText("预览"));
  expect(await screen.findByText("共 2 条")).toBeInTheDocument();
  fireEvent.click(screen.getByText("确认导入"));
  expect(await screen.findByText("已导入 2 条，新建联系人 1 个")).toBeInTheDocument();
});