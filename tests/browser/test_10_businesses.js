/**
 * Test 10 Diverse Businesses through SALAAR Live Command Centre
 */
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const SCREENSHOT_DIR = 'C:/Users/mkstu/.gemini/antigravity/brain/ce26a87a-d3f9-433c-aade-f0f7a2fa302b/browser_verification/ten_businesses';
if (!fs.existsSync(SCREENSHOT_DIR)) {
  fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
}

const businesses = [
  { id: 1, name: "tea_stall_warangal", prompt: "I want to start a tea stall in Warangal with a ₹80,000 budget. Give me a 90-day plan." },
  { id: 2, name: "tailoring_unit_tiruppur", prompt: "I want to launch a tailoring unit in Tiruppur with a ₹3 lakh budget. Give me a 90-day plan." },
  { id: 3, name: "d2c_skincare_brand", prompt: "I want to start a D2C skincare brand with a ₹15 lakh budget. Give me a 90-day plan." },
  { id: 4, name: "tuition_centre_patna", prompt: "I want to start a tuition centre in Patna with a ₹2 lakh budget. Give me a 90-day plan." },
  { id: 5, name: "cloud_kitchen_bengaluru", prompt: "I want to open a cloud kitchen in Bengaluru with a ₹25 lakh budget. Give me a 90-day plan." },
  { id: 6, name: "bike_service_garage", prompt: "I want to start a bike service garage with a ₹8 lakh budget. Give me a 90-day plan." },
  { id: 7, name: "saree_shop_kanchipuram", prompt: "I want to open a saree shop in Kanchipuram with a ₹12 lakh budget. Give me a 90-day plan." },
  { id: 8, name: "mobile_repair_kiosk", prompt: "I want to start a mobile repair kiosk with a ₹1.5 lakh budget. Give me a 90-day plan." },
  { id: 9, name: "small_bakery_kochi", prompt: "I want to open a small bakery in Kochi with a ₹6 lakh budget. Give me a 90-day plan." },
  { id: 10, name: "freelancer_agency", prompt: "I want to transition from a freelancer to an agency with a ₹1 lakh budget. Give me a 90-day plan." },
];

async function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

async function run() {
  console.log('=== TESTING 10 BUSINESSES THROUGH SALAAR ===');
  const browser = await chromium.launch({
    channel: 'msedge',
    headless: true,
  });

  const context = await browser.newContext({
    viewport: { width: 1440, height: 900 },
  });
  const page = await context.newPage();

  // Login
  console.log('[Auth] Logging in...');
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

  const results = [];

  for (const b of businesses) {
    console.log(`\n--------------------------------------------------`);
    console.log(`[Business ${b.id}] ${b.name}`);
    console.log(`Prompt: "${b.prompt}"`);

    // Click "New conversation" if available to start fresh
    const newChatBtn = await page.$('#new-chat, button:has-text("New conversation"), .new-chat');
    if (newChatBtn) {
      await newChatBtn.click();
      await sleep(1000);
    }

    // Submit prompt
    await page.fill('#input', b.prompt);
    await page.click('#send');

    // Wait for response or clarify
    await sleep(2500);
    await page.waitForFunction(() => {
      const msgs = document.querySelectorAll('.msg.assistant, .clarify-panel');
      if (!msgs.length) return false;
      const last = msgs[msgs.length - 1];
      return last && last.getAttribute('aria-busy') !== 'true';
    }, { timeout: 30000 }).catch(e => console.log('  -> Wait timeout / completed'));

    await sleep(1000);

    // Capture screenshot
    const shotPath = path.join(SCREENSHOT_DIR, `biz_${String(b.id).padStart(2, '0')}_${b.name}.png`);
    await page.screenshot({ path: shotPath, fullPage: false });
    console.log(`  -> Screenshot saved: ${shotPath}`);

    // Inspect the response
    const data = await page.evaluate(() => {
      const clarifyPanel = document.querySelector('.clarify-panel');
      const assistantMsgs = Array.from(document.querySelectorAll('.msg.assistant'));
      const lastAssistant = assistantMsgs.length ? assistantMsgs[assistantMsgs.length - 1] : null;

      const isClarify = !!clarifyPanel;
      const clarifyText = clarifyPanel ? clarifyPanel.innerText : '';
      const assistantText = lastAssistant ? lastAssistant.innerText : '';

      // Extract tables
      const tables = Array.from(document.querySelectorAll('table')).map(t => {
        const rows = Array.from(t.querySelectorAll('tr')).map(r =>
          Array.from(r.querySelectorAll('th, td')).map(c => c.innerText.trim())
        );
        return rows;
      });

      return {
        isClarify,
        clarifyText: clarifyText.slice(0, 500),
        assistantText: assistantText.slice(0, 1500),
        tablesCount: tables.length,
        tables,
      };
    });

    results.push({
      id: b.id,
      name: b.name,
      prompt: b.prompt,
      screenshot: shotPath,
      isClarify: data.isClarify,
      clarifyText: data.clarifyText,
      assistantText: data.assistantText,
      tablesCount: data.tablesCount,
      tables: data.tables,
    });

    console.log(`  -> Is Clarification: ${data.isClarify}`);
    if (data.isClarify) {
      console.log(`  -> Clarification text: ${data.clarifyText.split('\n')[0]}`);
    } else {
      console.log(`  -> Assistant response preview: ${data.assistantText.slice(0, 200).replace(/\n/g, ' ')}...`);
      console.log(`  -> Tables count: ${data.tablesCount}`);
    }
  }

  const resultsPath = path.join(SCREENSHOT_DIR, 'results.json');
  fs.writeFileSync(resultsPath, JSON.stringify(results, null, 2));
  console.log(`\n=== COMPLETED. Results written to ${resultsPath} ===`);

  await browser.close();
}

run().catch(err => {
  console.error('FATAL ERROR:', err);
  process.exit(1);
});
