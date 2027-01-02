/*
 * stream-client.js —— 可续传的流式客户端
 *
 * 解决的问题(对应服务端 /api/runs):
 *   断了能续  断线/刷新后按 seq 续传,服务端重放落盘事件
 *   续了不重  客户端按 seq 去重,服务端事件先落盘再推送(重放是权威来源)
 *   重了不卡  文本增量只做 append,不做整段重写;DOM 更新按 rAF 批处理
 *   状态真实 阶段文案来自服务端 status 事件,前端不再自编"正在思考..."
 *   重试有界 指数退避 + 抖动;同一 client_run_id 重复提交不会二次执行
 */
(function (global) {
    'use strict';

    const DEFAULTS = {
        maxRetries: 8,
        baseDelayMs: 400,
        maxDelayMs: 8000,
        pollIntervalMs: 900,
        // 'sse' = text/event-stream; 'poll' = JSON 轮询(公网隧道会缓冲 SSE,必须用轮询形态)
        mode: 'sse',
        storageKey: 'green_agent_active_stream_v1'
    };

    function sleep(ms, signal) {
        return new Promise((resolve, reject) => {
            const timer = setTimeout(resolve, ms);
            if (signal) {
                if (signal.aborted) { clearTimeout(timer); reject(new DOMException('Aborted', 'AbortError')); return; }
                signal.addEventListener('abort', () => {
                    clearTimeout(timer);
                    reject(new DOMException('Aborted', 'AbortError'));
                }, { once: true });
            }
        });
    }

    function backoffDelay(attempt, base, max) {
        const exp = Math.min(max, base * Math.pow(2, Math.max(0, attempt - 1)));
        // 抖动:避免多个客户端同时重连把服务端打穿
        return Math.round(exp * (0.75 + Math.random() * 0.5));
    }

    function newClientRunId() {
        if (global.crypto && global.crypto.getRandomValues) {
            const bytes = global.crypto.getRandomValues(new Uint8Array(16));
            return Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('');
        }
        return 'sr' + Date.now().toString(16) + Math.random().toString(16).slice(2);
    }

    /* ---------------- 错误信息提取 ----------------
     * 服务端的错误信封是 {"ok":false,"error":{"code","message","status",...}},
     * 直接把 error 对象塞进 Error 会渲染成 "[object Object]" —— 必须取 error.message。
     */
    function sanitizeStreamError(msg, status) {
        const text = String(msg || '').trim();
        const rawTech = /\b(Traceback|TypeError|ReferenceError|SyntaxError|Internal Server Error|Bad Gateway|Service Unavailable|Gateway Timeout|ECONNREFUSED|Failed to fetch|NetworkError)\b/i;
        if (!text || rawTech.test(text) || /^HTTP\s*[45]\d\d$/i.test(text) || /^[45]\d\d$/.test(text)) {
            if (status === 401) return '登录已失效，请重新登录后继续。';
            if (status === 403) return '当前操作暂无权限，请核对账号或配置后重试。';
            if (status === 404) return '本轮记录未找到或已过期，请重新发送。';
            if (status === 408 || status === 504 || /timeout|Gateway Timeout/i.test(text)) return '服务响应超时，请稍后重试。';
            if (status === 429) return '请求过于频繁，请稍等片刻后重试。';
            if (status === 502 || status === 503 || /Bad Gateway|Service Unavailable/i.test(text)) return '服务暂时繁忙或正在维护，请稍后重试。';
            if (status >= 500 || /Internal Server Error|Traceback|Error/i.test(text)) return '服务器处理时遇到临时异常，请稍后重试。';
            return '网络连接异常，请检查网络后重试。';
        }
        return text;
    }

    function extractErrorMessage(payload, status) {
        if (typeof payload === 'string' && payload.trim()) return sanitizeStreamError(payload.trim(), status);
        if (!payload || typeof payload !== 'object') return sanitizeStreamError('', status);
        const errorObj = (payload.error && typeof payload.error === 'object') ? payload.error : null;
        const candidates = [
            errorObj && typeof errorObj.message === 'string' ? errorObj.message : null,
            typeof payload.message === 'string' ? payload.message : null,
            typeof payload.error === 'string' ? payload.error : null,
            typeof payload.detail === 'string' ? payload.detail : null
        ];
        for (const candidate of candidates) {
            if (typeof candidate === 'string' && candidate.trim()) return sanitizeStreamError(candidate.trim(), status);
        }
        if (errorObj && errorObj.code) return sanitizeStreamError('', status);
        return sanitizeStreamError('', status);
    }

    function errorInfo(payload, status) {
        const errorObj = (payload && typeof payload.error === 'object') ? payload.error : null;
        return {
            message: extractErrorMessage(payload, status),
            code: errorObj && errorObj.code ? errorObj.code : null,
            reasonCode: errorObj && errorObj.reason_code ? errorObj.reason_code : null,
            httpStatus: status
        };
    }

    /* ---------------- SSE 解析 ---------------- */

    function parseSSE(buffer, final) {
        // 返回 { events: [{id, event, data}], rest }
        const events = [];
        let rest = buffer;
        let start = 0, frameStart = 0, lines = [];
        for (let index = 0; index < buffer.length; index++) {
            const character = buffer[index];
            if (character !== '\r' && character !== '\n') continue;
            // A CR at a network boundary may be the first half of CRLF.
            if (character === '\r' && index + 1 === buffer.length && !final) break;
            const line = buffer.slice(start, index).replace(/^\uFEFF/, '');
            if (character === '\r' && buffer[index + 1] === '\n') index++;
            start = index + 1;
            if (line) { lines.push(line); continue; }
            const chunk = lines;
            lines = [];
            frameStart = start;
            let id = null, event = 'message', dataLines = [];
            for (const line of chunk) {
                if (!line || line.startsWith(':')) continue;      // 注释/心跳
                const colon = line.indexOf(':');
                const field = colon >= 0 ? line.slice(0, colon) : line;
                const value = colon >= 0 ? line.slice(colon + 1).replace(/^ /, '') : '';
                if (field === 'id') id = value;
                else if (field === 'event') event = value;
                else if (field === 'data') dataLines.push(value);
            }
            if (!dataLines.length) continue;
            events.push({ id, event, data: dataLines.join('\n') });
        }
        rest = buffer.slice(frameStart);
        return { events, rest };
    }

    /* ---------------- 持久化(刷新后可续) ---------------- */

    const Store = {
        read() {
            try {
                const raw = global.sessionStorage.getItem(DEFAULTS.storageKey);
                if (!raw || raw.length > 4096) return null;
                const parsed = JSON.parse(raw);
                if (!parsed || parsed.schema_version !== 1 || (!parsed.stream_id && !(parsed.stop_requested && parsed.client_run_id))) return null;
                return parsed;
            } catch (_) { return null; }
        },
        write(payload) {
            try {
                global.sessionStorage.setItem(DEFAULTS.storageKey, JSON.stringify(
                    Object.assign({ schema_version: 1 }, payload)));
            } catch (_) { /* 隐私模式/配额满:忽略,不影响本轮 */ }
        },
        clear() {
            try { global.sessionStorage.removeItem(DEFAULTS.storageKey);
                global.localStorage.removeItem(DEFAULTS.storageKey); } catch (_) {}
        }
    };

    /* ---------------- 主类 ---------------- */

    class StreamRun {
        constructor(options) {
            const opts = Object.assign({}, DEFAULTS, options || {});
            this.message = opts.message || '';
            this.conversationId = opts.conversationId || null;
            this.location = opts.location || null;
            this.planAction = opts.planAction || null;
            this.pack = opts.pack ? {...opts.pack} : null;
            this.contextSources = opts.contextSources;
            this.routingMode = opts.routingMode;
            this.onAdmitted = opts.onAdmitted;
            this.commandId = opts.commandId || null;
            this.ownerId = opts.ownerId || null;
            this.startNew = !!opts.startNew;
            this.clientRunId = opts.clientRunId || newClientRunId();
            this.headers = opts.headers || {};
            this.onDelta = opts.onDelta || function () {};
            this.onTrace = opts.onTrace || function () {};
            this.onStatus = opts.onStatus || function () {};
            this.onStage = opts.onStage || function () {};
            this.onContextUsage = opts.onContextUsage || function () {};
            this.onReconnect = opts.onReconnect || function () {};
            this.onItem = opts.onItem || function () {};
            this.onPlan = opts.onPlan || function () {};
            this.onApproval = opts.onApproval || function () {};
            this.onArtifact = opts.onArtifact || function () {};
            this.signal = opts.signal || null;
            this.resumeStreamId = opts.resumeStreamId || null;
            this.mode = opts.mode || DEFAULTS.mode;
            this.pollIntervalMs = opts.pollIntervalMs || DEFAULTS.pollIntervalMs;

            this.streamId = this.resumeStreamId;
            this.lastSeq = 0;
            this.result = null;
            this.error = null;
            this.status = 'running';
            this.phase = '';
            this.partialText = '';
            this.retries = 0;
            this.terminal = false;
            this._stopped = false;
            this._canContinue = null;
        }

        /* --- 启动(幂等) --- */
        async _start() {
            if (this.streamId) {
                // 续传:直接进入事件读取
                const snapshot = await this._json(`/api/runs/${encodeURIComponent(this.streamId)}`);
                if (snapshot && snapshot.status) {
                    this.status = snapshot.status;
                    this.phase = snapshot.phase || '';
                    this.partialText = snapshot.partial_text || '';
                    this.result = snapshot.result || null;
                    this.error = snapshot.error || null;
                    this.lastSeq = snapshot.cursor || 0;
                    this._readContinuationFlag(snapshot);
                    if (['done','failed','cancelled','interrupted'].includes(this.status)) {
                        this.terminal = true;
                        return;
                    }
                    if (this.partialText) this.onDelta(this.partialText);
                    if (this.status === 'queued') this.onStatus({ status: 'queued', phase: '排队等待处理' });
                }
                return;
            }
            const body = {
                message: this.message,
                conversation_id: this.conversationId,
                client_run_id: this.clientRunId,
                start_new: this.startNew
            };
            if (this.location) body.location = this.location;
            if (this.commandId) body.command_id = this.commandId;
            if (this.planAction) body.plan_action = this.planAction;
            if (this.pack) body.pack = this.pack;
            try {
                const loc = global.localStorage.getItem('green_agent_locale') || '';
                if (loc) body.locale = loc;
                if (Array.isArray(this.contextSources)) body.context_sources = this.contextSources;
                if (this.routingMode) body.routing_mode = this.routingMode;
            } catch (_) {}
            const request = {
                method: 'POST',
                headers: Object.assign({ 'Content-Type': 'application/json' }, this.headers),
                body: JSON.stringify(body)
            };
            // Reuse the exact request and idempotency key only on explicit
            // temporary refusal. Never guess whether a network error committed.
            let payload;
            for (let attempt = 0; ; attempt++) {
                if (this._stopped || this.signal?.aborted) throw new DOMException('Aborted', 'AbortError');
                try {
                    payload = await this._createRun(request);
                    break;
                } catch (error) {
                    if (attempt >= 2 || error.httpStatus !== 503 || error.code !== 'DEPENDENCY_DOWN'
                            || !error.retryAfterSeconds || this._stopped || this.signal?.aborted) throw error;
                    this.onStatus({status: 'busy', phase: '服务繁忙，稍后自动重试（' + (attempt + 1) + '/2）'});
                    await sleep(error.retryAfterSeconds * 1000 + Math.floor(Math.random() * 400), this.signal);
                }
            }
            if (!payload || !payload.stream_id) {
                const error = new Error('未能开始本轮处理,请重试。');
                error.retryable = true;
                throw error;
            }
            this.streamId = payload.stream_id;
            this.onAdmitted?.();
            if (this._stopped || this.signal?.aborted) {
                void this._sendCancel();
                throw new DOMException('Aborted', 'AbortError');
            }
            this.status = payload.status || 'running';
            if (this.status === 'queued') this.onStatus({ status: 'queued', phase: '排队等待处理' });
            this._persist();
        }

        /* --- 事件消费(SSE 优先,JSON 轮询兜底) --- */
        async _consume() {
            while (!this.terminal && !this._stopped) {
                try {
                    const wantsSSE = this.mode !== 'poll';
                    const url = `/api/runs/${encodeURIComponent(this.streamId)}/events?after=${this.lastSeq}` + (wantsSSE ? '' : '&wait=15');
                    const response = await global.fetch(url, {
                        method: 'GET',
                        headers: Object.assign({
                            'Accept': wantsSSE ? 'text/event-stream' : 'application/json',
                            'Last-Event-ID': String(this.lastSeq)
                        }, this.headers),
                        signal: this.signal,
                        cache: 'no-store'
                    });
                    if (response.status === 404) {
                        const error = new Error('本轮记录已过期,请重新发送。');
                        error.notFound = true;
                        throw error;
                    }
                    if (!response.ok) {
                        const error = new Error(`服务返回 HTTP ${response.status}`);
                        error.retryable = response.status >= 500 || response.status === 429;
                        throw error;
                    }
                    const contentType = response.headers.get('Content-Type') || '';
                    if (contentType.indexOf('text/event-stream') >= 0) {
                        try { await this._readSSE(response); }
                        catch (error) {
                            if (!response.body.locked) void response.body.cancel().catch(() => {});
                            throw error;
                        }
                    } else {
                        await this._readJSON(response);
                    }
                    if (this.terminal) return;
                    if (this.mode === 'poll') {
                        // 自适应轮询间隔:活跃文本流出期 280ms 紧跟,工具等待期 480ms,排队期 900ms
                        const nextDelay = this._nextPollDelay();
                        await sleep(nextDelay, this.signal);
                    }
                } catch (error) {
                    if (error && error.name === 'AbortError') throw error;
                    if (error && error.notFound) throw error;
                    if (error?.sequenceGap) {
                        // A completed stream may have pruned its earliest events.
                        const snap = await this._json('/api/runs/' + encodeURIComponent(this.streamId))
                            .catch(() => null);
                        if (snap && snap.stream_id === this.streamId && snap.status === 'done' && snap.result) {
                            this.result = snap.result;
                            this.status = 'done';
                            this.terminal = true;
                            return;
                        }
                    }
                    this.retries += 1;
                    if (this.retries > DEFAULTS.maxRetries) throw error;
                    const delay = backoffDelay(this.retries, this.baseDelayMs || DEFAULTS.baseDelayMs,
                        this.maxDelayMs || DEFAULTS.maxDelayMs);
                    this.onReconnect({ attempt: this.retries, delay, error });
                    await sleep(delay, this.signal);
                }
            }
        }

        async _readSSE(response) {
            const reader = response.body.getReader();
            try {
                await this._readFrames(reader);
            } finally {
                reader.releaseLock?.();
            }
        }

        async _readFrames(reader) {
            const decoder = new TextDecoder();
            let buffer = '';
            while (true) {
                const { done, value } = await reader.read();
                if (done) {
                    const tail = parseSSE(buffer + decoder.decode(), true);
                    for (const item of tail.events) {
                        this._handle(item);
                        if (this.terminal) return;
                    }
                    break;
                }
                buffer += decoder.decode(value, { stream: true });
                const parsed = parseSSE(buffer);
                buffer = parsed.rest;
                for (const item of parsed.events) {
                    this._handle(item);
                    if (this.terminal) return;
                }
            }
        }

        async _readJSON(response) {
            const payload = await response.json();
            this._applySnapshot(payload);
        }

        _nextPollDelay() {
            const cap = this.pollIntervalMs || DEFAULTS.pollIntervalMs;
            if (this.mode === 'poll') {
                return this._lastPollHadDelta ? Math.min(cap, 60) : Math.min(cap, 120);
            }
            if (this.status === 'queued') return Math.max(cap, 900);
            if (this._lastPollHadDelta) return Math.min(cap, 280);
            return Math.min(cap, 480);
        }

        _readContinuationFlag(snapshot) {
            // A failed child can inherit an earlier answer even if it emitted no tokens.
            if (typeof snapshot.can_continue === 'boolean' &&
                    ['done', 'failed', 'interrupted', 'cancelled'].includes(snapshot.status)) {
                this._canContinue = snapshot.can_continue;
            }
        }

        _mayContinue() {
            return !this.planAction && (this._canContinue ?? !!this.partialText);
        }

        _applySnapshot(payload) {
            if (!payload) return;
            this._readContinuationFlag(payload);
            const events = Array.isArray(payload.events) ? payload.events : [];
            let sawDelta = false;
            for (const event of events) {
                if (event && event.type === 'delta') sawDelta = true;
                this._handle({ id: event.seq, event: event.type, data: JSON.stringify(event.data || {}) });
            }
            this._lastPollHadDelta = sawDelta;
            // A terminal snapshot may still have pages of undelivered deltas.
            // An event delivered after a running snapshot already owns the final status.
            if (!this.terminal) this.status = payload.status || this.status;
            this.phase = payload.phase || this.phase;
            if (!this.terminal && payload.cursor > this.lastSeq) {
                throw Object.assign(new Error('事件不连续，正在重新接收。'), {sequenceGap:true});
            }
            if (payload.has_more === true || this.terminal) return;
            if (this.status === 'done' && payload.result) {
                this.result = payload.result;
                this.terminal = true;
            } else if (this.status === 'failed' || this.status === 'interrupted') {
                this.error = payload.error || { message: '本轮回答未能完成。' };
                this.terminal = true;
            } else if (this.status === 'cancelled') {
                this.error = { code: 'CANCELLED', message: '本轮已停止。' };
                this.terminal = true;
            }
        }

        _handle(item) {
            // 去重:seq 单调,<= lastSeq 一律丢弃(续传不重复)
            if (this.terminal || this._stopped) return;
            const seq = item.id ? Number(item.id) : null;
            if (seq !== null && !isNaN(seq)) {
                if (seq <= this.lastSeq) return;
                if (seq !== this.lastSeq + 1) {
                    throw Object.assign(new Error('事件不连续，正在重新接收。'), {sequenceGap:true});
                }
                this.lastSeq = seq;
            }
            let data = {};
            try { data = JSON.parse(item.data || '{}'); } catch (_) { data = {}; }
            switch (item.event) {
                case 'status':
                    this.phase = data.phase || this.phase;
                    this.status = 'running';
                    this.onStatus(data);
                    this.onTrace(data);
                    try { global.dispatchEvent(new CustomEvent('ga:stream_stage', { detail: data })); } catch (_) {}
                    break;
                case 'stage':
                case 'tool_start':
                case 'tool_done':
                    this.phase = data.label || data.phase || this.phase;
                    this.status = 'running';
                    this.onStage(Object.assign({ event: item.event }, data));
                    this.onStatus(Object.assign({ phase: data.label || data.phase || this.phase, step: data.step || data.tool || data.stage }, data));
                    try { global.dispatchEvent(new CustomEvent('ga:stream_stage', { detail: Object.assign({ event: item.event }, data) })); } catch (_) {}
                    break;
                case 'context_usage':
                    this.onContextUsage(data);
                    try { global.dispatchEvent(new CustomEvent('ga:context_usage', { detail: data })); } catch (_) {}
                    break;
                case 'delta':
                    if (typeof data.text === 'string' && data.text) {
                        this.partialText += data.text;
                        this.onDelta(data.text);
                    }
                    break;
                case 'done':
                    this.result = data;
                    this.terminal = true;
                    this.status = 'done';
                    break;
                case 'cancelled':
                    this.error = Object.assign({ code: 'CANCELLED', message: '本轮已停止。' }, data);
                    this.terminal = true;
                    this.status = 'cancelled';
                    break;
                case 'trace':
                    this.onTrace(data);
                    break;
                case 'result':
                    this.result = data;
                    this.terminal = true;
                    this.status = 'done';
                    break;
                case 'error':
                    this.error = data;
                    this.terminal = true;
                    this.status = data.code === 'CANCELLED' ? 'cancelled' : 'failed';
                    break;
                case 'end':
                    this.terminal = true;
                    break;
                case 'item':
                    this.onItem(data);
                    break;
                case 'plan':
                    this.onPlan(data);
                    break;
                case 'approval':
                    this.onApproval(data);
                    break;
                case 'artifact':
                    this.onArtifact(data);
                    break;
                default:
                    break;
            }
        }

        /* --- 对外 --- */

        async execute() {
            await this._start();
            if (!this.terminal) {
                await this._consume();
            }
            return this._complete();
        }

        _complete() {
            if (this.signal?.aborted) throw new DOMException('Aborted', 'AbortError');
            this._persist();
            if (this.error) {
                const error = new Error(this.error.message || '本轮回答未能完成。');
                error.code = this.error.code;
                error.streamId = this.streamId;
                error.canContinue = this._mayContinue();
                error.partialText = this.partialText;
                throw error;
            }
            if (this.result) {
                Store.clear();
                return this.result;
            }
            const error = new Error('本轮连接已结束但未取得完整结果。');
            error.streamId = this.streamId;
            error.canContinue = this._mayContinue();
            error.partialText = this.partialText;
            throw error;
        }

        async cancel() {
            if (!this._stopped) {
                this._stopped = true;
                if (this.ownerId) Store.write({
                    stream_id: this.streamId, client_run_id: this.clientRunId,
                    owner_id: this.ownerId, conversation_id: this.conversationId,
                    stop_requested: true, saved_at: Date.now()
                });
            }
            return this._sendCancel();
        }

        async _sendCancel() {
            const id = this.streamId;
            if (!id || this._cancelSent === id) return;
            this._cancelSent = id;
            const controller = new AbortController();
            const timer = setTimeout(() => controller.abort(), 5000);
            try {
                await global.fetch(`/api/runs/${encodeURIComponent(id)}/cancel`, {
                    method: 'POST', signal: controller.signal,
                    headers: Object.assign({ 'Content-Type': 'application/json' }, this.headers),
                    body: '{}'
                });
            } catch (_) { /* Only a snapshot can confirm the outcome. */ }
            finally { clearTimeout(timer); }
        }

        async continueRun() {
            const parent = this.streamId;
            if (!parent) throw new Error('没有可续写的本轮记录。');
            this.clientRunId = 'continue:' + parent;
            this.streamId = null;
            const payload = await this._createRun({
                method: 'POST',
                headers: Object.assign({ 'Content-Type': 'application/json' }, this.headers),
                body: '{}'
            }, `/api/runs/${encodeURIComponent(parent)}/continue`);
            if (!payload?.stream_id) throw new Error('续写请求未被接受。');
            this.streamId = payload.stream_id;
            if (this._stopped || this.signal?.aborted) {
                void this._sendCancel();
                throw new DOMException('Aborted', 'AbortError');
            }
            this.lastSeq = 0;
            this.terminal = false;
            this.error = null;
            this.result = null;
            this.partialText = '';
            this._canContinue = null;
            this._persist();
            await this._consume();
            return this._complete();
        }
        // Query a bounded snapshot independently of the local receive abort.
        async waitForTerminal({ timeoutMs = 5000, intervalMs = 500, maxAttempts = 10 } = {}) {
            if (!this.streamId && !this._stopped) return null;
            const deadline = Date.now() + timeoutMs;
            for (let i = 0; i < maxAttempts && Date.now() < deadline; i++) {
                const controller = new AbortController();
                let timer;
                try {
                    const timeout = new Promise(resolve => {
                        // Leave time to use a late create response even if lookup stalls.
                        const remaining = Math.max(0, deadline - Date.now());
                        timer = setTimeout(() => resolve(null), this.streamId ? remaining : Math.min(1000, remaining));
                    });
                    const snapshot = await Promise.race([this._stopSnapshot(controller.signal), timeout]);
                    if (Date.now() <= deadline && snapshot && snapshot.stream_id === this.streamId &&
                            ['cancelled', 'done', 'completed', 'failed', 'interrupted'].includes(snapshot.status)) {
                        return snapshot;
                    }
                } catch (_) { /* Lost response or creation still pending. */ }
                finally { clearTimeout(timer); controller.abort(); }
                const remaining = deadline - Date.now();
                if (i + 1 < maxAttempts && remaining > 0) await sleep(Math.min(intervalMs, remaining));
            }
            return null;
        }

        async _stopSnapshot(signal) {
            if (!this.streamId) {
                const found = await this._json('/api/runs/lookup', {
                    method: 'POST', signal,
                    headers: Object.assign({ 'Content-Type': 'application/json' }, this.headers),
                    body: JSON.stringify({ client_run_id: this.clientRunId })
                });
                if (signal.aborted || !found?.stream_id) return null;
                this.streamId ||= found.stream_id;
            }
            if (this._stopped) void this._sendCancel();
            return this._json(`/api/runs/${encodeURIComponent(this.streamId)}`, { signal });
        }

        _persist() {
            if (this._stopped || this.signal?.aborted) return;
            if (this.terminal && (this.result || !this._mayContinue())) { Store.clear(); return; }
            Store.write({
                stream_id: this.streamId,
                client_run_id: this.clientRunId,
                last_seq: this.lastSeq,
                owner_id: this.ownerId,
                conversation_id: this.conversationId,
                saved_at: Date.now()
            });
        }
        async _createRun(request, url = '/api/runs') {
            // Keep the create response available for best-effort cancellation after a local stop.
            const creation = this._json(url, Object.assign({}, request, { signal: null }));
            if (!this.signal) return creation;
            let onAbort;
            const stopped = new Promise((_, reject) => {
                onAbort = () => reject(new DOMException('Aborted', 'AbortError'));
                if (this.signal.aborted) onAbort();
                else this.signal.addEventListener('abort', onAbort, { once: true });
            });
            try { return await Promise.race([creation, stopped]); }
            catch (error) {
                if (this.signal.aborted) {
                    creation.then(payload => {
                        if (payload && payload.stream_id) {
                            this.streamId = payload.stream_id;
                            return this._sendCancel();
                        }
                    }).catch(() => {});
                }
                throw error;
            }
            finally { this.signal.removeEventListener('abort', onAbort); }
        }
        async _json(url, init) {
            const response = await global.fetch(url, Object.assign({
                headers: Object.assign({}, this.headers),
                signal: this.signal,
                cache: 'no-store'
            }, init || {}));
            if (!response.ok) {
                let payload = {};
                try { payload = await response.json(); } catch (_) {}
                const info = errorInfo(payload, response.status);
                const error = new Error(info.message);
                error.code = info.code;
                error.reasonCode = info.reasonCode;
                error.httpStatus = info.httpStatus;
                const retryAfter = response.headers?.get?.('Retry-After');
                if (/^[1-8]$/.test(retryAfter)) error.retryAfterSeconds = Number(retryAfter);
                throw error;
            }
            return response.json();
        }
    }

    global.StreamClient = {
        createRun: function (options) { return new StreamRun(options); },
        Store: Store,
        parseSSE: parseSSE,
        newClientRunId: newClientRunId,
        extractErrorMessage: extractErrorMessage,
        errorInfo: errorInfo,
        StreamRun: StreamRun
    };
})(window);
