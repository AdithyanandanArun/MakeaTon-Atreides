import { chromium, firefox } from "playwright";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { period, reportQuery } from "../src/app/businessDates.js";

const browser = await (process.env.ENGINE === "firefox" ? firefox : chromium).launch();
try {
  const page = await browser.newPage({ baseURL: "http://127.0.0.1:8195" });
  page.setDefaultTimeout(10000);
  await page.goto("/sign-in");
  await page.fill("input[name=email]", "admin@example.com");
  await page.fill("input[name=password]", process.env.FIRSTGEAR_DEMO_PASSWORD);
  await page.click(".auth-form button");
  await page.waitForURL("**/operations?page=dashboard");
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: 844 });
    await page.goto("/operations?page=dashboard");
    if (width < 640) {
      const picker = page.getByLabel("Switch operations page");
      await picker.selectOption("fleet");
      await page.locator(".fleet-filters").waitFor();
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      await picker.selectOption("reports");
    } else {
      await page.locator(".operation-tabs a[href*='reports']").click();
    }
    await page.waitForLoadState("networkidle");
    await page.getByRole("button", { name: "This week" }).click();
    await page.waitForLoadState("networkidle");
    for (const type of ["CSV", "PDF"]) {
      const pending = page.waitForEvent("download");
      const response = page.waitForResponse(r => r.url().includes("/reports/export."));
      await page.getByRole("button", { name: "Export " + type }).click();
      const result = await response;
      assert.equal(new URL(result.url()).search.slice(1), reportQuery(period("week")));
      const data = await readFile(await (await pending).path());
      assert.ok(type === "PDF" ? data.toString().startsWith("%PDF") : data.includes("Revenue"));
    }
    console.log(width, "weekly CSV and PDF in three clicks each");
  }
  // Hold an older response until the next filter has already rendered.
  let release;
  const gate = new Promise(resolve => { release = resolve; });
  let started;
  const received = new Promise(resolve => { started = resolve; });
  let sequence = 0;
  await page.route("**/reports/summary?*", async route => {
    const index = ++sequence;
    const response = await route.fetch();
    const json = await response.json();
    json.data_quality.payroll_missing_rate_count = index;
    if (index === 1) {
      started();
      await gate;
    }
    await route.fulfill({ response, json });
  });
  await page.getByLabel("From (IST)").fill("2025-01-02");
  await received;
  await page.getByLabel("From (IST)").fill("2025-01-01");
  const warning = page.getByText(/Missing pay rates for 2 entries/);
  await warning.waitFor();
  release();
  await page.waitForLoadState("networkidle");
  assert.ok(await warning.isVisible());
  console.log("Latest report and missing-rate warning retained");
} finally {
  await browser.close();
}
