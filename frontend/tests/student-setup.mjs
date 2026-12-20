import assert from 'node:assert/strict';
import { randomUUID, randomInt } from 'node:crypto';
import { chromium } from 'playwright';

const browser = await chromium.launch();
try {
  const p = await browser.newPage({ baseURL: 'http://127.0.0.1:8195', viewport: { width: 375, height: 820 } });
  p.setDefaultTimeout(10000);
  const email = randomUUID() + '@example.com';
  const password = randomUUID() + '1aA';
  const button = name => p.getByRole('button', { name, exact: true }).click();
  const label = name => p.getByLabel(name).first();
  async function credentials() {
    await p.fill('[name=email]', email);
    await p.fill('[name=password]', password);
  }
  await p.goto('/sign-up');
  await p.fill('[name=display_name]', 'Setup Test');
  await credentials();
  await button('Create account');
  await p.waitForURL('**/sign-in');
  await credentials();
  await button('Sign in');
  await p.waitForURL('**/settings/booking-setup');
  await label('Phone number').fill('9' + randomInt(100000000, 999999999));
  await label('Age in years').fill('24');
  await label('Home address').fill('QA House, Pune');
  await label('Do you have').selectOption('true');
  await label('Vehicle preference').selectOption('both');
  await label('Transmission').selectOption('automatic');
  await label('Instructor preference').selectOption('male');
  await label('Preferred route').selectOption({ index: 1 });
  await label('Pickup point').selectOption({ index: 1 });
  await label('Drop-off point').selectOption({ index: 1 });
  const pickup = await label('Pickup point').inputValue();
  await button('Add time window');
  await label('Mon').check();
  for (const width of [320, 375, 1440]) {
    await p.setViewportSize({ width, height: 820 });
    assert(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  }
  await button('Finish setup');
  await p.waitForURL('**/choose-course');
  await p.getByRole('link', { name: 'Continue to documents' }).click();
  await p.waitForURL('**/documents?kind=learner_licence');
  assert.equal(await p.locator('[name=kind]').inputValue(), 'learner_licence');
  await p.goto('/enrolment');
  await p.waitForSelector('[name=category]');
  assert.equal(await p.locator('[name=category]:checked').count(), 2);
  await p.goto('/operations?page=scheduling');
  await p.waitForLoadState('networkidle');
  await button('Book a lesson');
  assert.equal(await label('Vehicle category').inputValue(), 'four_wheeler');
  assert.equal(await label('Pickup point').inputValue(), pickup);
  await p.goto('/settings');
  assert.equal(await label('Instructor preference').inputValue(), 'male');
  assert(await label('Mon').isChecked());
  await label('Instructor preference').selectOption('female');
  await button('Save preferences');
  await p.getByText('Profile and booking preferences saved.').waitFor();
  await p.context().clearCookies();
  await p.goto('/sign-in');
  await credentials();
  await button('Sign in');
  await p.waitForURL('**/dashboard/student');
  await p.goto('/settings');
  assert.equal(await label('Instructor preference').inputValue(), 'female');
  console.log('PASS student onboarding, route, enrolment, licence upload defaults and returning login');
} finally {
  await browser.close();
}
