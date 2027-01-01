const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');

(async () => {
    const root = path.resolve(__dirname, '..');
    const aside = fs.readFileSync(path.join(root,'web/index.html'),'utf8').match(/<aside class="eco-companion"[\s\S]*?<\/aside>/)[0];
    const html = '<!doctype html><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1"><link rel="stylesheet" href="/pet-companion.css">' +
        '<style>body{margin:0;min-height:100vh;background:#f0fdf4}textarea{position:fixed;bottom:0}</style>' + aside + '<textarea id="message-input"></textarea><script src="/pet-companion.js"></script>';
    const browser = await chromium.launch({headless:true,channel:'msedge'});
    const live = process.argv.includes('--public');
    const url = live ? JSON.parse(fs.readFileSync(path.join(root,'.public-run/state.json'),'utf8')).public_url : 'https://pet.test';
    try {
        const context = await browser.newContext({viewport:{width:1360,height:980},hasTouch:true});
        const page = await context.newPage();
        const errors = [];
        page.on('pageerror',error=>errors.push(error.message));
        if (!live) await page.route('https://pet.test/**', route => {
            const name = new URL(route.request().url()).pathname.slice(1);
            if (!name) return route.fulfill({contentType:'text/html',body:html});
            const types={css:'text/css',js:'application/javascript',png:'image/png'};
            return route.fulfill({contentType:types[name.split('.').pop()],body:fs.readFileSync(path.join(root,'web',name))});
        });
        const bounds = () => page.locator('#eco-companion').boundingBox();
        const state = () => page.locator('#eco-companion').getAttribute('data-state');
        const scale = () => page.locator('#eco-companion').evaluate(el=>Number(el.dataset.scale));
        async function drag(dx,dy,selector='#eco-companion-stage') {
            const b = await page.locator(selector).boundingBox();
            await page.mouse.move(b.x+b.width/2,b.y+b.height/2);
            await page.mouse.down(); await page.mouse.move(b.x+b.width/2+dx,b.y+b.height/2+dy,{steps:8}); await page.mouse.up();
        }
        if (live) {
            const manifest = JSON.parse(fs.readFileSync(path.join(JSON.parse(fs.readFileSync(path.join(root,'.public-run/state.json'),'utf8')).release,'manifest.json'),'utf8'));
            for (const name of ['pet-companion.js','pet-companion.css']) {
                const response = await context.request.get(url+'/'+name+'?pet=drag-zoom',{timeout:30000});
                assert.equal(response.status(),200);
                const digest = require('node:crypto').createHash('sha256').update(await response.body()).digest('hex');
                assert.equal(digest,manifest.files['web/'+name]);
            }
        }
        await page.goto(url+'/?pet=drag-zoom',{waitUntil:'domcontentloaded',timeout:60000});
        await page.waitForFunction(()=>window.greenPet);
        assert(await page.locator('#eco-companion').evaluate(el=>el.classList.contains('is-compact')),
            'First desktop visit should dock the companion compactly');
        await page.locator('#eco-companion-toggle').click();
        await page.waitForFunction(()=>!document.querySelector('#eco-companion').classList.contains('is-compact'));
        const initial = await bounds();
        await drag(-180,-180);
        const moved = await bounds();
        assert(moved.x < initial.x-150 && moved.y < initial.y-150,'Mouse drag did not move companion');
        assert.equal(await state(),'idle','Dragging must not trigger interaction');
        const b = await page.locator('#eco-companion-stage').boundingBox();
        await page.mouse.move(b.x+b.width/2,b.y+b.height/2); await page.mouse.wheel(0,-100);
        await page.waitForFunction(()=>Number(document.querySelector('#eco-companion').dataset.scale)>1.1);
        const enlarged = await scale();
        await page.reload(); await page.waitForFunction(()=>window.greenPet);
        assert(Math.abs(await scale()-enlarged)<.002,'Scale not persisted');
        assert((await bounds()).x < initial.x-100,'Position not persisted');
        const beforeHandle=await scale();
        await drag(28,28,'.eco-companion-resize');
        assert(await scale()>beforeHandle,'Resize handle failed');
        await page.locator('[data-pet-size="smaller"]').click();
        await page.locator('[data-pet-size="reset"]').click();
        assert.equal(await scale(),1);
        assert(Math.abs((await bounds()).x-initial.x)<2,'Reset did not restore default docking');
        await drag(-3000,-3000);
        let edge=await bounds(); assert(edge.x>=11 && edge.y>=11,'Pet escaped top-left');
        await drag(3000,3000);
        edge=await bounds(); assert(edge.x+edge.width<=1360-11 && edge.y+edge.height<=980-11,'Pet escaped bottom-right');
        await page.locator('[data-pet-size="reset"]').click();
        await page.setViewportSize({width:390,height:844});
        await page.waitForFunction(()=>document.querySelector('#eco-companion').classList.contains('is-compact'));
        const mobileStart = await bounds();
        const cdp = await context.newCDPSession(page);
        const stage = await page.locator('#eco-companion-stage').boundingBox();
        const x=stage.x+stage.width/2, y=stage.y+stage.height/2;
        await cdp.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[{x,y,id:1}]});
        await cdp.send('Input.dispatchTouchEvent',{type:'touchMove',touchPoints:[{x:x-100,y:y-110,id:1}]});
        await cdp.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});
        assert((await bounds()).x<mobileStart.x-80,'Touch drag failed');
        assert(await page.locator('#eco-companion').evaluate(el=>el.classList.contains('is-compact')),'Touch drag expanded pet unexpectedly');
        const touchStage = await page.locator('#eco-companion-stage').boundingBox();
        const px=touchStage.x+touchStage.width/2, py=touchStage.y+touchStage.height/2;
        const prePinch=await scale();
        await cdp.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[{x:px-12,y:py,id:2},{x:px+12,y:py,id:3}]});
        await cdp.send('Input.dispatchTouchEvent',{type:'touchMove',touchPoints:[{x:px-24,y:py,id:2},{x:px+24,y:py,id:3}]});
        await cdp.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});
        assert(await scale()>prePinch*1.5,'Two-finger pinch did not zoom');
        await page.reload(); await page.waitForFunction(()=>window.greenPet);
        assert(await scale()>1.5,'Mobile scale not restored');
        await page.setViewportSize({width:1360,height:980});
        await page.waitForFunction(()=>!document.querySelector('#eco-companion').classList.contains('is-compact'));
        assert.equal(await scale(),1,'Mobile settings contaminated desktop settings');
        await page.emulateMedia({reducedMotion:'reduce'});
        assert.equal(await page.locator('#eco-companion-stage img').evaluate(el=>getComputedStyle(el).animationName),'none');
        await page.locator('#eco-companion-bubble').click();
        assert.match(await page.locator('#message-input').inputValue(),/低碳/);
        assert.equal(errors.length,0,errors.join('\n'));
        const result = {status:'passed',environment:live?'real_public_https':'isolated_fixture',public_url:live?url:null,
            checks:'mouse drag, wheel, handle, reset, viewport bounds, persistence, touch drag, pinch zoom, device isolation and reduced motion',page_errors:errors};
        if (live) {
            const receipt=JSON.parse(fs.readFileSync(path.join(root,'.dev-run/pet-publication.json'),'utf8'));
            const current=JSON.parse(fs.readFileSync(path.join(root,'.public-run/state.json'),'utf8'));
            assert.deepEqual(current.server,receipt.server); assert.deepEqual(current.tunnel,receipt.tunnel);
            assert.equal(current.public_url,receipt.public_url);
            fs.writeFileSync(path.join(receipt.backup,'drag-zoom-online-check.json'),JSON.stringify(result,null,2));
        }
        console.log(JSON.stringify(result));
    } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
