import { chromium } from "playwright";
import assert from "node:assert/strict";
const browser = await chromium.launch();
try {
  const ctx = await browser.newContext({
    baseURL: "http://127.0.0.1:8195",
    viewport: { width: 375, height: 800 },
  });
  ctx.setDefaultTimeout(7000);
  const page = await ctx.newPage();
  await page.goto("/operations?page=billing");
  await page.fill("input[name=email]", "admin@example.com");
  await page.fill("input[name=password]", process.env.FIRSTGEAR_DEMO_PASSWORD);
  await page.click(".auth-form button");
  await page.getByText("Payment history & receipts").waitFor();
  await page.evaluate(() => navigator.serviceWorker.ready.then(() => true));
  await page.reload({ waitUntil: "networkidle" });
  const urls = await page.evaluate(async () =>
    Promise.all(
      (await caches.keys()).map(async (k) =>
        (await (await caches.open(k)).keys()).map(
          (r) => new URL(r.url).pathname,
        ),
      ),
    ),
  );
  const cached = urls.flat();
  for (const asset of ["/offline.html", "/manifest.webmanifest", "/mark.svg", "/icon-180.png", "/icon-192.png", "/icon-512.png"]) assert.ok(cached.includes(asset), `Missing ${asset}`);
  assert.ok(cached.every(path => ["/offline.html", "/manifest.webmanifest", "/mark.svg", "/icon-180.png", "/icon-192.png", "/icon-512.png"].includes(path) || /^\/assets\/[\w.-]+\.(js|css|woff2?|png|svg)$/.test(path)), `Unexpected cached URLs: ${cached}`);
  await ctx.setOffline(true);
  await page.getByText(/Changes cannot be sent/).waitFor();
  await page.reload();
  await page.getByText("You’re offline").waitFor();
  await ctx.setOffline(false);
  await page.getByText("Try again").click();
  await page.getByText("Payment history & receipts").waitFor();
  console.log("Offline, reconnect, cache and protected deep link passed");
  const other = await ctx.newPage();
  await other.goto("/account");
  await other.click("button.logout");
  await other.waitForURL("**/sign-in");
  await page.bringToFront();
  await page.waitForURL("**/sign-in", { timeout: 3000 });
  assert.equal(await page.getByText("Payment history & receipts").count(), 0);
  console.log("Sibling tab logout passed");
  await page.fill("input[name=email]", "parent@example.com");
  await page.fill("input[name=password]", process.env.FIRSTGEAR_DEMO_PASSWORD);
  await page.click(".auth-form button");
  await page.waitForURL("**/family");
  await page.goBack({waitUntil:"networkidle"});
  assert.equal(await page.getByText("Payment history & receipts").count(), 0);
  await page.goto("/operations?page=billing", {waitUntil:"networkidle"});
  assert.equal(await page.getByText("Payment history & receipts").count(), 0);
  console.log("Parent account switch and history passed");
} finally {
  await browser.close();
}
