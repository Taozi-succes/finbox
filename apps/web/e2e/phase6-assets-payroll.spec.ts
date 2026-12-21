import { expect, test } from "@playwright/test";

test("Phase 6: 固定资产自动折旧与源单穿透、薪酬累计预扣个税与扣缴端 Excel 导出", async ({ page }) => {
  const unique = `${Date.now().toString().slice(-6)}${Math.floor(Math.random() * 100)}`;
  const email = `e2e_p6_${unique}@finbox-test.cn`;
  const companyName = `星辰资产薪酬测试${unique}有限公司`;
  const creditCode = `91310115MB${unique.slice(-6)}66`;

  // 1. 注册并创建账套（2026-12）
  await page.goto("/login");
  await page.getByRole("button", { name: "注册企业工作区" }).click();
  await page.getByPlaceholder("例如：星辰财税咨询有限公司").fill(`P6测试集团-${unique.slice(-4)}`);
  await page.getByPlaceholder("张三").fill("P6测试主管");
  await page.getByPlaceholder("name@company.com").fill(email);
  await page.getByPlaceholder("至少 8 位密码").fill("StrongPassword123!");
  await page.getByRole("button", { name: "创建工作区并开始建账" }).click();
  await page.waitForURL("**/setup");

  await page.getByPlaceholder("例如：上海星辰信息技术有限公司").fill(companyName);
  await page.getByPlaceholder("91310000MA1K88888X").fill(creditCode);
  await page.getByPlaceholder("2026-01").fill("2026-12");
  await page.getByRole("button", { name: "下一步：选择准则与税种" }).click();
  await page.getByRole("button", { name: "一键创建账套" }).click();
  await expect(page.getByText("初始化完成").first()).toBeVisible();
  await page.getByRole("link", { name: "立即录入期初余额" }).click();
  await page.waitForURL("**/opening-balances");

  const row1002 = page.locator("tr", { hasText: "银行存款" }).first();
  await row1002.locator("input").nth(0).fill("200000.00");
  const row3001 = page.locator("tr", { hasText: "实收资本" }).first();
  await row3001.locator("input").nth(1).fill("200000.00");
  await page.getByRole("button", { name: /保存期初余额/ }).click();
  await expect(page.getByText("期初余额已保存，借贷与会计恒等式校验平衡！")).toBeVisible();

  // 2. 固定资产卡片与月度折旧生凭证穿透
  await page.goto("/assets");
  await expect(page.getByRole("heading", { name: "固定资产与自动折旧" })).toBeVisible();
  await page.getByRole("button", { name: "新增资产卡片" }).click();
  await page.getByPlaceholder("例如：MacBook Pro 研发电脑").fill("研发服务器");
  await page.getByPlaceholder("例如 18000.00").fill("18000.00");
  await page.getByLabel("开始折旧期间").fill("2026-12");
  await page.getByRole("button", { name: "确认登记" }).click();
  await expect(page.getByText(/固定资产卡片 FA-0001 已创建/)).toBeVisible();

  await page.getByRole("button", { name: "月度折旧计提" }).click();
  await expect(page.getByText("待计提 1 项")).toBeVisible();
  await page.getByLabel("自动过账").check();
  await page.getByRole("button", { name: "一键计提折旧并生凭证" }).click();
  await expect(page.getByText(/折旧计提完成：1 项/)).toBeVisible();

  await page.getByRole("button", { name: "记-0001" }).click();
  await expect(page.getByText("源单追溯：2026-12 固定资产月度折旧计提")).toBeVisible();
  await page.keyboard.press("Escape");

  // 3. 薪酬个税中心：建档、生成工资表、确认生双凭证、穿透与扣缴端导出
  await page.goto("/payroll");
  await expect(page.getByRole("heading", { name: "薪酬社保与个税中心" })).toBeVisible();
  await page.getByRole("button", { name: "新增员工" }).click();
  await page.getByPlaceholder("例如：李明").fill("李明");
  await page.getByPlaceholder("18 位身份证号").fill("310115199001011234");
  await page.getByLabel("基本工资").fill("20000.00");
  await page.getByLabel("子女教育").fill("2000.00");
  await page.getByRole("button", { name: "保存员工" }).click();
  await expect(page.getByText(/员工 EMP-0001 李明 已建档/)).toBeVisible();

  await page.getByRole("button", { name: "生成 / 重算工资表" }).click();
  await expect(page.getByText(/2026-12 工资表已生成（共 1 人）/)).toBeVisible();
  await page.getByRole("button", { name: "确认工资表" }).click();
  await expect(page.getByText("工资表已确认")).toBeVisible();

  await page.getByLabel("自动过账").check();
  await page.getByRole("button", { name: "生成工资凭证" }).click();
  await expect(page.getByText(/薪酬凭证已生成/)).toBeVisible();

  await page.getByRole("button", { name: "记-0002" }).click();
  await expect(page.getByText("源单追溯：2026-12 工资表（1 人）")).toBeVisible();
  await page.keyboard.press("Escape");

  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: "导出扣缴端 Excel" }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toContain(".xlsx");
});
