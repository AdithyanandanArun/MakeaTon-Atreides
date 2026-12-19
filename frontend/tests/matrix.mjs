import { chromium } from "playwright";
import AxeBuilder from "@axe-core/playwright";
import assert from "node:assert/strict";
const baseURL = "http://127.0.0.1:8195";
const password = process.env.FIRSTGEAR_DEMO_PASSWORD;
assert(password);
const browser = await chromium.launch();
const ops = (names) => names.split(" ").map((n) => "operations?page=" + n);
const common = ["account", "settings", "notifications"];
const learning = ["learning/exams", "assessments", "calls"];
const office = [
  ...learning,
  "learning/manage",
  "family",
  "garage",
  "rto",
  "students",
  ...ops(
    "dashboard today recovery scheduling matching automation enquiries courses instructors routes fleet billing reports",
  ),
];
const pages = {
  admin: [...office, "accounts", "audit", "finance", ...ops("school_policy"), ...ops("technical_staff")],
  manager: [...office, "audit", "finance", ...ops("school_policy")],
  staff: office,
  student: [
    ...learning,
    "family",
    "learning",
    "dashboard/student",
    "enrolment",
    "documents",
    "licensing",
    "settings/booking-setup",
    ...ops("checkout scheduling matching automation courses routes instructors billing"),
  ],
  coach: [
    ...learning,
    "learning/manage",
    "garage",
    "dashboard/instructor",
    "instructor/timetable",
    "progress-report",
    ...ops("scheduling courses fleet routes"),
  ],
  parent: ["family"],
};
let count = 0,
  failed = 0;
async function check([role, paths]) {
  const context = await browser.newContext({
    baseURL,
    viewport: { width: 390, height: 844 },
    timezoneId: "Asia/Kolkata",
  });
  const page = await context.newPage();
  page.setDefaultTimeout(20000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("response", (r) => {
    if (r.status() >= 400) errors.push([r.status(), new URL(r.url()).pathname]);
  });
  await page.goto("/sign-in");
  await page.fill("input[name=email]", role + "@example.com");
  await page.fill("input[name=password]", password);
  await page.click(".auth-form button");
  await page.waitForURL((u) => u.pathname != "/sign-in");
  for (const path of [...paths, ...common]) {
    await page.goto("/" + path);
    await page.waitForLoadState("networkidle");
    const url = new URL(page.url());
    if (url.pathname + url.search != "/" + path)
      errors.push("redirect " + url.pathname);
    const widths = [];
    for (const width of [320, 390, 768, 1440]) {
      await page.setViewportSize({ width, height: 844 });
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - innerWidth,
      );
      if (overflow > 1) widths.push([width, overflow]);
    }
    if (widths.length) errors.push({ widths });
    if (
      !(
        await page
          .locator("main")
          .innerText({ timeout: 500 })
          .catch(() => "")
      ).trim()
    )
      errors.push("blank main");
    for (const width of [390, 1440]) {
      await page.setViewportSize({ width, height: 844 });
      const results = await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
        .analyze();
      for (const v of results.violations)
        errors.push([width, v.id, v.nodes.length, v.nodes[0].target]);
    }
    console.log(JSON.stringify({ role, path, errors }));
    count++;
    if (errors.length) failed++;
    errors.length = 0;
  }
  await context.close();
}
try {
  await Promise.all(Object.entries(pages).map(check));
  console.log({ count, failed });
  if (failed) process.exitCode = 1;
} finally {
  await browser.close();
}
