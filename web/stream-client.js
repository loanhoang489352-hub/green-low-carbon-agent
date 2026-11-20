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
    function extractErrorMessage(payload, status) {
        if (typeof payload === 'string' && payload.trim()) return payload.trim();
        if (!payload || typeof payload !== 'object') return `服务返回 HTTP ${status}`;
        const errorObj = (payload.error && typeof payload.error === 'object') ? payload.error : null;
        const candidates = [
            errorObj && typeof errorObj.message === 'string' ? errorObj.message : null,
            typeof payload.message === 'string' ? payload.message : null,
            typeof payload.error === 'string' ? payload.error : null,
            typeof payload.detail === 'string' ? payload.detail : null
        ];
        for (const candidate of candidates) {
            if (typeof candidate === 'string' && candidate.trim()) return candidate.trim();
        }
        if (errorObj && errorObj.code) return `服务返回 ${errorObj.code}`;
        return `服务返回 HTTP ${status}`;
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
                const raw = global.localStorage.getItem(DEFAULTS.storageKey);
                if (!raw || raw.length > 4096) return null;
                const parsed = JSON.parse(raw);
                if (!parsed || parsed.schema_version !== 1 || !parsed.stream_id) return null;
                return parsed;
            } catch (_) { return null; }
        },
        write(payload) {
            try {
                global.localStorage.setItem(DEFAULTS.storageKey, JSON.stringify(
                    Object.assign({ schema_version: 1 }, payload)));
            } catch (_) { /* 隐私模式/配额满:忽略,不影响本轮 */ }
        },
        clear() {
            try { global.localStorage.removeItem(DEFAULTS.storageKey); } catch (_) {}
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
            this.startNew = !!opts.startNew;
            this.clientRunId = opts.clientRunId || newClientRunId();
            this.headers = opts.headers || {};
            this.onDelta = opts.onDelta || function () {};
            this.onTrace = opts.onTrace || function () {};
            this.onStatus = opts.onStatus || function () {};
            this.onReconnect = opts.onReconnect || function () {};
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
        }

        /* --- 启动(幂等) --- */
        async _start() {
            if (this.streamId) {
                // 续传:直接进入事件读取
                const snapshot = await this._json(`/api/runs/${encodeURIComponent(this.streamId)}`);
                if (snapshot && snapshot.status && snapshot.status !== 'running') {
                    this.status = snapshot.status;
                    this.phase = snapshot.phase || '';
                    this.partialText = snapshot.partial_text || '';
                    this.result = snapshot.result || null;
                    this.error = snapshot.error || null;
                    this.lastSeq = snapshot.cursor || 0;
                    if (this.status === 'done') { this.terminal = true; return; }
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
            if (this.planAction) body.plan_action = this.planAction;
            const payload = await this._json('/api/runs', {
                method: 'POST',
                headers: Object.assign({ 'Content-Type': 'application/json' }, this.headers),
                body: JSON.stringify(body)
            });
            if (!payload || !payload.stream_id) {
                const error = new Error('未能开始本轮处理,请重试。');
                error.retryable = true;
                throw error;
            }
            this.streamId = payload.stream_id;
            this.status = payload.status || 'running';
            this._persist();
        }

        /* --- 事件消费(SSE 优先,JSON 轮询兜底) --- */
        async _consume() {
            while (!this.terminal && !this._stopped) {
                try {
                    const url = `/api/runs/${encodeURIComponent(this.streamId)}/events?after=${this.lastSeq}`;
                    const wantsSSE = this.mode !== 'poll';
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
                        await this._readSSE(response);
                    } else {
                        await this._readJSON(response);
                    }
                    if (this.terminal) return;
                    if (this.mode === 'poll') {
                        // 轮询形态:按固定间隔取增量(同一套 seq 语义,断线同样能续)
                        await sleep(this.pollIntervalMs, this.signal);
                    }
                } catch (error) {
                    if (error && error.name === 'AbortError') throw error;
                    if (error && error.notFound) throw error;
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

        _applySnapshot(payload) {
            if (!payload) return;
            const events = Array.isArray(payload.events) ? payload.events : [];
            for (const event of events) {
                this._handle({ id: event.seq, event: event.type, data: JSON.stringify(event.data || {}) });
            }
            this.status = payload.status || this.status;
            this.phase = payload.phase || this.phase;
            if (typeof payload.cursor === 'number') this.lastSeq = Math.max(this.lastSeq, payload.cursor);
            if (this.status === 'done' && payload.result) {
                this.result = payload.result;
                this.terminal = true;
            } else if (this.status === 'failed') {
                this.error = payload.error || { message: '本轮回答未能完成。' };
                this.terminal = true;
            } else if (this.status === 'cancelled') {
                this.error = { code: 'CANCELLED', message: '本轮已停止。' };
                this.terminal = true;
            }
        }

        _handle(item) {
            // 去重:seq 单调,<= lastSeq 一律丢弃(续传不重复)
            const seq = item.id ? parseInt(item.id, 10) : null;
            if (seq !== null && !isNaN(seq)) {
                if (seq <= this.lastSeq) return;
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
                    break;
                case 'delta':
                    if (typeof data.text === 'string' && data.text) {
                        this.partialText += data.text;
                        this.onDelta(data.text);
                    }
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
            this._persist();
            if (this.error) {
                const error = new Error(this.error.message || '本轮回答未能完成。');
                error.code = this.error.code;
                error.streamId = this.streamId;
                error.canContinue = !!this.partialText;
                error.partialText = this.partialText;
                throw error;
            }
            if (this.result) {
                Store.clear();
                return this.result;
            }
            const error = new Error('本轮连接已结束但未取得完整结果。');
            error.streamId = this.streamId;
            error.canContinue = !!this.partialText;
            error.partialText = this.partialText;
            throw error;
        }

        async cancel() {
            if (!this.streamId) return;
            try {
                await global.fetch(`/api/runs/${encodeURIComponent(this.streamId)}/cancel`, {
                    method: 'POST',
                    headers: Object.assign({ 'Content-Type': 'application/json' }, this.headers),
                    body: JSON.stringify({})
                });
            } catch (_) {}
        }

        async continueRun() {
            if (!this.streamId) throw new Error('没有可续写的本轮记录。');
            const payload = await this._json(
                `/api/runs/${encodeURIComponent(this.streamId)}/continue`, {
                    method: 'POST',
                    headers: Object.assign({ 'Content-Type': 'application/json' }, this.headers),
                    body: JSON.stringify({})
                });
            if (!payload || !payload.stream_id) throw new Error('续写请求未被接受。');
            this.streamId = payload.stream_id;
            this.lastSeq = 0;
            this.terminal = false;
            this.error = null;
            this._persist();
            await this._consume();
            return this.result;
        }

        _persist() {
            if (this.terminal) { Store.clear(); return; }
            Store.write({
                stream_id: this.streamId,
                client_run_id: this.clientRunId,
                last_seq: this.lastSeq,
                message: this.message,
                conversation_id: this.conversationId,
                saved_at: Date.now()
            });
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
