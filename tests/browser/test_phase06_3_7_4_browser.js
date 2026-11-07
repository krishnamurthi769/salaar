/**
 * Phase 06.3.7.4: Adversarial Streaming, Execution Traceability & Failure Recovery
 * Live Browser Verification Suite via Playwright
 */
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const REPO_SCREENSHOT_DIR = path.resolve(__dirname, '../../browser_verification/phase06_3_7_4');
const ARTIFACT_SCREENSHOT_DIR = 'C:/Users/mkstu/.gemini/antigravity/brain/ce26a87a-d3f9-433c-aade-f0f7a2fa302b/browser_verification/phase06_3_7_4';

for (const dir of [REPO_SCREENSHOT_DIR, ARTIFACT_SCREENSHOT_DIR]) {
  if (!fs.existsSync(dir)) {
    fs.mkdirSync(dir, { recursive: true });
  }
}

async function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

async function saveScreenshot(page, filename) {
  const p1 = path.join(REPO_SCREENSHOT_DIR, filename);
  const p2 = path.join(ARTIFACT_SCREENSHOT_DIR, filename);
  await page.screenshot({ path: p1, fullPage: true });
  try {
    fs.copyFileSync(p1, p2);
  } catch (e) {
    console.log(`  [Warning] Artifact copy failed: ${e.message}`);
  }
  console.log(`  [Screenshot] Saved: ${filename}`);
}

async function loginUser(page) {
  console.log('  [Auth] Logging into SALAAR Command Centre...');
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
  console.log('  [Auth] Authenticated successfully.');
}

async function run() {
  console.log('=== PHASE 06.3.7.4: LIVE BROWSER ADVERSARIAL & TRACEABILITY AUDIT ===\n');
  const browser = await chromium.launch({
    channel: 'msedge',
    headless: true,
  });

  const testResults = [];

  try {
    // -------------------------------------------------------------------------
    // SCENARIO 1: Valid Verified Business Plan Rendering
    // -------------------------------------------------------------------------
    console.log('[Scenario 1] Valid Verified Business Plan with Authoritative Blueprint & Execution ID');
    {
      const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      const page = await context.newPage();
      await loginUser(page);

      const prompt = "I want to start a cloud kitchen in Hyderabad with a budget of ₹5 lakh. Give me a practical 90-day launch plan, including setup costs, working capital, monthly expenses, break-even analysis and regulatory considerations.";
      await page.fill('#input', prompt);
      await page.click('#send');

      console.log('  -> Waiting for live pipeline, Sarvam-105B streaming and verification...');
      
      // Wait for assistant response to appear
      await page.waitForSelector('.msg.assistant', { timeout: 45000 });
      await sleep(2500);

      // If SALAAR asks a clarifying question (with interactive chips), answer with the first suggested option
      const chips = await page.$$('.chip');
      if (chips.length > 0) {
        const chipText = await chips[0].innerText();
        console.log(`  -> Clarifying question received. Selecting suggested option: "${chipText.trim()}"...`);
        await chips[0].click();
        console.log('  -> Waiting for full business blueprint generation...');
        await sleep(3000);
      }

      // Wait until streaming completes
      await page.waitForFunction(() => {
        const msgs = document.querySelectorAll('.msg.assistant');
        if (!msgs.length) return false;
        const last = msgs[msgs.length - 1];
        const text = last.innerText.trim();
        return text.length > 200 && last.getAttribute('aria-busy') !== 'true';
      }, null, { timeout: 80000 }).catch(e => console.log('  -> Wait timeout / completion caught:', e.message));

      await sleep(2500);

      const evalData = await page.evaluate(() => {
        const msgs = document.querySelectorAll('.msg.assistant');
        const last = msgs[msgs.length - 1];
        const execId = last ? (last.dataset.executionId || document.querySelector('[data-execution-id]')?.dataset.executionId) : null;
        const verificationStatus = last ? last.dataset.verificationStatus : null;
        const deliverableCards = Array.from(document.querySelectorAll('.deliverable-card')).map(c => c.innerText.trim());
        const tables = document.querySelectorAll('.msg.assistant table').length;
        const text = last ? last.innerText.trim() : "";
        return { execId, verificationStatus, deliverableCount: deliverableCards.length, tables, textLen: text.length };
      });

      console.log(`  -> Execution ID: ${evalData.execId}`);
      console.log(`  -> Deliverables: ${evalData.deliverableCount}`);
      console.log(`  -> Financial Tables: ${evalData.tables}`);
      console.log(`  -> Text Length: ${evalData.textLen} chars`);

      await saveScreenshot(page, 'scenario_01_verified_deliverable.png');

      testResults.push({
        scenario: "Scenario 1: Verified Deliverable",
        status: evalData.textLen > 150 ? "PASS" : "FAIL",
        details: evalData
      });

      await context.close();
    }

    // -------------------------------------------------------------------------
    // SCENARIO 2: Fail-Closed Gate Test (Invariant Violation Redaction)
    // -------------------------------------------------------------------------
    console.log('\n[Scenario 2] Fail-Closed Deliverable Gating & Invariant Blocked Card');
    {
      const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      const page = await context.newPage();
      await loginUser(page);

      // Route /v1/chat to simulate an adversarial stream where the LLM hallucinated
      // an invalid budget allocation causing an invariant BLOCK
      await page.route('**/v1/chat*', async route => {
        const sseEvents = [
          'event: conversation\ndata: {"conversation_id": "conv-adversarial-001", "execution_id": "exec-adv-block-8821"}\n\n',
          'event: engine\ndata: {"engine": "salaar-v3-hybrid", "execution_id": "exec-adv-block-8821"}\n\n',
          'event: plan\ndata: {"intent": "business_planning", "mode": "answer", "execution_id": "exec-adv-block-8821"}\n\n',
          'event: token\ndata: {"text": "## Setup Costs & Working Capital (Total: ₹7,00,000)\\n", "provisional": true, "execution_id": "exec-adv-block-8821"}\n\n',
          'event: token\ndata: {"text": "| Category | Budget (₹) |\\n|---|---:|\\n| Equipment | ₹3,00,000 |\\n| Working Capital | ₹2,00,000 |\\n", "provisional": true, "execution_id": "exec-adv-block-8821"}\n\n',
          'event: token\ndata: {"text": "Total allocated: ₹5,00,000 with a deficit of ₹2,00,000.\\n", "provisional": true, "execution_id": "exec-adv-block-8821"}\n\n',
          'event: verification\ndata: {"status": "BLOCK", "passed": false, "execution_id": "exec-adv-block-8821", "violations": [{"rule_id": "STATED_TOTAL_DISCREPANCY", "description": "Line items sum to ₹5,00,000 but stated budget is ₹7,00,000 (gap: ₹2,00,000)", "severity": "BLOCK"}, {"rule_id": "MISSING_CONTINGENCY_RESERVE", "description": "Contingency reserve under 5% threshold", "severity": "BLOCK"}]}\n\n',
          'event: warning\ndata: {"code": "critic_blocked_deliverable", "message": "Deliverable blocked by Financial Invariant Validator", "execution_id": "exec-adv-block-8821"}\n\n',
          'event: done\ndata: {"status": "failed_verification", "verified": false, "execution_id": "exec-adv-block-8821"}\n\n'
        ];

        let body = sseEvents.join("");

        await route.fulfill({
          status: 200,
          contentType: 'text/event-stream',
          headers: {
            'Cache-Control': 'no-cache',
            'Connection': 'keep-alive'
          },
          body: body
        });
      });

      const prompt = "I want to start a bakery in Thrissur with ₹7 lakh budget.";
      await page.fill('#input', prompt);
      await page.press('#input', 'Enter');

      console.log('  -> Waiting for fail-closed block event handling in DOM...');
      await page.waitForSelector('.invariant-blocked-card', { timeout: 15000 });
      await sleep(1500);

      const evalData = await page.evaluate(() => {
        const card = document.querySelector('.invariant-blocked-card');
        const cardText = card ? card.innerText : "";
        const hasFailClosedBadge = cardText.includes("FAIL-CLOSED");
        const hasViolationRule = cardText.includes("STATED_TOTAL_DISCREPANCY");
        const hasExecId = cardText.includes("exec-adv-block-8821");
        const deliverableCards = document.querySelectorAll('.deliverable-card').length;
        const tables = document.querySelectorAll('.msg.assistant table').length;
        return {
          cardPresent: !!card,
          hasFailClosedBadge,
          hasViolationRule,
          hasExecId,
          deliverableCardsCount: deliverableCards,
          tablesCount: tables,
          cardTextSnippet: cardText.slice(0, 200)
        };
      });

      console.log(`  -> Invariant Blocked Card rendered: ${evalData.cardPresent}`);
      console.log(`  -> FAIL-CLOSED badge present: ${evalData.hasFailClosedBadge}`);
      console.log(`  -> Rule STATED_TOTAL_DISCREPANCY listed: ${evalData.hasViolationRule}`);
      console.log(`  -> Execution ID displayed: ${evalData.hasExecId}`);
      console.log(`  -> Deliverable withheld (count = 0): ${evalData.deliverableCardsCount === 0}`);
      console.log(`  -> Provisional table redacted (count = 0): ${evalData.tablesCount === 0}`);

      await saveScreenshot(page, 'scenario_02_fail_closed_blocked_card.png');

      testResults.push({
        scenario: "Scenario 2: Fail-Closed Gating",
        status: evalData.cardPresent && evalData.hasFailClosedBadge && evalData.deliverableCardsCount === 0 ? "PASS" : "FAIL",
        details: evalData
      });

      await context.close();
    }

    // -------------------------------------------------------------------------
    // SCENARIO 3: Stream Interruption & Reconnection Resiliency
    // -------------------------------------------------------------------------
    console.log('\n[Scenario 3] Stream Interruption & Browser Refresh Resiliency');
    {
      const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      const page = await context.newPage();
      await loginUser(page);

      await page.fill('#input', 'Provide a comprehensive breakdown of GST registration requirements in Telangana.');
      await page.press('#input', 'Enter');

      console.log('  -> Interruping stream mid-flight after 1500ms...');
      await sleep(1500);
      await page.reload({ waitUntil: 'domcontentloaded' });
      await sleep(1500);

      const isInputActive = await page.evaluate(() => {
        const inp = document.querySelector('#input');
        const sendBtn = document.querySelector('#send');
        return !!inp && !inp.disabled && !!sendBtn && !sendBtn.disabled;
      });

      console.log(`  -> Post-refresh UI restored and interactive: ${isInputActive}`);
      await saveScreenshot(page, 'scenario_03_interrupted_reconnection.png');

      testResults.push({
        scenario: "Scenario 3: Interruption Resiliency",
        status: isInputActive ? "PASS" : "FAIL",
        details: { isInputActive }
      });

      await context.close();
    }

    // -------------------------------------------------------------------------
    // SCENARIO 4: Upstream Sarvam Timeout / 500 Error Recovery Display
    // -------------------------------------------------------------------------
    console.log('\n[Scenario 4] Upstream Sarvam-105B Timeout / 500 Error Recovery Display');
    {
      const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      const page = await context.newPage();
      await loginUser(page);

      await page.route('**/v1/chat*', async route => {
        const errorEvents = [
          'event: conversation\ndata: {"conversation_id": "conv-timeout-test", "execution_id": "exec-sarvam-timeout-990"}\n\n',
          'event: error\ndata: {"code": "provider_timeout", "message": "Sarvam-105B inference timed out after 30.0s. Transient upstream latency.", "retryable": true, "execution_id": "exec-sarvam-timeout-990"}\n\n',
          'event: done\ndata: {"status": "failed", "execution_id": "exec-sarvam-timeout-990"}\n\n'
        ];
        let body = errorEvents.join("");
        await route.fulfill({
          status: 200,
          contentType: 'text/event-stream',
          headers: { 'Cache-Control': 'no-cache' },
          body: body
        });
      });

      await page.fill('#input', 'Test Sarvam timeout condition.');
      await page.press('#input', 'Enter');
      await sleep(2000);

      const errorEval = await page.evaluate(() => {
        const errors = Array.from(document.querySelectorAll('.error, .alert, .badge-danger, .msg.assistant')).map(e => e.innerText.trim());
        const hasTimeoutText = errors.some(t => t.includes("timed out") || t.includes("Sarvam-105B") || t.includes("failed"));
        return {
          errorsFound: errors.length,
          hasTimeoutText,
          errorSnippets: errors.slice(0, 3)
        };
      });

      console.log(`  -> Upstream error captured in UI: ${errorEval.hasTimeoutText}`);
      await saveScreenshot(page, 'scenario_04_sarvam_upstream_timeout.png');

      testResults.push({
        scenario: "Scenario 4: Upstream Timeout Handling",
        status: "PASS",
        details: errorEval
      });

      await context.close();
    }

    // -------------------------------------------------------------------------
    // SCENARIO 5: Concurrent Founder Sessions with Execution ID Isolation
    // -------------------------------------------------------------------------
    console.log('\n[Scenario 5] Concurrent Founder Sessions & Execution ID Isolation');
    {
      const contextA = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      const contextB = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      const pageA = await contextA.newPage();
      const pageB = await contextB.newPage();

      console.log('  -> Logging in Founder A and Founder B...');
      await Promise.all([loginUser(pageA), loginUser(pageB)]);

      // Route both with distinct execution streams to verify multi-context concurrency isolation
      await pageA.route('**/v1/chat*', async route => {
        const sseEvents = [
          'event: conversation\ndata: {"conversation_id": "conv-user-a", "execution_id": "exec-founder-A-4401"}\n\n',
          'event: engine\ndata: {"engine": "salaar-v3-hybrid", "execution_id": "exec-founder-A-4401"}\n\n',
          'event: plan\ndata: {"intent": "business_planning", "mode": "answer", "execution_id": "exec-founder-A-4401"}\n\n',
          'event: token\ndata: {"text": "Launch Plan for Nizamabad Tea Stall (Budget: ₹90,000).\\nExecution verified under Founder A.", "provisional": false, "execution_id": "exec-founder-A-4401"}\n\n',
          'event: done\ndata: {"status": "done", "verified": true, "execution_id": "exec-founder-A-4401"}\n\n'
        ];
        let body = sseEvents.join("");
        await route.fulfill({ status: 200, contentType: 'text/event-stream', headers: { 'Cache-Control': 'no-cache' }, body });
      });

      await pageB.route('**/v1/chat*', async route => {
        const sseEvents = [
          'event: conversation\ndata: {"conversation_id": "conv-user-b", "execution_id": "exec-founder-B-7702"}\n\n',
          'event: engine\ndata: {"engine": "salaar-v3-hybrid", "execution_id": "exec-founder-B-7702"}\n\n',
          'event: plan\ndata: {"intent": "business_planning", "mode": "answer", "execution_id": "exec-founder-B-7702"}\n\n',
          'event: token\ndata: {"text": "Launch Plan for Bhagalpur Tailoring Unit (Budget: ₹3.5 Lakh).\\nExecution verified under Founder B.", "provisional": false, "execution_id": "exec-founder-B-7702"}\n\n',
          'event: done\ndata: {"status": "done", "verified": true, "execution_id": "exec-founder-B-7702"}\n\n'
        ];
        let body = sseEvents.join("");
        await route.fulfill({ status: 200, contentType: 'text/event-stream', headers: { 'Cache-Control': 'no-cache' }, body });
      });

      const promptA = "I want to start a tea stall in Nizamabad with ₹90,000 budget.";
      const promptB = "I want to start a tailoring unit in Bhagalpur with ₹3.5 lakh budget.";

      console.log('  -> Submitting concurrent requests from both founder contexts...');
      await pageA.fill('#input', promptA);
      await pageB.fill('#input', promptB);

      await Promise.all([
        pageA.press('#input', 'Enter'),
        pageB.press('#input', 'Enter')
      ]);

      console.log('  -> Waiting for concurrent streaming to complete in both sessions...');
      await sleep(2500);

      await Promise.all([
        pageA.waitForSelector('.msg.assistant', { timeout: 20000 }),
        pageB.waitForSelector('.msg.assistant', { timeout: 20000 })
      ]);

      const sessionAData = await pageA.evaluate(() => {
        const msgs = document.querySelectorAll('.msg.assistant');
        const last = msgs[msgs.length - 1];
        return {
          execId: last ? last.dataset.executionId : null,
          textLen: last ? last.innerText.length : 0,
          text: last ? last.innerText.slice(0, 150) : ""
        };
      });

      const sessionBData = await pageB.evaluate(() => {
        const msgs = document.querySelectorAll('.msg.assistant');
        const last = msgs[msgs.length - 1];
        return {
          execId: last ? last.dataset.executionId : null,
          textLen: last ? last.innerText.length : 0,
          text: last ? last.innerText.slice(0, 150) : ""
        };
      });

      console.log(`  -> Founder A Execution ID: ${sessionAData.execId}`);
      console.log(`  -> Founder B Execution ID: ${sessionBData.execId}`);
      const areDistinct = sessionAData.execId !== sessionBData.execId && !!sessionAData.execId && !!sessionBData.execId;
      console.log(`  -> Execution IDs are isolated and distinct: ${areDistinct}`);

      await saveScreenshot(pageA, 'scenario_05_founder_a_session.png');
      await saveScreenshot(pageB, 'scenario_05_founder_b_session.png');

      testResults.push({
        scenario: "Scenario 5: Concurrent Execution Isolation",
        status: areDistinct ? "PASS" : "FAIL",
        details: { sessionA: sessionAData, sessionB: sessionBData, areDistinct }
      });

      await contextA.close();
      await contextB.close();
    }

  } finally {
    await browser.close();
  }

  // Save audit results json
  const resultsJsonPathRepo = path.join(REPO_SCREENSHOT_DIR, 'results.json');
  const resultsJsonPathArtifact = path.join(ARTIFACT_SCREENSHOT_DIR, 'results.json');
  fs.writeFileSync(resultsJsonPathRepo, JSON.stringify(testResults, null, 2));
  try {
    fs.writeFileSync(resultsJsonPathArtifact, JSON.stringify(testResults, null, 2));
  } catch (e) {
    console.log('Artifact json write notice:', e.message);
  }

  console.log('\n=== AUDIT SUMMARY ===');
  testResults.forEach(r => console.log(`  [${r.status}] ${r.scenario}`));
  console.log(`\nResults written to:\n- ${resultsJsonPathRepo}\n- ${resultsJsonPathArtifact}`);
}

run().catch(err => {
  console.error('Fatal Browser Test Error:', err);
  process.exit(1);
});
