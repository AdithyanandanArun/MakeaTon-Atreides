import { chromium } from "playwright";
import { randomInt, randomUUID } from "node:crypto";
import assert from "node:assert/strict";
const browser = await chromium.launch();
const options = {
  baseURL: "http://127.0.0.1:8195",
  timezoneId: "Asia/Kolkata",
  viewport: { width: 375, height: 844 },
};
const button = (page, name) => page.getByRole("button", { name, exact: true });
async function login(page, email, password) {
  await page.goto("/sign-in");
  await page.fill("input[name=email]", email);
  await page.fill("input[name=password]", password);
  await page.click(".auth-form button");
  await page.waitForURL((u) => u.pathname != "/sign-in");
}
try {
  const staff = await browser.newPage(options);
  const student = await browser.newPage(options);
  for (const p of [staff, student]) p.setDefaultTimeout(9000);
  const email = "qa-" + randomUUID() + "@example.com";
  const phone = "9" + randomInt(100000000, 999999999);
  const password = randomUUID() + "aA1";
  await login(staff, "staff@example.com", process.env.FIRSTGEAR_DEMO_PASSWORD);
  await staff.goto("/family");
  const form = staff.locator("form").filter({ hasText: "Save admission" });
  await form.locator("[name=name]").fill("Asha Test");
  await form.locator("[name=phone]").fill(phone);
  await form.locator("[name=category]").selectOption("both");
  const created = staff.waitForResponse((r) =>
    r.url().endsWith("/students/admissions"),
  );
  await button(staff, "Save admission").click();
  const response = await created;
  assert.equal(response.status(), 201);
  const { student: record } = await response.json();
  assert.equal(record.registrations.length, 2);
  await staff.getByText("Create activation link", { exact: true }).click();
  const invitation = staff
    .locator("form")
    .filter({ hasText: "Invite learner" });
  await invitation.locator("[name=email]").fill(email);
  await button(staff, "Invite learner").click();
  const link = await staff.getByLabel("Private activation link").inputValue();
  assert(link.startsWith(options.baseURL + "/activate#"));
  await student.goto(link);
  await student.fill("[name=password]", password);
  await button(student, "Activate and sign in").click();
  await student.waitForURL("**/sign-in");
  await login(student, email, password);
  await student.goto("/documents");
  await student.selectOption("[name=kind]", "photo");
  await student.setInputFiles("[name=file]", "../public/icon-192.png");
  await button(student, "Upload document").click();
  await student.getByText(/icon-192.png/).waitFor();
  await staff.goto("/students/" + record.id + "/documents");
  await staff.getByText(/icon-192.png/).waitFor();
  const file = await staff
    .getByRole("link", { name: "Download" })
    .getAttribute("href");
  const result = await staff.request.get(file);
  assert.equal(result.status(), 200);
  assert.match(result.headers()["cache-control"], /no-store/);
  assert.equal(
    (await (await browser.newContext(options)).request.get(file)).status(),
    401,
  );
  staff.on("dialog", (dialog) => dialog.accept());
  await staff.goto("/operations?page=courses");
  await staff.getByText("Purchased packages", { exact: true }).click();
  const purchase = staff
    .locator("form")
    .filter({ has: button(staff, "Enrol") });
  await purchase.locator("[name=student_id]").fill(String(record.id));
  const enrolled = staff.waitForResponse(
    (r) =>
      r.url().endsWith("/courses/enrolments") &&
      r.request().method() === "POST",
  );
  await button(staff, "Enrol").click();
  const enrolment = await enrolled;
  assert.equal(enrolment.status(), 201);
  const terms = await enrolment.json();
  const invoiceLink = staff
    .locator(".desk-item")
    .filter({ hasText: "Student #" + record.id + " ·" })
    .getByText("Prepare invoice");
  await invoiceLink.click();
  const create = staff
    .locator("form")
    .filter({ has: button(staff, "Create invoice") });
  assert.equal(
    await create.getByLabel("Purchased enrolment ID").inputValue(),
    String(terms.id),
  );
  const createdInvoice = staff.waitForResponse(
    (r) =>
      r.url().endsWith("/billing/invoices") && r.request().method() === "POST",
  );
  await button(staff, "Create invoice").click();
  const issued = await createdInvoice;
  assert.equal(issued.status(), 201);
  const invoice = await issued.json();
  assert.equal(Number(invoice.total_amount), Number(terms.purchased_price));
  const pay = staff
    .locator("form")
    .filter({ has: button(staff, "Record payment") });
  for (const [amount, method] of [
    [1, "cash"],
    [Number(invoice.total_amount) - 1, "upi"],
  ]) {
    await staff.waitForLoadState("networkidle");
    await pay.getByLabel("Invoice ID").fill(String(invoice.id));
    await pay.getByLabel("Amount").fill(String(amount));
    await pay.getByLabel("Method").selectOption(method);
    const payment = staff.waitForResponse(
      (r) => r.url().endsWith("/payments") && r.request().method() === "POST",
    );
    await button(staff, "Record payment").click();
    assert.equal((await payment).status(), 201);
    const overview = await (
      await student.request.get("/api/v1/billing/overview")
    ).json();
    assert.equal(
      overview.invoices[0].status,
      method === "cash" ? "partially_paid" : "paid",
    );
    assert.equal(
      overview.balances[0]?.available ?? 0,
      method === "cash" ? 0 : invoice.total_lessons,
    );
  }
  await student.goto("/operations?page=billing");
  await student.getByText(new RegExp(invoice.invoice_number)).first().waitFor();
  console.log(
    "Purchase, linked invoice, cash instalment, UPI settlement and learner credits passed",
  );
  await student.goto(link);
  await student.locator("[role=alert]").waitFor();
  assert.equal(await student.locator("[name=password]").count(), 0);
  console.log(
    "Walk-in, dual registration, activation, student upload, staff retrieval, anonymous denial and invite replay passed",
  );
} finally {
  await browser.close();
}
