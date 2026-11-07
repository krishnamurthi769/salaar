/**
 * Browser verification for Phase 06: Founder Workspace & Business Knowledge Centre
 */
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const SCREENSHOT_DIR = 'C:/Users/mkstu/.gemini/antigravity/brain/ce26a87a-d3f9-433c-aade-f0f7a2fa302b/browser_verification';
if (!fs.existsSync(SCREENSHOT_DIR)) {
  fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
}

async function runVerification() {
  console.log('--- STARTING PHASE 06 FOUNDER WORKSPACE BROWSER VERIFICATION ---');
  const browser = await chromium.launch({
    channel: 'msedge',
    headless: true,
  });

  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });

    // 0. Authenticate first via login.html
    console.log('[0/3] Authenticating as demo user...');
    await page.goto('http://localhost:3000/login.html', { waitUntil: 'domcontentloaded' });
    await page.waitForSelector('#email');
    await page.fill('#email', 'demo@salaar.local');
    await page.fill('#password', 'demo-password-123');
    await page.click('#login-submit');
    await page.waitForURL(url => url.pathname === '/' || url.pathname.includes('index.html'), { timeout: 8000 });
    await page.waitForSelector('#input', { timeout: 8000 });
    console.log('  -> Authenticated successfully.');

    // 1. Verify Command Centre (index.html)
    console.log('[1/3] Verifying Command Centre UI & Category Pills...');
    await new Promise(r => setTimeout(r, 600));

    // Check task category pills
    const categoryChips = await page.$$('.category-chip');
    console.log(`  Found ${categoryChips.length} task category chips.`);
    if (categoryChips.length < 5) throw new Error('Task category chips missing or incomplete');

    // Click "Finance & Runway" chip
    await page.click('[data-task-cat="finance"]');
    const inputValue = await page.$eval('#input', el => el.value);
    console.log(`  Composer text after clicking Finance & Runway: "${inputValue}"`);

    // Check conversation search input
    const convSearch = await page.$('#conv-search');
    if (!convSearch) throw new Error('Conversation search input (#conv-search) missing');
    console.log('  Conversation search box verified.');

    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'phase06_01_command_centre.png') });

    // 2. Verify Documents Library (documents.html)
    console.log('[2/3] Verifying Documents & Business Knowledge Centre...');
    await page.goto('http://localhost:3000/documents.html', { waitUntil: 'domcontentloaded' });
    await page.waitForSelector('#drop-zone', { timeout: 8000 });
    await new Promise(r => setTimeout(r, 600));

    const dropZone = await page.$('#drop-zone');
    if (!dropZone) throw new Error('Drag-and-drop zone missing');

    const collectionSelect = await page.$('#doc-collection');
    if (!collectionSelect) throw new Error('Collection dropdown missing');
    const options = await page.$$eval('#doc-collection option', opts => opts.map(o => o.value));
    console.log(`  Collection options available: ${options.join(', ')}`);

    const filterCollection = await page.$('#filter-collection');
    if (!filterCollection) throw new Error('Collection filter toolbar missing');

    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'phase06_02_documents_library.png') });

    // 3. Verify RAG Retrieval Inspector Tab
    console.log('[3/3] Verifying RAG Retrieval Inspector Tab...');
    await page.click('#tab-btn-rag');
    await new Promise(r => setTimeout(r, 400));

    const ragQuery = await page.$('#rag-query');
    if (!ragQuery) throw new Error('RAG Query input missing');
    const isRagVisible = await page.$eval('#pane-rag', el => el.style.display !== 'none');
    console.log(`  RAG Inspector tab visible: ${isRagVisible}`);

    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'phase06_03_rag_inspector.png') });

    console.log('>>> ALL PHASE 06 BROWSER VALIDATIONS PASSED PERFECTLY! <<<');
  } finally {
    await browser.close();
  }
}

runVerification().catch(err => {
  console.error('Browser verification failed:', err);
  process.exit(1);
});
