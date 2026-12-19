import assert from 'node:assert/strict';
import { chromium } from 'playwright';
import { build } from 'esbuild';
import { fileURLToPath } from 'node:url';

const bundle = await build({
  stdin: { loader: 'jsx', resolveDir: fileURLToPath(new URL('../src', import.meta.url)), contents: `
    import {createRoot} from 'react-dom/client';
    import {ReconnectForm} from './features/assessments/ReconnectForm';
    window.saves = 0;
    createRoot(document.body).render(<ReconnectForm owner="7" scope="lesson-1"
      onSubmit={e => { e.preventDefault(); window.saves++; }}>
      <input aria-label="Feedback" required/><button>Save</button>
    </ReconnectForm>);
  ` },
  bundle: true, write: false, jsx: 'automatic', define: { 'import.meta.env.VITE_API_BASE_URL': '"http://firstgear.test"' },
});
const browser = await chromium.launch();
try {
  const page = await browser.newPage({ viewport: {width: 375, height: 800} });
  page.setDefaultTimeout(5000);
  let owner = 7;
  await page.route('http://firstgear.test/**', r => r.request().url().endsWith('/auth/me')
    ? r.fulfill({json:{operations_id:owner}}) : r.fulfill({contentType:'text/html', body:'<body></body>'}));
  await page.goto('http://firstgear.test/');
  await page.addScriptTag({content:bundle.outputFiles[0].text});
  const offline = async () => {
    await page.context().setOffline(true);
    await page.getByLabel('Feedback').fill('Check blind spots');
    await page.getByText('Save',{exact:true}).click();
    await page.getByText('Cancel queued save').waitFor();
  };
  await offline();
  await page.getByLabel('Feedback').fill('Still editing');
  await page.context().setOffline(false);
  await page.getByText('Cancel queued save').waitFor({state:'detached'});
  assert.equal(await page.evaluate(()=>window.saves),0);
  await offline();
  await page.context().setOffline(false);
  await page.waitForFunction(()=>window.saves===1);
  await page.evaluate(()=>window.dispatchEvent(new Event('online')));
  await offline();
  owner = 9;
  await page.context().setOffline(false);
  await page.getByText(/account changed/).waitFor();
  assert.equal(await page.evaluate(()=>window.saves),1);
  console.log('Offline save, edit cancellation, duplicate online event and account isolation passed');
} finally { await browser.close(); }
