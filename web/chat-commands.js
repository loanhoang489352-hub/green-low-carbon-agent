/* Account-scoped pending command identity. Request bodies never enter storage. */
(function (root, factory) {
    const api = factory(root);
    if (typeof module === 'object' && module.exports) module.exports = api;
    else root.ChatCommands = api;
})(typeof globalThis !== 'undefined' ? globalThis : window, function (root) {
    'use strict';
    const storageKey = 'green_agent_pending_command_v1';
    const validId = value => typeof value === 'string' && /^[a-f0-9]{32}$/.test(value);
    function cancelReference(value) {
        if (!value || typeof value !== 'object' || Array.isArray(value) ||
            Object.keys(value).sort().join() !== 'conversation_id,run_id,schema_version' || value.schema_version !== 1 ||
            typeof value.conversation_id !== 'string' || !/^[A-Za-z0-9_.:-]{1,128}$/.test(value.conversation_id) ||
            typeof value.run_id !== 'string' || !/^[A-Za-z0-9_-]{1,80}$/.test(value.run_id)) return null;
        return Object.freeze({schema_version: 1, conversation_id: value.conversation_id, run_id: value.run_id});
    }
    function sameCancelReference(left, right) {
        left = cancelReference(left); right = cancelReference(right);
        return !!left && !!right && left.conversation_id === right.conversation_id && left.run_id === right.run_id;
    }
    function cancellationOutcome(value, reference) {
        const ref = cancelReference(reference);
        if (!ref || !value || value.ok !== true || value.run_id !== ref.run_id || value.conversation_id !== ref.conversation_id ||
            value.underlying_calls_stopped !== null || value.committed_artifacts_rolled_back !== false ||
            typeof value.cancellation_requested !== 'boolean') return null;
        if (value.request_status === 'requested' && value.run_status === 'running' && value.cancellation_requested) return 'requested';
        if (value.request_status === 'acknowledged' && value.run_status === 'cancelled' && value.cancellation_requested) return 'acknowledged';
        if (value.request_status === 'not_running' && ['done','partial','waiting_user','failed','cancelled','conflicted','interrupted'].includes(value.run_status)) return 'not_running';
        return null;
    }
    function admissionCancelReference(value) {
        if (!value || typeof value !== 'object' || Array.isArray(value) ||
            Object.keys(value).sort().join() !== 'command_id,job_id,schema_version' || value.schema_version !== 1 ||
            !validId(value.command_id) || typeof value.job_id !== 'string' || !/^[A-Za-z0-9_-]{32}$/.test(value.job_id)) return null;
        return Object.freeze({schema_version: 1, command_id: value.command_id, job_id: value.job_id});
    }
    function sameAdmissionCancelReference(left, right) {
        left = admissionCancelReference(left); right = admissionCancelReference(right);
        return !!left && !!right && left.command_id === right.command_id && left.job_id === right.job_id;
    }
    function admissionCancellationOutcome(value, reference) {
        const ref = admissionCancelReference(reference);
        if (!ref || !value || value.ok !== true || value.command_id !== ref.command_id || value.job_id !== ref.job_id ||
            value.cancellation_mode !== 'before_command_claim' || value.underlying_calls_stopped !== null ||
            value.committed_artifacts_rolled_back !== false || typeof value.cancellation_requested !== 'boolean') return null;
        if (value.request_status === 'requested' && ['accepted','running'].includes(value.admission_status) && value.cancellation_requested) return 'requested';
        if (value.request_status === 'acknowledged' && value.admission_status === 'cancelled' && value.cancellation_requested) return 'acknowledged';
        if (value.request_status === 'transitioned' && ['accepted','running','done','failed','cancelled'].includes(value.admission_status)) return 'transitioned';
        if (value.request_status === 'not_pending' && ['done','failed','cancelled','interrupted'].includes(value.admission_status)) return 'not_pending';
        return null;
    }
    function create(options = {}) {
        let storage = options.storage;
        if (storage === undefined) { try { storage = root.sessionStorage; } catch (_) { storage = null; } }
        const crypto = options.crypto || root.crypto;
        let active = null, suspended = null;
        function remove() { try { storage?.removeItem(storageKey); } catch (_) {} }
        function clear() { active = suspended = null; remove(); }
        function owned(handle, owner) { return !!active && active.handle === handle && handle.owner === owner; }
        function restore(owner) {
            if (active?.handle.owner === owner) return active.handle;
            if (active && active.handle.owner !== owner || suspended && suspended.handle.owner !== owner) {
                clear(); return null;
            }
            try {
                const raw = storage?.getItem(storageKey);
                if (!raw) {
                    if (!suspended) return null;
                    active = {...suspended, handle: Object.freeze({...suspended.handle})};
                    suspended = null;
                    return active.handle;
                }
                if (raw.length > 1024) { clear(); return null; }
                const value = JSON.parse(raw);
                if (!value || Object.keys(value).sort().join() !== 'command_id,owner_id,schema_version' ||
                    value.schema_version !== 1 || !validId(value.command_id) || value.owner_id !== owner) {
                    clear(); return null;
                }
                const handle = Object.freeze({commandId: value.command_id, owner});
                active = {handle, submitted: true, body: suspended?.handle.commandId === handle.commandId &&
                    suspended.handle.owner === owner ? suspended.body : null};
                suspended = null;
                return handle;
            } catch (_) { clear(); return null; }
        }
        return {
            available: !!crypto?.getRandomValues,
            begin(owner, body) {
                if (!owner || typeof owner !== 'string' || owner.length > 256 || !crypto?.getRandomValues) {
                    throw new Error('无法建立本轮请求，请刷新页面后重试。');
                }
                const bytes = crypto.getRandomValues(new Uint8Array(16));
                const commandId = Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('');
                const handle = Object.freeze({commandId, owner});
                active = {handle, body: JSON.stringify({...body, command_id: commandId}), submitted: false};
                suspended = null;
                return handle;
            },
            body(handle, owner) { return owned(handle, owner) && active.body ? JSON.parse(active.body) : null; },
            submitted(handle, owner) { return owned(handle, owner) && active.submitted; },
            markSubmitted(handle, owner) {
                if (!owned(handle, owner)) return false;
                active.submitted = true;
                try { storage?.setItem(storageKey, JSON.stringify({schema_version: 1,
                    owner_id: owner, command_id: handle.commandId})); } catch (_) {}
                return true;
            },
            isCurrent: owned,
            current: restore,
            settle(handle, owner) { if (owned(handle, owner)) clear(); },
            suspend() { suspended = active || suspended; active = null; },
            clear,
        };
    }
    return {create, storageKey, cancelReference, sameCancelReference, cancellationOutcome,
        admissionCancelReference, sameAdmissionCancelReference, admissionCancellationOutcome};
});
