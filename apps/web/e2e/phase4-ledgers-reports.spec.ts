import { expect, test } from "@playwright/test";

test("Phase 4 六大账簿与三大财务报表穿透闭环：建账 -> 记账过账 -> 结转 -> 三表勾稽 0.00 -> 四级穿透 -> 六大账簿切换", async ({
  page,
}) => {
  const unique = `${Date.now()}${Math.floor(Math.random() * 1000)}`;
  const email = `p4-${unique}@finbox-test.cn`;
  const creditCode = `91310000P4T${unique.slice(-7)}`;

  // 1. 注册并创建 2026-01 账套
  await page.goto("/login");
  await page.getByRole("button", { name: "注册企业工作区" }).click();
  await page.getByPlaceholder("例如：星辰财税咨询有限公司").fill(`P4测试集团-${unique.slice(-4)}`);
  await page.getByPlaceholder("张三").fill("P4总账主管");
  await page.getByPlaceholder("name@company.com").fill(email);
  await page.getByPlaceholder("至少 8 位密码").fill("StrongPassword123!");
  await page.getByRole("button", { name: "创建工作区并开始建账" }).click();
  await page.waitForURL("**/setup");

  await page.getByPlaceholder("例如：上海星辰信息技术有限公司").fill("P4财务报表测试主体");
  await page.getByPlaceholder("91310000MA1K88888X").fill(creditCode);
  await page.getByPlaceholder("2026-01").fill("2026-01");
  await page.getByRole("button", { name: "下一步：选择准则与税种" }).click();
  await page.getByRole("button", { name: "一键创建账套" }).click();
  await expect(page.getByText("初始化完成").first()).toBeVisible();
  await page.getByRole("link", { name: "立即录入期初余额" }).click();
  await page.waitForURL("**/opening-balances");

  // 2. 新增辅助核算档案
  await page.goto("/aux-items?type=CUSTOMER");
  await page.getByRole("button", { name: /新增\s*客户/ }).click();
  await page.getByPlaceholder("例如：C001").fill("C001");
  await page.getByPlaceholder("输入客户名称").fill("P4重点客户");
  await page.getByRole("button", { name: "确认保存" }).click();
  await expect(page.getByText("P4重点客户")).toBeVisible();

  await page.getByRole("button", { name: "部门" }).click();
  await page.getByRole("button", { name: /新增\s*部门/ }).click();
  await page.getByPlaceholder("例如：C001").fill("D001");
  await page.getByPlaceholder("输入部门名称").fill("P4研发部");
  await page.getByRole("button", { name: "确认保存" }).click();
  await expect(page.getByText("P4研发部")).toBeVisible();

  // 3. 期初余额（银行存款 300,000 / 实收资本 300,000）
  await page.goto("/opening-balances");
  const row1002 = page.locator("tr", { hasText: "银行存款" }).first();
  await row1002.locator("input").nth(0).fill("300000.00");
  const row3001 = page.locator("tr", { hasText: "实收资本" }).first();
  await row3001.locator("input").nth(1).fill("300000.00");
  await page.getByRole("button", { name: /保存期初余额/ }).click();
  await expect(page.getByText("期初余额已保存，借贷与会计恒等式校验平衡！")).toBeVisible();

  // 4. 录入两张凭证并批量审过
  await page.goto("/vouchers/new");
  await page.getByTestId("voucher-line-0-summary").fill("收到P4项目服务款");
  await page.getByTestId("voucher-line-0-account").fill("1002");
  await page.getByTestId("account-option-1002").dispatchEvent("mousedown");
  await page.getByTestId("voucher-line-0-debit").fill("50000.00");
  await page.getByTestId("voucher-line-1-summary").fill("..");
  await page.getByTestId("voucher-line-1-account").fill("zyywsr");
  await page.getByTestId("account-option-5001").dispatchEvent("mousedown");
  await page.getByTestId("voucher-line-1-aux-CUSTOMER").selectOption({ label: "C001 P4重点客户" });
  await page.getByTestId("voucher-line-1-credit").focus();
  await page.keyboard.press("=");
  await page.getByRole("button", { name: "保存草稿" }).click();
  await page.waitForURL("**/vouchers**");

  await page.goto("/vouchers/new");
  await page.getByTestId("voucher-line-0-summary").fill("支付P4办公费用");
  await page.getByTestId("voucher-line-0-account").fill("560202");
  await page.getByTestId("account-option-560202").dispatchEvent("mousedown");
  await page.getByTestId("voucher-line-0-aux-DEPARTMENT").selectOption({ label: "D001 P4研发部" });
  await page.getByTestId("voucher-line-0-debit").fill("10000.00");
  await page.getByTestId("voucher-line-1-summary").fill("//");
  await page.getByTestId("voucher-line-1-account").fill("1002");
  await page.getByTestId("account-option-1002").dispatchEvent("mousedown");
  await page.getByTestId("voucher-line-1-credit").focus();
  await page.keyboard.press(" ");
  await page.getByRole("button", { name: "保存草稿" }).click();
  await page.waitForURL("**/vouchers**");

  await page.getByLabel("全选凭证").check();
  await expect(page.getByRole("button", { name: "批量审核" })).toBeEnabled();
  await page.getByRole("button", { name: "批量审核" }).click();
  await expect(page.getByText("批量审核完成：成功 2 张，失败 0 张")).toBeVisible();

  await page.getByLabel("全选凭证").check();
  await expect(page.getByRole("button", { name: "批量过账" })).toBeEnabled();
  await page.getByRole("button", { name: "批量过账" }).click();
  await expect(page.getByText("批量过账完成：成功 2 张，失败 0 张")).toBeVisible();

  // 5. 执行 2026-01 期末结转
  await page.goto("/closing");
  await expect(page.getByText("可安全结账")).toBeVisible();
  await page.getByRole("button", { name: /执行期末结账/ }).click();
  await expect(page.getByText("期间 2026-01 结账成功")).toBeVisible();

  // 6. 打开三大财务报表：核对 2026-01 四项勾稽全部通过（0.00 误差）
  await page.goto("/reports");
  await page.getByLabel("选择报表期间").selectOption("2026-01");
  await expect(page.getByText("全部通过（0.00 误差）")).toBeVisible();
  await expect(page.getByText("340,000.00").first()).toBeVisible();

  // 切换利润表核对净利润 40,000.00 未被结转清零
  await page.getByRole("button", { name: "利润表" }).click();
  await expect(page.locator("tr", { hasText: "四、净利润" }).getByText("40,000.00").first()).toBeVisible();

  // 切换现金流量表并验证行次穿透到原始凭证抽屉
  await page.getByRole("button", { name: "现金流量表" }).click();
  await expect(page.getByText("340,000.00").first()).toBeVisible();
  await page.getByRole("button", { name: "销售产成品、商品、提供劳务收到的现金" }).click();
  await expect(page.getByRole("dialog").getByText("记-0001")).toBeVisible();
  await page.getByRole("dialog").getByText("记-0001").click();
  await expect(page.getByRole("dialog").getByText("收到P4项目服务款").first()).toBeVisible();
  await page.keyboard.press("Escape");
  await page.keyboard.press("Escape");

  // 7. 资产负债表 -> 货币资金 -> 穿透抽屉 -> 科目余额表 -> 1002 明细账 -> 凭证抽屉
  await page.getByRole("button", { name: "资产负债表" }).click();
  await page.getByRole("button", { name: "货币资金" }).click();
  await expect(page.getByRole("dialog").getByText("在科目余额表中打开")).toBeVisible();
  await page.getByRole("link", { name: "在科目余额表中打开" }).click();
  await page.waitForURL("**/ledgers**");
  await expect(page.getByText("穿透筛选科目：1001,1002,1012")).toBeVisible();
  await expect(page.getByText("返回财务报表")).toBeVisible();

  await page.locator("tr", { hasText: "银行存款" }).first().click();
  await expect(page.getByText("收到P4项目服务款")).toBeVisible();
  await page.getByText("记-0001").first().click();
  await expect(page.getByRole("dialog").getByText("原始凭证：2026-01 记-0001")).toBeVisible();
  await page.keyboard.press("Escape");

  // 8. 依次验证总账、序时账、多栏账、辅助核算四个标签页均正常渲染
  await page.getByRole("button", { name: "总账" }).click();
  await expect(page.getByText("穿透至明细账 →").first()).toBeVisible();

  await page.getByRole("button", { name: "序时账" }).click();
  await expect(page.getByText("支付P4办公费用").first()).toBeVisible();

  await page.getByRole("button", { name: "多栏账" }).click();
  await expect(page.getByText("办公费").first()).toBeVisible();

  await page.getByRole("button", { name: "辅助核算" }).click();
  await expect(page.getByText("P4重点客户")).toBeVisible();
});
