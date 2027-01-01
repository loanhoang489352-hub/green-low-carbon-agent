const assert = require('node:assert/strict');
const path = require('node:path');
const { chromium } = require('playwright');

(async () => {
  const browser = await chromium.launch({headless: true,
    ...(process.env.GREEN_AGENT_BROWSER_EXECUTABLE ? {executablePath: process.env.GREEN_AGENT_BROWSER_EXECUTABLE} : {})});
  try {
    const page = await browser.newPage();
    await page.setContent('<div id="host"></div>');
    await page.addScriptTag({path: path.join(__dirname, '..', 'skills', 'low-carbon-travel', 'assets', 'report.js')});
    const result = await page.evaluate(() => {
      const host = document.getElementById('host');
      const base = {request_kind:'itinerary', duration_days:1,
        itinerary:{days:[{day:1,requested_places:['第一站'],places:[]}],
          coverage:{partial:false},missing_fields:[]}};
      const pending = TravelReport.mount(host, base);
      const noDays = TravelReport.mount(host, {...base,itinerary:{days:[],coverage:{partial:false},missing_fields:[]}});
      const missing = TravelReport.mount(host, {...base,itinerary:{...base.itinerary,missing_fields:['trip_date']}});
      const hotel = TravelReport.mount(host, {...base,itinerary:{...base.itinerary,
        days:[{day:1,requested_places:['第一站'],places:[{place_index:1,selection_status:'user_confirmed'}]}],
        hotel_choice_required:true,hotels:[{id:'h1'}]}});
      return {pending,noDays,missing,hotel,count:host.querySelectorAll('.travel-report').length,
        pendingHint:host.querySelector('.travel-report-pending')?.textContent || ''};
    });
    assert.equal(result.pending,false);assert.equal(result.noDays,false);
    assert.equal(result.missing,false);assert.equal(result.hotel,false);
    assert.equal(result.count,0);
    assert.match(result.pendingHint,/第1天第1站/);
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
