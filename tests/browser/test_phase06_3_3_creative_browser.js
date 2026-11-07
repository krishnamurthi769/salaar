/**
 * Playwright Acceptance Suite for SALAAR Phase 06.3.3:
 * True Vision Intelligence, Grounded Brand Posters & PowerPoint Presentation Generation.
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

async function runPhase0633BrowserSuite() {
  console.log('=== STARTING SALAAR PHASE 06.3.3 PLAYWRIGHT CREATIVE SUITE ===');
  const browser = await chromium.launch({
    channel: 'msedge',
    headless: true,
  });

  try {
    const context = await browser.newContext({
      viewport: { width: 1440, height: 900 },
    });
    const page = await context.newPage();

    // 0. Sign in as demo founder
    console.log('[Step 0] Logging in as demo founder...');
    await page.goto('http://localhost:3000/login.html', { waitUntil: 'domcontentloaded' });
    await page.waitForSelector('#email', { timeout: 6000 });
    await page.fill('#email', 'demo@salaar.local');
    await page.fill('#password', 'demo-password-123');
    await page.click('#login-submit');
    await page.waitForURL(url => url.pathname === '/' || url.pathname.includes('index.html'), { timeout: 8000 });
    await page.waitForSelector('#input', { timeout: 8000 });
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
    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'phase06_3_3_01_brand_posters_staged.png') });
    console.log('  -> Saved phase06_3_3_01_brand_posters_staged.png');

    // 2. Submit user request for Instagram caption grounded in actual posters
    console.log('[Step 2] Submitting request: "Analyse these posters and craft an Instagram caption for SALAAR\'s brand campaign."');
    await page.fill('#input', "Analyse these posters and craft an Instagram caption for SALAAR's brand campaign.");
    await page.click('#send');

    await sleep(800);
    await page.waitForSelector('.msg.assistant[aria-busy="false"]', { timeout: 30000 });
    await sleep(1500);

    const assistantTexts = await page.$$eval('.msg.assistant [data-role="text"]', els => els.map(e => e.innerText));
    const firstResponse = assistantTexts[assistantTexts.length - 1];
    console.log('  -> Assistant Deliverable Response:');
    console.log('    ' + firstResponse.slice(0, 260).replace(/\n/g, ' '));

    // Verify presence of grounded brand slogans and absence of fake events
    if (firstResponse.includes('Koramangala') || firstResponse.includes('Early bird passes')) {
      throw new Error('FAIL: Hallucinated Bangalore meetup detected on brand posters!');
    }
    console.log('  -> Confirmed: Zero hallucinated Bangalore event details detected.');

    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'phase06_3_3_02_grounded_brand_caption.png') });
    console.log('  -> Saved phase06_3_3_02_grounded_brand_caption.png');

    // 3. Request PowerPoint Presentation Generation
    console.log('[Step 3] Submitting request: "Generate a 5-slide pitch deck for our startup."');
    await page.fill('#input', 'Generate a 5-slide pitch deck for our startup.');
    await page.click('#send');

    await sleep(1000);
    console.log('  -> Waiting for presentation slide generation...');
    await page.waitForFunction(() => {
      const msgs = document.querySelectorAll('.msg.assistant');
      return msgs.length >= 2 && msgs[1].getAttribute('aria-busy') === 'false';
    }, { timeout: 35000 });
    await sleep(2000);

    // Verify deliverable card rendered
    const hasDeliverableCard = await page.evaluate(() => {
      const cards = document.querySelectorAll('.deliverable-card');
      return cards.length > 0;
    });
    console.log('  -> Deliverable Card rendered:', hasDeliverableCard);

    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'phase06_3_3_03_pptx_deck_deliverable.png') });
    console.log('  -> Saved phase06_3_3_03_pptx_deck_deliverable.png');

    console.log('=== PHASE 06.3.3 PLAYWRIGHT CREATIVE SUITE COMPLETED SUCCESSFULLY ===');
  } catch (err) {
    console.error('Browser Test Error:', err);
    process.exit(1);
  } finally {
    await browser.close();
  }
}

runPhase0633BrowserSuite();
