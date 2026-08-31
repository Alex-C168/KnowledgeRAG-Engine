import { expect, test } from "@playwright/test";

test("renders the workspace and opens document question answering", async ({ page }) => {
  await page.goto("/");

  await expect(page.getByRole("heading", { name: "KnowledgeRAG Engine" })).toBeVisible();
  await page.getByRole("menuitem", { name: "智能问答" }).click();
  await expect(page.getByRole("heading", { name: "智能问答", exact: true })).toBeVisible();
  await page.getByText("文档问答", { exact: true }).click();
  await expect(page.getByText("文档范围", { exact: true })).toBeVisible();
  await expect(page.getByText(/未选择时检索当前知识库全部文档/)).toBeVisible();
  await expect(page.getByRole("button", { name: "运行问答" })).toBeVisible();

  await page.getByRole("menuitem", { name: "知识分析" }).click();
  await expect(page.getByRole("heading", { name: "知识分析", exact: true })).toBeVisible();
  await expect(page.getByText("文档范围", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "开始分析" })).toBeVisible();
});
