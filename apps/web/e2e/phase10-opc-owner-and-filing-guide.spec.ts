import { expect, test } from "@playwright/test";

test("Phase 10: 股东往来垫付报销与月季报税清单及电子税局栏次照抄表", async ({ page }) => {
  const unique = `${Date.now().toString().slice(-6)}${Math.floor(Math.random() * 100)}`;
  const email = `e2e_p10_${unique}@finbox-test.cn`;
  const companyName = `一人公司测试${unique}有限公司`;
  const creditCode = `91310115OP${unique.slice(-6)}66`;

  // 1. 注册并创建 2026-12 小规模账套
  await page.goto("/login");
  await page.getByRole("button", { name: "注册企业工作区" }).click();
  await page.getByPlaceholder("例如：星辰财税咨询有限公司").fill(`P10测试-${unique.slice(-4)}`);
  await page.getByPlaceholder("张三").fill("P10老板");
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

  // 2. 股东往来：登记一笔个人垫付并自动生成草稿凭证
  await page.goto("/owner");
  await expect(page.getByRole("heading", { name: "股东往来" })).toBeVisible();
  await page.getByRole("button", { name: "记一笔" }).click();
  await page.getByLabel("往来金额").fill("500.00");
  await page.getByPlaceholder("例如：刻章费、域名服务器年费").fill("刻章开办费");
  await page.getByRole("button", { name: "确认保存" }).click();
  await expect(page.getByText("刻章开办费")).toBeVisible();
  await expect(page.getByText("¥500.00").first()).toBeVisible();
  await expect(page.getByRole("button", { name: "偿还垫付" })).toBeVisible();

  // 3. 税务申报 -> 报税清单与填表（验证零申报指引、栏次照抄表与回执持久化）
  await page.goto("/tax");
  await page.getByRole("button", { name: "报税清单与填表" }).click();
  await expect(page.getByText("全项可零申报")).toBeVisible();
  await expect(page.getByText("个人所得税全员全额申报")).toBeVisible();
  await expect(page.getByText("增值税及附加税费申报", { exact: true })).toBeVisible();
  await page.getByLabel("个人所得税全员全额申报回执编号").fill("IIT-E2E-001");
  await page.getByRole("button", { name: "保存回执" }).first().click();
  await expect(page.getByText("已完成 1 / 5 项").first()).toBeVisible();
});
