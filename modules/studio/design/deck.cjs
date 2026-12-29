// Standalone deck with a limited browser payload
const fs = require('node:fs')
const {chromium} = require('playwright-core')
const html = fs.readFileSync(0, 'utf8')
const url = 'https://slides.invalid/'
async function capture(browser, width, height) {
  const ctx = await browser.newContext({viewport:{width,height}, reducedMotion:'reduce',
    serviceWorkers:'block', acceptDownloads:false})
  const page = await ctx.newPage()
  const notes = new Map()
  function note(issue, frame) {
    if (!notes.has(issue)) notes.set(issue, [])
    if (frame) notes.get(issue).push(frame)
  }
  page.setDefaultTimeout(3000)
  page.on('pageerror', () => note('ошибка JavaScript'))
  const policy = "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; font-src data:; media-src data:; base-uri 'none'; form-action 'none'"
  await ctx.route('**/*', r => r.request().url() === url && r.request().isNavigationRequest()
    ? r.fulfill({contentType:'text/html; charset=utf-8', headers:{'Content-Security-Policy':policy}, body:html})
    : r.abort())
  await page.goto(url)
  const slides = page.locator('section.slide')
  const count = await slides.count()
  if (count < 2 || count > 32) throw Error('Нужно от 2 до 32 элементов section.slide')
  const frames = []
  for (let i=0; i<count; ++i) {
    if (i) await page.keyboard.press('ArrowRight')
    await slides.nth(i).waitFor({state:'visible'})
    await page.waitForTimeout(300)
    if (await page.locator('section.slide:visible').count() !== 1)
      throw Error('Ожидался один видимый слайд после переключения')
    const info = await slides.nth(i).evaluate(slide => {
      const issues = []
      const box = slide.getBoundingClientRect()
      if (box.right > innerWidth+2 || box.left < -2 || document.documentElement.scrollWidth > innerWidth+2)
        issues.push('горизонтальный выход за экран')
      const nodes = [...slide.querySelectorAll('h1,h2,h3,p,li,blockquote')].filter(e=>e.getClientRects().length)
      if (nodes.some(e => e.scrollWidth>e.clientWidth+2 && e.clientWidth)) issues.push('проверь ширину текста')
      if (nodes.some(e => e.getBoundingClientRect().bottom > innerHeight+2)) issues.push('текст ниже первого экрана')
      if (nodes.some(e => e.textContent.trim().length>35 && parseFloat(getComputedStyle(e).fontSize)<14)) issues.push('текст мельче 14 px')
      const buttons = [...document.querySelectorAll('nav button')].map(e=>e.getBoundingClientRect())
      if (buttons.length===2 && Math.abs(buttons[0].top-buttons[1].top)>8) issues.push('кнопки на разных строках')
      return issues
    })
    for (const issue of info) note(issue,i+1)
    const file = width+'-'+(i+1)+'.png'
    await page.screenshot({path:file, animations:'disabled'})
    frames.push(file)
  }
  await ctx.close()
  return {width,frames,notes:[...notes].map(([issue, ids]) => issue + (ids.length ? ' (' + (ids.length===count?'все':ids.join(', ')) + ')' : ''))}
}
;(async()=>{
  const browser = await chromium.launch({executablePath:process.argv[2],chromiumSandbox:true})
  try {
    const results = []
    for (const size of [[1440,900],[390,844]]) results.push(await capture(browser,...size))
    console.log(JSON.stringify(results))
  } finally {await browser.close()}
})().catch(e=>{console.error(e.message);process.exitCode=1})
