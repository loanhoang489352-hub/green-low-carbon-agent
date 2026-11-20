const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

// Isolated synthetic origin, API responses and GPS. Never opens a personal
// profile, contacts the deployed site or requests a device's real location.
const root = path.resolve(__dirname, '..');
const sourceHtml = fs.readFileSync(path.join(root, 'web', 'index.html'), 'utf8');

async function fixture(browser, { session = false, gps = 'success', html = sourceHtml, secure = true } = {}) {
  const context = await browser.newContext({ viewport: { width: 1360, height: 980 } });
  await context.addInitScript(({ session, gps, secure }) => {
    if (!secure) Object.defineProperty(window,'isSecureContext',{value:false});
    localStorage.clear();
    if (session) {
      localStorage.setItem('green_agent_session_id', 'synthetic-session');
      localStorage.setItem('green_agent_account_id', 'synthetic-account');
      localStorage.setItem('green_agent_user_id', 'synthetic-user');
    }
    window.testGPSCalls = [];
    window.testUnhandled = [];
    window.addEventListener('unhandledrejection', event => {
      window.testUnhandled.push(String(event.reason));
    });
    Object.defineProperty(navigator, 'geolocation', { value: {
      getCurrentPosition(success, failure, options) {
        window.testGPSCalls.push(options);
        if (gps === 'silent') return;
        if (gps === 'denied') return failure({ code: 1 });
        if (gps === 'unavailable') return failure({ code: 2 });
        if (gps === 'native_timeout') return failure({ code: 3 });
        success({ coords: { latitude: 31.23, longitude: 121.47, accuracy: 26 }, timestamp: Date.now() });
      },
    } });
  }, { session, gps, secure });
  const page = await context.newPage();
  const errors = [], locationRequests = [], authChecks = [], logins = [], externalRequests = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url()), p = url.pathname;
    if (url.origin !== 'https://green-agent.test') {
      externalRequests.push(request.url());
      return route.abort();
    }
    if (p === '/') return route.fulfill({ status: 200, contentType: 'text/html', body: html });
    if (!p.startsWith('/api/')) {
      const file = path.join(root, 'web', path.basename(p));
      if (!fs.existsSync(file)) return route.abort();
      const contentType = p.endsWith('.js') ? 'application/javascript' : p.endsWith('.css') ? 'text/css' : 'image/jpeg';
      return route.fulfill({ status: 200, contentType, body: fs.readFileSync(file) });
    }
    let body = {};
    if (p === '/api/auth/check') {
      authChecks.push(request.postDataJSON());
      body = { valid: true, username: '测试用户', user_id: 'synthetic-user' };
    }
    if (p === '/api/auth/login') {
      logins.push(request.postDataJSON());
      body = { status: 'success', session_id: 'synthetic-session', account_id: 'synthetic-account', user_id: 'synthetic-user', username: '测试用户', first_login: false };
    }
    if (p === '/api/onboarding/status') body = { completed: true, dismissed: false, step: 8 };
    if (p.startsWith('/api/profile/')) body = { profile: { basic_info: {}, eco_profile: {}, statistics: {} }, domain_summary: { domains: {} } };
    if (p.startsWith('/api/personalization/')) body = { context: { primary_interests: [], profile_summary: { fields: {} } } };
    if (p === '/api/knowledge/stats') body = { total_documents: 785 };
    if (p === '/api/health') body = { ok: true };
    if (p === '/api/policy/latest') body = [];
    if (p === '/api/location/resolve') {
      locationRequests.push({ data: request.postDataJSON(), headers: request.headers() });
      body = { ok: true, location: { lat: 31.228, lng: 121.475, accuracy_m: 26, coordinate_system: 'gcj02', source: 'browser', city: '上海', detail: '上海市浦东新区测试地点', acquired_at: Date.now(), precision: 'exact', error_code: '' } };
    }
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
  });
  await page.goto('https://green-agent.test/');
  return { context, page, errors, locationRequests, authChecks, logins, externalRequests };
}

async function assertReady(test, loggedIn = false) {
  assert.equal(await test.page.evaluate(() => typeof authReady.then), 'function', 'authReady must be a Promise on every startup path');
  await test.page.evaluate(() => authReady);
  assert.equal(await test.page.evaluate(() => readBrowserLocation()), null);
  assert.equal(await test.page.evaluate(() => testGPSCalls.length), 0, 'page load must not request GPS');
  const status = await test.page.locator('#header-user-area').innerText();
  assert.match(status, loggedIn ? /测试用户/ : /登录/);
}

async function clickLocation(test) {
  await test.page.locator('#header-more').evaluate(el => el.open = true);
  await test.page.locator('#browser-location-button').click();
  await test.page.waitForFunction(() => !document.querySelector('#browser-location-button').disabled);
  assert.equal(await test.page.locator('#header-more').getAttribute('open'), null, 'selected action closes the menu');
  await test.page.locator('#header-more summary').click();
}

async function assertClean(test) {
  assert.deepEqual(test.errors, [], 'page must not have startup or GPS script errors');
  assert.deepEqual(await test.page.evaluate(() => testUnhandled), [], 'page must not have rejected promises');
  assert.equal(test.externalRequests.length, 0, 'fixture must not attempt external network requests');
}

async function assertGPS(test) {
  await clickLocation(test);
  const state = await test.page.evaluate(() => ({ loc: readBrowserLocation(), calls: testGPSCalls }));
  assert.equal(state.calls.length, 1);
  assert.equal(state.calls[0].enableHighAccuracy, true);
  assert.equal(state.calls[0].maximumAge, 0);
  assert.equal(state.loc.coordinate_system, 'gcj02');
  assert.equal(state.loc.accuracy_m, 26);
  assert.match(await test.page.locator('#browser-location-detail').innerText(), /浦东新区.*26/);
  assert.match(await test.page.locator('#browser-location-button').innerText(), /更新当前位置/);
  assert.equal(test.locationRequests.length, 1);
  assert.equal(test.locationRequests[0].headers.authorization, undefined, 'location endpoint is usable without an auth token');
  assert.equal(test.locationRequests[0].data.coordinate_system, 'wgs84');
  assert.equal(test.locationRequests[0].data.source, 'browser');
  await assertClean(test);
}

(async () => {
  const browser = await chromium.launch({ headless: true, channel: 'msedge' });
  const cases = [];
  const run = async (name, options, check) => {
    const test = await fixture(browser, options);
    try { await check(test); cases.push(name); console.log(`PASS: ${name}`); }
    finally { await test.context.close(); }
  };
  try {
    await run('anonymous first load and GPS without a token', {}, async test => {
      await assertReady(test);
      assert.equal(test.authChecks.length, 0);
      await assertGPS(test);
    });
    for (const gps of ['denied', 'unavailable', 'native_timeout']) {
      await run(`anonymous ${gps} unlocks location button`, { gps }, async test => {
        await assertReady(test);
        await clickLocation(test);
        assert.match(await test.page.locator('#browser-location-detail').innerText(), gps === 'denied' ? /权限未开启/ : gps==='native_timeout'?/设备定位超时/:/暂时无法定位/);
        assert.match(await test.page.locator('#browser-location-button').innerText(), /使用当前位置/);
        assert.equal(test.locationRequests.length, 0);
        assert.equal(await test.page.evaluate(() => readBrowserLocation()), null);
        await assertClean(test);
      });
    }
    await run('insecure context gives actionable fallback without GPS', {secure:false}, async test=>{
      await assertReady(test);await clickLocation(test);
      assert.match(await test.page.locator('#browser-location-detail').innerText(),/HTTPS/);
      assert.equal(await test.page.evaluate(()=>testGPSCalls.length),0);
      await assertClean(test);
    });
    await run('silent native GPS reaches the 20 second timeout and unlocks', { gps: 'silent' }, async test => {
      await assertReady(test);
      // Accelerate only the existing outer 20s timer. The production handler,
      // its cancellation and button finally block execute unchanged.
      await test.page.evaluate(() => {
        const original = window.setTimeout;
        window.testTimeoutDelays = [];
        window.setTimeout = function(callback, delay, ...args) {
          if (delay === 20000) {
            window.testTimeoutDelays.push(delay);
            return original(callback, 50, ...args);
          }
          return original(callback, delay, ...args);
        };
      });
      await clickLocation(test);
      assert.deepEqual(await test.page.evaluate(() => testTimeoutDelays), [20000]);
      assert.match(await test.page.locator('#browser-location-detail').innerText(), /定位等待超时/);
      assert.match(await test.page.locator('#browser-location-button').innerText(), /使用当前位置/);
      assert.equal(test.locationRequests.length, 0);
      await assertClean(test);
    });
    await run('anonymous startup then synthetic login still permits GPS', {}, async test => {
      await assertReady(test);
      await test.page.locator('#header-user-area button').click();
      await test.page.locator('#login-username').fill('synthetic-user');
      await test.page.locator('#login-password').fill('synthetic-password');
      await test.page.locator('#login-submit').click();
      await test.page.waitForFunction(() => document.querySelector('#header-user-area').textContent.includes('测试用户'));
      assert.equal(test.logins.length, 1);
      await assertGPS(test);
    });
    await run('existing synthetic session initializes GPS normally', { session: true }, async test => {
      await assertReady(test, true);
      assert.equal(test.authChecks.length, 1);
      await assertGPS(test);
    });
    // Reproduce the previously deployed bug with an in-memory HTML control.
    // This proves the anonymous regression would fail with a non-Promise path.
    const brokenHtml = sourceHtml.replace('async function checkAuthStatus()', 'function checkAuthStatus()');
    assert.notEqual(brokenHtml, sourceHtml, 'control must remove the async fix');
    await run('in-memory pre-fix control reproduces startup error and GPS TDZ', { html: brokenHtml }, async test => {
      assert(test.errors.some(error => /then/.test(error)), test.errors.join('\n'));
      const error = await test.page.evaluate(() => {
        try { readBrowserLocation(); return ''; } catch (failure) { return failure.message; }
      });
      assert.match(error, /before initialization/);
      assert.equal(test.locationRequests.length, 0);
    });
    console.log(`PASS: ${cases.length} isolated location initialization scenarios`);
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
