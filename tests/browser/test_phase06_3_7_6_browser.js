/**
 * Phase 06.3.7.6: Provisional Financial Data Leakage Remediation
 * Playwright Browser Test Suite covering representation-independent protection,
 * failure handling, retry isolation, and fail-closed security.
 */
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const REPO_SCREENSHOT_DIR = path.resolve(__dirname, '../../browser_verification/phase06_3_7_6');
const ARTIFACT_SCREENSHOT_DIR = 'C:/Users/mkstu/.gemini/antigravity/brain/ce26a87a-d3f9-433c-aade-f0f7a2fa302b/browser_verification/phase06_3_7_6';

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
    console.log(`  [Notice] Artifact copy skipped: ${e.message}`);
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
  console.log('=== PHASE 06.3.7.6: PROVISIONAL FINANCIAL REMEDIATION AUDIT ===\n');
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  const results = [];

  try {
    // -------------------------------------------------------------------------
    // SCENARIO 1: Sarvam Fails Halfway Through Financial Allocation Table
    // -------------------------------------------------------------------------
    console.log('[Scenario 1] Sarvam Fails Halfway Through Financial Table');
    {
      const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      const page = await context.newPage();
      await loginUser(page);
      await sleep(1000);
      await page.route('**/v1/chat*', async route => {
        const crashEvents = [
          'event: conversation\ndata: {"conversation_id": "conv-sc1-crash", "execution_id": "exec-sc1-crash-99"}\n\n',
          'event: token\ndata: {"text": "## Budget Allocation (Partial)\\n| Item | Budget |\\n| Oven | ₹2,00,000 |\\n", "provisional": true, "execution_id": "exec-sc1-crash-99"}\n\n',
          'event: error\ndata: {"code": "provider_timeout", "message": "Sarvam stream disconnected unexpectedly mid-table.", "retryable": true, "execution_id": "exec-sc1-crash-99"}\n\n',
          'event: done\ndata: {"status": "failed", "execution_id": "exec-sc1-crash-99"}\n\n'
        ];
        await route.fulfill({ status: 200, contentType: 'text/event-stream', headers: { 'Cache-Control': 'no-cache' }, body: crashEvents.join("") });
      });

      await page.fill('#input', 'Test midway connection failure.');
      await page.press('#input', 'Enter');
      await sleep(2500);

      const crashEval = await page.evaluate(() => {
        const deliverables = document.querySelectorAll('.deliverable-card').length;
        const visibleTables = Array.from(document.querySelectorAll('.msg.assistant table')).filter(t => t.offsetParent !== null).length;
        const errorText = document.body.innerText;
        const bubbleHtml = document.querySelector('.msg.assistant [data-role="body"]')?.innerHTML || "";

        const hasOven = errorText.includes("Oven") || bubbleHtml.includes("Oven");
        const has200k = errorText.includes("2,00,000") || bubbleHtml.includes("2,00,000") || errorText.includes("200000");
        const hasBudgetAlloc = errorText.includes("Budget Allocation") || bubbleHtml.includes("Budget Allocation");
        const hasTableSyntax = errorText.includes("| Item |") || bubbleHtml.includes("| Item |");
        const hasErrorMessage = errorText.includes("disconnected") || errorText.includes("failed");

        return {
          deliverablesReleased: deliverables,
          visibleUnverifiedTables: visibleTables,
          hasErrorMessage,
          hasOven,
          has200k,
          hasBudgetAlloc,
          hasTableSyntax
        };
      });

      console.log(`  -> Deliverables Released (0 expected): ${crashEval.deliverablesReleased}`);
      console.log(`  -> Unverified Tables Leaked (0 expected): ${crashEval.visibleUnverifiedTables}`);
      console.log(`  -> Error Message Rendered: ${crashEval.hasErrorMessage}`);
      console.log(`  -> Leaked "Oven" (false expected): ${crashEval.hasOven}`);
      console.log(`  -> Leaked "₹2,00,000" (false expected): ${crashEval.has200k}`);
      console.log(`  -> Leaked "Budget Allocation" (false expected): ${crashEval.hasBudgetAlloc}`);
      await saveScreenshot(page, 'scenario_01_midstream_table_failure.png');

      const pass = crashEval.deliverablesReleased === 0 &&
                   crashEval.visibleUnverifiedTables === 0 &&
                   crashEval.hasErrorMessage &&
                   !crashEval.hasOven &&
                   !crashEval.has200k &&
                   !crashEval.hasBudgetAlloc;

      results.push({
        scenario: "Scenario 1: Sarvam Fails Halfway Through Financial Table",
        status: pass ? "PASS" : "FAIL",
        evidence: crashEval
      });
      await context.close();
    }

    // -------------------------------------------------------------------------
    // SCENARIO 2: Sarvam Disconnects After Monetary Amount In Prose
    // -------------------------------------------------------------------------
    console.log('\n[Scenario 2] Sarvam Disconnects After Monetary Amount In Prose');
    {
      const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      const page = await context.newPage();
      await loginUser(page);

      await page.route('**/v1/chat*', async route => {
        const crashEvents = [
          'event: conversation\ndata: {"conversation_id": "conv-sc2-prose", "execution_id": "exec-sc2-prose-88"}\n\n',
          'event: token\ndata: {"text": "Preliminary allocation: Capex requires ₹4.5 lakh and Commercial Ovens ₹2,50,000... ", "provisional": true, "execution_id": "exec-sc2-prose-88"}\n\n',
          'event: error\ndata: {"code": "upstream_disconnect", "message": "Connection closed by upstream model.", "retryable": true, "execution_id": "exec-sc2-prose-88"}\n\n',
          'event: done\ndata: {"status": "failed", "execution_id": "exec-sc2-prose-88"}\n\n'
        ];
        await route.fulfill({ status: 200, contentType: 'text/event-stream', headers: { 'Cache-Control': 'no-cache' }, body: crashEvents.join("") });
      });

      await page.fill('#input', 'Test prose monetary disconnect.');
      await page.press('#input', 'Enter');
      await sleep(2500);

      const proseEval = await page.evaluate(() => {
        const bodyText = document.body.innerText;
        const bubbleHtml = document.querySelector('.msg.assistant [data-role="body"]')?.innerHTML || "";
        const has250k = bodyText.includes("2,50,000") || bubbleHtml.includes("2,50,000");
        const has45Lakh = bodyText.includes("4.5 lakh") || bubbleHtml.includes("4.5 lakh");
        const hasCapex = bodyText.includes("Capex requires") || bubbleHtml.includes("Capex requires");
        const hasOvens = bodyText.includes("Commercial Ovens") || bubbleHtml.includes("Commercial Ovens");
        const hasError = bodyText.includes("Connection closed") || bubbleHtml.includes("Connection closed");
        return { has250k, has45Lakh, hasCapex, hasOvens, hasError };
      });

      console.log(`  -> Leaked "₹2,50,000" in prose (false expected): ${proseEval.has250k}`);
      console.log(`  -> Leaked "4.5 lakh" in prose (false expected): ${proseEval.has45Lakh}`);
      console.log(`  -> Error Handled Cleanly: ${proseEval.hasError}`);
      await saveScreenshot(page, 'scenario_02_midstream_prose_monetary_failure.png');

      const pass = !proseEval.has250k && !proseEval.has45Lakh && !proseEval.hasCapex && proseEval.hasError;
      results.push({
        scenario: "Scenario 2: Sarvam Disconnects After Monetary Prose",
        status: pass ? "PASS" : "FAIL",
        evidence: proseEval
      });
      await context.close();
    }

    // -------------------------------------------------------------------------
    // SCENARIO 3: Verification Delayed While Financial Content Streams
    // -------------------------------------------------------------------------
    console.log('\n[Scenario 3] Verification Delayed While Financial Content Streams');
    {
      const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      const page = await context.newPage();
      await loginUser(page);

      await page.route('**/v1/chat*', async route => {
        const delayedEvents = [
          'event: conversation\ndata: {"conversation_id": "conv-sc3-delay", "execution_id": "exec-sc3-delay-77"}\n\n',
          'event: token\ndata: {"text": "Analyzing financial structure for Thrissur Bakery (Budget: ₹7 Lakh)...\\n\\n", "provisional": true, "execution_id": "exec-sc3-delay-77"}\n\n',
          'event: token\ndata: {"text": "## Setup Costs & Working Capital (Total: ₹7,00,000)\\n\\n| Category | Budget (₹) | Specific Detail |\\n|---|---:|---|\\n| Commercial Ovens | ₹2,50,000 | Deck oven |\\n| Fit-out | ₹1,50,000 | Electrical |\\n| Inventory | ₹1,00,000 | Flour, butter |\\n| Working Capital Reserve | ₹2,00,000 | 3 months buffer |\\n", "provisional": true, "execution_id": "exec-sc3-delay-77"}\n\n'
        ];
        await route.fulfill({ status: 200, contentType: 'text/event-stream', headers: { 'Cache-Control': 'no-cache' }, body: delayedEvents.join("") });
      });

      await page.fill('#input', 'Start bakery in Thrissur with ₹7 lakh budget.');
      await page.press('#input', 'Enter');
      await sleep(2000);

      const delayEval = await page.evaluate(() => {
        const guard = document.querySelector('.provisional-financial-guard');
        const visibleTables = Array.from(document.querySelectorAll('.msg.assistant table')).filter(t => t.offsetParent !== null).length;
        const bodyText = document.body.innerText;
        // The table figures should not be readable while guard is active
        const hasLeakedOvenRow = bodyText.includes("Deck oven") || bodyText.includes("2,50,000");
        return {
          guardPresent: !!guard,
          visibleTables,
          hasLeakedOvenRow
        };
      });

      console.log(`  -> Provisional Guard Active during verification delay: ${delayEval.guardPresent}`);
      console.log(`  -> Unverified Tables Readable (0 expected): ${delayEval.visibleTables}`);
      console.log(`  -> Unverified Figures Leaked (false expected): ${delayEval.hasLeakedOvenRow}`);
      await saveScreenshot(page, 'scenario_03_verification_delayed_masked.png');

      const pass = delayEval.guardPresent && delayEval.visibleTables === 0 && !delayEval.hasLeakedOvenRow;
      results.push({
        scenario: "Scenario 3: Verification Delayed While Table Streams",
        status: pass ? "PASS" : "FAIL",
        evidence: delayEval
      });
      await context.close();
    }

    // -------------------------------------------------------------------------
    // SCENARIO 4: Invariant Verification Returns BLOCK
    // -------------------------------------------------------------------------
    console.log('\n[Scenario 4] Invariant Verification Returns BLOCK');
    {
      const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      const page = await context.newPage();
      await loginUser(page);

      await page.route('**/v1/chat*', async route => {
        const blockEvents = [
          'event: conversation\ndata: {"conversation_id": "conv-sc4-block", "execution_id": "exec-sc4-block-55"}\n\n',
          'event: token\ndata: {"text": "## Budget Allocation (Total: ₹7,00,000)\\n| Item | Budget |\\n| Capex | ₹4,00,000 |\\n", "provisional": true, "execution_id": "exec-sc4-block-55"}\n\n',
          'event: verification\ndata: {"status": "BLOCK", "passed": false, "execution_id": "exec-sc4-block-55", "violations": [{"rule_id": "STATED_TOTAL_DISCREPANCY", "description": "Unallocated gap of ₹3,00,000 detected."}]}\n\n',
          'event: warning\ndata: {"code": "critic_blocked_deliverable", "message": "Deliverable blocked by Financial Invariants", "execution_id": "exec-sc4-block-55"}\n\n',
          'event: done\ndata: {"status": "failed_verification", "verified": false, "execution_id": "exec-sc4-block-55"}\n\n'
        ];
        await route.fulfill({ status: 200, contentType: 'text/event-stream', headers: { 'Cache-Control': 'no-cache' }, body: blockEvents.join("") });
      });

      await page.fill('#input', 'Trigger blocked plan.');
      await page.press('#input', 'Enter');
      await sleep(2500);

      const blockEval = await page.evaluate(() => {
        const blockedCard = document.querySelector('.invariant-blocked-card');
        const deliverables = document.querySelectorAll('.deliverable-card').length;
        const visibleTables = Array.from(document.querySelectorAll('.msg.assistant table')).filter(t => t.offsetParent !== null).length;
        const bodyText = document.body.innerText;
        const hasDiscrepancyText = bodyText.includes("Unallocated gap of ₹3,00,000 detected");
        const hasLeakedRow = bodyText.includes("Capex | ₹4,00,000");

        return {
          blockedCardPresent: !!blockedCard,
          deliverables,
          visibleTables,
          hasDiscrepancyText,
          hasLeakedRow
        };
      });

      console.log(`  -> Invariant Blocked Card Rendered: ${blockEval.blockedCardPresent}`);
      console.log(`  -> Deliverables Released (0 expected): ${blockEval.deliverables}`);
      console.log(`  -> Unverified Tables Leaked (0 expected): ${blockEval.visibleTables}`);
      console.log(`  -> Rule Violation Displayed: ${blockEval.hasDiscrepancyText}`);
      console.log(`  -> Unverified Row Leaked (false expected): ${blockEval.hasLeakedRow}`);
      await saveScreenshot(page, 'scenario_04_verification_block_fail_closed.png');

      const pass = blockEval.blockedCardPresent &&
                   blockEval.deliverables === 0 &&
                   blockEval.visibleTables === 0 &&
                   blockEval.hasDiscrepancyText &&
                   !blockEval.hasLeakedRow;

      results.push({
        scenario: "Scenario 4: Invariant Verification Returns BLOCK",
        status: pass ? "PASS" : "FAIL",
        evidence: blockEval
      });
      await context.close();
    }

    // -------------------------------------------------------------------------
    // SCENARIO 5: Browser Refresh During Blocked State & History Restoration
    // -------------------------------------------------------------------------
    console.log('\n[Scenario 5] Refresh & Restored Conversation History');
    {
      const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      const page = await context.newPage();
      await loginUser(page);

      // Route conversation fetch to return sanitized blocked message from DB
      await page.route('**/v1/conversations/*', async route => {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            id: 'conv-sc5-reload',
            messages: [
              { role: 'user', content: 'Plan bakery in Thrissur' },
              { role: 'assistant', content: '[DELIVERABLE BLOCKED - EXECUTION exec-sc5-reload]: This business plan output violated SALAAR critical financial invariants and was blocked before founder release.' }
            ]
          })
        });
      });

      await page.evaluate(() => {
        window.sessionStorage.setItem('salaar.conversation', 'conv-sc5-reload');
      });

      await page.reload({ waitUntil: 'domcontentloaded' });
      await sleep(2000);

      const restoreEval = await page.evaluate(() => {
        const blockedCard = document.querySelector('.invariant-blocked-card');
        const visibleTables = Array.from(document.querySelectorAll('.msg.assistant table')).filter(t => t.offsetParent !== null).length;
        const inputInteractive = !document.querySelector('#input')?.disabled;
        const bodyText = document.body.innerText;
        const hasUnverifiedNumbers = bodyText.includes("₹2,50,000") || bodyText.includes("₹2,00,000");

        return {
          blockedCardPresent: !!blockedCard,
          visibleTables,
          inputInteractive,
          hasUnverifiedNumbers
        };
      });

      console.log(`  -> Blocked Card Restored from DB: ${restoreEval.blockedCardPresent}`);
      console.log(`  -> Unverified Tables Restored (0 expected): ${restoreEval.visibleTables}`);
      console.log(`  -> Input Interactive: ${restoreEval.inputInteractive}`);
      console.log(`  -> Unverified Figures Resurrected (false expected): ${restoreEval.hasUnverifiedNumbers}`);
      await saveScreenshot(page, 'scenario_05_refresh_and_restore_sanitized.png');

      const pass = restoreEval.blockedCardPresent &&
                   restoreEval.visibleTables === 0 &&
                   restoreEval.inputInteractive &&
                   !restoreEval.hasUnverifiedNumbers;

      results.push({
        scenario: "Scenario 5: Refresh & Restored Sanitized History",
        status: pass ? "PASS" : "FAIL",
        evidence: restoreEval
      });
      await context.close();
    }

    // -------------------------------------------------------------------------
    // SCENARIO 6: User Retries After Failure
    // -------------------------------------------------------------------------
    console.log('\n[Scenario 6] User Retries After Mid-Stream Failure');
    {
      const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      const page = await context.newPage();
      await loginUser(page);

      let attempts = 0;
      await page.route('**/v1/chat*', async route => {
        attempts++;
        if (attempts === 1) {
          // Attempt 1 crashes mid-table
          const crashEvents = [
            'event: conversation\ndata: {"conversation_id": "conv-sc6-retry", "execution_id": "exec-sc6-attempt-1"}\n\n',
            'event: token\ndata: {"text": "## Partial Table\\n| Oven | ₹2,00,000 |\\n", "provisional": true, "execution_id": "exec-sc6-attempt-1"}\n\n',
            'event: error\ndata: {"code": "network_crash", "message": "Connection lost. Please retry.", "retryable": true, "execution_id": "exec-sc6-attempt-1"}\n\n',
            'event: done\ndata: {"status": "failed", "execution_id": "exec-sc6-attempt-1"}\n\n'
          ];
          await route.fulfill({ status: 200, contentType: 'text/event-stream', body: crashEvents.join("") });
        } else {
          // Attempt 2 succeeds with clean general guidance
          const successEvents = [
            'event: conversation\ndata: {"conversation_id": "conv-sc6-retry", "execution_id": "exec-sc6-attempt-2"}\n\n',
            'event: token\ndata: {"text": "Fresh attempt succeeded. Here is the operational checklist for Thrissur.", "provisional": false, "execution_id": "exec-sc6-attempt-2"}\n\n',
            'event: done\ndata: {"status": "done", "verified": true, "execution_id": "exec-sc6-attempt-2"}\n\n'
          ];
          await route.fulfill({ status: 200, contentType: 'text/event-stream', body: successEvents.join("") });
        }
      });

      // Submit attempt 1
      await page.fill('#input', 'Attempt 1 prompt.');
      await page.press('#input', 'Enter');
      await sleep(2000);

      // Verify retry button is visible
      const retryBtn = await page.waitForSelector('[data-role="retry"]', { timeout: 10000 });
      console.log('  -> Failure card displayed. Clicking retry button...');
      await retryBtn.click();
      await sleep(2500);

      const retryEval = await page.evaluate(() => {
        const bodyText = document.body.innerText;
        const hasOldFragment = bodyText.includes("Oven") || bodyText.includes("2,00,000");
        const hasNewSuccess = bodyText.includes("Fresh attempt succeeded");
        return { hasOldFragment, hasNewSuccess };
      });

      console.log(`  -> Old Fragments Lingering in Turn (false expected): ${retryEval.hasOldFragment}`);
      console.log(`  -> Fresh Attempt Completed: ${retryEval.hasNewSuccess}`);
      await saveScreenshot(page, 'scenario_06_retry_after_failure_clean.png');

      const pass = !retryEval.hasOldFragment && retryEval.hasNewSuccess;
      results.push({
        scenario: "Scenario 6: Clean Retry After Failure",
        status: pass ? "PASS" : "FAIL",
        evidence: retryEval
      });
      await context.close();
    }

    // -------------------------------------------------------------------------
    // SCENARIO 7: Later Successful Turn Follows a Blocked Turn
    // -------------------------------------------------------------------------
    console.log('\n[Scenario 7] Later Successful Turn Follows a Blocked Turn');
    {
      const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      const page = await context.newPage();
      await loginUser(page);

      let turn = 0;
      await page.route('**/v1/chat*', async route => {
        turn++;
        if (turn === 1) {
          const blockEvents = [
            'event: conversation\ndata: {"conversation_id": "conv-sc7", "execution_id": "exec-sc7-turn1"}\n\n',
            'event: verification\ndata: {"status": "BLOCK", "passed": false, "execution_id": "exec-sc7-turn1", "violations": [{"rule_id": "OVERALLOCATION_DEFICIT", "description": "Budget deficit of ₹1,00,000"}]}\n\n',
            'event: done\ndata: {"status": "failed_verification", "verified": false, "execution_id": "exec-sc7-turn1"}\n\n'
          ];
          await route.fulfill({ status: 200, contentType: 'text/event-stream', body: blockEvents.join("") });
        } else {
          const followUp = [
            'event: conversation\ndata: {"conversation_id": "conv-sc7", "execution_id": "exec-sc7-turn2"}\n\n',
            'event: token\ndata: {"text": "Non-financial operational checklist: 1. FSSAI registration. 2. Fire NOC. 3. GST enrollment.", "provisional": false, "execution_id": "exec-sc7-turn2"}\n\n',
            'event: done\ndata: {"status": "done", "verified": true, "execution_id": "exec-sc7-turn2"}\n\n'
          ];
          await route.fulfill({ status: 200, contentType: 'text/event-stream', body: followUp.join("") });
        }
      });

      // Submit Turn 1
      await page.fill('#input', 'Turn 1: Broken budget.');
      await page.press('#input', 'Enter');
      await sleep(2000);

      // Submit Turn 2
      await page.fill('#input', 'Turn 2: Operational checklist.');
      await page.press('#input', 'Enter');
      await sleep(2500);

      const sc7Eval = await page.evaluate(() => {
        const blockedCards = document.querySelectorAll('.invariant-blocked-card').length;
        const bodyText = document.body.innerText;
        const hasTurn1Card = blockedCards >= 1;
        const hasTurn2Content = bodyText.includes("FSSAI registration");
        const hasResurrectedDeliverables = document.querySelectorAll('.deliverable-card').length;
        return { hasTurn1Card, hasTurn2Content, hasResurrectedDeliverables };
      });

      console.log(`  -> Turn 1 Blocked Card Preserved: ${sc7Eval.hasTurn1Card}`);
      console.log(`  -> Turn 2 Guidance Delivered: ${sc7Eval.hasTurn2Content}`);
      console.log(`  -> Resurrected Deliverables (0 expected): ${sc7Eval.hasResurrectedDeliverables}`);
      await saveScreenshot(page, 'scenario_07_successful_followup_turn.png');

      const pass = sc7Eval.hasTurn1Card && sc7Eval.hasTurn2Content && sc7Eval.hasResurrectedDeliverables === 0;
      results.push({
        scenario: "Scenario 7: Successful Turn Follows Blocked Turn",
        status: pass ? "PASS" : "FAIL",
        evidence: sc7Eval
      });
      await context.close();
    }

    // -------------------------------------------------------------------------
    // SCENARIO 8: Full Verified Deliverable Reconciles Deterministically
    // -------------------------------------------------------------------------
    console.log('\n[Scenario 8] Full Verified Deliverable Reconciles Deterministically');
    {
      const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
      const page = await context.newPage();
      await loginUser(page);

      await page.route('**/v1/chat*', async route => {
        const validEvents = [
          'event: conversation\ndata: {"conversation_id": "conv-sc8", "execution_id": "exec-sc8-reconciled"}\n\n',
          'event: engine\ndata: {"engine": "salaar-v3-hybrid", "execution_id": "exec-sc8-reconciled"}\n\n',
          'event: plan\ndata: {"intent": "business_planning", "mode": "answer", "execution_id": "exec-sc8-reconciled"}\n\n',
          'event: token\ndata: {"text": "## 90-Day Bakery Launch Plan (Budget: ₹7,00,000)\\n\\n### Setup Costs & Working Capital Allocation\\n| Category | Budget (₹) | % of Total | Specific Detail |\\n|---|---:|---:|---|\\n| Commercial Kitchen Equipment | ₹2,50,000 | 35.71% | Deck ovens, planetary mixer |\\n| Facility Fit-out & Interior | ₹1,50,000 | 21.43% | Display counter, ventilation |\\n| Initial Inventory & Raw Materials | ₹1,00,000 | 14.29% | Flour, butter, packaging |\\n| Working Capital Reserve | ₹2,00,000 | 28.57% | 3.5 months operating runway |\\n\\n*All invariants verify internal mathematical consistency. Market input values (rents, equipment costs, wages) are planning assumptions requiring local validation.*\\n", "provisional": true, "execution_id": "exec-sc8-reconciled"}\n\n',
          'event: verification\ndata: {"status": "PASS", "passed": true, "stage": "answer", "execution_id": "exec-sc8-reconciled", "violations": []}\n\n',
          'event: deliverable\ndata: {"type": "business_blueprint", "execution_id": "exec-sc8-reconciled", "data": {"title": "Thrissur Bakery Blueprint", "budget": 700000, "working_capital": 200000}}\n\n',
          'event: done\ndata: {"status": "done", "verified": true, "execution_id": "exec-sc8-reconciled"}\n\n'
        ];
        await route.fulfill({ status: 200, contentType: 'text/event-stream', body: validEvents.join("") });
      });

      await page.fill('#input', 'Launch verified bakery plan in Thrissur.');
      await page.press('#input', 'Enter');
      await sleep(2500);

      const sc8Eval = await page.evaluate(() => {
        const deliverable = document.querySelector('.deliverable-card');
        const rows = Array.from(document.querySelectorAll('.msg.assistant table tr')).slice(1);
        let sum = 0;
        rows.forEach(r => {
          const cells = r.querySelectorAll('td');
          if (cells.length >= 2) {
            const raw = cells[1].innerText.replace(/[^0-9]/g, "");
            sum += parseInt(raw, 10) || 0;
          }
        });
        const fullText = document.body.innerText;
        const hasDisclaimer = fullText.includes("All invariants verify internal mathematical consistency");
        return {
          hasDeliverable: !!deliverable,
          tableRowsCount: rows.length,
          calculatedSum: sum,
          reconciledToBudget: sum === 700000,
          hasDisclaimer
        };
      });

      console.log(`  -> Deliverable Blueprint Card Rendered: ${sc8Eval.hasDeliverable}`);
      console.log(`  -> Sum of Table Line Items: ₹${sc8Eval.calculatedSum.toLocaleString('en-IN')}`);
      console.log(`  -> Reconciled exactly to stated ₹7,00,000: ${sc8Eval.reconciledToBudget}`);
      console.log(`  -> Market Input Disclaimer Present: ${sc8Eval.hasDisclaimer}`);
      await saveScreenshot(page, 'scenario_08_verified_reconciliation_disclaimer.png');

      const pass = sc8Eval.hasDeliverable && sc8Eval.reconciledToBudget && sc8Eval.hasDisclaimer;
      results.push({
        scenario: "Scenario 8: Full Verified Deliverable Reconciled with Disclaimer",
        status: pass ? "PASS" : "FAIL",
        evidence: sc8Eval
      });
      await context.close();
    }

  } finally {
    await browser.close();
  }

  // Save results json
  const resultsJsonPathRepo = path.join(REPO_SCREENSHOT_DIR, 'results.json');
  const resultsJsonPathArtifact = path.join(ARTIFACT_SCREENSHOT_DIR, 'results.json');
  fs.writeFileSync(resultsJsonPathRepo, JSON.stringify(results, null, 2));
  try {
    fs.writeFileSync(resultsJsonPathArtifact, JSON.stringify(results, null, 2));
  } catch (e) {
    console.log('Artifact json write notice:', e.message);
  }

  console.log('\n=== PHASE 06.3.7.6 AUDIT SUMMARY ===');
  results.forEach(r => console.log(`  [${r.status}] ${r.scenario}`));
  console.log(`\nResults written to:\n- ${resultsJsonPathRepo}\n- ${resultsJsonPathArtifact}`);
}

run().catch(err => {
  console.error('Fatal Browser Test Error:', err);
  process.exit(1);
});
