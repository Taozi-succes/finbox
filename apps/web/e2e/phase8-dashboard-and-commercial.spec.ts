import { expect, test } from "@playwright/test";

test("Phase 8: 老板经营驾驶舱 KPI/趋势/账龄/待办与订阅升级解锁风控体检", async ({ page }) => {
  const unique = `${Date.now().toString().slice(-6)}${Math.floor(Math.random() * 100)}`;
  const email = `e2e_p8_${unique}@finbox-test.cn`;
  const companyName = `星辰驾驶舱测试${unique}有限公司`;
  const creditCode = `91310115MD${unique.slice(-6)}99`;

  // 1. 注册并创建账套（2026-12）
  await page.goto("/login");
  await page.getByRole("button", { name: "注册企业工作区" }).click();
  await page.getByPlaceholder("例如：星辰财税咨询有限公司").fill(`P8测试集团-${unique.slice(-4)}`);
  await page.getByPlaceholder("张三").fill("P8测试老板");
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
  await row1002.locator("input").nth(0).fill("150000.00");
  const row3001 = page.locator("tr", { hasText: "实收资本" }).first();
  await row3001.locator("input").nth(1).fill("150000.00");
  await page.getByRole("button", { name: /保存期初余额/ }).click();
  await expect(page.getByText("期初余额已保存，借贷与会计恒等式校验平衡！")).toBeVisible();

  // 2. 新增客户并录入一笔赊销收入凭证，审核并过账
  await page.goto("/aux-items?type=CUSTOMER");
  await page.getByRole("button", { name: "新增客户" }).click();
  await page.getByPlaceholder("例如：C001").fill("C01");
  await page.getByPlaceholder("输入客户名称").fill("银河大客户");
  await page.getByRole("button", { name: "确认保存" }).click();
  await expect(page.getByText("银河大客户")).toBeVisible();

  await page.goto("/vouchers/new");
  await page.getByTestId("voucher-line-0-summary").fill("确认赊销收入");
  await page.getByTestId("voucher-line-0-account").fill("1122");
  await page.getByTestId("account-option-1122").dispatchEvent("mousedown");
  await page.getByTestId("voucher-line-0-aux-CUSTOMER").selectOption({ label: "C01 银河大客户" });
  await page.getByTestId("voucher-line-0-debit").fill("50000.00");

  await page.getByTestId("voucher-line-1-summary").fill("确认赊销收入");
  await page.getByTestId("voucher-line-1-account").fill("5001");
  await page.getByTestId("account-option-5001").dispatchEvent("mousedown");
  await page.getByTestId("voucher-line-1-aux-CUSTOMER").selectOption({ label: "C01 银河大客户" });
  await page.getByTestId("voucher-line-1-credit").focus();
  await page.keyboard.press("=");
  await expect(page.getByTestId("voucher-line-1-credit")).toHaveValue("50000.00");

  await page.getByRole("button", { name: "保存草稿" }).click();
  await page.waitForURL("**/vouchers**");
  await expect(page.getByText("确认赊销收入")).toBeVisible();
  await page.getByLabel("全选凭证").check();
  await page.getByRole("button", { name: "批量审核" }).click();
  await expect(page.getByText(/批量审核完成/)).toBeVisible();
  await page.getByLabel("全选凭证").check();
  await page.getByRole("button", { name: "批量过账" }).click();
  await expect(page.getByText(/批量过账完成/)).toBeVisible();

  // 3. 打开首页老板经营驾驶舱并校验 KPI、趋势图与应收账龄
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "老板经营驾驶舱" })).toBeVisible();
  await expect(page.getByTestId("kpi-cash-balance")).toContainText("150,000.00");
  await expect(page.getByTestId("kpi-month-revenue")).toContainText("50,000.00");
  await expect(page.getByTestId("kpi-ar-total")).toContainText("50,000.00");
  await expect(page.getByRole("img", { name: "收支与净利润趋势图" })).toBeVisible();
  await expect(page.getByRole("img", { name: "现金流入流出与期末余额趋势图" })).toBeVisible();
  await expect(page.getByText("银河大客户")).toBeVisible();

  // 4. 设置页查看存储配额与私有化 License 面板，一键升级 PRO 套餐
  await page.goto("/settings");
  await page.getByRole("button", { name: "套餐配额与功能开关" }).click();
  await expect(page.getByTestId("storage-quota-usage")).toBeVisible();
  await expect(page.getByText("私有化离线签名 License（Ed25519）")).toBeVisible();
  await page.getByRole("button", { name: "切换至 PRO" }).click();
  await expect(page.getByText(/已更新为 PRO 套餐/)).toBeVisible();

  // 5. 返回税务中心验证 PRO 专属「税务风控体检」已解锁并可执行扫描
  await page.goto("/tax");
  await page.getByRole("button", { name: "税务风控体检" }).click();
  await page.getByRole("button", { name: "执行 8 项风险扫描" }).click();
  await expect(page.getByText(/税务风控体检完成/)).toBeVisible();
});
