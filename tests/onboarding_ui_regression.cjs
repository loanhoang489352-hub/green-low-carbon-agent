// Execute the actual inline UI handlers with controlled API/DOM responses.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const html = fs.readFileSync(path.join(__dirname, '../web/index.html'), 'utf8');
for (const match of html.matchAll(/^[ \t]*<script\b[^>]*>([\s\S]*?)<\/script>/gmi)) {
    new vm.Script(match[1]);
}
const handlers = ['getAuthHeaders', 'showOnboardingModal', 'hideOnboardingModal',
    'syncOnboardingState', 'skipOnboarding', 'finishOnboarding', 'startOnboarding',
    'nextOnboardingStep', 'handleLogin', 'checkAuthStatus', 'openOnboardingSettings'];
const code = handlers.map(name => {
    const match = html.match(new RegExp(`^        (?:async )?function ${name}\\([^]*?^        }`, 'm'));
    assert.ok(match, `Missing UI handler ${name}`);
    return match[0];
}).join('\n');

function setup(state = {}) {
    const model = { completed: false, dismissed: false, first_login: false, ...state };
    const calls = [], classes = new Set(), storage = new Map();
    const elements = {
        'login-username': { value: 'synthetic_account' },
        'login-password': { value: 'synthetic_password' },
        'btn-next': { disabled: false },
        'onboarding-modal': { classList: { add: k => classes.add(k), remove: k => classes.delete(k) } }
    };
    const ctx = vm.createContext({
        sessionId: 'session-a', accountId: 'account-a', userId: 'user-a',
        loggedInUsername: 'synthetic_account', isRegistered: true, messageCount: 0,
        onboardingData: {}, currentOnboardingStep: 7,
        onboardingQuestions: [{ step: 7, field: 'eco_knowledge' }, { step: 8, field: 'behavior_stage' }],
        defaultQuestions: [{ step: 1, field: 'age_group' }],
        document: { getElementById: id => elements[id] },
        localStorage: { getItem: k => storage.get(k) || null, setItem: (k, v) => storage.set(k, v) },
        console: { log() {}, warn() {}, error() {} },
        clearAuthError() {}, showAuthError() {}, setAuthButtonLoading() {},
        renderLoggedInStatus() {}, renderGuestStatus() {}, hideAuthModal() {},
        loadProfile: async () => calls.push(['profile', ctx.userId, ctx.sessionId]),
        showFeedbackToast: (...args) => calls.push(['toast', ...args]),
        showOnboardingStep: step => calls.push(['step', step]),
        renderOnboardingQuestion: () => calls.push(['question']),
        showPersonalizationIndicator: () => calls.push(['indicator']),
        showApiKeyModal: () => calls.push(['key-modal']),
        showAuthModal: () => calls.push(['login-modal']),
        clearAuthSession: () => { ctx.sessionId = null; ctx.accountId = null; },
        createUserId: () => { throw new Error('Logged-in identity must not be replaced'); },
        fetch: async (url, options) => {
            calls.push(['fetch', url, options]);
            let body = {};
            if (url === '/api/auth/login') body = { status: 'success', session_id: 'session-a',
                account_id: 'account-a', user_id: 'user-a', username: 'synthetic_account', first_login: model.first_login };
            if (url === '/api/auth/check') body = { valid: true, user_id: 'user-a', username: 'synthetic_account' };
            if (url === '/api/onboarding/skip' && !model.fail) model.dismissed = true;
            if (url === '/api/onboarding/start') body = { started: true };
            if (url === '/api/onboarding/answer') body = model.answer || { success: true, completed: false, next_step: 8 };
            if (url === '/api/onboarding/status' || url === '/api/onboarding/skip') body = { ...model };
            return { ok: !model.fail, status: model.fail ? 500 : 200, json: async () => body };
        }
    });
    vm.runInContext(code, ctx);
    return { ctx, model, calls, storage, classes, elements };
}

(async () => {
    let checks = 0;
    for (const state of [{ completed: true, first_login: true },
        { dismissed: true, first_login: true }, {}, { first_login: true }, { first_login: undefined }]) {
        const { ctx, calls, classes } = setup(state);
        await ctx.handleLogin({ preventDefault() {} });
        assert.equal(classes.has('show'), state.first_login === true && !state.completed && !state.dismissed);
        assert.ok(calls.some(c => c[0] === 'profile' && c[1] === 'user-a' && c[2] === 'session-a'));
        const req = calls.find(c => c[0] === 'fetch' && c[1] === '/api/onboarding/status');
        if (state.first_login === true) assert.equal(req[2].headers.Authorization, 'Bearer session-a');
        else assert.equal(req, undefined);
        checks++;
    }
    {
        const { ctx, calls, classes } = setup({ first_login: true });
        await ctx.checkAuthStatus();
        assert.equal(classes.has('show'), false);
        assert.ok(calls.some(c => c[0] === 'profile'));
        assert.equal(calls.some(c => c[1] === '/api/onboarding/status'), false);
        checks++;
    }
    for (const state of [{}, { completed: true }, { dismissed: true }]) {
        const { ctx, classes } = setup(state);
        ctx.openOnboardingSettings();
        assert.equal(classes.has('show'), true);
        assert.equal(ctx.userId, 'user-a');
        checks++;
    }
    {
        const { ctx, model, classes, storage } = setup();
        ctx.showOnboardingModal();
        storage.set('green_agent_user_id', 'user-a');
        await ctx.skipOnboarding();
        assert.equal(ctx.userId, 'user-a');
        assert.equal(storage.get('green_agent_user_id'), 'user-a');
        assert.equal(ctx.sessionId, 'session-a');
        assert.equal(model.completed, false);
        assert.equal(classes.has('show'), false);
        const reload = setup(model);
        await reload.ctx.checkAuthStatus();
        assert.equal(reload.classes.has('show'), false);
        checks++;
    }
    {
        const { ctx, classes } = setup({ fail: true });
        ctx.showOnboardingModal();
        await ctx.skipOnboarding();
        assert.equal(classes.has('show'), true);
        assert.equal(ctx.userId, 'user-a');
        checks++;
    }
    {
        const { ctx, classes } = setup({ fail: true });
        await ctx.syncOnboardingState(true);
        assert.equal(classes.has('show'), false);
        checks++;
    }
    {
        const { ctx, classes } = setup();
        let resolveResponse;
        ctx.fetch = () => new Promise(resolve => { resolveResponse = resolve; });
        const pending = ctx.syncOnboardingState(true);
        ctx.sessionId = 'session-b'; ctx.userId = 'user-b';
        resolveResponse({ ok: true, json: async () => ({ completed: false, dismissed: false }) });
        await pending;
        assert.equal(classes.has('show'), false);
        checks++;
    }
    for (const failure of [{ fail: true }, { answer: { success: false } }]) {
        const { ctx, elements } = setup(failure);
        ctx.onboardingData = { eco_knowledge: 'high' };
        await ctx.nextOnboardingStep();
        assert.equal(ctx.currentOnboardingStep, 7);
        assert.equal(elements['btn-next'].disabled, false);
        checks++;
    }
    {
        const { ctx, calls } = setup();
        ctx.onboardingData = { eco_knowledge: 'high' };
        await ctx.nextOnboardingStep();
        assert.equal(ctx.currentOnboardingStep, 8);
        const req = calls.find(c => c[0] === 'fetch');
        assert.equal(req[2].headers.Authorization, 'Bearer session-a');
        assert.equal(calls.some(c => c[1] === 'onboarding-complete'), false);
        checks++;
    }
    {
        const { ctx, calls } = setup({ answer: { success: true, completed: true } });
        ctx.currentOnboardingStep = 8;
        ctx.onboardingData = { behavior_stage: '行动' };
        await ctx.nextOnboardingStep();
        assert.equal(calls.some(c => c[1] === 'onboarding-complete'), true);
        checks++;
    }
    {
        const { ctx, calls } = setup();
        await ctx.nextOnboardingStep();
        assert.equal(calls.some(c => c[0] === 'fetch'), false);
        ctx.showOnboardingModal();
        await ctx.finishOnboarding();
        assert.equal(calls.some(c => c[0] === 'indicator'), false);
        assert.equal(ctx.userId, 'user-a');
        checks++;
    }
    console.log(`PASS: ${checks} onboarding UI scenarios; inline scripts compile.`);
})().catch(error => { console.error(error); process.exitCode = 1; });
