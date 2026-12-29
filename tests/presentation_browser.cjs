/* Run with Node and Playwright Chromium to exercise the installed HTML examples. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium} = require('playwright');

const root = process.argv[2] || path.join(__dirname, '../bundled_skills/presentation-design');
const languages = [
  ['en-US', 'Copied', 'Select and copy', 'Compare before and after'],
  ['ru', 'Скопировано', 'Выделите и скопируйте', 'Сравнение до и после'],
  ['ja-JP', 'コピーしました', '選択してコピーしてください', '変更前と変更後を比較'],
  ['zh-Hans', '已复制', '请选中并复制', '比较前后效果'],
];

async function offlinePage(context, work) {
  const page = await context.newPage();
  const issues = new Set();
  page.setDefaultTimeout(8000);
  page.on('pageerror', error => issues.add(error.message));
  await page.route('**/*', route => {
    const url = route.request().url();
    if (!/^https?:/.test(url)) return route.continue();
    issues.add(new URL(url).host);
    return route.abort();
  });
  try {
    await work(page);
    assert.deepEqual([...issues], [], page.url());
  } finally {
    await page.close();
  }
}

async function example(context, file) {
  await offlinePage(context, async page => {
    await page.goto(pathToFileURL(path.resolve(root, file)).href);
    for (const width of [1320, 390]) {
      await page.setViewportSize({width, height: 800});
      await page.evaluate(async () => {
        await document.fonts.ready;
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      });
      const dims = await page.evaluate(() => ({
        content: document.body.innerText.trim().length,
        width: document.documentElement.scrollWidth,
      }));
      assert.ok(dims.content > 0, file);
      assert.ok(dims.width <= width + 1, file + ' overflows at ' + width + 'px');
    }
    if (file.endsWith('hero-3d.html')) {
      assert.equal(await page.locator('#stage svg').count(), 1);
      await page.locator('#t').press('End');
      assert.match(await page.locator('#tout').innerText(), /21/);
    }
  });
  console.log('PASS', file);
}

async function controls(context, order, [lang, label, manual, compare]) {
  await offlinePage(context, async page => {
    await page.setContent(`<html lang="${lang}"><body><pre id="src">  indented  </pre>
      <button data-copy="#src"><span>Copy</span></button>
      <div data-compare="0"><div>first</div><div>last</div></div></body></html>`);
    await page.evaluate(() => {
      window.writes = [];
      Object.defineProperty(navigator, 'clipboard', {value: {
        async writeText(text) {
          window.writes.push(text);
          if (window.fail) throw Error('denied');
        },
      }});
    });
    for (const name of [...order, 'effects', 'effects-extra']) {
      await page.addScriptTag({path: path.join(root, 'lib', name + '.js')});
    }
    const button = page.locator('button');
    await button.click();
    assert.deepEqual(await page.evaluate(() => window.writes), ['  indented  ']);
    assert.equal(await button.innerText(), label);
    await page.evaluate(() => { window.fail = true; });
    await button.click();
    assert.equal(await button.innerText(), manual);
    assert.equal(await page.locator('input').getAttribute('aria-label'), compare);
    assert.equal(await page.locator('input').inputValue(), '0');
    if (order.length === 2 && order[0] === 'interactions' && lang === 'en-US') {
      assert.equal(await button.locator('span').innerText(), 'Copy');
    }
  });
  console.log('PASS', lang, order.join('+'));
}

async function main() {
  const browser = await chromium.launch({timeout: 90000});
  try {
    const context = await browser.newContext({offline: true, reducedMotion: 'reduce', viewport: {width: 1320, height: 800}});
    for (const dir of ['templates', 'lib']) {
      const files = fs.readdirSync(path.join(root, dir)).filter(name => name.endsWith('.html'));
      assert.ok(files.length >= (dir === 'templates' ? 31 : 8));
      for (const name of files) await example(context, path.join(dir, name));
    }
    for (const order of [['interactions', 'effects-modern'], ['effects-modern', 'interactions'], ['interactions'], ['effects-modern']]) {
      for (const labels of languages) await controls(context, order, labels);
    }
  } finally {
    await browser.close();
  }
}

main().catch(error => {console.error(error); process.exitCode = 1;});
