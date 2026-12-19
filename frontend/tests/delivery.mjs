import { chromium } from "playwright";
import assert from "node:assert/strict";

const password = process.env.FIRSTGEAR_DEMO_PASSWORD;
assert.ok(password, "FIRSTGEAR_DEMO_PASSWORD is required");
const browser = await chromium.launch();

async function role(email, checks) {
  const context = await browser.newContext({
    baseURL: "http://127.0.0.1:8195",
    viewport: { width: 390, height: 844 },
    isMobile: true,
    hasTouch: true,
  });
  const page = await context.newPage();
  page.setDefaultTimeout(12000);
  try {
    await page.goto("/sign-in");
    await page.locator('input[name="email"]').fill(email);
    await page.locator('input[name="password"]').fill(password);
    await page.locator(".auth-form button").click();
    await page.waitForURL(url => !url.pathname.includes("sign-in"));
    await page.route("**/api/**", route => {
      if (!["GET", "HEAD", "OPTIONS"].includes(route.request().method())) {
        throw new Error(`Unexpected mutating request: ${route.request().method()} ${new URL(route.request().url()).pathname}`);
      }
      return route.continue();
    });
    await checks(page);
  } finally {
    await context.close();
  }
}

async function open(page, path, heading) {
  await page.goto(path);
  await page.getByRole("heading", { name: heading, exact: true }).first().waitFor();
  await page.waitForLoadState("networkidle");
  const alerts = await page.getByRole("alert").allTextContents();
  assert.deepEqual(alerts, [], `${path}: ${alerts.join("; ")}`);
  console.log(`PASS ${path}: ${heading}`);
}

try {
  await role("manager@example.com", async page => {
    await open(page, "/operations?page=today", "Today’s operations");
    await page.getByRole("heading", { name: /Automatic confirmations and calls/ }).waitFor();
    await open(page, "/operations?page=recovery", "Disruption recovery");
    await page.getByRole("heading", { name: "Unresolved bookings" }).waitFor();
    await open(page, "/operations?page=automation", "Needs follow-up");
    await page.getByRole("form", { name: "Set automatic booking deadline" }).waitFor();
    await open(page, "/operations?page=matching", "Matching preferences");
    await page.getByRole("heading", { name: "Matching profiles" }).waitFor();
  });
  await role("coach@example.com", async page => {
    await open(page, "/dashboard/instructor", "Instructor dashboard");
    await open(page, "/operations?page=recovery", "Disruption recovery");
    assert.equal(await page.getByRole("heading", { name: "Unresolved bookings" }).count(), 0);
  });
  await role("student@example.com", async page => {
    await open(page, "/dashboard/student", "My progress");
    await page.getByText("Next Practical Lesson", { exact: true }).waitFor();
    await open(page, "/operations?page=matching", "Matching preferences");
    await page.getByRole("heading", { name: "Your preferences" }).waitFor();
    await page.goto("/operations?page=automation");
    await page.waitForLoadState("networkidle");
    await page.locator('section[aria-label="Automatic booking"], [role="status"]').filter({ hasText: /Book by|No automatic booking/ }).first().waitFor();
    assert.deepEqual(await page.getByRole("alert").allTextContents(), []);
    console.log("PASS student automatic booking");
  });
} finally {
  await browser.close();
}
