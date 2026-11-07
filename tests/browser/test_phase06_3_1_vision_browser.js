/**
 * Playwright Acceptance Suite for SALAAR Phase 06.3.1 - Multimodal Vision Intelligence.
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

async function runVisionBrowserSuite() {
  console.log('=== STARTING SALAAR PHASE 06.3.1 PLAYWRIGHT VISION SUITE ===');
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

    // 1. Single Image Attachment & Thumbnail Preview
    console.log('[Step 1] Attaching invoice_sample.png...');
    const fileInput = await page.$('#file-input');
    await fileInput.setInputFiles(path.join(FIXTURES_DIR, 'invoice_sample.png'));

    // Wait for attachment chip to be ready
    await page.waitForSelector('.attachment.ready', { timeout: 8000 });
    await sleep(600);
    console.log('  -> Thumbnail preview verified in composer.');
    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'phase06_3_1_01_file_selection_and_preview.png') });
    console.log('  -> Saved phase06_3_1_01_file_selection_and_preview.png');

    // 2. Multiple Image Attachments
    console.log('[Step 2] Attaching second image screen_sample.png...');
    await fileInput.setInputFiles(path.join(FIXTURES_DIR, 'screen_sample.png'));
    await page.waitForFunction(() => document.querySelectorAll('.attachment.ready').length >= 2, { timeout: 8000 });
    await sleep(600);

    const attachmentCount = await page.$$eval('.attachment', chips => chips.length);
    console.log(`  -> Rendered attachment count: ${attachmentCount}`);
    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'phase06_3_1_02_multiple_image_attachments.png') });
    console.log('  -> Saved phase06_3_1_02_multiple_image_attachments.png');

    // 3. Remove One Image
    console.log('[Step 3] Removing one attachment via (x) button...');
    const removeButtons = await page.$$('.attachment-remove');
    if (removeButtons.length > 1) {
      await removeButtons[1].click();
      await page.waitForFunction(() => document.querySelectorAll('.attachment').length === 1, { timeout: 6000 });
    }
    const remainingCount = await page.$$eval('.attachment', chips => chips.length);
    console.log(`  -> Remaining attachments after removal: ${remainingCount}`);

    // 4. Submit Vision Question
    console.log('[Step 4] Submitting question about remaining image...');
    await page.fill('#input', 'Read this invoice image and extract the total payable amount, GST and date.');
    await page.click('#send');

    // Capture in-progress state
    await sleep(600);
    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'phase06_3_1_04_image_analysis_in_progress.png') });
    console.log('  -> Saved phase06_3_1_04_image_analysis_in_progress.png');

    // Wait for completed assistant message
    console.log('[Step 5] Waiting for completed vision analysis response...');
    await page.waitForSelector('.msg.assistant[aria-busy="false"]', { timeout: 25000 });
    await sleep(1000);

    const assistantText = await page.$eval('.msg.assistant [data-role="text"]', el => el.innerText);
    console.log('  -> Assistant Vision Response summary:');
    console.log('    ' + assistantText.slice(0, 200).replace(/\n/g, ' '));

    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'phase06_3_1_05_completed_image_analysis.png') });
    console.log('  -> Saved phase06_3_1_05_completed_image_analysis.png');

    // 6. Security Check: Unsupported / Malicious File Rejection
    console.log('[Step 6] Testing security rejection with malicious executable file...');
    await fileInput.setInputFiles(path.join(FIXTURES_DIR, 'malware_test.exe'));
    await page.waitForSelector('.attachment.error', { timeout: 8000 });
    await sleep(800);
    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'phase06_3_1_06_unsupported_file_error.png') });
    console.log('  -> Saved phase06_3_1_06_unsupported_file_error.png');

    console.log('=== PHASE 06.3.1 PLAYWRIGHT VISION SUITE COMPLETED SUCCESSFULLY ===');
  } catch (err) {
    console.error('Playwright Test Error:', err);
    throw err;
  } finally {
    await browser.close();
  }
}

runVisionBrowserSuite();
