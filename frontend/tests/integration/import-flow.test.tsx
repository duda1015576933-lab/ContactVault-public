/**
 * 前端集成（链路 6-1）：导入页真实流程。
 *
 * 组件 → api.ts → fetch（假服务端）→ 状态回写，覆盖上传、预览、字段映射、
 * 同名检测、提交入库与跳转「挑人」页；错误用例覆盖上传被拒、预览 400、提交 500。
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test } from "vitest";

import App from "../../src/App";
import { createFakeServer, shellRoutes, type Route, type ServerReply } from "./fakeServer";

const PREVIEW_PATH = "C:\\fake\\uploads\\20260101-120000-abcd.csv";

const PREVIEW = {
  kind: "csv",
  total_rows: 2,
  sample: [
    { ts: "2026-01-05T09:00:00", sender: "我", text: "最近怎么样" },
    { ts: "2026-01-05T09:01:00", sender: "对方", text: "最近在准备科目三" },
  ],
  mapping: { ts: "时间", sender: "发送人", text: "内容" },
  contact_guess: "chat",
  warnings: [] as string[],
  columns: ["时间", "发送人", "内容"],
};

function importRoutes(): Route[] {
  return [
    ...shellRoutes(),
    {
      method: "POST",
      path: /^\/api\/import\/upload$/,
      handle: (req, state): ServerReply => {
        if (state.rejectUpload) {
          return { status: 400, body: { detail: "只支持 csv / txt 文件" } };
        }
        const file = req.body as File;
        state.uploadedName = file?.name;
        state.uploadedSize = file?.size;
        return {
          body: {
            path: PREVIEW_PATH,
            name: file?.name ?? "chat.csv",
            stem: "chat",
            size: file?.size ?? 0,
          },
        };
      },
    },
    {
      method: "POST",
      path: /^\/api\/import\/preview$/,
      handle: (req, state): ServerReply => {
        state.previewPath = req.body?.path;
        if (state.rejectPreview) {
          return { status: 400, body: { detail: "找不到文件：C:\\missing.csv" } };
        }
        return { body: PREVIEW };
      },
    },
    {
      method: "GET",
      path: /^\/api\/contacts\/lookup$/,
      handle: (req, state) => {
        state.lookupName = req.query.get("name");
        return {
          body: {
            exists: Boolean(state.existingContactId),
            contact_id: state.existingContactId ?? null,
          },
        };
      },
    },
    {
      method: "POST",
      path: /^\/api\/import\/commit$/,
      handle: (req, state): ServerReply => {
        state.commitBody = req.body;
        if (state.rejectCommit) return { status: 500, body: "Internal Server Error" };
        return {
          body: {
            source_id: 3,
            contact_id: state.existingContactId ?? 9,
            created_contact: !state.existingContactId,
            ambiguous_existing: Boolean(state.existingContactId),
            inserted: 2,
            skipped: 0,
          },
        };
      },
    },
    { method: "GET", path: /^\/api\/contacts$/, handle: () => ({ body: { items: [], total: 0 } }) },
  ];
}

let server: ReturnType<typeof createFakeServer>;

beforeEach(() => {
  window.location.hash = "#/import";
});

afterEach(() => {
  server?.restore();
});

describe("导入页集成", () => {
  test("上传 → 预览 → 同名检测 → 提交 → 跳转挑人页", async () => {
    server = createFakeServer(importRoutes());
    render(<App />);

    expect(await screen.findByText("从文件导入")).toBeInTheDocument();

    // 选文件：api.uploadImport 走真实 fetch（octet-stream + name 查询参数）
    const fileInput = document.querySelector('input[type="file"]') as HTMLInputElement;
    const file = new File(["时间,发送人,内容\n"], "chat.csv", { type: "text/csv" });
    fireEvent.change(fileInput, { target: { files: [file] } });

    expect(await screen.findByText(/已选择：chat\.csv/)).toBeInTheDocument();
    const uploads = server.callsTo("POST", "/api/import/upload");
    expect(uploads).toHaveLength(1);
    expect(uploads[0].query.get("name")).toBe("chat.csv");
    expect((uploads[0].body as File).name).toBe("chat.csv");
    // 上传返回的 stem 被用作默认联系人名
    expect((screen.getByLabelText("联系人") as HTMLInputElement).value).toBe("chat");

    // 预览
    fireEvent.click(screen.getByRole("button", { name: "预览" }));
    expect(await screen.findByText("共 2 条")).toBeInTheDocument();
    expect(server.state.previewPath).toBe(PREVIEW_PATH);
    expect(
      (screen.getByLabelText("时间戳对应的列") as HTMLSelectElement).value
    ).toBe("时间");
    expect(
      (screen.getByLabelText("正文对应的列") as HTMLSelectElement).value
    ).toBe("内容");
    expect(screen.getByText("最近在准备科目三")).toBeInTheDocument();

    // 提交：先 lookup（不存在）→ 自动 commit(new_contact=false)
    fireEvent.click(screen.getByRole("button", { name: "确认导入" }));
    await waitFor(() => expect(server.state.commitBody).toBeTruthy());

    expect(server.state.lookupName).toBe("chat");
    expect(server.state.commitBody).toEqual({
      path: PREVIEW_PATH,
      mapping: { ts: "时间", sender: "发送人", text: "内容" },
      contact_id: null,
      contact_name: "chat",
      new_contact: false,
    });
    expect(await screen.findByText("已导入 2 条，新建联系人 1 个")).toBeInTheDocument();

    // 跳转：路由真的切换到了挑人页
    fireEvent.click(screen.getByRole("link", { name: /挑出要维护的人/ }));
    expect(
      await screen.findByRole("heading", { name: "挑出要维护的人" })
    ).toBeInTheDocument();
    expect(window.location.hash).toBe("#/contacts/pick");
    expect(server.unmatched).toEqual([]);
  });

  test("同名联系人：先提示选择归并还是新建，选归并后带 contact_id 提交", async () => {
    server = createFakeServer(importRoutes(), { existingContactId: 42 });
    render(<App />);

    await screen.findByText("从文件导入");
    fireEvent.change(document.querySelector('input[type="file"]') as HTMLInputElement, {
      target: { files: [new File(["x"], "chat.csv", { type: "text/csv" })] },
    });
    await screen.findByText(/已选择：chat\.csv/);
    fireEvent.click(screen.getByRole("button", { name: "预览" }));
    await screen.findByText("共 2 条");

    fireEvent.click(screen.getByRole("button", { name: "确认导入" }));
    expect(await screen.findByText(/已存在同名联系人「chat」/)).toBeInTheDocument();
    expect(server.state.commitBody).toBeUndefined();

    fireEvent.click(screen.getByRole("button", { name: "归入现有联系人" }));
    await waitFor(() => expect(server.state.commitBody).toBeTruthy());
    expect(server.state.commitBody.contact_id).toBe(42);
    expect(server.state.commitBody.new_contact).toBe(false);
    expect(await screen.findByText("已导入 2 条，新建联系人 0 个")).toBeInTheDocument();
  });

  test("错误态：上传被拒 / 预览 400 / 提交 500 都有可读提示", async () => {
    server = createFakeServer(importRoutes(), { rejectUpload: true });
    render(<App />);

    await screen.findByText("从文件导入");
    fireEvent.change(document.querySelector('input[type="file"]') as HTMLInputElement, {
      target: { files: [new File(["x"], "chat.txt", { type: "text/plain" })] },
    });
    // 上传失败：服务端 detail 原样展示，且不残留「已选择」
    expect(await screen.findByRole("alert")).toHaveTextContent("只支持 csv / txt 文件");
    expect(screen.queryByText(/已选择：chat\.txt/)).not.toBeInTheDocument();

    // 预览 400（上传后服务端文件缺失）
    server.state.rejectUpload = false;
    server.state.rejectPreview = true;
    fireEvent.change(document.querySelector('input[type="file"]') as HTMLInputElement, {
      target: { files: [new File(["x"], "missing.csv", { type: "text/csv" })] },
    });
    await screen.findByText(/已选择：missing\.csv/);
    fireEvent.click(screen.getByRole("button", { name: "预览" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("找不到文件：C:\\missing.csv");
    expect(screen.queryByText("共 2 条")).not.toBeInTheDocument();

    // 提交 500：api.ts 把纯文本 500 翻译成人类可读提示
    server.state.rejectPreview = false;
    server.state.rejectCommit = true;
    fireEvent.click(screen.getByRole("button", { name: "预览" }));
    await screen.findByText("共 2 条");
    fireEvent.click(screen.getByRole("button", { name: "确认导入" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "服务暂时出了点问题，请稍后重试"
    );
    expect(screen.queryByText(/已导入/)).not.toBeInTheDocument();
    expect(server.unmatched).toEqual([]);
  });
});