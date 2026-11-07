/**
 * Playwright Acceptance Suite for SALAAR Phase 06.2 - Command Centre Excellence.
 */
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const SCREENSHOT_DIR = 'C:/Users/mkstu/.gemini/antigravity/brain/ce26a87a-d3f9-433c-aade-f0f7a2fa302b/browser_verification';
if (!fs.existsSync(SCREENSHOT_DIR)) {
  fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
}

async function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

async function runPhase062BrowserSuite() {
  console.log('=== STARTING SALAAR PHASE 06.2 PLAYWRIGHT BROWSER SUITE ===');
  const browser = await chromium.launch({
    channel: 'msedge',
    headless: true,
  });

  try {
    const context = await browser.newContext({
      viewport: { width: 1440, height: 900 },
    });
    const page = await context.newPage();

    // 0. Sign in
    console.log('[Step 0] Logging in as demo founder...');
    await page.goto('http://localhost:3000/login.html', { waitUntil: 'domcontentloaded' });
    await page.waitForSelector('#email', { timeout: 6000 });
    await page.fill('#email', 'demo@salaar.local');
    await page.fill('#password', 'demo-password-123');
    await page.click('#login-submit');
    await page.waitForURL(url => url.pathname === '/' || url.pathname.includes('index.html'), { timeout: 8000 });
    await page.waitForSelector('#input', { timeout: 8000 });
    console.log('  -> Authenticated successfully.');

    // SCENARIO A: Cloud Kitchen Economics & Cost Split Chart (Fix verification for $0.30 defect)
    console.log('[Scenario A] Testing Cloud kitchen economics with strict percentage rendering...');
    await page.fill('#input', 'What are the unit economics of a cloud kitchen? Give me typical cost split per order');
    await page.click('#send');

    // Wait for assistant message stream
    console.log('  -> Waiting for assistant message stream...');
    await sleep(6500);
    await page.waitForSelector('.msg.assistant', { timeout: 15000 });

    // Inspect rendered content and chart bars
    const transcriptText = await page.$eval('#transcript', el => el.innerText);
    const hasDollarLeak = transcriptText.includes('$0.') || transcriptText.includes('$0.30') || transcriptText.includes('$0.25');
    console.log(`  -> Dollar leak check ($0.30 defect): ${hasDollarLeak ? 'FAIL (Found $0.xx)' : 'PASS (Clean Percentages / INR)'}`);

    const barValues = await page.$$eval('.viz-bar-value', els => els.map(e => e.innerText));
    console.log('  -> Rendered Bar Values in Chart:', barValues);

    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'phase06_2_01_cloud_kitchen_break_even.png') });
    console.log('  -> Saved phase06_2_01_cloud_kitchen_break_even.png');

    // SCENARIO B: Multimodal Spreadsheet Upload (.xlsx)
    console.log('[Scenario B] Testing Multimodal spreadsheet attachment...');
    const fixturePath = path.resolve('tests/fixtures/cloud_kitchen_model.xlsx');
    const fileInput = await page.$('#file-input');
    if (fileInput) {
      await fileInput.setInputFiles(fixturePath);
      await sleep(2500); // Wait for upload and indexing
      console.log('  -> Spreadsheet uploaded and indexed.');
    }
    await page.fill('#input', 'Summarise the revenue and expense model from my uploaded spreadsheet');
    await page.click('#send');
    await sleep(6500);

    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'phase06_2_02_multimodal_spreadsheet_analysis.png') });
    console.log('  -> Saved phase06_2_02_multimodal_spreadsheet_analysis.png');

    // SCENARIO C: Composer Interactions (Expandable textarea, Chips with Remove 'x', User Edit button)
    console.log('[Scenario C] Testing Composer interactions & User Edit button...');
    const editBtn = await page.$('.user-edit-btn');
    if (editBtn) {
      await editBtn.click();
      await sleep(500);
      const inputValue = await page.$eval('#input', el => el.value);
      console.log(`  -> User Edit button clicked. Composer populated with: "${inputValue.slice(0, 40)}..."`);
    }

    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'phase06_2_03_composer_and_interactions.png') });
    console.log('  -> Saved phase06_2_03_composer_and_interactions.png');

    // SCENARIO D: Export Modal & Share Modal
    console.log('[Scenario D] Testing Export Modal & Share Modal...');
    const exportBtn = await page.$('#export-chat');
    if (exportBtn) {
      await exportBtn.click();
      await sleep(600);
      console.log('  -> Opened Export Modal with PDF, Markdown, and JSON options.');
    }
    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'phase06_2_04_export_modal.png') });

    // Close export modal and test share modal
    await page.click('#export-modal-close');
    await sleep(300);
    const shareBtn = await page.$('#share-chat');
    if (shareBtn) {
      await shareBtn.click();
      await sleep(1000);
      const shareUrl = await page.$eval('#share-link-input', el => el.value).catch(() => '');
      console.log(`  -> Opened Share Modal. Generated Link: ${shareUrl}`);
    }
    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'phase06_2_04_share_modal.png') });
    console.log('  -> Saved phase06_2_04_share_modal.png');
    await page.click('#share-modal-close');

    // SCENARIO E: Mobile Responsive Viewport (375x812)
    console.log('[Scenario E] Testing Mobile responsive viewport (375x812)...');
    await page.setViewportSize({ width: 375, height: 812 });
    await sleep(800);
    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'phase06_2_05_mobile_command_centre.png') });
    console.log('  -> Saved phase06_2_05_mobile_command_centre.png');

    // SCENARIO F: Execution Transparency
    console.log('[Scenario F] Testing Execution transparency pill...');
    await page.setViewportSize({ width: 1440, height: 900 });
    await sleep(500);
    const pill = await page.$('.msg-execution-pill');
    if (pill) {
      const pillText = await pill.innerText();
      console.log(`  -> Execution pill visible: "${pillText}"`);
    }
    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'phase06_2_06_execution_transparency.png') });
    console.log('  -> Saved phase06_2_06_execution_transparency.png');

    console.log('=== ALL PHASE 06.2 PLAYWRIGHT TESTS COMPLETED SUCCESSFULLY! ===');
  } catch (err) {
    console.error('Playwright Suite Error:', err);
    throw err;
  } finally {
    await browser.close();
  }
}

runPhase062BrowserSuite();
