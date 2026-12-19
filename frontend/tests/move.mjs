import { chromium } from "playwright";
import assert from "node:assert/strict";
const browser = await chromium.launch();
try {
  const page = await browser.newPage({
    baseURL: "http://127.0.0.1:8195",
    timezoneId: "Asia/Kolkata",
    viewport: { width: 390, height: 844 },
  });
  page.setDefaultTimeout(8000);
  await page.goto("/sign-in");
  await page.fill("input[name=email]", "admin@example.com");
  await page.fill("input[name=password]", process.env.FIRSTGEAR_DEMO_PASSWORD);
  await page.click(".auth-form button");
  await page.waitForURL("**/operations?page=dashboard");
  await page.goto("/operations?page=scheduling");
  const button = (name) => page.getByRole("button", { name, exact: true });
  await button("Day").click();
  // The demo may have crossed midnight since seeding.
  for (let day = 0; day < 7; day++) {
    if (await button("Reschedule").first().isVisible({ timeout: 500 })) break;
    const loaded = page.waitForResponse(r => r.url().includes("/scheduling/") && r.ok());
    await button("Next day").click();
    await loaded;
    try {
      await button("Reschedule").first().waitFor({timeout: 1000});
      break;
    } catch (error) {
      if (error.name !== "TimeoutError") throw error;
    }
  }
  await button("Reschedule").first().click();
  const form = page
    .locator("form.schedule-form")
    .filter({ hasText: "Find available times" });
  const slotResponse = page.waitForResponse((r) =>
    /scheduling\/(availability|bookings\/\d+\/alternatives)\?/.test(r.url()),
  );
  await button("Find available times").click();
  const res = await slotResponse;
  console.log(new URL(res.url()).pathname, res.status());
  assert.match(res.url(), /\/alternatives\?/);
  assert(res.ok());
  assert((await res.json()).length > 0);
  assert(await form.getByLabel("Lesson type").isDisabled());
  await button("Stop rescheduling").click();
  await button("Book a lesson").click();
  assert.equal(await page.locator(".schedule-slot").count(), 0);
} finally {
  await browser.close();
}
