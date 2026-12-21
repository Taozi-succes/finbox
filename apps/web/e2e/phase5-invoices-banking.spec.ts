import { expect, test } from "@playwright/test";

test("Phase 5: 数电票解析防重、源单穿透与银行流水 5 步状态机及余额调节表", async ({ page }) => {
  const unique = `${Date.now().toString().slice(-6)}${Math.floor(Math.random() * 100)}`;
  const email = `e2e_p5_${unique}@finbox-test.cn`;
  const companyName = `星辰数电票测试${unique}有限公司`;
  const creditCode = `91310115MA${unique.slice(-6)}88`;

  // 1. 注册并创建小规模纳税人账套（2026-12）
  await page.goto("/login");
  await page.getByRole("button", { name: "注册企业工作区" }).click();
  await page.getByPlaceholder("例如：星辰财税咨询有限公司").fill(`P5测试集团-${unique.slice(-4)}`);
  await page.getByPlaceholder("张三").fill("P5测试员");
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

  // 2. 录入平衡期初：银行存款 100,000.00 = 实收资本 100,000.00
  const row1002 = page.locator("tr", { hasText: "银行存款" }).first();
  await row1002.locator("input").nth(0).fill("100000.00");
  const row3001 = page.locator("tr", { hasText: "实收资本" }).first();
  await row3001.locator("input").nth(1).fill("100000.00");
  await page.getByRole("button", { name: /保存期初余额/ }).click();
  await expect(page.getByText("期初余额已保存，借贷与会计恒等式校验平衡！")).toBeVisible();

  // 3. 进入数电票中心，上传真实 XML 销项发票与重复副本
  await page.goto("/invoices");
  await expect(page.getByRole("heading", { name: "数电票解析中心" })).toBeVisible();

  const invoiceNo = `263120000000${unique.slice(-8)}`;
  const xmlContent = `<?xml version="1.0" encoding="UTF-8"?>
<EInvoice>
  <Header><InherentLabel><GeneralOrSpecialVATLabelName>电子发票（普通发票）</GeneralOrSpecialVATLabelName></InherentLabel></Header>
  <TaxSupervisionInfo><InvoiceNumber>${invoiceNo}</InvoiceNumber><IssueTime>2026-12-08 09:00:00</IssueTime></TaxSupervisionInfo>
  <SellerInformation><SellerName>${companyName}</SellerName><SellerIdNum>${creditCode}</SellerIdNum></SellerInformation>
  <BuyerInformation><BuyerName>杭州云帆客户有限公司</BuyerName><BuyerIdNum>91330100MA11223344</BuyerIdNum></BuyerInformation>
  <BasicInformation><TotalAmWithoutTax>10000.00</TotalAmWithoutTax><TotalTaxAm>300.00</TotalTaxAm><TotalTax-includedAmount>10300.00</TotalTax-includedAmount></BasicInformation>
  <IssuItemInformation><ItemName>*技术服务*开发费</ItemName><Amount>10000.00</Amount><TaxRate>0.03</TaxRate><ComTaxAm>300.00</ComTaxAm></IssuItemInformation>
</EInvoice>`;

  const fileBuf = Buffer.from(xmlContent, "utf-8");
  await page.getByTestId("invoice-file-input").setInputFiles([
    { name: "sales_out.xml", mimeType: "application/xml", buffer: fileBuf },
    { name: "sales_out_dup.xml", mimeType: "application/xml", buffer: fileBuf },
  ]);

  await expect(page.getByText(/成功 1，失败 1/)).toBeVisible();
  await expect(page.getByText(invoiceNo, { exact: true })).toBeVisible();

  // 全选并一键批量生凭证
  await page.getByLabel("全选待生凭证发票").check();
  await page.getByRole("button", { name: "一键批量生凭证" }).click();
  await expect(page.getByText(/已生成凭证 记-0001/)).toBeVisible();

  // 点击凭证号穿透抽屉并校验源单追溯横幅
  await page.getByRole("button", { name: "记-0001" }).click();
  await expect(page.getByText(`源单追溯：数电票 ${invoiceNo}`)).toBeVisible();
  await page.keyboard.press("Escape");

  // 4. 进入银行流水 5 步状态机工作台
  await page.goto("/banking");
  await expect(page.getByRole("heading", { name: "银行流水与余额调节表" })).toBeVisible();

  await page.getByRole("button", { name: "新增银行账户" }).click();
  await page.getByPlaceholder("例如 121900001234567").fill(`121900${unique}`);
  await page.getByLabel("银行对账单期初余额").fill("100000.00");
  await page.getByRole("button", { name: "创建账户" }).click();
  await expect(page.getByText(/已创建/)).toBeVisible();

  const csvBuf = Buffer.from(
    `\uFEFF交易日期,收支方向,交易金额,余额,对方户名,对方账号,摘要,银行流水号\n` +
      `2026-12-10,收入,10300.00,110300.00,杭州云帆客户有限公司,62220011,收货款,E2E001\n` +
      `2026-12-15,支出,50.00,110250.00,招商银行,,对公网银转账手续费,E2E002\n`,
    "utf-8",
  );
  await page.getByTestId("bank-file-input").setInputFiles({
    name: "statement.csv",
    mimeType: "text/csv",
    buffer: csvBuf,
  });
  await expect(page.getByText(/新增 2 条/)).toBeVisible();

  await page.getByRole("button", { name: "执行规则归类" }).click();
  await expect(page.getByText(/规则归类完成/)).toBeVisible();

  await page.getByRole("button", { name: "执行智能匹配" }).click();
  await expect(page.getByText(/智能匹配完成/)).toBeVisible();

  await page.getByRole("button", { name: "检测内部互转" }).click();
  await expect(page.getByText(/互转检测完成/)).toBeVisible();

  await page.getByLabel("全选流水").check();
  await page.getByLabel("自动过账").check();
  await page.getByRole("button", { name: "一键批量生凭证" }).click();
  await expect(page.getByText("批量生凭证完成：成功 2，失败/排除 0")).toBeVisible();

  // 切换至期末银行余额调节表并验证双方余额严格相等
  await page.getByRole("button", { name: "期末银行余额调节表" }).click();
  await expect(page.getByText("调节后双方余额严格相等（0.00 差额）")).toBeVisible();
  const adjBook = await page.getByTestId("recon-adjusted-book").innerText();
  const adjBank = await page.getByTestId("recon-adjusted-bank").innerText();
  expect(adjBook).toBe(adjBank);
});
