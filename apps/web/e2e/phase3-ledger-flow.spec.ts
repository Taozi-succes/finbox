import { expect, test } from "@playwright/test";

test("Phase 3 完整财务闭环：建账 -> 辅助核算 -> 期初平衡 -> 拼音录凭证/找平 -> 批量审过 -> 年末结转 -> 税期锁账", async ({
  page,
}) => {
  const unique = `${Date.now()}${Math.floor(Math.random() * 1000)}`;
  const email = `e2e-${unique}@finbox-test.cn`;
  const creditCode = `91310000E2E${unique.slice(-7)}`;

  // 1. 注册新租户与拥有者
  await page.goto("/login");
  await page.getByRole("button", { name: "注册企业工作区" }).click();
  await page.getByPlaceholder("例如：星辰财税咨询有限公司").fill(`E2E测试集团-${unique.slice(-4)}`);
  await page.getByPlaceholder("张三").fill("E2E财务负责人");
  await page.getByPlaceholder("name@company.com").fill(email);
  await page.getByPlaceholder("至少 8 位密码").fill("StrongPassword123!");
  await page.getByRole("button", { name: "创建工作区并开始建账" }).click();
  await page.waitForURL("**/setup");

  // 2. 完成 3 步建账向导（2026-12 小企业会计准则）
  await page.getByPlaceholder("例如：上海星辰信息技术有限公司").fill("E2E小企业测试主体");
  await page.getByPlaceholder("91310000MA1K88888X").fill(creditCode);
  await page.getByPlaceholder("2026-01").fill("2026-12");
  await page.getByRole("button", { name: "下一步：选择准则与税种" }).click();
  await page.getByRole("button", { name: "一键创建账套" }).click();
  await expect(page.getByText("初始化完成").first()).toBeVisible();
  await page.getByRole("link", { name: "立即录入期初余额" }).click();
  await page.waitForURL("**/opening-balances");

  // 3. 创建客户 C001 与部门 D001 辅助核算档案
  await page.goto("/aux-items?type=CUSTOMER");
  await page.getByRole("button", { name: "新增客户" }).click();
  await page.getByPlaceholder("例如：C001").fill("C001");
  await page.getByPlaceholder("输入客户名称").fill("E2E重点客户");
  await page.getByRole("button", { name: "确认保存" }).click();
  await expect(page.getByText("E2E重点客户")).toBeVisible();

  await page.getByRole("button", { name: "部门" }).click();
  await page.getByRole("button", { name: "新增部门" }).click();
  await page.getByPlaceholder("例如：C001").fill("D001");
  await page.getByPlaceholder("输入部门名称").fill("E2E综合部");
  await page.getByRole("button", { name: "确认保存" }).click();
  await expect(page.getByText("E2E综合部")).toBeVisible();

  // 4. 录入期初余额（1002 银行存款 100,000.00 / 3001 实收资本 100,000.00）并验证借贷已平衡
  await page.goto("/opening-balances");
  const row1002 = page.locator("tr", { hasText: "银行存款" }).first();
  await row1002.locator("input").nth(0).fill("100000.00");
  const row3001 = page.locator("tr", { hasText: "实收资本" }).first();
  await row3001.locator("input").nth(1).fill("100000.00");
  await page.getByRole("button", { name: /保存期初余额/ }).click();
  await expect(page.getByText("期初余额已保存，借贷与会计恒等式校验平衡！")).toBeVisible();

  // 5. 录入凭证 1：拼音搜索 zyywsr 选中 5001 + `=` 自动找平
  await page.goto("/vouchers/new");
  await page.getByTestId("voucher-line-0-summary").fill("收到E2E服务款");
  await page.getByTestId("voucher-line-0-account").fill("1002");
  await page.getByTestId("account-option-1002").dispatchEvent("mousedown");
  await page.getByTestId("voucher-line-0-debit").fill("20000.00");

  await page.getByTestId("voucher-line-1-summary").fill("..");
  await expect(page.getByTestId("voucher-line-1-summary")).toHaveValue("收到E2E服务款");
  await page.getByTestId("voucher-line-1-account").fill("zyywsr");
  await page.getByTestId("account-option-5001").dispatchEvent("mousedown");
  await page.getByTestId("voucher-line-1-aux-CUSTOMER").selectOption({ label: "C001 E2E重点客户" });
  await page.getByTestId("voucher-line-1-credit").focus();
  await page.keyboard.press("=");
  await expect(page.getByTestId("voucher-line-1-credit")).toHaveValue("20000.00");
  await expect(page.getByText("借贷已平衡")).toBeVisible();
  await page.getByRole("button", { name: "保存草稿" }).click();
  await page.waitForURL("**/vouchers**");
  await expect(page.getByText("收到E2E服务款")).toBeVisible();

  // 6. 录入凭证 2：费用支出 5,000.00 + Space 自动找平
  await page.goto("/vouchers/new");
  await page.getByTestId("voucher-line-0-summary").fill("支付E2E办公费");
  await page.getByTestId("voucher-line-0-account").fill("560202");
  await page.getByTestId("account-option-560202").dispatchEvent("mousedown");
  await page
    .getByTestId("voucher-line-0-aux-DEPARTMENT")
    .selectOption({ label: "D001 E2E综合部" });
  await page.getByTestId("voucher-line-0-debit").fill("5000.00");

  await page.getByTestId("voucher-line-1-summary").fill("//");
  await page.getByTestId("voucher-line-1-account").fill("yhck");
  await page.getByTestId("account-option-1002").dispatchEvent("mousedown");
  await page.getByTestId("voucher-line-1-credit").focus();
  await page.keyboard.press(" ");
  await expect(page.getByTestId("voucher-line-1-credit")).toHaveValue("5000.00");
  await page.getByRole("button", { name: "保存草稿" }).click();
  await page.waitForURL("**/vouchers**");

  // 7. 批量审核 + 批量过账 + 抽屉不可变校验
  await page.getByLabel("全选凭证").check();
  await expect(page.getByRole("button", { name: "批量审核" })).toBeEnabled();
  await page.getByRole("button", { name: "批量审核" }).click();
  await expect(page.getByText("批量审核完成：成功 2 张，失败 0 张")).toBeVisible();
  await expect(page.getByRole("button", { name: "批量过账" })).toHaveCount(0);

  await page.getByLabel("全选凭证").check();
  await expect(page.getByRole("button", { name: "批量过账" })).toBeEnabled();
  await page.getByRole("button", { name: "批量过账" }).click();
  await expect(page.getByText("批量过账完成：成功 2 张，失败 0 张")).toBeVisible();

  // 打开凭证抽屉验证已过账不可编辑/删除，并可打开套打预览
  await page.getByText("记-0001").click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(page.getByRole("dialog").getByText("已过账凭证不可直接修改或删除")).toBeVisible();
  await page.getByRole("dialog").getByRole("button", { name: "预览套打" }).click();
  await expect(page.locator('iframe[title="凭证套打预览"]')).toBeVisible();
  await page.keyboard.press("Escape");

  // 8. 期末结转向导：年末 2026-12 结转至 2027-01，核对净利润与未分配利润
  await page.goto("/closing");
  await expect(page.getByText("可安全结账")).toBeVisible();
  await expect(page.getByText("¥15,000.00").first()).toBeVisible();
  await page.getByRole("button", { name: /执行期末结账/ }).click();
  await expect(page.getByText("期间 2026-12 结账成功")).toBeVisible();
  await expect(page.getByText("未分配利润").first()).toBeVisible();
  await expect(
    page.locator("tr", { hasText: "未分配利润" }).getByText("15,000.00").first(),
  ).toBeVisible();

  // 9. 独立税期锁账创建与解锁
  await page.getByRole("button", { name: /模块\/税期锁账/ }).click();
  await page.getByRole("button", { name: "新增锁账规则" }).click();
  await page.getByPlaceholder("例如：已完成 2026-12 增值税与附加税申报").fill("E2E税期归档测试");
  await page.getByRole("button", { name: "确认锁账" }).click();
  await expect(page.getByText("E2E税期归档测试")).toBeVisible();

  await page.getByRole("button", { name: "解锁" }).click();
  await page.getByPlaceholder("请输入解锁原因（必填，将记录至审计日志）").fill("E2E测试完成解锁");
  await page.getByRole("button", { name: "确认解锁" }).click();
  await expect(page.getByText("锁账已解除并写入审计日志")).toBeVisible();
});
