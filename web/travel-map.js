/**
 * renderTravelMap / renderSVGMap: AMap interactive map with aligned static fallback.
 * AMap routes are GCJ02. The static image and SVG share one Mercator viewport;
 * no external map SDK failure can erase the provider's route geometry.
 *
 * 用法:
 *   renderTravelMap(containerEl, toolResult)
 *     - containerEl: DOM 元素(已存在的 .travel-card 容器)
 *     - toolResult: {origin, destination, origin_coord, destination_coord, routes: [{type, polyline, ...}]}
 *
 * 数据契约:
 *   - toolResult.routes[i].polyline: 高德编码字符串(lng,lat;lng,lat;...)
 *   - toolResult.origin_coord / destination_coord: {lat, lng} 用于 marker
 */
(function (global) {
    'use strict';

    /**
     * 解码高德 polyline 字符串 → [{lat, lng}, ...]
     * 格式:"lng1,lat1;lng2,lat2;..."
     * 兼容缺分号(逗号分隔)、缺逗号(空格分隔)的鲁棒解析
     */
    function decodeAmapPolyline(str) {
        if (!str || typeof str !== 'string') return [];
        var points = [];
        // 高德返回的 polyline 段间用 ; 分隔,坐标用 , 分隔
        var segments = str.split(';');
        for (var i = 0; i < segments.length; i++) {
            var seg = segments[i].trim();
            if (!seg) continue;
            // 兼容 "lng,lat" / "lng lat" 两种格式
            var parts = seg.split(/[,\s]+/);
            if (parts.length >= 2) {
                var lng = parseFloat(parts[0]);
                var lat = parseFloat(parts[1]);
                if (!isNaN(lng) && !isNaN(lat) && Math.abs(lat) <= 90 && Math.abs(lng) <= 180) {
                    points.push({ lat: lat, lng: lng });
                }
            }
        }
        return points;
    }

    /**
     * 计算一组 {lat,lng} 的中心点(用于 fitBounds)
     */
    function computeCenter(points) {
        if (!points || points.length === 0) return { lat: 39.9042, lng: 116.4074 }; // 北京兜底
        var sumLat = 0, sumLng = 0;
        for (var i = 0; i < points.length; i++) {
            sumLat += points[i].lat;
            sumLng += points[i].lng;
        }
        return { lat: sumLat / points.length, lng: sumLng / points.length };
    }

    function hasRouteGeometry(route) {
        return Boolean(route && (route.polyline || (Array.isArray(route.geometry_segments) && route.geometry_segments.length)));
    }

    function routePolylineKey(route) {
        if (!route || typeof route !== 'object') return '';
        if (typeof route.polyline === 'string' && route.polyline) return route.polyline;
        return Array.isArray(route.geometry_segments) ? route.geometry_segments.join(';') : '';
    }

    function routeSegments(route) {
        // New responses preserve provider segment boundaries. An absent road
        // section is a gap, never a straight connector to the next section.
        var raw = Array.isArray(route.geometry_segments) ? route.geometry_segments : [route.polyline];
        return raw.map(decodeAmapPolyline).filter(function (points) { return points.length > 1; });
    }

    function visibleRoute(data, index, focus) {
        return data.show_all_routes === true || index === focus;
    }

    function mercatorPoint(point, zoom) {
        var lat = Math.max(-85.05112878, Math.min(85.05112878, point.lat));
        var sin = Math.sin(lat * Math.PI / 180);
        var world = 256 * Math.pow(2, zoom);
        return { x: (point.lng + 180) / 360 * world,
            y: (0.5 - Math.log((1 + sin) / (1 - sin)) / (4 * Math.PI)) * world };
    }

    function staticViewport(points, width, height) {
        var projected = points.map(function (p) { return mercatorPoint(p, 0); });
        var xs = projected.map(function (p) { return p.x; }), ys = projected.map(function (p) { return p.y; });
        var minX = Math.min.apply(null, xs), maxX = Math.max.apply(null, xs);
        var minY = Math.min.apply(null, ys), maxY = Math.max.apply(null, ys);
        var zoom = Math.min(17, Math.floor(Math.log2(Math.min(
            (width - 100) / Math.max(maxX - minX, 0.0001),
            (height - 100) / Math.max(maxY - minY, 0.0001)))));
        zoom = Math.max(1, zoom);
        var center = { lng: (minX + maxX) / 512 * 360 - 180,
            lat: Math.atan(Math.sinh(Math.PI * (1 - (minY + maxY) / 256))) * 180 / Math.PI };
        var cp = mercatorPoint(center, zoom);
        return { zoom: zoom, center: center, project: function (point) {
            var p = mercatorPoint(point, zoom);
            return [width / 2 + p.x - cp.x, height / 2 + p.y - cp.y];
        }};
    }

    async function ensureInitRelay(config) {
        if (!config.init_relay || !global.isSecureContext || !global.navigator || !global.navigator.serviceWorker) return false;
        var workers = global.navigator.serviceWorker, ownPath = '/amap-init-worker.js', timer;
        var isOwn = function (worker) { return worker && new URL(worker.scriptURL).origin === global.location.origin && new URL(worker.scriptURL).pathname === ownPath; };
        var job = (async function () {
            var existing = await workers.getRegistration('/');
            if (existing && !isOwn(existing.active || existing.waiting || existing.installing)) return false;
            if (workers.controller && !isOwn(workers.controller)) return false;
            if (isOwn(workers.controller)) return true;
            await workers.register(ownPath + '?v=20261115.1', {scope: '/', updateViaCache: 'none'});
            var deadline = Date.now() + 4000;
            while (Date.now() < deadline) {
                if (isOwn(workers.controller)) return true;
                await new Promise(function (resolve) { setTimeout(resolve, 50); });
            }
            return false;
        })();
        try { return await Promise.race([job, new Promise(function (resolve) { timer = setTimeout(function () { resolve(false); }, 5000); })]); }
        catch (_) { return false; }
        finally { clearTimeout(timer); }
    }

    var _amapLoader = null, _amapInteractive = null, _amapConfigCode = '';
    function ensureAMap() {
        if (global.AMap && global.AMap.Map) return Promise.resolve(global.AMap);
        if (_amapInteractive === false) return Promise.reject(new Error(_amapConfigCode));
        if (_amapLoader) return _amapLoader;
        _amapLoader = (async function () {
            var controller = new AbortController(), timer = setTimeout(function () { controller.abort(); }, 6000);
            var config;
            try {
                var response = await fetch('/api/map/config', { signal: controller.signal, cache: 'no-store' });
                if (!response.ok) throw new Error('MAP_CONFIG_UNAVAILABLE');
                config = await response.json();
            } finally { clearTimeout(timer); }
            _amapInteractive = !!(config.interactive && config.js_key);
            _amapConfigCode = config.code || 'MAP_JS_NOT_CONFIGURED';
            if (!_amapInteractive) throw new Error(_amapConfigCode);
            global._AMapSecurityConfig = { serviceHost: global.location.origin + config.service_host };
            await ensureInitRelay(config);
            return new Promise(function (resolve, reject) {
                var script = document.createElement('script');
                var timeout = setTimeout(function () { cleanup(); reject(new Error('MAP_SDK_TIMEOUT')); }, 12000);
                function cleanup() { clearTimeout(timeout); script.remove(); delete global.greenAgentAMapLoaded; }
                global.greenAgentAMapLoaded = function () {
                    cleanup();
                    if (global.AMap && global.AMap.Map) resolve(global.AMap);
                    else reject(new Error('MAP_SDK_INVALID'));
                };
                script.async = true;
                script.onerror = function () { cleanup(); reject(new Error('MAP_SDK_NETWORK_ERROR')); };
                script.src = 'https://webapi.amap.com/maps?v=2.0&key=' + encodeURIComponent(config.js_key) + '&callback=greenAgentAMapLoaded';
                document.head.appendChild(script);
            });
        })().catch(function (error) {
            _amapLoader = null; // A transient SDK/config failure must be retryable.
            throw error;
        });
        return _amapLoader;
    }

    function showMapStatus(containerEl, text) {
        var status = containerEl.querySelector('.travel-map-status');
        if (status) status.textContent = text;
    }

    function updateMapModeControls(containerEl) {
        if (!containerEl.querySelectorAll) return;
        containerEl.querySelectorAll('.travel-map-mode-control').forEach(function (button) {
            if (!button.hasAttribute('data-map-mode')) return;
            if (!button.hasAttribute('data-map-mode')) return;
            var interactive = button.getAttribute('data-map-mode') === 'interactive';
            button.hidden = !interactive && _amapInteractive === false;
            button.textContent = interactive
                ? (_amapInteractive === false ? '重新检查交互地图' : '交互地图') : '静态地图';
        });
    }

    function mapUnavailableMessage() {
        if (_amapInteractive !== false) return '交互地图暂不可用';
        return _amapConfigCode === 'MAP_JS_DISABLED'
            ? '交互地图尚未启用，可点击“重新检查交互地图”更新状态'
            : '交互地图尚未配置完成，可点击“重新检查交互地图”更新状态';
    }

    function verifiedPlaces(data) {
        return (Array.isArray(data.places) ? data.places : []).filter(function (p) {
            return p && p.status === 'verified' && p.coordinate_system === 'gcj02' &&
                p.lng !== null && p.lat !== null && p.lng !== '' && p.lat !== '' &&
                Number.isFinite(Number(p.lng)) && Number.isFinite(Number(p.lat)) &&
                Math.abs(Number(p.lng)) <= 180 && Math.abs(Number(p.lat)) <= 85;
        }).slice(0, 8).map(function (p) { return Object.assign({}, p, {lng:Number(p.lng), lat:Number(p.lat)}); });
    }

    /**
     * 渲染旅行地图到指定容器
     * Draw a real static basemap first, then enhance with the configured AMap SDK.
     * @param {HTMLElement} containerEl - .travel-card 内的 map 占位 div
     * @param {Object} toolResult - 后端 tool_result 数据
     * @param {number} [focusIndex] - 默认聚焦的路线索引(0-based),默认 0
     * @returns {boolean} - true=成功渲染, false=降级
     */
    function renderTravelMap(containerEl, toolResult, focusIndex) {
        if (!containerEl || !toolResult) return false;
        var routes = toolResult.routes || [];
        // An itinerary may have verified public places before any route succeeds.
        var places = verifiedPlaces(toolResult);
        var hasPolyline = routes.some(function (r) { return r && r.polyline; });
        if (!hasPolyline && !places.length) {
            console.log('[TravelMap] 无 polyline 数据,降级 CSS 路线条');
            return false;
        }

        if (typeof focusIndex !== 'number' || focusIndex < 0 || focusIndex >= routes.length) {
            focusIndex = 0;
        }

        containerEl._mapRenderVersion = (containerEl._mapRenderVersion || 0) + 1;
        var version = containerEl._mapRenderVersion;
        containerEl._amapToolResult = toolResult;
        containerEl._amapFocusIndex = focusIndex;
        containerEl.setAttribute('data-focus-index', String(focusIndex));
        try {
            if (containerEl._amapMap && containerEl._amapElement && containerEl._amapElement.isConnected) {
                renderAMap(containerEl, toolResult, focusIndex);
            } else {
                disposeAMap(containerEl);
                if (!hasCurrentRoadPreview(containerEl, toolResult, focusIndex)) {
                    renderSVGMap(containerEl, toolResult, routes, focusIndex);
                }
                if (!containerEl._preferStaticMap && !toolResult.archived_public_days) {
                    ensureAMap().then(function () {
                        // Clicking a scheme while the SDK loads must only draw
                        // the latest selection, and never revive removed cards.
                        if (version !== containerEl._mapRenderVersion || !containerEl.isConnected || containerEl._preferStaticMap) return;
                        try { renderAMap(containerEl, toolResult, focusIndex); }
                        catch (_) { useStaticMap(containerEl, '交互地图暂不可用'); }
                    }).catch(function () {
                        if (version === containerEl._mapRenderVersion && containerEl.isConnected && !containerEl._preferStaticMap) {
                            updateMapModeControls(containerEl);
                            containerEl._mapFallbackMessage = mapUnavailableMessage();
                            var statusMessage = containerEl._staticMapStatus === 'failed'
                                ? '地图底图暂不可用，当前显示路线示意图。'
                                : containerEl._staticMapStatus === 'loaded'
                                    ? '高德静态地图 · 选择方案可切换路线'
                                    : '正在加载高德静态底图…';
                            showMapStatus(containerEl, statusMessage + ' · ' + containerEl._mapFallbackMessage);
                        }
                    });
                }
            }
        } catch (e) {
            console.error('[TravelMap] 渲染失败:', e);
            containerEl.innerHTML = '<div class="travel-map-error">⚠️ 地图渲染失败:' + escapeHtml(String(e && e.message || e)) + '</div>';
            return false;
        }

        return true;
    }

    function disposeAMap(containerEl) {
        if (containerEl._mapReadyTimer) clearTimeout(containerEl._mapReadyTimer);
        if (containerEl._mapResizeObserver) containerEl._mapResizeObserver.disconnect();
        if (containerEl._amapMap) { try { containerEl._amapMap.destroy(); } catch (_) {} }
        if (containerEl._amapElement) containerEl._amapElement.remove();
        containerEl._mapReadyTimer = null;
        containerEl._mapResizeObserver = null;
        containerEl._amapMap = null;
        containerEl._amapElement = null;
    }

    function hasCurrentRoadPreview(containerEl, data, focusIndex) {
        return data && containerEl._staticMapStatus === 'loaded' &&
            containerEl._staticMapData === data && containerEl._staticMapFocus === (focusIndex || 0) &&
            !!containerEl.querySelector('.travel-staticmap-bg');
    }

    function useStaticMap(containerEl, message) {
        disposeAMap(containerEl);
        containerEl._preferStaticMap = true;
        containerEl._mapFallbackMessage = message || '';
        var data = containerEl._amapToolResult;
        var keepRoadPreview = hasCurrentRoadPreview(containerEl, data, containerEl._amapFocusIndex || 0);
        if (keepRoadPreview) {
            var preview = containerEl.querySelector('.travel-svg-map');
            var wrap = preview && preview.querySelector('.travel-staticmap-wrap');
            if (wrap) wrap.style.display = '';
            if (preview) preview.style.paddingTop = '';
            containerEl.style.height = 'auto';
            containerEl.querySelectorAll('.travel-preview-control').forEach(function (el) { el.hidden = false; });
            showMapStatus(containerEl, '道路地图可拖动、缩放 · 底图与路线同步更新' + (message ? ' · ' + message : ''));
        } else {
            if (data) renderSVGMap(containerEl, data, data.routes || [], containerEl._amapFocusIndex || 0);
            if (message) showMapStatus(containerEl, message);
        }
    }

    // P6.S.x: 高德 JS API 交互地图 —— 可拖拽/缩放,点卡片重画并高亮该方案
    function renderAMap(containerEl, toolResult, focusIndex) {
        var AMap = global.AMap;
        containerEl._mapFallbackMessage = '';
        var routes = toolResult.routes || [];
        var places = verifiedPlaces(toolResult);
        var center = places[0] || ((toolResult.origin_coord && toolResult.origin_coord.lng) ? toolResult.origin_coord
            : (toolResult.destination_coord || { lat: 39.9, lng: 116.4 }));
        var map;
        if (containerEl._amapMap) {
            map = containerEl._amapMap;
            // 显式移除所有 overlay(clearMap 在某些版本下清不干净,导致切卡片不刷新)
            try { map.remove(map.getAllOverlays()); } catch (e) { map.clearMap(); }
        } else {
            containerEl.style.position = 'relative';
            containerEl.style.width = '100%';
            var mapHeight = Math.max(300, Math.min(420, Math.round(containerEl.clientWidth * 0.625)));
            var interactiveEl = document.createElement('div');
            interactiveEl.className = 'travel-interactive-map';
            interactiveEl.style.cssText = 'position:absolute;top:0;left:0;width:100%;height:' + mapHeight + 'px;visibility:hidden;';
            containerEl.appendChild(interactiveEl);
            containerEl._amapElement = interactiveEl;
            // Map.complete alone may fire even if the SDK /web/init failed.
            var roadLayer = typeof AMap.TileLayer === 'function' ? new AMap.TileLayer() : null;
            map = new AMap.Map(interactiveEl, {
                zoom: 13,
                center: [center.lng, center.lat],
                mapStyle: 'amap://styles/normal',
                viewMode: '2D', resizeEnable: true,
                dragEnable: true, zoomEnable: true, scrollWheel: false,
                ...(roadLayer ? {layers: [roadLayer]} : {}),
            });
            // Handle the standard wheel event explicitly: some embedded Edge
            // surfaces deliver wheel without the legacy SDK mousewheel event.
            var zoomBy = function (delta) {
                if (containerEl._amapMap !== map || typeof map.setZoom !== 'function') return;
                var range = typeof map.getZooms === 'function' ? map.getZooms() : [2, 20];
                var zoom = Math.max(range[0], Math.min(range[1], map.getZoom() + delta));
                map.setZoom(zoom, true);
            };
            var lastWheelAt = 0;
            interactiveEl.addEventListener('wheel', function (event) {
                if (event.ctrlKey || event.metaKey || !event.deltaY) return;
                event.preventDefault(); event.stopImmediatePropagation();
                var now = Date.now();
                if (now - lastWheelAt < 100) return;
                lastWheelAt = now;
                zoomBy(event.deltaY < 0 ? 1 : -1);
            }, {passive: false, capture: true});
            var zoomControls = document.createElement('div');
            zoomControls.style.cssText = 'position:absolute;right:12px;top:12px;z-index:120;display:grid;gap:4px;';
            [['＋', '放大地图', 1], ['−', '缩小地图', -1]].forEach(function (item) {
                var button = document.createElement('button');
                button.type = 'button'; button.textContent = item[0]; button.setAttribute('aria-label', item[1]);
                button.style.cssText = 'width:34px;height:34px;background:white;color:#176451;border:1px solid #aacabb;border-radius:7px;font-size:23px;cursor:pointer;';
                button.addEventListener('click', function (event) { event.stopPropagation(); zoomBy(item[2]); });
                zoomControls.appendChild(button);
            });
            interactiveEl.appendChild(zoomControls);
            containerEl._amapMap = map;
            containerEl._mapReadyTimer = setTimeout(function () {
                if (containerEl._amapMap !== map) return;
                useStaticMap(containerEl, '道路底图加载超时，已保留路线；可重新加载底图');
            }, 35000);
            function revealRoadMap() {
                if (containerEl._amapMap !== map) return;
                // Tile layers can complete again after zoom/tile updates.
                // Initialization must not reset the user's later viewport.
                if (!containerEl._mapReadyTimer) return;
                clearTimeout(containerEl._mapReadyTimer);
                containerEl._mapReadyTimer = null;
                interactiveEl.style.visibility = 'visible';
                containerEl.style.height = (mapHeight + 80) + 'px';
                var staticEl = containerEl.querySelector('.travel-svg-map');
                var staticWrap = staticEl && staticEl.querySelector('.travel-staticmap-wrap');
                if (staticWrap) staticWrap.style.display = 'none';
                if (staticEl) staticEl.style.paddingTop = mapHeight + 'px';
                containerEl.querySelectorAll('.travel-preview-control').forEach(function (el) { el.hidden = true; });
                showMapStatus(containerEl, '可拖动、缩放 · 点击方案切换路线 · 底图异常时可重新加载');
            }
            if (roadLayer && typeof roadLayer.on === 'function') roadLayer.on('complete', revealRoadMap);
            else map.on('complete', revealRoadMap); // Older SDK adapter compatibility.
            map.on('error', function () {
                if (containerEl._amapMap === map) useStaticMap(containerEl, '交互地图服务返回异常');
            });
            var lastWidth = 0, lastHeight = 0;
            var refreshSize = function () {
                if (containerEl._amapMap !== map) return;
                if (!containerEl.isConnected) {
                    if (containerEl._mapResizeObserver) containerEl._mapResizeObserver.disconnect();
                    return;
                }
                var width = containerEl.clientWidth, height = containerEl.clientHeight;
                if (!width || (width === lastWidth && height === lastHeight)) return;
                lastWidth = width; lastHeight = height;
                if (typeof map.resize === 'function') map.resize();
                try { map.setFitView(containerEl._amapSelectedOverlays || null, false, [45, 35, 45, 35]); } catch (_) {}
            };
            if (global.ResizeObserver) {
                containerEl._mapResizeObserver = new ResizeObserver(function () {
                    (global.requestAnimationFrame || setTimeout)(refreshSize);
                });
                containerEl._mapResizeObserver.observe(containerEl);
            }
        }
        // A/B 标记
        var selectedOverlays = [];
        places.forEach(function (place, index) {
            selectedOverlays.push(new AMap.Marker({position:[place.lng, place.lat], map:map,
                title:String(place.name || '地点'), label:{content:String(index + 1), offset:new AMap.Pixel(0, -8)}}));
        });
        if (toolResult.origin_coord) {
            selectedOverlays.push(new AMap.Marker({
                position: [toolResult.origin_coord.lng, toolResult.origin_coord.lat],
                map: map, title: toolResult.origin || '起点',
                label: { content: 'A', offset: new AMap.Pixel(-10, -10) },
            }));
        }
        if (toolResult.destination_coord) {
            selectedOverlays.push(new AMap.Marker({
                position: [toolResult.destination_coord.lng, toolResult.destination_coord.lat],
                map: map, title: toolResult.destination || '终点',
                label: { content: 'B', offset: new AMap.Pixel(10, -10) },
            }));
        }
        // 路线折线:每条一个颜色(切换方案时颜色/粗细明显变化),聚焦=亮绿粗线
        var palette = ['#6366f1', '#f59e0b', '#dc2626', '#0ea5e9'];
        routes.forEach(function (r, idx) {
            if (!visibleRoute(toolResult, idx, focusIndex)) return;
            routeSegments(r).forEach(function (points) {
            var pts = points.map(function (p) { return [p.lng, p.lat]; });
            var isFocus = toolResult.show_all_routes === true || (typeof focusIndex === 'number' && focusIndex === idx);
            var color = isFocus ? '#11998e' : palette[idx % palette.length];
            var line = new AMap.Polyline({
                path: pts, map: map,
                strokeColor: color,
                strokeWeight: isFocus ? 8 : 4,
                strokeOpacity: isFocus ? 1 : 0.28,
                lineJoin: 'round', lineCap: 'round',
                zIndex: isFocus ? 60 : 30,
                showDir: isFocus
            });
            selectedOverlays.push(line);
            line.on('click', function () {
                var messageId = containerEl.getAttribute('data-message-id');
                if (messageId && typeof global.selectTravelRoute === 'function') global.selectTravelRoute(messageId, idx);
                else renderTravelMap(containerEl, toolResult, idx);
            });
            });
        });
        containerEl._amapSelectedOverlays = selectedOverlays.length ? selectedOverlays : null;
        try { map.setFitView(containerEl._amapSelectedOverlays, false, [45, 35, 45, 35]); } catch (e) {}
        // 供点卡片重画时复用(存到容器上,index.html selectTravelRoute 会再调 renderTravelMap)
        containerEl._amapMap = map;
        containerEl._amapToolResult = toolResult;
        containerEl._amapFocusIndex = focusIndex;
        containerEl.setAttribute('data-focus-index', String(focusIndex));
        showMapStatus(containerEl, places.length ? '已核验公共地点 · 仅显示已取得的真实路线 · 可切换静态地图' :
            '已选择：' + ((routes[focusIndex] || {}).type || ('方案 ' + (focusIndex + 1))) + ' · 可切换静态地图');
    }

    /**
     * P6.S.24 + Bug13 + Bug15: 高德静态地图作底图 + 路线 overlay
     * 高德静态地图: 单 HTTP 请求返单张带真实道路/建筑/水系的 PNG
     * 我们用代理 /api/staticmap(避免 API key 暴露前端)
     * 然后叠 SVG 折线 + A/B 标记(独立于底图,永远能渲染)
     */
    function renderSVGMap(containerEl, toolResult, routes, focusIndex, viewOverride) {
        var offline = toolResult.archived_public_days === true;
        var places = verifiedPlaces(toolResult);
        // 收集所有折线点
        var allPolylines = [];
        routes.forEach(function (r, idx) {
            if (!visibleRoute(toolResult, idx, focusIndex)) return;
            routeSegments(r).forEach(function (pts) {
                allPolylines.push({ index: idx, points: pts, route: r });
            });
        });

        if (allPolylines.length === 0 && !places.length) {
            containerEl.innerHTML = '<div class="travel-map-loading">⚠️ 路线数据为空</div>';
            return;
        }

        // 计算 bounding box
        var minLat = Infinity, maxLat = -Infinity, minLng = Infinity, maxLng = -Infinity;
        places.forEach(function (p) {
            minLat = Math.min(minLat, p.lat); maxLat = Math.max(maxLat, p.lat);
            minLng = Math.min(minLng, p.lng); maxLng = Math.max(maxLng, p.lng);
        });
        allPolylines.forEach(function (pl) {
            pl.points.forEach(function (p) {
                if (p.lat < minLat) minLat = p.lat;
                if (p.lat > maxLat) maxLat = p.lat;
                if (p.lng < minLng) minLng = p.lng;
                if (p.lng > maxLng) maxLng = p.lng;
            });
        });
        if (toolResult.origin_coord) {
            minLat = Math.min(minLat, toolResult.origin_coord.lat);
            maxLat = Math.max(maxLat, toolResult.origin_coord.lat);
            minLng = Math.min(minLng, toolResult.origin_coord.lng);
            maxLng = Math.max(maxLng, toolResult.origin_coord.lng);
        }
        if (toolResult.destination_coord) {
            minLat = Math.min(minLat, toolResult.destination_coord.lat);
            maxLat = Math.max(maxLat, toolResult.destination_coord.lat);
            minLng = Math.min(minLng, toolResult.destination_coord.lng);
            maxLng = Math.max(maxLng, toolResult.destination_coord.lng);
        }
        var W = 800, H = 500;
        var viewport = staticViewport([{lat: minLat, lng: minLng}, {lat: maxLat, lng: maxLng}], W, H);
        if (viewOverride) viewport = rasterViewport(viewOverride.center, viewOverride.zoom, W, H);
        var zoom = viewport.zoom;

        // 高德静态图 markers(起点 A 绿色 / 终点 B 红色)
        var markersParam = '';
        if (toolResult.origin_coord) {
            markersParam += 'mid,0x11998e,A:' + toolResult.origin_coord.lng + ',' + toolResult.origin_coord.lat;
        }
        if (toolResult.destination_coord) {
            if (markersParam) markersParam += ';';
            markersParam += 'mid,0xef4444,B:' + toolResult.destination_coord.lng + ',' + toolResult.destination_coord.lat;
        }

        // 高德静态图 paths(高德一次只能 4 条,我们的 4 个方案刚好)
        var pathsParam = '';
        for (var pi = 0; pi < allPolylines.length && pi < 4; pi++) {
            var pl = allPolylines[pi];
            var isFocus = toolResult.show_all_routes === true || (pl.index === focusIndex);
            var color = isFocus ? '0x11998e' : '0x9ca3af';
            var weight = isFocus ? 6 : 3;
            var ptsStr = pl.points.map(function (p) { return p.lng + ',' + p.lat; }).join(';');
            if (pathsParam) pathsParam += '|';
            pathsParam += weight + ',' + color + ',1,' + ptsStr;  // 1 = solid
        }

        // 静态图 URL(走代理) —— 只要真实路网底图;路线折线与 A/B 标记由下方 SVG overlay 绘制。
        // (amap 静态图的 paths 参数报 UNKNOWN_ERROR,且 markers 会与 SVG 标记重复,故都不传)
        var bboxStr = minLng + ',' + minLat + ',' + maxLng + ',' + maxLat;
        var staticMapUrl = '/api/staticmap?bbox=' + encodeURIComponent(bboxStr) +
            '&location=' + encodeURIComponent(viewport.center.lng.toFixed(6) + ',' + viewport.center.lat.toFixed(6)) +
            '&size=800*500' +
            '&zoom=' + zoom +
            '&scale=1';

        // viewBox 尺寸
        // Match the same center/zoom Mercator pixels as the returned image.
        function project(lat, lng) {
            return viewport.project({lat: lat, lng: lng});
        }

        // 路线 paths(SVG overlay,可 hover 交互)
        // Bug17 修复: 浅色底图上白色不可见,改用对比色(4 方案 4 色)
        var pathsSvg = '';
        var palette = ['#6366f1', '#f59e0b', '#dc2626', '#0ea5e9'];
        // Draw the selected route last so shared segments remain visible.
        var drawingOrder = allPolylines.slice().sort(function (a, b) {
            return (a.index === focusIndex ? 1 : 0) - (b.index === focusIndex ? 1 : 0);
        });
        drawingOrder.forEach(function (pl) {
            var isFocus = toolResult.show_all_routes === true || (pl.index === focusIndex);
            var color = isFocus ? '#11998e' : palette[pl.index % palette.length];
            var width = isFocus ? 7 : 3;
            var opacity = isFocus ? 1.0 : 0.4;
            var samplePts = pl.points;
            if (samplePts.length > 500) {
                var step = Math.ceil(samplePts.length / 500);
                samplePts = samplePts.filter(function (_, i) { return i % step === 0 || i === pl.points.length - 1; });
            }
            var d = samplePts.map(function (p, i) {
                var xy = project(p.lat, p.lng);
                return (i === 0 ? 'M' : 'L') + xy[0].toFixed(1) + ',' + xy[1].toFixed(1);
            }).join(' ');
            // 非聚焦路线: 先画白色粗描边,再画彩色主线(实现立体描边效果)
            if (!isFocus) {
                pathsSvg += '<path d="' + d + '" fill="none" stroke="white" stroke-width="10" stroke-linecap="round" stroke-linejoin="round" opacity="0.9" data-mode="' + escapeHtml(pl.route.type || '') + '" data-route-index="' + pl.index + '" data-stroke="outline"></path>';
            }
            pathsSvg += '<path d="' + d + '" fill="none" stroke="' + color + '" stroke-width="' + width + '" stroke-linecap="round" stroke-linejoin="round" opacity="' + opacity + '" data-mode="' + escapeHtml(pl.route.type || '') + '" data-route-index="' + pl.index + '"><title>' + escapeHtml(pl.route.type || '方案' + (pl.index + 1)) + '</title></path>';
        });

        // 起点/终点 marker
        function marker(lat, lng, label, color, name) {
            var xy = project(lat, lng);
            return '<g transform="translate(' + xy[0].toFixed(1) + ',' + xy[1].toFixed(1) + ')">' +
                '<title>' + escapeHtml(name || label) + '</title><circle r="16" fill="' + color + '" stroke="white" stroke-width="3" filter="drop-shadow(0 2px 4px rgba(0,0,0,0.3))" />' +
                '<text x="0" y="5" text-anchor="middle" fill="white" font-size="15" font-weight="800">' + label + '</text>' +
                '</g>';
        }
        var startMarker = '';
        var endMarker = '';
        var placeMarkers = places.map(function (p, i) { return marker(p.lat, p.lng, i + 1, '#11998e', p.name); }).join('');
        if (toolResult.origin_coord) {
            startMarker = marker(toolResult.origin_coord.lat, toolResult.origin_coord.lng, 'A', '#11998e');
        }
        if (toolResult.destination_coord) {
            endMarker = marker(toolResult.destination_coord.lat, toolResult.destination_coord.lng, 'B', '#ef4444');
        }

        // 输出标头
        var headerText = escapeHtml(toolResult.origin || '起点') + ' → ' + escapeHtml(toolResult.destination || '终点');

        // 组装 HTML: 高德静态图作底图,SVG overlay 路线 + 标记
        var displayedRouteCount = new Set(allPolylines.map(function (pl) { return pl.index; })).size;
        var html = '<div class="travel-svg-map" data-message-id="' + escapeHtml(containerEl.getAttribute('data-message-id') || '') + '">' +
            '<div class="travel-staticmap-wrap" style="width:100%;aspect-ratio:8/5;height:auto;position:relative;overflow:hidden;background:#eef5f1;touch-action:pan-y;">' +
              '<div class="travel-map-scene" style="position:absolute;inset:0;transform-origin:center;">' +
                (offline ? '' : '<img class="travel-staticmap-bg" alt="高德路线底图" src="' + escapeHtml(staticMapUrl) + '" style="position:absolute;inset:0;width:100%;height:100%;object-fit:contain;" />') +
                '<svg class="travel-overlay-svg" viewBox="0 0 ' + W + ' ' + H + '" preserveAspectRatio="xMidYMid meet" xmlns="http://www.w3.org/2000/svg" style="position:absolute;top:0;left:0;width:100%;height:100%;pointer-events:none;">' +
                    '<g class="svg-routes">' + pathsSvg + '</g>' +
                    '<g class="svg-markers">' + startMarker + endMarker + placeMarkers + '</g>' +
                '</svg>' +
              '</div>' +
            '</div>' +
            '<div class="travel-svg-legend">' + (places.length ? '编号对应下方公共地点 · 当前显示 ' + displayedRouteCount + ' 条所选分段路线；保留道路缺口' : '起点 A · 终点 B · 当前显示所选方案；保留道路缺口') + '</div>' +
            '<div class="travel-map-status" role="status">正在加载地图底图…</div>' +
            '</div>';

        containerEl.innerHTML = html;
        containerEl.style.height = 'auto';
        containerEl._staticMapStatus = 'loading';
        containerEl._staticMapData = toolResult;
        containerEl._staticMapFocus = focusIndex || 0;
        var image = containerEl.querySelector('.travel-staticmap-bg');
        if (image) {
            image.onload = function () { if (containerEl.querySelector('.travel-staticmap-bg') !== image) return; containerEl._staticMapStatus = 'loaded'; if (!containerEl._amapMap) showMapStatus(containerEl, '高德静态地图 · 选择方案可切换路线' + (containerEl._mapFallbackMessage ? ' · ' + containerEl._mapFallbackMessage : '')); };
            image.onerror = function () { if (containerEl.querySelector('.travel-staticmap-bg') !== image) return; containerEl._staticMapStatus = 'failed'; image.style.display = 'none'; if (!containerEl._amapMap) showMapStatus(containerEl, (places.length ? '地图底图暂不可用，保留核验地点及已取得的路线几何。' : '地图底图暂不可用，当前显示路线示意图。可通过“高德导航”查看地图。') + (containerEl._mapFallbackMessage ? ' · ' + containerEl._mapFallbackMessage : '')); };
        }
        var controls = document.createElement('div');
        controls.className = 'travel-map-controls';
        controls.style.cssText = 'display:flex;gap:8px;align-items:center;flex-wrap:wrap;padding:6px 0;';
        if (offline) {
            containerEl._staticMapStatus = 'archived';
            showMapStatus(containerEl, '历史路线示意图 · 仅显示已保存的地点和分段轨迹，未联网更新。');
            containerEl.querySelector('.travel-svg-map').appendChild(controls);
            installPreviewControls(containerEl, controls, toolResult, routes, focusIndex, viewport);
            return;
        }
        [['静态地图', function () { useStaticMap(containerEl); }],
         ['交互地图', function () {
             // Only an explicit request invalidates the passive negative cache.
             // Keep any pending loader so repeated clicks/cards share one fetch.
             if (_amapInteractive === false) _amapInteractive = null;
             containerEl._mapFallbackMessage = '';
             containerEl._preferStaticMap = false;
             renderTravelMap(containerEl, containerEl._amapToolResult || toolResult, containerEl._amapFocusIndex || 0);
         }],
         ['重新加载底图', function () {
             disposeAMap(containerEl);
             containerEl._mapRenderVersion = (containerEl._mapRenderVersion || 0) + 1;
             containerEl._preferStaticMap = false;
             if (_amapInteractive === false) _amapInteractive = null;
             renderTravelMap(containerEl, containerEl._amapToolResult || toolResult, containerEl._amapFocusIndex || 0);
         }]].forEach(function (item, index) {
            var button = document.createElement('button');
            button.type = 'button'; button.textContent = item[0]; button.className = 'travel-map-mode-control';
            if (index < 2) button.setAttribute('data-map-mode', index === 1 ? 'interactive' : 'static');
            button.style.cssText = 'border:1px solid #b5d8ce;border-radius:8px;padding:5px 10px;background:white;color:#176451;cursor:pointer;font-size:12px;';
            button.addEventListener('click', item[1]); controls.appendChild(button);
        });
        containerEl.querySelector('.travel-svg-map').appendChild(controls);
        updateMapModeControls(containerEl);
        installPreviewControls(containerEl, controls, toolResult, routes, focusIndex, viewport);
    }

    function rasterViewport(center, zoom, width, height) {
        var cp = mercatorPoint(center, zoom);
        return {center:center, zoom:zoom, project:function (point) {
            var p = mercatorPoint(point, zoom); return [width/2+p.x-cp.x,height/2+p.y-cp.y];
        }};
    }

    function installPreviewControls(container, controls, data, routes, focus, viewport) {
        var wrap = container.querySelector('.travel-staticmap-wrap');
        var scene = container.querySelector('.travel-map-scene');
        var scale = 1, x = 0, y = 0, drag = null, wheelTimer = null;
        wrap.dataset.rasterZoom = String(viewport.zoom);
        wrap.style.touchAction = 'none';
        function apply() {
            scene.style.transform = 'translate(' + x + 'px,' + y + 'px) scale(' + scale + ')';
            wrap.dataset.previewScale = String(scale);
        }
        function commit(zoom) {
            if (!wrap.isConnected || container._amapMap) return;
            clearTimeout(wheelTimer);
            var p = mercatorPoint(viewport.center,viewport.zoom), world = 256*Math.pow(2,viewport.zoom);
            var cx=p.x-x*800/Math.max(1,wrap.clientWidth),cy=p.y-y*500/Math.max(1,wrap.clientHeight);
            var center={lng:((cx/world*360-180+540)%360)-180,
                lat:Math.max(-85,Math.min(85,Math.atan(Math.sinh(Math.PI*(1-2*cy/world)))*180/Math.PI))};
            renderSVGMap(container,data,routes,focus,{center:center,zoom:Math.max(1,Math.min(17,zoom))});
        }
        function zoom(delta) { commit(viewport.zoom + delta); }
        [['复位', '复位地图预览', function () { scale = 1; x = 0; y = 0; apply(); }],
         ['−', '缩小地图预览', function () { zoom(-1); }],
         ['＋', '放大地图预览', function () { zoom(1); }]].forEach(function (item) {
            var b = document.createElement('button'); b.className = 'travel-preview-control'; b.type = 'button'; b.textContent = item[0];
            b.setAttribute('aria-label', item[1]); b.style.cssText = 'min-width:44px;min-height:44px;border:1px solid #b5d8ce;border-radius:8px;background:white;color:#176451;cursor:pointer;';
            b.addEventListener('click', item[0] === '复位' ? function () { renderSVGMap(container,data,routes,focus); } : item[2]); controls.prepend(b);
        });
        var label = document.createElement('small'); label.className = 'travel-preview-control'; label.textContent = data.archived_public_days ? '可拖动、缩放历史轨迹' : '可拖动、缩放 · 底图与线路同步更新';
        controls.appendChild(label);
        wrap.addEventListener('wheel', function (event) {
            if (event.ctrlKey || event.metaKey) return;
            event.preventDefault();
            scale = Math.max(.5, Math.min(2, scale * (event.deltaY < 0 ? 2 : .5))); apply();
            clearTimeout(wheelTimer);wheelTimer = setTimeout(function () { commit(viewport.zoom+(scale>1?1:scale<1?-1:0)); },180);
        }, {passive:false});
        wrap.addEventListener('pointerdown', function (event) {
            event.preventDefault(); drag = {id:event.pointerId, x:event.clientX, y:event.clientY};
            wrap.setPointerCapture(event.pointerId);
        });
        wrap.addEventListener('pointermove', function (event) {
            if (!drag || drag.id !== event.pointerId) return;
            x += event.clientX - drag.x; y += event.clientY - drag.y;
            drag.x = event.clientX; drag.y = event.clientY; apply();
        });
        wrap.addEventListener('pointerup',function () { if(drag){drag=null;commit(viewport.zoom);} });
        ['pointercancel', 'lostpointercapture'].forEach(function(name){wrap.addEventListener(name,function(){drag=null;});});
        apply();
    }


    function placeName(value) {
        return typeof value === 'string' ? value : String(value && (value.name || value.label) || '待确认地点');
    }

    function knownNumber(value, unit, precision, prefix = '') {
        if (typeof value === 'string' && /^(?:\d+(?:\.\d*)?|\.\d+)$/.test(value.trim())) value = Number(value);
        return Number.isFinite(value) && value >= 0
            ? prefix + value.toFixed(precision) + unit : '未知';
    }

    function retireItineraryChoice(card) {
        if (!card.classList.contains('trip-choice') || card.dataset.superseded) return;
        card.dataset.superseded = 'true';
        card.querySelectorAll('button, input, select, textarea').forEach(function (el) { el.disabled = true; });
        var old = document.createElement('details');
        old.className = 'itinerary-past';
        var caption = document.createElement('summary');
        caption.textContent = '行程已更新 · 查看当时的候选（只读）';
        old.appendChild(caption);
        while (card.firstChild) old.appendChild(card.firstChild);
        card.appendChild(old);
    }

    // Only compare versions within the rendered conversation and this exact task.
    // A late replay may arrive after the final map; it cannot reactivate a choice.
    function trackItineraryVersion(card, data) {
        var root = card.closest('#chat-container') || card.parentElement;
        if (!root || typeof data.task_id !== 'string' || !data.task_id ||
            !Number.isSafeInteger(data.task_version) || data.task_version < 1) return;
        card.dataset.itineraryTask = data.task_id;
        card.dataset.itineraryVersion = String(data.task_version);
        root.querySelectorAll('.itinerary-card[data-itinerary-task]').forEach(function (other) {
            if (other === card || other.dataset.itineraryTask !== data.task_id) return;
            var version = Number(other.dataset.itineraryVersion);
            if (version > data.task_version || (version === data.task_version &&
                !other.classList.contains('trip-choice'))) retireItineraryChoice(card);
            else retireItineraryChoice(other);
        });
    }

    function mountItineraryCard(host, toolResult) {
        var itinerary = toolResult && toolResult.itinerary;
        if (!host || !itinerary || itinerary.schema_version !== 1 || !Array.isArray(itinerary.days)) return false;
        var days = itinerary.days.filter(function (day) { return day && typeof day === 'object'; }).slice(0, 14);
        if (!days.length) { host.textContent = '尚无可展示的日程地点，请补充目的城市或景点。'; return false; }
        host.className = 'itinerary-card';
        delete host.dataset.itineraryTask;
        delete host.dataset.itineraryVersion;
        delete host.dataset.superseded;
        var sending = false;
        function submitChoice(message, action) {
            if (sending || host.dataset.superseded || typeof global.submitPlanAction !== 'function') return;
            var result = global.submitPlanAction(message, action);
            if (!result || typeof result.then !== 'function') return;
            sending = true;
            var controls = Array.from(host.querySelectorAll('button:enabled'));
            controls.forEach(function (el) { el.disabled = true; });
            host.setAttribute('aria-busy', 'true');
            function settle() {
                sending = false;
                host.removeAttribute('aria-busy');
                if (!host.dataset.superseded) controls.forEach(function (el) { el.disabled = false; });
            }
            Promise.resolve(result).then(settle, settle);
        }
        function finishChoice() {
            var selections = [];
            days.forEach(function (row) {
                var points = (row.places || []).filter(function (p) {
                    return p.status === 'verified' && p.selection_status === 'user_confirmed' && p.name;
                }).sort(function (a,b) { return a.place_index-b.place_index; });
                if (points.length) selections.push('第' + row.day + '天 · ' + points.map(p => p.name).join(' → '));
            });
            if (selections.length) {
                var saved = document.createElement('details');
                saved.className = 'itinerary-chosen';
                var label = document.createElement('summary');
                label.textContent = '查看已选地点';
                saved.appendChild(label);
                selections.forEach(function (text) {
                    var row = document.createElement('p');
                    row.textContent = text;
                    saved.appendChild(row);
                });
                host.appendChild(saved);
            }
            showArrival(host, itinerary.arrival_plan);
            trackItineraryVersion(host, itinerary);
            return true;
        }
        host.innerHTML = '<h3>城市行程与低碳交通</h3><p class="itinerary-caption">公共地点为助手建议；已核验表示地点匹配，不代表已核验开放时间或预约。</p>' +
            '<div class="itinerary-tabs" role="tablist" aria-label="选择行程日期"></div><div class="itinerary-day" role="tabpanel"></div>' +
            '<p class="itinerary-coverage" role="status"></p>';
        var tabs = host.querySelector('.itinerary-tabs'), panel = host.querySelector('.itinerary-day');
        var missingLabels = {origin:'出发地点', destination:'目的地', hotel:'住宿地点', accommodation:'住宿地点', departure:'出发地点', return:'返程地点', verified_places:'具体城市与景点'};
        var missing = (Array.isArray(itinerary.missing_fields) ? itinerary.missing_fields : []).map(function (x) {
            var value = typeof x === 'string' ? x : (x && (x.label || x.field || x.name));
            return missingLabels[value] || value;
        }).filter(Boolean);
        host.querySelector('.itinerary-coverage').textContent = (itinerary.destination_status ? '景区地点和单程到达分别核验；内部游览与返程待确认，完整碳排尚未确定。' : '仅比较已取得路线的景点间分段；完整行程总碳量尚未确定。') +
            (missing.length ? ' 待补充：' + missing.join('、') + '。' : '');
        var daySelections = {};
        var firstPending = null;
        days.slice().sort(function(a,b){return a.day-b.day;}).some(function(day) {
            var records = new Map((day.places || []).map(function(p){return [p.place_index,p];}));
            var indices = (day.requested_places || []).map(function(_,i){return i+1;});
            if (!indices.length) indices = Array.from(records.keys()).filter(Number.isInteger).sort(function(a,b){return a-b;});
            return indices.some(function(index) {
                var point = records.get(index) || {};
                if (point.selection_status === 'user_confirmed' || point.provenance === 'user_constraint') return false;
                firstPending = {day:day.day, place_index:index}; return true;
            });
        });
        var choosing = !!itinerary.choice_stage || !!(itinerary.task_id && !itinerary.destination_status &&
            (firstPending || (itinerary.hotel_choice_required && !itinerary.selected_hotel)));
        if (choosing) {
            host.classList.add('trip-choice');
            host.replaceChildren();
            var progress = itinerary.choice_progress;
            if (progress && [progress.confirmed, progress.total, progress.remaining].every(Number.isInteger)
                && progress.total > 0 && progress.confirmed >= 0 && progress.remaining >= 0
                && progress.confirmed + progress.remaining === progress.total) {
                var group = document.createElement('div');
                group.className = 'ga-stop-progress';
                var meter = document.createElement('progress');
                meter.setAttribute('aria-label', '已确定的行程站点');
                meter.max = progress.total;
                meter.value = progress.confirmed;
                var label = document.createElement('span');
                label.textContent = '已定 ' + progress.confirmed + ' / ' + progress.total + ' 站 · ' +
                    (progress.remaining ? '还需选 ' + progress.remaining + ' 站' :
                        itinerary.choice_stage === 'hotel' ? '下一步选住宿' : '站点已选完');
                group.append(label, meter);
                host.appendChild(group);
            }
            if (firstPending) {
                var activeDay = days.find(function(d){return d.day === firstPending.day;});
                var slot = (activeDay.places || []).concat(activeDay.unresolved_places || []).find(function(p){
                    return p.place_index === firstPending.place_index;
                }) || {place_index:firstPending.place_index};
                var heading = document.createElement('h4');
                heading.className = 'itinerary-coverage';
                heading.textContent = (itinerary.style_name ? itinerary.style_name + ' · ' : '') + (activeDay.city || '目的地') + ' · 请先确认第' + firstPending.day + '天第' + firstPending.place_index + '站';
                host.appendChild(heading);
                // Wave 11: 1-Shot Batch Confirm all remaining recommended stops when >= 2 verified candidates exist
                if (progress && progress.remaining >= 2 && itinerary.task_id && Number.isInteger(itinerary.task_version)) {
                    var batchChoices = [];
                    var batchNames = [];
                    days.slice().sort(function(a,b){return a.day-b.day;}).forEach(function(d){
                        var recs = new Map((d.places || []).concat(d.unresolved_places || []).map(function(p){return [p.place_index, p];}));
                        var idxs = (d.requested_places || []).map(function(_,i){return i+1;});
                        if (!idxs.length) idxs = Array.from(recs.keys()).filter(Number.isInteger).sort(function(a,b){return a-b;});
                        idxs.forEach(function(idx){
                            var pt = recs.get(idx) || {};
                            if (pt.selection_status === 'user_confirmed' || pt.provenance === 'user_constraint') return;
                            var alts = (Array.isArray(pt.candidate_alternatives) && pt.candidate_alternatives.length) ? pt.candidate_alternatives : (pt.id ? [pt] : []);
                            var pick = alts.find(function(c){return c && c.status === 'verified' && c.id;});
                            if (pick) {
                                batchChoices.push({day: d.day, place_index: idx, poi_id: pick.id});
                                batchNames.push(pick.name || ('第' + idx + '站'));
                            }
                        });
                    });
                    if (batchChoices.length >= 2) {
                        var batchBtn = document.createElement('button');
                        batchBtn.type = 'button';
                        batchBtn.className = 'energy-confirm-btn ga-batch-confirm-btn';
                        batchBtn.style.margin = '6px 0 10px';
                        batchBtn.textContent = '⚡ 一键采纳推荐全部 ' + batchChoices.length + ' 站（' + batchNames.slice(0, 3).join(' → ') + (batchNames.length > 3 ? '…' : '') + '）';
                        batchBtn.addEventListener('click', function () {
                            submitChoice('一键确认全部推荐站点：' + batchNames.join('、'), {
                                type: 'travel_place_batch',
                                task_id: itinerary.task_id,
                                task_version: itinerary.task_version,
                                choices: batchChoices
                            });
                        });
                        host.appendChild(batchBtn);
                    }
                }
                candidateButtons(host, slot, activeDay);
                return finishChoice();
            }
            if (!itinerary.hotels || !itinerary.hotels.length) {
                host.append(itinerary.choice_stage === 'hotel' ? '请在输入框补充住宿安排。' : '请补充想参观的地点。');
                return finishChoice();
            }
        }
        if (!choosing) {
            trackItineraryVersion(host, itinerary);
            if (itinerary.history_scope === 'public_days') {
                host.querySelector('h3').textContent = '已确认行程 · 历史分日地图';
                host.querySelector('.itinerary-caption').textContent =
                    '仅恢复已确认的公共地点和相邻路段。首程、住宿和返程不在这张图内。';
            }
            showArrival(host, itinerary.arrival_plan);
        }
        if (firstPending) host.querySelector('.itinerary-coverage').textContent += ' 当前为候选预览，请先确认第'+firstPending.day+'天第'+firstPending.place_index+'站；后续站点尚未替你决定。';
        if (!firstPending && itinerary.hotel_choice_required && !itinerary.selected_hotel && Array.isArray(itinerary.hotels) && itinerary.hotels.length) {
            var hotelForm = document.createElement('form');
            hotelForm.className = 'itinerary-hotel-form';
            hotelForm.setAttribute('aria-label', '选择住宿候选');
            var heading = document.createElement('h4'); heading.textContent = '选择住宿候选';
            var explanation = document.createElement('p');
            explanation.textContent = '这些地点来自地图检索。靠近已确认景点可能减少额外接驳；直线距离不等于步行距离，房价、房态与绿色认证尚未核验。';
            hotelForm.append(heading, explanation);
            const cap = itinerary.nightly_limit;
            const quoted = [];
            if (cap) {
                const budgetNote = document.createElement('p');
                budgetNote.textContent = '每晚预算 '+cap+' 元。可填入自己查到的每晚房价，报价仅在本页比较。';
                hotelForm.appendChild(budgetNote);
            }
            itinerary.hotels.slice(0, 3).forEach(function (hotel) {
                if (!hotel || hotel.status !== 'verified' || !hotel.id) return;
                var label = document.createElement('label'); label.className = 'itinerary-hotel-choice';
                var radio = document.createElement('input'); radio.type = 'radio'; radio.name = 'hotel'; radio.value = hotel.id; radio.required = true;
                var caption = document.createElement('span');
                caption.textContent = hotel.name + (hotel.address ? ' · ' + hotel.address : '') +
                    (Number.isFinite(hotel.straight_line_km) ? ' · 距' + (hotel.anchor_name || '已确认景点') + '约 ' + hotel.straight_line_km + ' km（直线）' : ' · 目的城市候选');
                label.append(radio, caption); hotelForm.appendChild(label);
                if (cap) {
                    const row=document.createElement('div'); row.className='night-rate';
                    const field=document.createElement('input'); field.type='number';
                    field.min='1'; field.max='99999'; field.step='0.01'; field.placeholder='每晚报价';
                    field.setAttribute('aria-label',hotel.name+'每晚报价（元）');
                    const status=document.createElement('output');
                    row.append(field,status); hotelForm.appendChild(row);
                    quoted.push({field,status,label,radio,row});
                }
            });
            if (quoted.length) {
                const filter=document.createElement('label');
                const only=document.createElement('input'); only.type='checkbox';
                filter.append(only,' 仅显示已填报价且预算内的酒店');
                const count=document.createElement('output');
                hotelForm.append(filter,count);
                function compare() {
                    let n=0;
                    for (const q of quoted) {
                        const value=q.field.valueAsNumber;
                        const known=q.field.validity.valid && Number.isFinite(value);
                        const inBudget=known && value<=cap;
                        if (inBudget) n++;
                        q.status.textContent=!known?'价格待核实':inBudget?'预算内':'超出 '+(value-cap).toFixed(2)+' 元';
                        q.label.hidden=q.row.hidden=only.checked&&!inBudget;
                        q.field.disabled=q.label.hidden;
                        if (q.label.hidden) q.radio.checked=false;
                    }
                    count.textContent=only.checked&&!n?'没有符合的已填报价，请取消筛选后补充。':n+' 家报价在预算内';
                }
                hotelForm.addEventListener('input',compare);
                compare();
            }
            var submit = document.createElement('button'); submit.type = 'submit'; submit.textContent = '确认这家住宿候选';
            hotelForm.appendChild(submit);
            hotelForm.addEventListener('submit', function (event) {
                event.preventDefault();
                var chosen = hotelForm.querySelector('input[name="hotel"]:checked');
                if (!chosen || typeof global.submitPlanAction !== 'function') return;
                var hotel = itinerary.hotels.find(function (item) { return item.id === chosen.value; });
                submitChoice('我选择住宿候选：' + hotel.name,
                    {type:'travel_hotel', task_id:itinerary.task_id,
                     task_version:itinerary.task_version, hotel_id:hotel.id});
            });
            host.appendChild(hotelForm);
            if (choosing) return finishChoice();
        } else if (itinerary.selected_hotel && itinerary.selected_hotel.name) {
            var selectedNote = document.createElement('p'); selectedNote.className = 'itinerary-caption';
            selectedNote.textContent = '你已选择住宿候选：' + itinerary.selected_hotel.name + '。地点已匹配；价格、房态与入住仍待自行确认。';
            host.appendChild(selectedNote);
        }
        function showArrival(parent, arrival) {
            if (!arrival) return;
            var routes = arrival.status === 'verified' && Array.isArray(arrival.routes)
                ? arrival.routes.filter(r => r && !r.composition && r.recommendation_eligible !== false) : [];
            var box = document.createElement(routes.length ? 'details' : 'p');
            box.className = 'itinerary-arrival';
            box.style.cssText = 'padding:12px 14px;background:#eef8f3;color:#164b39;border-radius:12px;margin:8px 0;overflow-wrap:anywhere';
            if (routes.length) {
                var summary = document.createElement('summary');
                summary.style.cssText = 'min-height:44px;cursor:pointer;font-weight:600';
                summary.textContent = '首程 · ' + arrival.origin + ' → ' + arrival.destination + '（城市参考点） · ' + routes.length + ' 种走法';
                box.append(summary);
                var firstRec = arrival.recommended || routes[0];
                if (firstRec && typeof firstRec.duration_min === 'number' && firstRec.duration_min >= 360) {
                    var fasterArr = routes.find(function (r) { return r !== firstRec && typeof r.duration_min === 'number' && r.duration_min <= 300; });
                    if (fasterArr) {
                        var hintP = document.createElement('p');
                        hintP.className = 'itinerary-arrival-hint';
                        hintP.style.cssText = 'color:#92400e;background:#fffbeb;padding:6px 10px;border-radius:8px;margin:6px 0 8px;font-size:12.5px;';
                        hintP.textContent = '⏱️ 跨城时效提示：低碳推荐单程约 ' + (firstRec.duration_min / 60).toFixed(1) +
                            ' 小时，短途行程建议优先对比「' + (fasterArr.type || '快捷班次') + ' · ' + Math.round(fasterArr.duration_min) + ' 分钟」。';
                        box.append(hintP);
                    }
                }
                routes.forEach(function(r) {
                    var line = document.createElement('p');
                    line.style.cssText = 'font-weight:600;margin:8px 0 4px;';
                    line.textContent = [r.type, Number.isFinite(r.duration_min) ? Math.round(r.duration_min)+' 分钟' : '',r.line || r.description].filter(Boolean).join(' · ');
                    box.append(line);
                    var stepTexts = (Array.isArray(r.steps) ? r.steps : []).slice(0,24).map(function(step){
                        return typeof step === 'string' ? step : (step && step.instruction) || '';
                    }).filter(Boolean);
                    if (stepTexts.length > 4) {
                        var fold = document.createElement('details');
                        fold.className = 'itinerary-arrival-steps';
                        fold.style.cssText = 'margin:2px 0 8px;font-size:12.5px;';
                        var fsum = document.createElement('summary');
                        fsum.style.cssText = 'cursor:pointer;color:#0f6950;font-weight:600;';
                        fsum.textContent = '展开逐段走法（共 ' + stepTexts.length + ' 步）';
                        fold.append(fsum);
                        stepTexts.forEach(function(txt){
                            var row = document.createElement('div');
                            row.style.cssText = 'padding:2px 0;color:#285042;';
                            row.textContent = txt;
                            fold.append(row);
                        });
                        box.append(fold);
                    } else {
                        stepTexts.forEach(function(txt){
                            var row = document.createElement('div');
                            row.textContent = txt;
                            box.append(row);
                        });
                    }
                });
                box.append(arrival.access ? '参考点 → 首站 · '+[arrival.access.line,arrival.access.description].filter(Boolean).join(' · ') : '到第一站的接驳待核验，城市参考点不代表车站。');
            } else {
                box.textContent = arrival.status === 'refresh_on_confirm' ? '首程 · 选好后用有效定位重新核验' :
                    '首程待补充 · 请填写出发城市或车站，或更新定位后重查。';
            }
            if (choosing) parent.appendChild(box);
            else parent.prepend(box);
        }
        function candidateButtons(parent, entry, day) {
            if (!firstPending || day.day !== firstPending.day || entry.place_index !== firstPending.place_index) return;
            var candidates = (Array.isArray(entry.candidate_alternatives) && (entry.candidate_alternatives.length || entry.candidate_scope === 'distinct_sites') ? entry.candidate_alternatives : entry.id ? [entry] : []).slice(0,8);
            // Historical tasks can predate server-side discovery grouping.
            if (choosing && !entry.candidate_scope && !itinerary.destination_status) {
                var seen = new Set();
                candidates = candidates.filter(function(c) {
                    var identity = String(c.name || '').replace(/\s/g,'') + '|' + String(c.address || '').trim();
                    if (seen.has(identity)) return false;
                    seen.add(identity);
                    return true;
                });
            }
            if (choosing && candidates.length) {
                var context = document.createElement('p');
                context.textContent = entry.candidate_scope === 'address_check' ?
                    (candidates.length === 1 ? '请核对地址，确认是你想去的地点。' : '请按地址选择具体地点。') :
                    (candidates.length === 1 ? '仅核验到 1 处，可手动换地点。' : '本站可选 ' + candidates.length + ' 处，点击选定一处。');
                parent.appendChild(context);
                var previous = (day.places || []).find(function(p){return p.place_index === entry.place_index-1 && p.selection_status === 'user_confirmed';});
                var group = document.createElement('div'); group.className='itinerary-candidates';
                var more = document.createElement('details');
                var toggle = document.createElement('summary');
                toggle.style.cssText = 'cursor:pointer;min-height:44px;padding:10px';
                toggle.textContent = '更多同城候选（' + (candidates.length - 3) + '）';
                var extra = document.createElement('div'); extra.className = 'itinerary-candidates';
                more.append(toggle, extra);
                candidates.forEach(function(c, idx){
                    var button=document.createElement('button'); button.type='button'; button.className='itinerary-candidate';
                    var name=document.createElement('strong'); name.textContent=c.name;
                    var location=document.createElement('span'); location.textContent=c.address || c.city || day.city;
                    var note=document.createElement('small');
                    note.textContent = c.name === (day.requested_places || [])[entry.place_index-1] ?
                        '与候选名称一致，请核对地址' : '同城备选 · 可按所在片区选择';
                    if(previous && [previous.lat,previous.lng,c.lat,c.lng].every(Number.isFinite)){
                        var dy=(c.lat-previous.lat)*111.2, dx=(c.lng-previous.lng)*111.2*Math.cos(previous.lat*Math.PI/180);
                        note.textContent='距上一站「'+previous.name+'」直线约 '+Math.hypot(dx,dy).toFixed(1)+' km · 实际路线待查';
                    }
                    if (c.style_reason) note.textContent = c.style_reason + ' · ' + note.textContent;
                    var actionLabel = document.createElement('span');
                    actionLabel.className = 'itinerary-confirm-label';
                    actionLabel.textContent = '确认此站';
                    button.append(name, location, note, actionLabel);
                    button.addEventListener('click',function(){
                        submitChoice('确认第'+day.day+'天第'+entry.place_index+'站：'+c.name,
                            {type:'travel_place', task_id:itinerary.task_id,task_version:itinerary.task_version,
                             day:day.day,place_index:entry.place_index,poi_id:c.id});
                    });
                    (idx < 3 ? group : extra).appendChild(button);
                });
                parent.appendChild(group);
                if (candidates.length > 3) parent.appendChild(more);
            }
            if ((choosing || (!candidates.length && entry.status === 'unmatched')) && entry.place_index) {
                var manual = document.createElement('div'); manual.className = 'itinerary-candidates';
                var explanation = document.createElement('p');
                explanation.setAttribute('role', 'status');
                explanation.textContent = entry.candidate_scope === 'distinct_sites' ?
                    '没有找到其他可核验的景点。请补充地点名称，之前选好的站点会保留。' :
                    '地图服务未找到该站候选。请补充正式地点名称，再重新核验相邻交通。';
                var edit = document.createElement('button'); edit.type = 'button';
                edit.className = 'itinerary-edit-stop'; edit.textContent = candidates.length ? '换一个地点' : '补充该站名称';
                if (candidates.length) explanation.textContent = '选定后继续。开放时间和预约需另行核实。';
                else if (['provider_unavailable', 'provider_not_configured', 'not_loaded'].includes(entry.status)) {
                    explanation.textContent = '本次地图查询未完成，已选地点仍保留。可以稍后再查或另填一个地点。';
                }
                edit.addEventListener('click', function () {
                    if (host.dataset.superseded || sending) return;
                    var input = document.getElementById('message-input');
                    if (!input) return;
                    if (input.value.trim()) {
                        explanation.textContent = '输入框已有草稿，请先处理草稿，再补充该站名称。';
                    } else {
                        input.value = '第' + day.day + '天第' + entry.place_index + '站改为：';
                        input.dispatchEvent(new Event('input', {bubbles:true}));
                        explanation.textContent = '请在冒号后填写正式地点名称，再发送；发送前不会修改行程。';
                    }
                    input.focus(); input.scrollIntoView({behavior:'smooth',block:'center'});
                });
                manual.append(explanation, edit); parent.appendChild(manual);
                return;
            }
            if (!candidates.length || !itinerary.task_id || !Number.isInteger(itinerary.task_version) || !entry.place_index) return;
            var group = document.createElement('div'); group.className = 'itinerary-candidates';
            var title = document.createElement('p'); title.textContent = '选择实际要去的地点，确认后更新相邻交通：'; group.appendChild(title);
            candidates.forEach(function (candidate) {
                var b = document.createElement('button'); b.type='button'; b.className='itinerary-candidate';
                b.textContent = String(candidate.name || '候选地点') + (candidate.city ? '（'+String(candidate.city)+'）' : '') + (candidate.address ? ' · '+String(candidate.address) : '');
                b.addEventListener('click',function () {
                    if (typeof global.submitPlanAction === 'function') global.submitPlanAction('确认第'+day.day+'天第'+entry.place_index+'站：'+candidate.name,
                        {type:'travel_place', task_id:itinerary.task_id,task_version:itinerary.task_version,
                         day:day.day,place_index:entry.place_index,poi_id:candidate.id});
                });
                group.appendChild(b);
            });
            parent.appendChild(group);
        }
        function drawDay(index) {
            var day = days[index], places = verifiedPlaces(day), legs = (Array.isArray(day.legs) ? day.legs : []).slice(0, 8);
            var arrival = itinerary.arrival_plan;
            if (index === 0 && arrival && arrival.status === 'verified' && Array.isArray(arrival.routes)) {
                legs = [{origin:arrival.origin, destination:arrival.destination, routes:arrival.routes,
                         recommended:arrival.recommended, status:'verified', role:'arrival'}].concat(legs);
            }
            var namesById = new Map(places.map(function (p) { return [p.id, p.name]; }));
            function endpointName(value) {
                return namesById.get(value) || placeName(value);
            }
            tabs.querySelectorAll('button').forEach(function (b, i) { b.setAttribute('aria-selected', String(i === index)); b.tabIndex = i === index ? 0 : -1; });
            var oldMap = panel.querySelector('.itinerary-map');
            if (oldMap) { oldMap._mapRenderVersion = (oldMap._mapRenderVersion || 0) + 1; disposeAMap(oldMap); }
            panel.innerHTML = '<h4>第' + escapeHtml(day.day || index + 1) + '天 · ' + escapeHtml(day.city || '城市待确认') + '</h4>' +
                '<div class="itinerary-map" aria-label="当天公共地点地图"></div>' +
                '<ol class="itinerary-places">' + places.map(function (p) {
                    return '<li><strong>' + escapeHtml(p.name || '公共地点') + '</strong><small>地点已核验 · ' +
                        escapeHtml(p.source || '地图服务') + (p.provenance === 'user_constraint' ? ' · 你指定的目的地' : p.selection_status === 'user_confirmed' ? ' · 你已确认' : ' · 助手建议，尚待你确认') + '</small>' +
                        (p.selection_note ? '<small>' + escapeHtml(p.selection_note) + '</small>' : '') +
                        (Array.isArray(p.candidate_alternatives) && p.candidate_alternatives.length ?
                            '<small>其他候选：' + p.candidate_alternatives.slice(0,5).map(function (x) {
                                return escapeHtml(x.name || '同名地点') + (x.address ? '（' + escapeHtml(x.address) + '）' : '');
                            }).join('；') + '</small>' : '') + '</li>';
                }).join('') + '</ol><div class="itinerary-legs"></div>';
            var unresolved = (Array.isArray(day.unresolved_places) ? day.unresolved_places : []).slice(0, 8);
            if (unresolved.length) {
                var reasons = {ambiguous:'存在同名地点，请明确名称', unmatched:'尚未匹配到本城地点',
                    provider_unavailable:'地点查询暂不可用', not_loaded:'本轮查询预算已用完',
                    provider_not_configured:'地点服务暂不可用', city_required:'请明确目的城市'};
                var notice = document.createElement('p'); notice.className = 'itinerary-caption';
                notice.textContent = '待确认地点：' + unresolved.map(function (p) {
                    return String(p.name || '地点') + '（' + (reasons[p.status] || '尚未完成核验') + '）';
                }).join('；');
                panel.querySelector('.itinerary-places').after(notice);
                unresolved.forEach(function (entry) { candidateButtons(notice, entry, day); });
            }
            places.forEach(function (entry) {
                if (entry.selection_status !== 'user_confirmed' && entry.provenance !== 'user_constraint') candidateButtons(panel.querySelector('.itinerary-places'),entry,day);
            });
            var map = panel.querySelector('.itinerary-map'), currentRoutes = [];
            var mapNotice = document.createElement('p');
            mapNotice.className = 'itinerary-caption itinerary-map-focus-status';
            mapNotice.setAttribute('role', 'status');
            mapNotice.setAttribute('aria-live', 'polite');
            map.after(mapNotice);
            var selections = daySelections[index] || (daySelections[index] = {});
            function drawSelection() {
                var selected = currentRoutes.filter(hasRouteGeometry);
                if (places.length || selected.length) renderTravelMap(map, {
                    places: places, routes: selected, show_all_routes: true,
                    archived_public_days: itinerary.history_scope === 'public_days'
                }, 0);
            }
            if (!places.length) map.textContent = '当天地点尚未完成核验，暂不生成地图。';
            legs.forEach(function (leg, legIndex) {
                if (!leg || typeof leg !== 'object') return;
                var routes = (Array.isArray(leg.routes) ? leg.routes : []).filter(function (r) { return r && typeof r === 'object'; }).slice(0, leg.role === 'arrival' ? 20 : 4);
                var rec = leg.recommended, recKey = routePolylineKey(rec), recIndex = routes.findIndex(function (r) { return r === rec || (rec && r.type === rec.type && routePolylineKey(r) === recKey && r.duration_min === rec.duration_min); });
                if (recIndex < 0) recIndex = 0;
                var chosen = Number.isInteger(selections[legIndex]) && routes[selections[legIndex]] ? selections[legIndex] : recIndex;
                currentRoutes[legIndex] = routes[chosen];
                var section = document.createElement('section'); section.className = 'itinerary-leg';
                var arrivalHint = '';
                if (leg.role === 'arrival' && days.length <= 2 && rec && typeof rec.duration_min === 'number' && rec.duration_min >= 360) {
                    var faster = routes.find(function (r) { return r !== rec && typeof r.duration_min === 'number' && r.duration_min <= 300; });
                    if (faster) {
                        arrivalHint = '<p class="itinerary-caption" style="color:#92400e;background:#fffbeb;padding:6px 10px;border-radius:8px;margin:6px 0 8px;">⏱️ ' + days.length + ' 日跨城提示：低碳推荐单程约 ' +
                            (rec.duration_min / 60).toFixed(1) + ' 小时，' + (days.length === 1 ? '当日往返' : '短途行程') + '建议切换对比「' +
                            escapeHtml(faster.type || '快捷班次') + ' · ' + Math.round(faster.duration_min) + '分钟」。</p>';
                    }
                }
                section.innerHTML = '<h5>' + (leg.role === 'arrival' ? '单程到达 · ' : (legIndex + 1) + '. ') + escapeHtml(endpointName(leg.origin)) + ' → ' + escapeHtml(endpointName(leg.destination)) + '</h5>' + arrivalHint +
                    (routes.length ? '<div class="itinerary-route-switch" role="group" aria-label="该段交通方案">' + routes.map(function (r, ri) {
                        return '<button type="button" data-route="' + ri + '" aria-pressed="' + (ri === chosen) + '">' +
                            escapeHtml(r.type || '交通方案') + ' · ' + knownNumber(r.duration_min, '分钟', 0) +
                            (ri === recIndex && rec ? ' · 推荐' : '') + '</button>';
                    }).join('') + '</div>' :
                        '<p class="itinerary-caption">该段尚未取得真实交通路线（' + escapeHtml(leg.status || '待查询') + '）；保留地点，不估造线路与费用。</p>') +
                    routes.map(function (r, ri) {
                        var steps = (Array.isArray(r.steps) ? r.steps : []).filter(function (s) { return typeof s === 'string' || (s && typeof s.instruction === 'string'); }).slice(0, 30);
                        var carbon = typeof global.travelCarbonLabel === 'function' ? global.travelCarbonLabel(r) : '信息不足';
                        var details = typeof global.travelCarbonDetails === 'function' ? global.travelCarbonDetails(r) : '';
                        return '<article class="itinerary-option" data-option="' + ri + '"' + (ri !== chosen ? ' hidden' : '') + '><strong>' + escapeHtml(r.type || '交通方案') + '</strong>' +
                            (ri === recIndex && rec ? '<span class="itinerary-recommended">综合推荐</span>' : '') +
                            '<p class="itinerary-stats">距离 ' + knownNumber(r.distance_km, ' km', 1) + ' · 时长 ' + knownNumber(r.duration_min, ' 分钟', 0) +
                            ' · 费用 ' + knownNumber(r.cost_yuan, ' 元', 1) + '</p><p class="itinerary-carbon">碳排情景：' + escapeHtml(carbon) + '</p>' + details +
                            (steps.length ? '<details class="itinerary-directions"><summary>详细走法（' + steps.length + '步）</summary><ol class="itinerary-steps">' + steps.map(function (s) { return '<li>' + escapeHtml(typeof s === 'string' ? s : s.instruction) + '</li>'; }).join('') + '</ol></details>' : '<p class="itinerary-caption">服务尚未提供逐步走法，请核实后出行。</p>') +
                            (hasRouteGeometry(r) ? '<button type="button" class="itinerary-show-route" data-route="' + ri + '">查看这条路线</button>' : '<p class="itinerary-caption">暂无该方案的道路几何。</p>') + '</article>';
                    }).join('');
                section.querySelectorAll('[data-route]').forEach(function (button) {
                    button.addEventListener('click', function () {
                        var ri = Number(button.dataset.route);
                        selections[legIndex] = ri;
                        currentRoutes[legIndex] = routes[ri];
                        section.querySelectorAll('.itinerary-option').forEach(function (article) { article.hidden = Number(article.dataset.option) !== ri; });
                        section.querySelectorAll('.itinerary-route-switch button').forEach(function (b) { b.setAttribute('aria-pressed', String(Number(b.dataset.route) === ri)); });
                        drawSelection();
                        if (button.classList.contains('itinerary-show-route')) {
                            mapNotice.textContent = '已在上方地图显示这段已查询路线；其他已查询路段仍同时显示。';
                            map.tabIndex = -1;
                            map.scrollIntoView({behavior:'smooth', block:'center'});
                            map.focus({preventScroll:true});
                        }
                    });
                });
                panel.querySelector('.itinerary-legs').appendChild(section);
            });
            if (!legs.length) panel.querySelector('.itinerary-legs').textContent = '尚无已核验的景点间交通分段；地图先展示已匹配的公共地点。';
            drawSelection();
        }
        days.forEach(function (day, index) {
            var button = document.createElement('button'); button.type = 'button'; button.role = 'tab';
            button.textContent = '第' + (day.day || index + 1) + '天' + (day.city ? ' · ' + day.city : '');
            button.addEventListener('click', function () { drawDay(index); });
            button.addEventListener('keydown', function (event) {
                if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
                event.preventDefault(); var next = event.key === 'Home' ? 0 : event.key === 'End' ? days.length - 1 : (index + (event.key === 'ArrowLeft' ? -1 : 1) + days.length) % days.length;
                drawDay(next); tabs.children[next].focus();
            });
            tabs.appendChild(button);
        });
        var pendingIndex = firstPending ? days.findIndex(function(d){ return d.day === firstPending.day; }) : 0;
        drawDay(Math.max(0, pendingIndex)); return true;
    }

    // escapeHtml — 复用 addMessage 内的转义函数(若已存在),否则内联一份
    function escapeHtml(s) {
        if (s == null) return '';
        return String(s)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;')
            .replace(/`/g, '&#96;');
    }

    global.tripStyleSelector = function(settings, submit) {
        const host = document.createElement('div');
        host.id = 'travel-form-overlay';
        const node = (tag, parent, text) => {
            const n = document.createElement(tag);
            if (text) n.textContent = text;
            parent.appendChild(n);
            return n;
        };
        const form = node('form', host);
        form.className = 'trip-themes';
        form.setAttribute('aria-label','选择旅行风格');
        node('h3',form,'想怎么逛？');
        node('p',form,'以下为主题示例，选好方向后再查实际地点。');
        const grid = node('div',form);
        for (const item of settings.trip_styles.slice(0,3)) {
            const label = node('label',grid);
            const radio = node('input',label);
            radio.type='radio'; radio.name='theme'; radio.required=true; radio.value=item.name;
            node('strong',label,item.name);
            if (item.reason) node('em',label,item.reason);
            node('span',label,item.benefit);
            node('small',label,item.outline);
        }
        let budget;
        if (settings.offer_budget) {
            const field = node('label',form,'住宿预算 · 元/间夜（选填）');
            budget=node('input',field);
            budget.type='number'; budget.min='1'; budget.max='99999';
            budget.placeholder='例如 350'; budget.value=settings.nightly_limit || '';
        }
        const actions=node('footer',form);
        const free=node('button',actions,'自由组合'); free.type='button';
        const send = name => submit('我选'+name+(budget?.value ? '，每晚预算'+budget.value+'元' : ''));
        free.onclick=()=>{if(!budget || budget.reportValidity()) send('自由组合');};
        node('button',actions,'查看景点候选').type='submit';
        form.onsubmit=e=>{e.preventDefault();send(form.elements.theme.value);};
        return host;
    };

    // 暴露到全局
    global.formatTravelMetric = knownNumber;
    global.renderTravelMap = renderTravelMap;
    global.decodeAmapPolyline = decodeAmapPolyline;  // 测试用
    global.computeCenter = computeCenter;            // 测试用
    global.travelStaticViewport = staticViewport;
    global.ensureTravelMapSDK = ensureAMap;
    global.mountItineraryCard = mountItineraryCard;
    global.prewarmTravelMap = function () {
        try { ensureAMap().catch(function () {}); } catch (_) {}
    };

})(window);
