/**
 * Phase 06.3.7.3: Independent Live-Output Reconciliation & Evidence Integrity Audit
 * Live Browser Verification via Playwright
 */
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const SCREENSHOT_DIR = 'C:/Users/mkstu/.gemini/antigravity/brain/ce26a87a-d3f9-433c-aade-f0f7a2fa302b/browser_verification/phase06_3_7_3';
if (!fs.existsSync(SCREENSHOT_DIR)) {
  fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
}

const scenarios = [
  {
    id: 1,
    name: "bakery_thrissur_kerala",
    city: "Thrissur",
    state: "Kerala",
    budget: 700000,
    prompt: "I want to start a small bakery in Thrissur, Kerala, with a budget of ₹7 lakh. Give me a practical 90-day launch plan, including setup costs, working capital, monthly expenses, break-even analysis and regulatory considerations."
  },
  {
    id: 2,
    name: "tea_stall_nizamabad_telangana",
    city: "Nizamabad",
    state: "Telangana",
    budget: 90000,
    prompt: "I want to start a tea stall in Nizamabad, Telangana, with a budget of ₹90,000. Give me a practical 90-day plan, including cart setup, inventory, pricing, daily sales targets, monthly expenses and working capital."
  },
  {
    id: 3,
    name: "tailoring_unit_bhagalpur_bihar",
    city: "Bhagalpur",
    state: "Bihar",
    budget: 350000,
    prompt: "I want to start a small tailoring unit in Bhagalpur, Bihar, with a budget of ₹3.5 lakh. Give me a practical 90-day plan covering machinery, staff, materials, operating costs, customer acquisition and financial projections."
  },
  {
    id: 4,
    name: "hydroponic_farm_nashik_maharashtra",
    city: "Nashik",
    state: "Maharashtra",
    budget: 1000000,
    prompt: "I want to start a commercial hydroponic farm in Nashik with a budget of ₹10 lakh. Give me a practical 90-day plan covering growing equipment, polyhouse lease, nutrient stock, monthly operating burn, runway and regulatory compliance."
  },
  {
    id: 5,
    name: "ev_rental_kiosk_mysuru_karnataka",
    city: "Mysuru",
    state: "Karnataka",
    budget: 500000,
    prompt: "I want to set up an electric 2-wheeler rental kiosk near Mysuru transit hubs with a budget of ₹5 lakh. Give me a practical 90-day launch plan covering EV fleet, charging/battery swap deposit, operating burn, and transport permits."
  },
  {
    id: 6,
    name: "handloom_weaving_pochampally_telangana",
    city: "Pochampally",
    state: "Telangana",
    budget: 400000,
    prompt: "I want to establish a small handloom weaving unit in Pochampally with a budget of ₹4 lakh. Give me a practical 90-day plan covering traditional looms, raw silk yarn inventory, master weaver compensation, and local approvals."
  }
];

async function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

async function run() {
  console.log('=== PHASE 06.3.7.3: LIVE BROWSER RECONCILIATION & EVIDENCE INTEGRITY AUDIT ===');
  const browser = await chromium.launch({
    channel: 'msedge',
    headless: true,
  });

  const context = await browser.newContext({
    viewport: { width: 1440, height: 900 },
  });
  const page = await context.newPage();

  // 1. Authenticate
  console.log('[Auth] Logging into SALAAR Command Centre...');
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

  for (const s of scenarios) {
    console.log(`\n--------------------------------------------------`);
    console.log(`[Scenario ${s.id}] ${s.name}`);
    console.log(`Prompt: "${s.prompt}"`);

    // Reset conversation
    const newChatBtn = await page.$('#new-chat, button:has-text("New conversation"), .new-chat');
    if (newChatBtn) {
      await newChatBtn.click();
      await sleep(1500);
    }

    // Submit prompt
    await page.fill('#input', s.prompt);
    await page.click('#send');

    // Wait for streaming completion
    console.log('  -> Waiting for Sarvam-105B generation and agents...');
    await sleep(3000);

    // Wait until assistant message appears and is not busy
    await page.waitForFunction(() => {
      const msgs = document.querySelectorAll('.msg.assistant');
      if (!msgs.length) return false;
      const last = msgs[msgs.length - 1];
      const text = last.innerText.trim();
      // Check that it has finished streaming (status indicator is idle or text is long enough)
      return text.length > 300 && last.getAttribute('aria-busy') !== 'true';
    }, { timeout: 65000 }).catch(e => console.log('  -> Wait timeout / completed check'));

    await sleep(2500);

    // Capture screenshot
    const screenshotPath = path.join(SCREENSHOT_DIR, `unseen_0${s.id}_${s.name}.png`);
    await page.screenshot({ path: screenshotPath, fullPage: true });
    console.log(`  -> Screenshot saved: ${screenshotPath}`);

    // Extract DOM response
    const evaluation = await page.evaluate(() => {
      const assistantMsgs = document.querySelectorAll('.msg.assistant');
      let assistantText = "";
      if (assistantMsgs.length > 0) {
        assistantText = assistantMsgs[assistantMsgs.length - 1].innerText.trim();
      }

      // Check for tables
      const tables = [];
      const tableEls = document.querySelectorAll('.msg.assistant table');
      tableEls.forEach(tbl => {
        const rows = [];
        tbl.querySelectorAll('tr').forEach(tr => {
          const cells = Array.from(tr.querySelectorAll('th, td')).map(td => td.innerText.trim());
          if (cells.length) rows.push(cells);
        });
        if (rows.length) tables.push(rows);
      });

      // Check deliverables
      const deliverableCards = Array.from(document.querySelectorAll('.deliverable-card')).map(card => card.innerText.trim());

      // Check badges / citations / warnings
      const badges = Array.from(document.querySelectorAll('.badge, .status-pill, .badge-warning, .badge-danger, .badge-critic')).map(b => b.innerText.trim());

      return {
        assistantText,
        textLength: assistantText.length,
        tablesCount: tables.length,
        tables,
        deliverableCards,
        badges
      };
    });

    console.log(`  -> Response text length: ${evaluation.textLength} chars`);
    console.log(`  -> Tables extracted: ${evaluation.tablesCount}`);
    console.log(`  -> Deliverables: ${evaluation.deliverableCards.length}`);

    results.push({
      id: s.id,
      name: s.name,
      city: s.city,
      state: s.state,
      budget: s.budget,
      prompt: s.prompt,
      screenshot: screenshotPath,
      assistantText: evaluation.assistantText,
      tablesCount: evaluation.tablesCount,
      tables: evaluation.tables,
      deliverables: evaluation.deliverableCards,
      badges: evaluation.badges
    });
  }

  const resultsPath = path.join(SCREENSHOT_DIR, 'results.json');
  fs.writeFileSync(resultsPath, JSON.stringify(results, null, 2), 'utf-8');
  console.log(`\n=== All ${results.length} scenarios executed successfully. Results written to ${resultsPath} ===`);

  await browser.close();
}

run().catch(err => {
  console.error('Fatal execution error in browser test:', err);
  process.exit(1);
});
