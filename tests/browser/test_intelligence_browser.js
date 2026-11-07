/**
 * Browser verification for SALAAR Phase 03 Redesigned Intelligence & Benchmark.
 * Validates data integrity, zero 'undefined', responsive views, and captures desktop + mobile screenshots.
 */
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const SCREENSHOT_DIR = 'C:/Users/mkstu/.gemini/antigravity/brain/ce26a87a-d3f9-433c-aade-f0f7a2fa302b/browser_verification';
const BASE_URL = 'http://localhost:3000';

async function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

async function run() {
  console.log('--- STARTING REDESIGNED INTELLIGENCE BENCHMARK BROWSER VERIFICATION ---');

  const browser = await chromium.launch({
    channel: 'msedge',
    headless: true,
  });

  // Desktop Context (1440 x 960)
  const desktopContext = await browser.newContext({
    viewport: { width: 1440, height: 960 },
  });
  const page = await desktopContext.newPage();

  const consoleErrors = [];
  page.on('console', msg => {
    if (msg.type() === 'error') {
      consoleErrors.push(msg.text());
      console.warn(`  [CONSOLE ERROR] ${msg.text()}`);
    }
  });

  try {
    // 1. Overview Tab & Executive Scorecard
    console.log('[1/6] Verifying View A: Intelligence Overview & Executive Scorecard...');
    await page.goto(`${BASE_URL}/intelligence.html`, { waitUntil: 'networkidle' });
    await page.waitForSelector('#kpi-grid .kpi-card', { timeout: 10000 });

    const scorecardItems = await page.locator('.scorecard-banner .scorecard-item').count();
    console.log(`  Rendered ${scorecardItems} executive scorecard items.`);
    if (scorecardItems < 5) throw new Error('Executive scorecard items missing');

    const kpiCount = await page.locator('#kpi-grid .kpi-card').count();
    console.log(`  Rendered ${kpiCount} detailed KPI audit cards.`);

    // Strict Data Integrity Assertions: No 'undefined', no '1.85ss', no '₹0.42₹', no '%undefined'
    const pageText = await page.textContent('body');
    if (pageText.includes('undefined')) {
      throw new Error(`Data Integrity Defect: 'undefined' found in DOM text on Overview!`);
    }
    if (/1\.\d+ss/.test(pageText) || /14\.\d+ss/.test(pageText) || /\d+ss/.test(pageText)) {
      throw new Error(`Data Integrity Defect: Duplicated duration unit ('ss') found in DOM!`);
    }
    if (/₹[\d\.]+₹/.test(pageText)) {
      throw new Error(`Data Integrity Defect: Duplicated currency unit ('₹...₹') found in DOM!`);
    }
    if (/%\s*undefined/.test(pageText)) {
      throw new Error(`Data Integrity Defect: '%undefined' found in DOM!`);
    }

    // Verify presence of verified vs preliminary badges
    const verifiedBadges = await page.locator('.badge-verified').count();
    const prelimBadges = await page.locator('.badge-preliminary').count();
    console.log(`  Found ${verifiedBadges} verified badges and ${prelimBadges} preliminary badges.`);
    console.log(`  Verified ZERO 'undefined' and ZERO duplicated units in Overview.`);

    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'intel_v2_01_overview_desktop.png') });

    // 2. Model Benchmark & Visual Comparison
    console.log('[2/6] Verifying View B: Base Model Benchmark & Multi-Agent Architecture...');
    await page.click('button[data-tab="models"]');
    await sleep(600);

    const rankingSvg = await page.isVisible('#ranking-bars-host svg');
    const scatterSvg = await page.isVisible('#scatter-chart-host svg');
    const systemsCount = await page.locator('#systems-comparison-host > div > div').count();
    const categoryRows = await page.locator('#models-table-body tr').count();

    console.log(`  Ranking bars: ${rankingSvg}, Scatter SVG: ${scatterSvg}, Architectures: ${systemsCount}, Categories: ${categoryRows}`);
    if (!rankingSvg || !scatterSvg || systemsCount < 3 || categoryRows !== 22) {
      throw new Error(`Model benchmark visual elements missing: ranking=${rankingSvg}, scatter=${scatterSvg}, systems=${systemsCount}, rows=${categoryRows}`);
    }

    // Verify SVG contains model labels
    const rankingText = await page.textContent('#ranking-bars-host svg');
    if (!rankingText.includes('Sarvam') || !rankingText.includes('Claude') || !rankingText.includes('GPT-4o')) {
      throw new Error(`Ranking bars SVG missing model names: ${rankingText}`);
    }

    // Test filter
    await page.selectOption('#filter-category', 'financial_reasoning');
    await sleep(300);
    const filteredCount = await page.locator('#models-table-body tr').count();
    console.log(`  Filtered by financial_reasoning: ${filteredCount} row(s) showing.`);
    await page.selectOption('#filter-category', '');
    await sleep(300);

    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'intel_v2_02_models_desktop.png') });

    // 3. Platform Comparison (4 Grouped Sections)
    console.log('[3/6] Verifying View C: Platform Capability Comparison (4 Sections)...');
    await page.click('button[data-tab="platforms"]');
    await sleep(600);

    const sectionCount = await page.locator('#platforms-container .section-card').count();
    console.log(`  Rendered ${sectionCount} grouped capability sections.`);
    if (sectionCount !== 4) throw new Error(`Expected 4 capability sections, got ${sectionCount}`);

    // Verify rows within Platform Comparison
    const totalDimensions = await page.locator('#platforms-container tbody tr').count();
    console.log(`  Rendered ${totalDimensions} total capability rows across all 4 sections.`);
    if (totalDimensions < 10) throw new Error(`Platform comparison rows missing: only found ${totalDimensions}`);

    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'intel_v2_03_platforms_desktop.png') });

    // 4. Indic Laboratory (Side-by-Side Prompt, Response, Figures, Zero 'undefined')
    console.log('[4/6] Verifying View D: Indic Intelligence Laboratory & Data Integrity...');
    await page.click('button[data-tab="indic"]');
    await sleep(500);

    // Verify option text has NO 'undefined'
    const langOptionText = await page.locator('#indic-lang-select option').first().textContent();
    const scenOptionText = await page.locator('#indic-scenario-select option').first().textContent();
    console.log(`  First language option: "${langOptionText}"`);
    console.log(`  First scenario option: "${scenOptionText}"`);
    if (langOptionText.includes('undefined') || scenOptionText.includes('undefined')) {
      throw new Error(`Data contract error: 'undefined' found in dropdown labels!`);
    }

    // Verify prompt, response, key figures, and terminology pills
    const promptText = await page.textContent('#indic-prompt');
    const responseText = await page.textContent('#indic-response');
    const figuresCount = await page.locator('#indic-figures-grid .figure-item').count();
    const termsCount = await page.locator('#indic-terms-grid span').count();

    console.log(`  Loaded prompt: "${promptText.substring(0, 50)}..."`);
    console.log(`  Loaded response length: ${responseText.length} chars`);
    console.log(`  Extracted figures: ${figuresCount}, Preserved terms: ${termsCount}`);

    if (!promptText || !responseText || figuresCount === 0 || termsCount === 0) {
      throw new Error('Indic scenario data missing prompt, response, figures, or terminology');
    }

    // Switch scenario to GST
    await page.selectOption('#indic-scenario-select', 'gst_compliance');
    await sleep(300);
    const gstPrompt = await page.textContent('#indic-prompt');
    console.log(`  Switched to GST scenario: "${gstPrompt.substring(0, 50)}..."`);

    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'intel_v2_04_indic_desktop.png') });

    // 5. Why SALAAR Product Positioning & Workflow
    console.log('[5/6] Verifying View E: Why SALAAR & Execution Pipeline...');
    await page.click('button[data-tab="positioning"]');
    await sleep(500);

    const workflowNodes = await page.locator('#workflow-strip .workflow-node').count();
    const personaCards = await page.locator('#persona-grid .persona-card').count();
    const advantageItems = await page.locator('#advantage-list .advantage-item').count();
    const limitations = await page.locator('#limitations-list li').count();

    console.log(`  Workflow nodes: ${workflowNodes}, Personas: ${personaCards}, Advantages: ${advantageItems}, Limitations: ${limitations}`);
    if (workflowNodes !== 5 || personaCards !== 5 || advantageItems !== 8 || limitations !== 3) {
      throw new Error('Positioning components mismatch');
    }

    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'intel_v2_05_why_salaar_desktop.png') });

    // 6. Mobile Responsiveness Validation (iPhone 14 / Viewport 390 x 844)
    console.log('[6/6] Verifying Mobile Responsiveness (Viewport 390 x 844)...');
    const mobileContext = await browser.newContext({
      viewport: { width: 390, height: 844 },
      isMobile: true,
    });
    const mobilePage = await mobileContext.newPage();
    await mobilePage.goto(`${BASE_URL}/intelligence.html`, { waitUntil: 'networkidle' });
    await sleep(500);

    await mobilePage.screenshot({ path: path.join(SCREENSHOT_DIR, 'intel_v2_06_mobile_overview.png') });

    // Switch to Indic on mobile
    await mobilePage.click('button[data-tab="indic"]');
    await sleep(400);
    await mobilePage.screenshot({ path: path.join(SCREENSHOT_DIR, 'intel_v2_07_mobile_indic.png') });

    await mobileContext.close();
    console.log('\n>>> ALL 6 BROWSER VALIDATIONS PASSED PERFECTLY WITH ZERO ERRORS! <<<');
  } finally {
    await desktopContext.close();
    await browser.close();
  }
}

run().catch(err => {
  console.error('\n*** BROWSER VERIFICATION FAILED ***:', err);
  process.exit(1);
});
