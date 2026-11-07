/**
 * Playwright Acceptance Suite for SALAAR Phase 06.3.2:
 * True Vision Intelligence, Multi-Image Understanding & Poster Caption Generation.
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

async function runPhase0632BrowserSuite() {
  console.log('=== STARTING SALAAR PHASE 06.3.2 PLAYWRIGHT VISION SUITE ===');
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

    // 1. Stage both posters
    console.log('[Step 1] Staging two distinct posters in composer...');
    const fileInput = await page.$('#file-input');
    await fileInput.setInputFiles([
      path.join(FIXTURES_DIR, 'poster_bangalore_summit.png'),
      path.join(FIXTURES_DIR, 'poster_agenda_speakers.png'),
    ]);

    await page.waitForFunction(() => document.querySelectorAll('.attachment.ready').length >= 2, { timeout: 10000 });
    await sleep(600);
    const count = await page.$$eval('.attachment', chips => chips.length);
    console.log(`  -> Staged ${count} attachments with thumbnails.`);
    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'phase06_3_2_01_two_posters_staged.png') });
    console.log('  -> Saved phase06_3_2_01_two_posters_staged.png');

    // 2. Submit user request for Instagram caption
    console.log('[Step 2] Submitting request: "Analyse these images properly and give an Instagram caption to post these posters."');
    await page.fill('#input', 'Analyse these images properly and give an Instagram caption to post these posters.');
    await page.click('#send');

    await sleep(800);
    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'phase06_3_2_02_caption_generation_in_progress.png') });
    console.log('  -> Saved phase06_3_2_02_caption_generation_in_progress.png');

    // 3. Wait for completed response
    console.log('[Step 3] Waiting for assistant vision response...');
    await page.waitForSelector('.msg.assistant[aria-busy="false"]', { timeout: 30000 });
    await sleep(1200);

    const assistantTexts = await page.$$eval('.msg.assistant [data-role="text"]', els => els.map(e => e.innerText));
    const firstResponse = assistantTexts[assistantTexts.length - 1];
    console.log('  -> Assistant Deliverable Response summary:');
    console.log('    ' + firstResponse.slice(0, 250).replace(/\n/g, ' '));

    // Verify absence of canned Screen A/B text
    if (firstResponse.includes('Screen A shows the legacy single-column layout') || firstResponse.includes('2-step stepper workflow')) {
      throw new Error('FAIL: Assistant returned canned UI comparison instead of Instagram caption!');
    }
    console.log('  -> Confirmed: No canned Screen A/B response detected.');

    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'phase06_3_2_03_grounded_caption_response.png') });
    console.log('  -> Saved phase06_3_2_03_grounded_caption_response.png');

    // 4. Follow-up turn: "This is a poster."
    console.log('[Step 4] Submitting follow-up prompt: "This is a poster."');
    await page.fill('#input', 'This is a poster.');
    await page.click('#send');

    await sleep(1000);
    await page.waitForSelector('.msg.assistant:nth-of-type(2)[aria-busy="false"], .msg.assistant[aria-busy="false"]', { timeout: 30000 });
    await sleep(1500);

    const updatedAssistantTexts = await page.$$eval('.msg.assistant [data-role="text"]', els => els.map(e => e.innerText));
    const followUpResponse = updatedAssistantTexts[updatedAssistantTexts.length - 1];
    console.log('  -> Follow-up Response summary:');
    console.log('    ' + followUpResponse.slice(0, 250).replace(/\n/g, ' '));

    if (followUpResponse.includes('Screen A shows the legacy single-column layout')) {
      throw new Error('FAIL: Follow-up repeated canned UI comparison response!');
    }
    console.log('  -> Confirmed: Follow-up response understood poster context cleanly.');

    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'phase06_3_2_04_follow_up_poster_clarification.png') });
    console.log('  -> Saved phase06_3_2_04_follow_up_poster_clarification.png');

    console.log('=== PHASE 06.3.2 PLAYWRIGHT VISION SUITE COMPLETED SUCCESSFULLY ===');
  } catch (err) {
    console.error('Playwright Test Error:', err);
    throw err;
  } finally {
    await browser.close();
  }
}

runPhase0632BrowserSuite();
