import { expect, test } from "@playwright/test";

test("Phase 9: 商业化 UI 壳层/驾驶舱升级、账套编辑归档删除与个人账号安全注销", async ({ page }) => {
  const unique = `${Date.now().toString().slice(-6)}${Math.floor(Math.random() * 100)}`;
  const email = `e2e_p9_${unique}@finbox-test.cn`;
  const book1Name = `星辰主账套${unique}`;
  const book1Renamed = `星辰改名账套${unique}`;
  const book2Name = `待删测试账套${unique}`;
  const creditCode1 = `91310115ME${unique.slice(-6)}11`;
  const creditCode2 = `91310115ME${unique.slice(-6)}22`;

  // 1. 注册并建立第一套账
  await page.goto("/login");
  await page.getByRole("button", { name: "注册企业工作区" }).click();
  await page.getByPlaceholder("例如：星辰财税咨询有限公司").fill(`P9测试工作区-${unique.slice(-4)}`);
  await page.getByPlaceholder("张三").fill("P9测试老板");
  await page.getByPlaceholder("name@company.com").fill(email);
  await page.getByPlaceholder("至少 8 位密码").fill("StrongPassword123!");
  await page.getByRole("button", { name: "创建工作区并开始建账" }).click();
  await page.waitForURL("**/setup");

  await page.getByPlaceholder("例如：上海星辰信息技术有限公司").fill(book1Name);
  await page.getByPlaceholder("91310000MA1K88888X").fill(creditCode1);
  await page.getByPlaceholder("2026-01").fill("2026-12");
  await page.getByRole("button", { name: "下一步：选择准则与税种" }).click();
  await page.getByRole("button", { name: "一键创建账套" }).click();
  await expect(page.getByRole("link", { name: "立即录入期初余额" })).toBeVisible();

  // 2. 校验升级后的驾驶舱：做账流程指引、交互趋势图、首页无工程探针面板
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "经营总览" })).toBeVisible();
  await expect(page.getByText("做账报税流程指引")).toBeVisible();
  await expect(page.getByRole("img", { name: "收支与净利润趋势图" })).toBeVisible();
  await expect(page.getByText("基础设施探针与 8 阶段交付状态")).toHaveCount(0);

  // 3. 系统状态已迁移至设置页「系统状态」
  await page.goto("/settings?tab=system");
  await expect(page.getByText("FastAPI 后端")).toBeVisible();
  await expect(page.getByText("PostgreSQL 17")).toBeVisible();

  // 4. 创建第二套测试账套
  await page.goto("/setup");
  await page.getByPlaceholder("例如：上海星辰信息技术有限公司").fill(book2Name);
  await page.getByPlaceholder("91310000MA1K88888X").fill(creditCode2);
  await page.getByPlaceholder("2026-01").fill("2026-12");
  await page.getByRole("button", { name: "下一步：选择准则与税种" }).click();
  await page.getByRole("button", { name: "一键创建账套" }).click();
  await expect(page.getByRole("link", { name: "立即录入期初余额" })).toBeVisible();

  // 5. 设置页：编辑账套 1、归档/恢复账套 1、彻底删除账套 2
  await page.goto("/settings?tab=books");
  const row1 = page.locator("tr", { hasText: book1Name });
  await row1.getByRole("button", { name: "编辑" }).click();
  await page.getByRole("dialog").locator("input").first().fill(book1Renamed);
  await page.getByRole("button", { name: "保存修改" }).click();
  await expect(page.getByText(book1Renamed).first()).toBeVisible();

  const row1Renamed = page.locator("tr", { hasText: book1Renamed });
  await row1Renamed.getByRole("button", { name: "归档" }).click();
  await expect(row1Renamed.getByText("已归档")).toBeVisible();
  await row1Renamed.getByRole("button", { name: "恢复" }).click();
  await expect(row1Renamed.getByText("活跃")).toBeVisible();

  const row2 = page.locator("tr", { hasText: book2Name });
  await row2.getByRole("button", { name: "删除" }).click();
  const delBookDlg = page.getByRole("dialog");
  await delBookDlg.getByPlaceholder("请输入完整企业名称").fill(book2Name);
  await delBookDlg.getByPlaceholder("请输入登录密码").fill("StrongPassword123!");
  await delBookDlg.getByRole("button", { name: "确认永久删除账套" }).click();
  await expect(page.getByText(/及其全部账务数据已彻底删除/)).toBeVisible();
  await expect(page.locator("tr", { hasText: book2Name })).toHaveCount(0);

  // 6. 个人账号与安全：改名、改密、安全注销并验证无法再登录
  await page.getByRole("button", { name: "账号与安全" }).click();
  await page.locator('label:has-text("显示姓名") + input').fill("P9已改名老板");
  await page.getByRole("button", { name: "保存资料" }).click();
  await expect(page.getByText("个人资料已更新").first()).toBeVisible();

  await page.locator('label:has-text("当前密码") + input').fill("StrongPassword123!");
  await page.locator('label:has-text("新密码（至少 8 位）") + input').fill("NewStrongPass456!");
  await page.locator('label:has-text("确认新密码") + input').fill("NewStrongPass456!");
  await page.getByRole("button", { name: "更新密码" }).click();
  await expect(page.getByText("登录密码已修改").first()).toBeVisible();

  await page.getByRole("button", { name: "注销我的账号" }).click();
  const delAcctDlg = page.getByRole("dialog");
  await delAcctDlg.getByPlaceholder("请输入您的登录邮箱").fill(email);
  await delAcctDlg.getByPlaceholder("请输入登录密码").fill("NewStrongPass456!");
  await delAcctDlg.getByRole("button", { name: "永久注销账号" }).click();
  await page.waitForURL("**/login");

  await page.getByPlaceholder("name@company.com").fill(email);
  await page.getByPlaceholder("请输入密码").fill("NewStrongPass456!");
  await page.getByRole("button", { name: "立即登录" }).click();
  await expect(page.getByText("邮箱或密码错误")).toBeVisible();
});
