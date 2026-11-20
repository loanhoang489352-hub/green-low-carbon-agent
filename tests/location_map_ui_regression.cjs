// Execute the renderer and viewport math; do not request a real user's GPS.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../web/travel-map.js'), 'utf8');

function container(id = 'same-message') {
    const image = { style: {} }, status = { textContent: '' }, staticEl = {style: {}, appendChild() {}, querySelector() { return {style: {}}; }};
    return { innerHTML: '', style: {}, isConnected: true, clientWidth: 700, clientHeight: 320,
        appendChild(el) { this.child = el; },
        attrs: {'data-message-id': id},
        setAttribute(name, value) { this.attrs[name] = value; },
        getAttribute(name) { return this.attrs[name] || null; },
        querySelector: sel => sel === '.travel-staticmap-bg' ? image : sel === '.travel-map-status' ? status : sel === '.travel-svg-map' ? staticEl : null,
        image, status };
}
function runtime() {
    const sandbox = { console: { log() {}, error() {} }, AbortController,
        setTimeout: (fn, ms) => { const timer = setTimeout(fn, ms); timer.unref(); return timer; }, clearTimeout,
        fetch: async () => ({ ok: true, json: async () => ({ interactive: false, code: 'MAP_JS_NOT_CONFIGURED' }) }),
        location: { origin: 'https://example.test' },
        document: { head: { appendChild() {} }, createElement: () => ({style: {}, isConnected: true, appendChild() {}, addEventListener() {}, setAttribute() {}}) },
    };
    sandbox.window = sandbox;
    vm.createContext(sandbox);
    vm.runInContext(source, sandbox);
    return sandbox;
}
const tool = { origin: '合成测试起点', destination: '合成测试终点',
    origin_coord: { lng: 116.3, lat: 39.8 }, destination_coord: { lng: 116.6, lat: 40.1 },
    routes: [{ type: '步行', polyline: '116.3,39.8;116.4,39.95;116.6,40.1' },
             { type: '自驾', polyline: '116.3,39.8;116.45,40.2;116.6,40.1' }] };

async function main() {
    const ui = runtime();
    for (const points of [
        [{lat: 39.8, lng: 116.3}, {lat: 40.2, lng: 116.6}],
        [{lat: 22.5, lng: 113.9}, {lat: 22.51, lng: 114.2}],
        [{lat: 50, lng: 100}, {lat: 55, lng: 105}],
        [{lat: 39.9, lng: 116.4}, {lat: 39.9, lng: 116.4}],
    ]) {
        const view = ui.travelStaticViewport(points, 800, 500);
        assert(view.zoom >= 1 && view.zoom <= 17);
        for (const point of points) {
            const [x, y] = view.project(point);
            assert(x >= 45 && x <= 755 && y >= 45 && y <= 455,
                'All route points must fit the actual static image viewport with marker padding');
        }
        const [x, y] = view.project(view.center);
        assert(Math.abs(x - 400) < 1e-6 && Math.abs(y - 250) < 1e-6);
    }
    const fallback = container();
    assert.equal(ui.renderTravelMap(fallback, tool, 0), true);
    assert(fallback.innerHTML.includes('object-fit:contain'));
    assert(!fallback.innerHTML.includes('background-size:cover'));
    assert(fallback.innerHTML.includes('/api/staticmap?bbox='));
    assert(fallback.innerHTML.includes('&amp;location='));
    assert(fallback.innerHTML.includes('aspect-ratio:8/5'));
    fallback.image.onerror();
    assert(fallback.status.textContent.includes('完整路线示意图'));
    assert(fallback.innerHTML.includes('<path '), 'A failed tile/background must preserve route geometry');

    const manyPoints = Array.from({length: 1003}, (_, i) => `${116.3 + i / 100000},${39.8 + i / 100000}`).join(';');
    const longRoute = container();
    ui.renderTravelMap(longRoute, {...tool, routes: [{type: '步行', polyline: manyPoints}]}, 0);
    const viewport = ui.travelStaticViewport([{lat: 39.8, lng: 116.3}, {lat: 40.1, lng: 116.6}], 800, 500);
    const last = viewport.project({lat: 39.81002, lng: 116.31002}).map(x => x.toFixed(1));
    assert(longRoute.innerHTML.includes(`L${last[0]},${last[1]}`), 'Polyline sampling must preserve the last route point');

    const maps = [], observers = [];
    class FakeMap {
        constructor(el) { this.el = el; this.events = {}; this.overlays = []; this.fitCalls = 0; this.resizeCalls = 0; maps.push(this); }
        on(name, fn) { (this.events[name] ||= []).push(fn); }
        emit(name) { for (const fn of this.events[name] || []) fn(); }
        remove() { this.overlays = []; }
        getAllOverlays() { return this.overlays; }
        clearMap() { this.overlays = []; }
        setFitView() { this.fitCalls++; }
        resize() { this.resizeCalls++; }
        destroy() { this.destroyed = true; }
    }
    class Overlay { constructor(opts) { opts.map.overlays.push(opts); } on() {} }
    ui.AMap = { Map: FakeMap, Marker: Overlay, Polyline: Overlay, Pixel: class {} };
    ui.ResizeObserver = class { constructor(fn) { this.fn = fn; observers.push(this); } observe(el) { this.el = el; } disconnect() {} };
    ui.requestAnimationFrame = fn => fn();
    const first = container(), second = container();
    first.clientWidth = 0;
    ui.renderTravelMap(first, tool, 0);
    ui.renderTravelMap(second, tool, 0);
    await new Promise(resolve => setImmediate(resolve));
    assert(first.innerHTML.includes('<svg') && first.child.style.cssText.includes('visibility:hidden'),
        'Routes remain visible until the authorized interactive map reports completion');
    assert.equal(maps.length, 2, 'Distinct DOM containers with identical message IDs need isolated maps');
    maps[0].emit('complete');
    maps[1].emit('complete');
    const initialFits = maps[0].fitCalls;
    maps[0].emit('complete');
    assert.equal(maps[0].fitCalls, initialFits, 'Tile completion after user zoom must not reset the viewport');
    first.clientWidth = 700;
    const before = maps[0].fitCalls;
    observers[0].fn();
    assert(maps[0].fitCalls > before && maps[0].resizeCalls > 0, 'A hidden map must refit when its container becomes visible');
    ui.renderTravelMap(first, tool, 1);
    assert.equal(maps.length, 2, 'Changing route focus reuses only the container-owned map');
    assert.equal(first._amapFocusIndex, 1);
    const secondPaths = maps[1].overlays.filter(o => o.path);
    assert(secondPaths.length >= 2, 'Changing first map must not clear the second map');
    maps[0].emit('error');
    assert.equal(first._amapMap, null);
    assert(first.innerHTML.includes('<svg'), 'An SDK error must restore static SVG routes');
    await new Promise(resolve => setImmediate(resolve));
    console.log('Location/map UI regression: viewport, image failure, complete geometry, instance isolation, hidden resize and SDK failure passed.');
}
main().catch(error => { console.error(error); process.exitCode = 1; });
