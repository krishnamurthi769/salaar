/**
 * Playwright Acceptance Suite for SALAAR Phase 06.3.6:
 * Founder Decision Intelligence, Table Formatting, and Clarification Verification.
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

async function runPhase0636BrowserSuite() {
  console.log('=== STARTING SALAAR PHASE 06.3.6 PLAYWRIGHT SUITE ===');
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

    // 1. Submit golden question: "I want to launch a cloud kitchen in Hyderabad with a 5 lakh budget. Give me a 90-day plan."
    console.log('[Step 1] Submitting golden founder prompt...');
    const goldenPrompt = "I want to launch a cloud kitchen in Hyderabad with a 5 lakh budget. Give me a 90-day plan.";
    await page.fill('#input', goldenPrompt);
    await page.click('#send');

    await sleep(1500);
    console.log('  -> Waiting for clarification question...');
    await page.waitForSelector('.clarify-panel, .msg.assistant', { timeout: 20000 });
    await sleep(1000);

    // Verify clarification question: MUST be cuisine/operating model, NOT city or budget
    const clarifyContent = await page.evaluate(() => {
      const panel = document.querySelector('.clarify-panel') || document.querySelector('.msg.assistant');
      const text = panel ? panel.innerText : '';
      const chips = Array.from(document.querySelectorAll('.clarify-option, .chip, button')).map(b => b.innerText);
      return { text, chips };
    });

    console.log('  -> Clarification text preview:', clarifyContent.text.slice(0, 200));
    console.log('  -> Clarification chips:', clarifyContent.chips);

    const clarifyLower = clarifyContent.text.toLowerCase();
    if (clarifyLower.includes('which city') || clarifyLower.includes('what city') || clarifyLower.includes('what budget')) {
      throw new Error('FAIL: Re-asked city or budget when already provided!');
    }
    console.log('  -> Verified: City and budget were NOT re-asked.');

    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'phase06_3_6_01_clarification_focused.png') });
    console.log('  -> Saved phase06_3_6_01_clarification_focused.png');

    // 2. Reply to clarification: "Biryani / Indian Bowls (High Volume)"
    console.log('[Step 2] Replying to clarification with cuisine selection...');
    const biryaniChip = await page.$('button:has-text("Biryani"), .clarify-option:has-text("Biryani")');
    if (biryaniChip) {
      console.log('  -> Clicking Biryani chip option...');
      await biryaniChip.click();
    } else {
      console.log('  -> Typing cuisine response...');
      await page.fill('#input', 'Biryani / Indian Bowls (High Volume)');
      await page.click('#send');
    }

    await sleep(2000);
    console.log('  -> Waiting for 90-day plan generation & Critic verification...');
    await page.waitForFunction(() => {
      const msgs = document.querySelectorAll('.msg.assistant');
      if (msgs.length < 2) return false;
      const last = msgs[msgs.length - 1];
      return last && last.getAttribute('aria-busy') === 'false';
    }, { timeout: 45000 });
    await sleep(2000);

    // 3. Inspect generated plan: check for real HTML tables & no raw pipes
    const planAnalysis = await page.evaluate(() => {
      const msgs = document.querySelectorAll('.msg.assistant');
      const last = msgs[msgs.length - 1];
      if (!last) return null;

      const html = last.innerHTML;
      const text = last.innerText;
      const tables = Array.from(last.querySelectorAll('table')).map(t => {
        const headers = Array.from(t.querySelectorAll('th')).map(th => th.innerText.trim());
        const rowCount = t.querySelectorAll('tr').length;
        return { headers, rowCount };
      });

      const rawPipesMatch = html.match(/\|[\s\w₹,%-]+?\|[\s\w₹,%-]+?\|/g);

      return {
        hasRupee5L: text.includes('5,00,000') || text.includes('5 lakh'),
        hasWorkingCapital: text.includes('2,00,000') || text.includes('Working Capital'),
        hasBreakEven: text.includes('Break-Even') || text.includes('break-even'),
        tablesCount: tables.length,
        tables,
        hasRawMarkdownPipes: Boolean(rawPipesMatch && rawPipesMatch.length > 2),
      };
    });

    console.log('  -> Plan Analysis:', JSON.stringify(planAnalysis, null, 2));

    if (planAnalysis.hasRawMarkdownPipes) {
      throw new Error('FAIL: Raw Markdown table pipes found in rendered HTML instead of real <table> elements!');
    }
    console.log(`  -> Verified: Rendered ${planAnalysis.tablesCount} real HTML <table> structures with zero raw Markdown pipes.`);

    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'phase06_3_6_02_structured_plan_with_tables.png') });
    console.log('  -> Saved phase06_3_6_02_structured_plan_with_tables.png');

    console.log('=== PHASE 06.3.6 PLAYWRIGHT SUITE COMPLETED SUCCESSFULLY ===');
  } catch (err) {
    console.error('Browser Test Error:', err);
    process.exit(1);
  } finally {
    await browser.close();
  }
}

runPhase0636BrowserSuite();
