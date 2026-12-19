// Exercise the new search pickers end to end against a local QA stack.
import { chromium } from "playwright";
import assert from "node:assert/strict";
const baseURL = process.argv[2] || "http://127.0.0.1:8199";
const browser = await chromium.launch();
const page = await (await browser.newContext({ baseURL, viewport: { width: 1280, height: 900 } })).newPage();
await page.goto("/sign-in");
await page.getByLabel(/email/i).fill("staff@example.com");
await page.getByLabel(/password/i).fill(process.env.FIRSTGEAR_DEMO_PASSWORD);
await page.getByRole("button", { name: /sign in/i }).click();
await page.waitForURL((u) => !u.pathname.includes("sign-in"));

// Callbacks: choose a learner by name, schedule, and see the card appear.
await page.goto("/calls");
const learner = page.getByLabel(/^Learner/);
await learner.fill("Ira");
await page.waitForTimeout(600);
const option = await page.locator("datalist option").first().getAttribute("value");
assert(option?.startsWith("Ira Joshi"), "learner option " + option);
await learner.fill(option);
await page.getByRole("combobox", { name: /purpose/i }).selectOption("confirmation");
await page.getByRole("button", { name: "Schedule call" }).click();
await page.getByText("Saved").waitFor();
await page.getByRole("heading", { name: /Ira Joshi · Confirmation/ }).first().waitFor();
assert.equal(await learner.inputValue(), "", "picker resets after save");

// Enquiries: assign a new lead to a staff member by name.
await page.goto("/operations?page=enquiries");
await page.getByLabel("Name", { exact: true }).fill("QA Picker Lead");
await page.getByLabel("Phone", { exact: true }).fill("9811112222");
const assign = page.getByLabel(/^Assign to/);
await assign.fill("staff");
await page.waitForTimeout(600);
const staff = await page.locator("datalist option").first().getAttribute("value");
assert(staff, "staff option");
await assign.fill(staff);
const saved = page.waitForResponse((r) => r.url().endsWith("/api/v1/enquiries") && r.request().method() === "POST");
await page.getByRole("button", { name: "Save enquiry" }).click();
const response = await saved;
const body = await response.json();
assert.equal(response.status(), 201, JSON.stringify(body));
assert(Number.isInteger(body.assigned_to_id), "assigned_to_id " + body.assigned_to_id);
console.log("pickers OK:", option, "| assigned", staff, "->", body.assigned_to_id);
await browser.close();
