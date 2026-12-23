import { expect, test } from "@playwright/test";

test("Phase 12: 业务合同台账、印花税联动、分期收款核销与免税额度看板", async ({ page }) => {
  const unique = `${Date.now().toString().slice(-6)}${Math.floor(Math.random() * 100)}`;
  const email = `e2e_p12_${unique}@finbox-test.cn`;
  const companyName = `合同测试${unique}有限公司`;
  const creditCode = `91310115CT${unique.slice(-6)}88`;

  // 1. 注册并创建 2026-12 小规模账套
  await page.goto("/login");
  await page.getByRole("button", { name: "注册企业工作区" }).click();
  await page.getByPlaceholder("例如：星辰财税咨询有限公司").fill(`P12测试-${unique.slice(-4)}`);
  await page.getByPlaceholder("张三").fill("P12老板");
  await page.getByPlaceholder("name@company.com").fill(email);
  await page.getByPlaceholder("至少 8 位密码").fill("StrongPassword123!");
  await page.getByRole("button", { name: "创建工作区并开始建账" }).click();
  await page.waitForURL("**/setup");

  await page.getByPlaceholder("例如：上海星辰信息技术有限公司").fill(companyName);
  await page.getByPlaceholder("91310000MA1K88888X").fill(creditCode);
  await page.getByPlaceholder("2026-01").fill("2026-12");
  await page.getByRole("button", { name: "下一步：选择准则与税种" }).click();
  await page.getByRole("button", { name: "一键创建账套" }).click();
  await expect(page.getByRole("link", { name: "立即录入期初余额" })).toBeVisible();

  // 2. 进入 /contracts 新建带分期计划和印花税联动的技术合同
  await page.goto("/contracts");
  await expect(page.getByRole("heading", { name: "业务合同" })).toBeVisible();
  await expect(page.getByText("2026-Q4 剩余免税额")).toBeVisible();

  await page.getByRole("button", { name: "新建合同" }).click();

  // 方案一联动 1：合同名称自动推印花税税目
  await page.getByLabel("合同名称").fill("办公室场地租赁合同");
  await expect(page.getByLabel("印花税税目")).toHaveValue("LEASE_CONTRACT");
  await page.getByLabel("合同名称").fill("SaaS 系统研发合同");
  await expect(page.getByLabel("印花税税目")).toHaveValue("TECH_CONTRACT");

  await page.getByLabel("对方单位").fill("华东数据有限公司");

  // 方案一联动 2：总额 + 税率自动反算不含税额与预计印花税（享小微减半）
  await page.getByLabel("含税总额").fill("80000.00");
  await page.getByLabel("税率").selectOption("0.010000");
  await expect(page.getByLabel("不含税额")).toHaveValue("79207.92");
  await expect(page.getByText("预计 ¥11.88（减半）")).toBeVisible();

  // 方案一联动 3：快捷算期（1年）
  await page.getByRole("button", { name: "1年" }).click();
  await expect(page.getByLabel("到期日期")).toHaveValue("2027-12-14");

  // 方案一联动 4：分期模板、比例双向联动与补齐尾款
  await page.getByRole("button", { name: "30-70" }).click();
  await expect(page.getByLabel("节点1金额")).toHaveValue("24000.00");
  await expect(page.getByLabel("节点2金额")).toHaveValue("56000.00");
  await page.getByLabel("节点1比例").fill("40");
  await expect(page.getByLabel("节点1金额")).toHaveValue("32000.00");
  await page.getByRole("button", { name: "删除节点" }).nth(1).click();
  await page.getByRole("button", { name: "+ 补齐尾款" }).click();
  await expect(page.getByLabel("节点2金额")).toHaveValue("48000.00");
  await expect(page.getByLabel("节点2比例")).toHaveValue("60.00");

  await page.getByRole("button", { name: "保存合同" }).click();
  await expect(page.getByText("SaaS 系统研发合同")).toBeVisible();
  await expect(page.getByText("¥80,000.00").first()).toBeVisible();
  await expect(page.getByText("已登记")).toBeVisible();

  // 3. 打开详情抽屉 -> 手工登记收款 32000 -> 验证第一期节点变成已结
  await page.getByRole("button", { name: "详情" }).first().click();
  await expect(page.getByRole("button", { name: "导出对账单" })).toBeVisible();
  await page.getByRole("button", { name: /收付款核销/ }).click();
  await page.getByRole("button", { name: "手工登记收付" }).click();
  await page.getByPlaceholder("自动取余").fill("32000.00");
  await page.getByRole("button", { name: "登记核销" }).click();
  await expect(page.getByText("¥32,000.00").first()).toBeVisible();

  await page.getByRole("button", { name: /分期计划/ }).click();
  await expect(page.getByText("已结", { exact: true })).toBeVisible();
});
