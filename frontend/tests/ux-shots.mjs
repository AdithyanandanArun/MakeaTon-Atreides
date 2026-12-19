// Screenshot sweep for UI review: node ux-shots.mjs <outdir> [baseURL]
import { chromium } from "playwright";
const out = process.argv[2] || "/tmp/fgux";
const baseURL = process.argv[3] || "http://127.0.0.1:8199";
const password = process.env.FIRSTGEAR_DEMO_PASSWORD;
const sets = {
  admin: ["operations?page=dashboard", "operations?page=today", "operations?page=enquiries", "operations?page=scheduling",
    "operations?page=fleet", "operations?page=billing", "operations?page=reports", "operations?page=courses",
    "students", "accounts", "finance", "garage", "calls", "rto", "family", "account", "notifications", "settings"],
  student: ["dashboard/student", "operations?page=scheduling", "learning", "licensing", "documents", "operations?page=billing", "calls"],
  coach: ["dashboard/instructor", "instructor/timetable", "assessments"],
  parent: ["family"],
};
const browser = await chromium.launch();
const shots = [];
for (const [role, paths] of Object.entries(sets)) {
  for (const [label, viewport] of [["d", { width: 1440, height: 900 }], ["m", { width: 390, height: 844 }]]) {
    const ctx = await browser.newContext({ baseURL, viewport, timezoneId: "Asia/Kolkata" });
    const page = await ctx.newPage();
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto("/sign-in");
    await page.getByLabel(/email/i).fill(role + "@example.com");
    await page.getByLabel(/password/i).fill(password);
    await page.getByRole("button", { name: /sign in/i }).click();
    await page.waitForURL((u) => !u.pathname.includes("sign-in"), { timeout: 20000 });
    for (const p of paths) {
      await page.goto("/" + p);
      await page.waitForLoadState("networkidle").catch(() => {});
      await page.waitForTimeout(500);
      const name = `${role}-${label}-${p.replace(/[^a-z0-9]+/gi, "_")}.png`;
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
      const h = await page.evaluate(() => document.documentElement.scrollHeight);
      await page.screenshot({ path: `${out}/${name}`, fullPage: label === "d" ? h < 4000 : h < 2600 });
      shots.push({ name, overflow, height: h });
    }
    if (errors.length) console.log(role, label, "page errors:", errors.slice(0, 3));
    await ctx.close();
  }
}
await browser.close();
for (const s of shots) console.log(s.name, "overflow", s.overflow, "height", s.height);
