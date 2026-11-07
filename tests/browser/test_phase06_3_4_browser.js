/**
 * Playwright Acceptance Suite for SALAAR Phase 06.3.4:
 * Production Proof, Presentation Download Verification & Deliverable Integrity.
 */
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const SCREENSHOT_DIR = 'C:/Users/mkstu/.gemini/antigravity/brain/ce26a87a-d3f9-433c-aade-f0f7a2fa302b/browser_verification';
if (!fs.existsSync(SCREENSHOT_DIR)) {
  fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
}

const FIXTURES_DIR = 'D:/salaardev/salaar-agent-wall/salaar/tests/fixtures/images';

async function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

async function runPhase0634BrowserSuite() {
  console.log('=== STARTING SALAAR PHASE 06.3.4 PLAYWRIGHT PRODUCTION PROOF SUITE ===');
  const browser = await chromium.launch({
    channel: 'msedge',
    headless: true,
  });

  try {
    const context = await browser.newContext({
      viewport: { width: 1440, height: 900 },
      acceptDownloads: true,
    });
    const page = await context.newPage();
    page.on('console', msg => console.log('  [Browser Log]:', msg.text()));
    page.on('pageerror', err => console.log('  [Browser PageError]:', err.message));

    // 0. Sign in as demo founder
    console.log('[Step 0] Logging in as demo founder...');
    await page.goto('http://localhost:3000/login.html', { waitUntil: 'domcontentloaded' });
    await page.waitForSelector('#email', { timeout: 8000 });
    await page.fill('#email', 'demo@salaar.local');
    await page.fill('#password', 'demo-password-123');
    await Promise.all([
      page.waitForNavigation({ timeout: 15000 }).catch(() => {}),
      page.click('#login-submit'),
    ]);
    if (!page.url().includes('index.html') && page.url() !== 'http://localhost:3000/') {
      await page.goto('http://localhost:3000/index.html', { waitUntil: 'domcontentloaded' });
    }
    await page.waitForSelector('#input', { timeout: 10000 });
    console.log('  -> Authenticated successfully.');

    // 1. Stage the two real SALAAR brand posters
    console.log('[Step 1] Staging the two canonical brand posters: salaar_brand_vision.png & salaar_brand_window.png...');
    const fileInput = await page.$('#file-input');
    await fileInput.setInputFiles([
      path.join(FIXTURES_DIR, 'salaar_brand_vision.png'),
      path.join(FIXTURES_DIR, 'salaar_brand_window.png'),
    ]);

    await page.waitForFunction(() => document.querySelectorAll('.attachment.ready').length >= 2, { timeout: 10000 });
    await sleep(600);
    const count = await page.$$eval('.attachment', chips => chips.length);
    console.log(`  -> Staged ${count} attachments with visual thumbnails.`);
    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'phase06_3_4_01_brand_posters_staged.png') });
    console.log('  -> Saved phase06_3_4_01_brand_posters_staged.png');

    // 2. Submit user request: "Generate a pitch deck for this"
    console.log('[Step 2] Submitting request: "Generate a pitch deck for this"');
    await page.fill('#input', 'Generate a pitch deck for this');
    await page.click('#send');

    await sleep(1000);
    console.log('  -> Waiting for presentation generation & Critic verification...');
    await page.waitForSelector('.msg.assistant[aria-busy="false"]', { timeout: 35000 });
    await sleep(2000);

    const assistantHtml = await page.$eval('.msg.assistant', el => el.innerHTML);
    console.log('  -> Assistant HTML:\n', assistantHtml.slice(0, 500));

    // 3. Inspect deliverable card & slide outline
    const cardInfo = await page.evaluate(() => {
      const card = document.querySelector('.deliverable-card');
      if (!card) return null;
      const title = card.querySelector('span[style*="font-weight:700"]')?.innerText || '';
      const outlineItems = Array.from(card.querySelectorAll('li')).map(li => li.innerText);
      const downloadBtn = card.querySelector('a[download]');
      return {
        title,
        outlineItems,
        downloadHref: downloadBtn?.getAttribute('href'),
        downloadFilename: downloadBtn?.getAttribute('download'),
      };
    });

    console.log('  -> Card Info:', JSON.stringify(cardInfo, null, 2));
    if (!cardInfo) {
      throw new Error('FAIL: Deliverable card was not rendered!');
    }

    const outlineText = cardInfo.outlineItems.join(' ').toLowerCase();
    console.log('  -> Checking outline for brand grounding vs hallucinations...');
    if (outlineText.includes('food delivery') || outlineText.includes('swiggy') || outlineText.includes('gachibowli')) {
      throw new Error('FAIL: Hallucinated Hyderabad food delivery found in pitch deck outline!');
    }
    console.log('  -> Verified: Zero hallucinated food-delivery or Gachibowli claims!');

    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'phase06_3_4_02_grounded_deck_deliverable.png') });
    console.log('  -> Saved phase06_3_4_02_grounded_deck_deliverable.png');

    // 4. Test actual file download by clicking the button
    console.log('[Step 4] Triggering PowerPoint download via UI button click...');
    const [download] = await Promise.all([
      page.waitForEvent('download', { timeout: 15000 }),
      page.click('.deliverable-card a[download]'),
    ]);

    const suggestedFilename = download.suggestedFilename();
    console.log(`  -> Download initiated: ${suggestedFilename}`);
    const downloadPath = path.join(SCREENSHOT_DIR, suggestedFilename);
    await download.saveAs(downloadPath);

    const stats = fs.statSync(downloadPath);
    console.log(`  -> Downloaded file saved (${stats.size} bytes).`);
    if (stats.size < 5000) {
      throw new Error(`FAIL: Downloaded file too small (${stats.size} bytes)`);
    }

    // Verify zip header for .pptx (PK\x03\x04)
    const buffer = fs.readFileSync(downloadPath);
    const isPptx = buffer[0] === 0x50 && buffer[1] === 0x4B && buffer[2] === 0x03 && buffer[3] === 0x04;
    console.log(`  -> PPTX PK Binary Signature Verified: ${isPptx}`);
    if (!isPptx) {
      throw new Error('FAIL: Downloaded file does not have valid PPTX PK signature!');
    }

    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'phase06_3_4_03_download_verified.png') });
    console.log('  -> Saved phase06_3_4_03_download_verified.png');

    console.log('=== PHASE 06.3.4 PLAYWRIGHT PRODUCTION PROOF COMPLETED SUCCESSFULLY ===');
  } catch (err) {
    console.error('Browser Test Error:', err);
    process.exit(1);
  } finally {
    await browser.close();
  }
}

runPhase0634BrowserSuite();
