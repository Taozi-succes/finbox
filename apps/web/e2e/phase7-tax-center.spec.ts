import { expect, test } from "@playwright/test";

test("Phase 7: 全税种核算、企税调账与小微测算、印花税生凭证、电子税局导出与风控门控", async ({
  page,
}) => {
  const unique = `${Date.now().toString().slice(-6)}${Math.floor(Math.random() * 100)}`;
  const email = `e2e_p7_${unique}@finbox-test.cn`;
  const companyName = `星辰税务测试${unique}有限公司`;
  const creditCode = `91310115MC${unique.slice(-6)}77`;

  // 1. 注册并创建账套（2026-12 小规模纳税人）
  await page.goto("/login");
  await page.getByRole("button", { name: "注册企业工作区" }).click();
  await page.getByPlaceholder("例如：星辰财税咨询有限公司").fill(`P7测试集团-${unique.slice(-4)}`);
  await page.getByPlaceholder("张三").fill("P7测试主管");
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

  // 2. 增值税及附加：测算 -> 确认 -> 生成计提凭证(自动过账) -> 源单穿透 -> 下载 Excel
  await page.goto("/tax");
  await expect(page.getByRole("heading", { name: "全税种核算与申报中心" })).toBeVisible();
  await page.getByLabel("普票不含税销售额（可选覆盖）").fill("350000.00");
  await page.getByRole("button", { name: "计算增值税及附加" }).click();
  await expect(page.getByText(/2026-Q4 增值税及附加底稿测算完成/)).toBeVisible();
  await expect(page.getByText("¥3,710.00").first()).toBeVisible();

  await page.getByRole("button", { name: "确认底稿" }).click();
  await expect(page.getByText("2026-Q4 申报底稿已确认")).toBeVisible();
  await page.getByLabel("自动过账").check();
  await page.getByRole("button", { name: "生成税务凭证" }).click();
  await expect(page.getByText(/2026-Q4 税务凭证已生成/)).toBeVisible();

  await page.getByRole("button", { name: "记-0001" }).click();
  await expect(page.getByText("源单追溯：2026-Q4 增值税及附加税费申报底稿")).toBeVisible();
  await page.keyboard.press("Escape");

  const vatDl = page.waitForEvent("download");
  await page.getByRole("button", { name: "导出申报包 Excel" }).click();
  expect((await vatDl).suggestedFilename()).toContain(".xlsx");

  // 3. 企业所得税预缴与调账
  await page.getByRole("button", { name: "企业所得税预缴与调账" }).click();
  await page.getByRole("button", { name: "新增纳税调整" }).click();
  await page.getByLabel("账面金额").fill("50000.00");
  await page.getByLabel("税法允许额").fill("30000.00");
  await page.getByRole("button", { name: "保存调整" }).click();
  await expect(page.getByText("纳税调整记录已新增")).toBeVisible();

  await page.getByLabel("账面利润总额（覆盖）").fill("180000.00");
  await page.getByRole("button", { name: "计算企税预缴" }).click();
  await expect(page.getByText("符合（实际税率 5%）")).toBeVisible();
  await page.getByRole("button", { name: "确认底稿" }).click();
  await expect(page.getByText("2026-Q4 申报底稿已确认")).toBeVisible();
  await page.getByRole("button", { name: "生成税务凭证" }).click();
  await expect(page.getByText(/2026-Q4 税务凭证已生成/)).toBeVisible();

  // 4. 印花税登记与汇总生凭证
  await page.getByRole("button", { name: "印花税与财产行为税" }).click();
  await page.getByRole("button", { name: "登记合同/税源" }).click();
  await page.getByPlaceholder("例如 500000.00").fill("500000.00");
  await page.getByRole("button", { name: "确认登记" }).click();
  await expect(page.getByText("税源明细已登记并自动测算六税两费减免")).toBeVisible();
  await expect(page.getByText("¥75.00").first()).toBeVisible();
  await page.locator("tbody input[type='checkbox']").first().check();
  await page.getByRole("button", { name: /汇总生成计提凭证/ }).click();
  await expect(page.getByText("印花税及财产行为税计提凭证已生成")).toBeVisible();

  // 5. 征期日历与税规配置
  await page.getByRole("button", { name: "征期日历与税规配置" }).click();
  await expect(page.getByText(/2026 年度征期日历/)).toBeVisible();
  await page.getByRole("button", { name: "保存税务档案" }).click();
  await expect(page.getByText("账套税务档案与风控阈值已保存")).toBeVisible();

  // 6. 税务风控体检（STARTER 套餐展示 PRO 升级提示，零报错）
  await page.getByRole("button", { name: "税务风控体检" }).click();
  await expect(page.getByText("税务风控体检为 PRO 及以上套餐专属功能")).toBeVisible();
});
