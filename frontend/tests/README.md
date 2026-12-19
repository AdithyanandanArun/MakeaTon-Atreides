# Browser regression suite

Use a disposable local stack on port 8195. The admission test creates new learners, uploads and financial transactions. Never target a live school. The workflow in `.github/workflows/deploy.yml` shows the exact setup. The six roles use `app.demo` accounts with the same password. Run immediately after seeding so the first planned lesson is tomorrow in India.

From this directory, set FIRSTGEAR_DEMO_PASSWORD to the seed password and run the following commands.

```sh
npm ci
npx playwright install chromium
npm test
```

The tests cover reporting dates, cross-tab logout, real offline navigation, rescheduling, route access across six roles, page overflow at 320/390/768/1440 pixels, axe WCAG checks at phone and desktop widths, walk-in registration, invitation replay, private photo downloads, purchases, partial payments and credit release. The route matrix checks initial renders. It cannot verify every control, native installation, assistive technology or physical device.

For the Firefox report subset, install Firefox with Playwright and run `ENGINE=firefox node navigation.mjs` using the same seeded test environment.
