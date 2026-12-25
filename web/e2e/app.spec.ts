import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

function collectConsoleErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });
  page.on("pageerror", (error) => errors.push(error.message));
  return errors;
}

test.describe("portal", () => {
  test("asks a question and renders streamed answer with citations", async ({ page }) => {
    const errors = collectConsoleErrors(page);
    await page.goto("/portal");
    await expect(page.getByRole("heading", { name: "知识问答" })).toBeVisible();

    await page.getByLabel("输入问题，例如：报销时限是多久？").fill("报销时限是多久？");
    await page.getByRole("button", { name: /发送/ }).click();

    const article = page.locator("article").first();
    await expect(article).toContainText("住宿标准", { timeout: 15_000 });
    await expect(article).toContainText("报销制度");
    await expect(article.getByRole("button", { name: "有帮助" })).toBeVisible();
    expect(errors).toEqual([]);
  });

  test("shows unauthorized state when identity headers are missing", async ({ browser }) => {
    const context = await browser.newContext({
      baseURL: process.env.KB_WEB_URL ?? "http://127.0.0.1:18090",
      extraHTTPHeaders: {
        "x-principal-id": "",
        "x-roles": "",
        "x-tenant-id": "",
      },
    });
    const page = await context.newPage();
    await page.goto("/portal");
    await expect(page.getByText(/未登录或身份缺失|未获取到身份信息/)).toBeVisible();
    await context.close();
  });

  test("is usable on a mobile viewport without horizontal overflow", async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await page.goto("/portal");
    await expect(page.getByRole("heading", { name: "知识问答" })).toBeVisible();
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(overflow).toBeLessThanOrEqual(1);
  });

  test("has no serious accessibility violations", async ({ page }) => {
    await page.goto("/portal");
    await expect(page.getByRole("heading", { name: "知识问答" })).toBeVisible();
    const results = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa"])
      .analyze();
    const serious = results.violations.filter((item) =>
      ["serious", "critical"].includes(item.impact ?? ""),
    );
    expect(serious).toEqual([]);
  });
});

test.describe("console", () => {
  const routes: Array<[string, string]> = [
    ["/console", "运行概览"],
    ["/console/sources", "知识源管理"],
    ["/console/documents", "文档管理"],
    ["/console/feedback", "反馈处理"],
    ["/console/usage", "用量分析"],
    ["/console/monitor", "系统监控"],
  ];

  for (const [path, heading] of routes) {
    test(`renders ${path}`, async ({ page }) => {
      const errors = collectConsoleErrors(page);
      await page.goto(path);
      await expect(page.getByRole("heading", { name: heading })).toBeVisible({
        timeout: 15_000,
      });
      await expect(page.locator("pre")).toHaveCount(0);
      expect(errors).toEqual([]);
    });
  }

  test("sources page shows records from the API", async ({ page }) => {
    await page.goto("/console/sources");
    await expect(page.getByText("演示源", { exact: false }).first()).toBeVisible({
      timeout: 15_000,
    });
  });

  test("documents page uploads a markdown file to a source", async ({ page }) => {
    await page.goto("/console/documents");
    await expect(page.getByRole("heading", { name: "文档管理" })).toBeVisible({
      timeout: 15_000,
    });
    await page.getByRole("button", { name: "上传文档" }).click();
    await page.getByLabel(/归属知识源/).selectOption("src_demo");
    await page.locator("#upload-files").setInputFiles({
      name: "上传测试.md",
      mimeType: "text/markdown",
      buffer: Buffer.from("# 上传测试\n\n上传文档内容。\n"),
    });
    await page.getByRole("button", { name: "开始上传" }).click();
    await expect(page.getByText("上传测试.md").first()).toBeVisible({
      timeout: 15_000,
    });
  });

  test("console is usable on a mobile viewport without horizontal overflow", async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await page.goto("/console");
    await expect(page.getByRole("heading", { name: "运行概览" })).toBeVisible({
      timeout: 15_000,
    });
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(overflow).toBeLessThanOrEqual(1);
  });
});

test.describe("embed sidebar", () => {
  test("asks a question and renders an answer", async ({ page }) => {
    const errors = collectConsoleErrors(page);
    await page.goto("/embed/sidebar");
    await expect(page.getByText("知识助手").first()).toBeVisible();
    await page.getByLabel("输入客户问题…").fill("报销时限是多久？");
    await page.getByRole("button", { name: /查询/ }).click();
    await expect(page.locator(".answer-text").first()).toContainText("住宿标准", {
      timeout: 15_000,
    });
    expect(errors).toEqual([]);
  });
});
