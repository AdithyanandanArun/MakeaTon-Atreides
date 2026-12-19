// Read-only viewport regression. Supply FIRSTGEAR_DEMO_PASSWORD or a password file.
import { chromium } from 'playwright';
import { readFileSync } from 'node:fs';
import assert from 'node:assert/strict';

const baseURL = process.env.FIRSTGEAR_URL || 'http://127.0.0.1:8195';
const password = process.env.FIRSTGEAR_DEMO_PASSWORD || (process.env.FIRSTGEAR_PASSWORD_FILE && readFileSync(process.env.FIRSTGEAR_PASSWORD_FILE, 'utf8').trim());
assert(password, 'Demo password is required');
const ops = (names) => names.split(' ').map((name) => `operations?page=${name}`);
const common = ['account', 'settings', 'notifications'];
const learning = ['learning/exams', 'assessments', 'calls'];
const pages = {
  manager: [...learning, 'learning/manage', 'family', 'garage', 'rto', 'students', ...ops('dashboard today recovery scheduling matching automation enquiries courses instructors routes fleet billing reports school_policy'), 'audit', 'finance', ...common],
  student: [...learning, 'family', 'learning', 'dashboard/student', 'enrolment', 'documents', 'licensing', 'settings/booking-setup', ...ops('recovery checkout scheduling matching automation courses routes instructors billing'), ...common],
  coach: [...learning, 'learning/manage', 'garage', 'dashboard/instructor', 'instructor/timetable', 'progress-report', ...ops('recovery scheduling courses fleet routes'), ...common],
};
const browser = await chromium.launch({ headless: true });
let failures = 0, checked = 0;
try {
  for (const [role, paths] of Object.entries(pages)) {
    const context = await browser.newContext({ baseURL, viewport: { width: 390, height: 844 }, timezoneId: 'Asia/Kolkata' });
    const page = await context.newPage();
    await page.goto('/sign-in');
    await page.fill('input[name=email]', `${role}@example.com`);
    await page.fill('input[name=password]', password);
    await page.click('.auth-form button');
    await page.waitForURL((url) => url.pathname !== '/sign-in', { timeout: 20000 });
    for (const path of paths) {
      await page.goto('/' + path);
      await page.waitForLoadState('networkidle');
      const url = new URL(page.url());
      if (url.pathname + url.search !== '/' + path) {
        console.error(JSON.stringify({ role, path, redirect: url.pathname + url.search })); failures++; continue;
      }
      if (!(await page.locator('main').innerText().catch(() => '')).trim()) {
        console.error(JSON.stringify({ role, path, error: 'blank main' })); failures++; continue;
      }
      for (const width of [320, 390]) {
        await page.setViewportSize({ width, height: 844 });
        const result = await page.evaluate(() => ({
          overflow: document.documentElement.scrollWidth - innerWidth,
          elements: [...document.querySelectorAll('body *')].filter((el) => {
            const rect = el.getBoundingClientRect();
            return rect.width && (rect.right > innerWidth + 1 || rect.left < -1) && getComputedStyle(el).position !== 'fixed';
          }).slice(0, 8).map((el) => ({ tag: el.tagName, class: String(el.className).slice(0, 100), width: Math.round(el.getBoundingClientRect().width), right: Math.round(el.getBoundingClientRect().right) })),
        }));
        checked++;
        if (result.overflow > 1) { console.error(JSON.stringify({ role, path, width, ...result })); failures++; }
      }
    }
    await context.close();
  }
} finally { await browser.close(); }
console.log(JSON.stringify({ checked, failures }));
if (failures) process.exitCode = 1;
