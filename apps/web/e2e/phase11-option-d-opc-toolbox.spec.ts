import { expect, test } from "@playwright/test";

test("Phase 11: 5 年实缴资本追踪、老板发薪分红税负模拟器与月底 5 步清单", async ({ page }) => {
  const unique = `${Date.now().toString().slice(-6)}${Math.floor(Math.random() * 100)}`;
  const email = `e2e_p11_${unique}@finbox-test.cn`;
  const companyName = `选项D测试${unique}有限公司`;
  const creditCode = `91310115OD${unique.slice(-6)}77`;

  // 1. 注册并创建 2026-12 小规模账套
  await page.goto("/login");
  await page.getByRole("button", { name: "注册企业工作区" }).click();
  await page.getByPlaceholder("例如：星辰财税咨询有限公司").fill(`P11测试-${unique.slice(-4)}`);
  await page.getByPlaceholder("张三").fill("P11老板");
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

  // 2. /owner -> 实缴资本：配置 10 万认缴 + 登记 2 万实缴（联动印花税与草稿凭证）
  await page.goto("/owner?tab=capital");
  await expect(page.getByRole("button", { name: "认缴配置" })).toBeVisible();
  await page.getByRole("button", { name: "认缴配置" }).click();
  await page.getByLabel("认缴资本总额").fill("100000.00");
  await page.getByRole("button", { name: "保存配置" }).click();
  await expect(page.getByText("¥100,000.00").first()).toBeVisible();

  await page.getByRole("button", { name: "登记实缴" }).click();
  await page.getByLabel("实缴金额").fill("20000.00");
  await page.getByPlaceholder("例如：首期货币实缴出资").fill("首期货币实缴");
  await page.getByRole("button", { name: "确认保存" }).click();
  await expect(page.getByText("首期货币实缴")).toBeVisible();
  await expect(page.getByText("已登记账簿税")).toBeVisible();
  await expect(page.getByText("完成率 20.00%")).toBeVisible();

  // 3. /tax?tab=comp -> 老板发薪与分红税负模拟器
  await page.goto("/tax?tab=comp");
  await expect(page.getByLabel("预计年税前利润")).toBeVisible();
  await expect(page.getByText("最优方案")).toBeVisible();
  await expect(page.getByText("工资 + 年终奖 + 分红最优组合")).toBeVisible();

  // 4. /closing -> 月底关账 5 步清单
  await page.goto("/closing");
  await expect(page.getByText("月底关账 5 步清单（2026-12）")).toBeVisible();
  await expect(page.getByText("1. 核对股东垫付与发票")).toBeVisible();
  await expect(page.getByText("5. 照抄填表并归档回执")).toBeVisible();
});
