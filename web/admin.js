// 管理后台逻辑(纯 vanilla JS + fetch)
(function () {
  'use strict';

  var SESSION_KEY = 'green_agent_session_id';
  var sessionId = localStorage.getItem(SESSION_KEY) || null;

  function getAuthHeaders() {
    return sessionId ? { 'Authorization': 'Bearer ' + sessionId } : {};
  }
  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function fmtTime(s) {
    if (!s) return '—';
    return String(s).replace('T', ' ').slice(0, 16);
  }
  function $(id) { return document.getElementById(id); }

  async function api(path, opts) {
    opts = opts || {};
    var headers = Object.assign({ 'Content-Type': 'application/json' }, getAuthHeaders());
    var resp = await fetch(path, { method: opts.method || 'GET', headers: headers, body: opts.body ? JSON.stringify(opts.body) : undefined });
    var data = null;
    try { data = await resp.json(); } catch (e) { data = null; }
    if (!resp.ok) {
      var msg = data && data.error && data.error.message ? data.error.message : ('HTTP ' + resp.status);
      throw new Error(msg);
    }
    return data;
  }

  // ---------- 登录 ----------
  function showLogin() {
    $('login-screen').classList.remove('hidden');
    $('app').classList.add('hidden');
  }
  function showApp(me) {
    $('login-screen').classList.add('hidden');
    $('app').classList.remove('hidden');
    $('who').textContent = (me.admin && me.admin.username) || '';
    loadOverview();
    loadUsers();
    loadConversations();
    loadFeedback();
  }

  async function boot() {
    if (!sessionId) { showLogin(); return; }
    try {
      var me = await api('/api/admin/me');
      if (me && me.admin && me.admin.is_admin) { showApp(me); }
      else { localStorage.removeItem(SESSION_KEY); sessionId = null; showLogin(); }
    } catch (e) {
      localStorage.removeItem(SESSION_KEY); sessionId = null; showLogin();
    }
  }

  $('login-form').addEventListener('submit', async function (ev) {
    ev.preventDefault();
    $('login-error').classList.add('hidden');
    var username = $('login-username').value.trim();
    var password = $('login-password').value;
    try {
      var resp = await fetch('/api/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: username, password: password }),
      });
      var data = await resp.json();
      if (!resp.ok || !data.session_id) {
        throw new Error((data && data.error && data.error.message) || '登录失败');
      }
      sessionId = data.session_id;
      localStorage.setItem(SESSION_KEY, sessionId);
      var me = await api('/api/admin/me');
      if (!me || !me.admin || !me.admin.is_admin) {
        localStorage.removeItem(SESSION_KEY); sessionId = null;
        $('login-error').textContent = '该账号无管理员权限';
        $('login-error').classList.remove('hidden');
        return;
      }
      showApp(me);
    } catch (e) {
      $('login-error').textContent = e.message || '登录失败';
      $('login-error').classList.remove('hidden');
    }
  });

  $('logout').addEventListener('click', function () {
    localStorage.removeItem(SESSION_KEY);
    location.reload();
  });

  // ---------- Tab 切换 ----------
  document.querySelectorAll('.tab').forEach(function (btn) {
    btn.addEventListener('click', function () {
      document.querySelectorAll('.tab').forEach(function (b) { b.classList.remove('active'); });
      btn.classList.add('active');
      document.querySelectorAll('.tab-panel').forEach(function (p) { p.classList.add('hidden'); });
      $('tab-' + btn.dataset.tab).classList.remove('hidden');
    });
  });

  // ---------- 概览 ----------
  async function loadOverview() {
    try {
      var [stats, fb] = await Promise.all([
        api('/api/admin/stats'),
        api('/api/admin/feedback?days=30'),
      ]);
      var cards = [
        ['用户', stats.total_accounts],
        ['对话', stats.total_conversations],
        ['消息', stats.total_messages],
        ['反馈', stats.total_feedback],
        ['满意度', (fb.stats && fb.stats.satisfaction_rate != null ? fb.stats.satisfaction_rate + '%' : '—')],
      ];
      $('overview-cards').innerHTML = cards.map(function (c) {
        return '<div class="card"><div class="num">' + esc(c[1]) + '</div><div class="label">' + esc(c[0]) + '</div></div>';
      }).join('');
      renderReasons($('overview-reasons'), fb.stats && fb.stats.dislike_reasons);
      renderNegative($('overview-negative'), fb.negative);
    } catch (e) {
      $('overview-cards').innerHTML = '<div class="card"><div class="label">加载失败: ' + esc(e.message) + '</div></div>';
    }
  }

  function renderReasons(el, reasons) {
    reasons = reasons || {};
    var keys = Object.keys(reasons);
    if (!keys.length) { el.innerHTML = '<div class="muted">暂无数据</div>'; return; }
    var max = Math.max.apply(null, keys.map(function (k) { return reasons[k]; }));
    el.innerHTML = keys.map(function (k) {
      var w = Math.max(6, Math.round(reasons[k] / max * 100));
      return '<div class="reason-row"><div class="name">' + esc(k) + '</div>'
        + '<div class="bar" style="width:' + w + '%"></div>'
        + '<div class="muted">' + reasons[k] + '</div></div>';
    }).join('');
  }

  function renderNegative(el, list) {
    list = list || [];
    if (!list.length) { el.innerHTML = '<div class="muted">暂无负面反馈</div>'; return; }
    el.innerHTML = list.slice(0, 20).map(function (f) {
      var txt = f.comment || f.reason || '';
      return '<div class="neg-item"><div class="meta">' + esc(f.feedback_type) + ' · ' + esc(fmtTime(f.created_at)) + '</div>'
        + (txt ? '<div>' + esc(txt) + '</div>' : '') + '</div>';
    }).join('');
  }

  // ---------- 用户 ----------
  async function loadUsers() {
    try {
      var data = await api('/api/admin/users');
      var tbody = document.querySelector('#users-table tbody');
      tbody.innerHTML = data.users.map(function (u) {
        var p = u.profile || {};
        var interests = (p.primary_interests || []).slice(0, 3).map(esc).join(', ');
        var onboard = p.onboarding_completed ? '已完成' : ('第' + (p.onboarding_step || 0) + '步');
        var uid = u.user_id || u.account_id;
        var active = u.is_active;
        return '<tr>'
          + '<td><a href="#" class="user-link" data-uid="' + esc(uid) + '">' + esc(u.username) + '</a>'
            + (u.is_admin ? ' <span class="pill green">admin</span>' : '') + '</td>'
          + '<td>' + esc(p.region || '—') + '</td>'
          + '<td>' + esc(p.behavior_stage || '—') + '</td>'
          + '<td class="muted">' + interests + '</td>'
          + '<td>' + esc(onboard) + '</td>'
          + '<td class="muted">' + esc(fmtTime(u.last_login)) + '</td>'
          + '<td>' + (active ? '<span class="pill green">正常</span>' : '<span class="pill red">已停用</span>') + '</td>'
          + '<td><button class="btn" data-act="' + (active ? 'deactivate' : 'activate') + '" data-uid="' + esc(uid) + '" data-name="' + esc(u.username) + '">'
          + (active ? '停用' : '恢复') + '</button></td>'
          + '</tr>';
      }).join('');
    } catch (e) {
      document.querySelector('#users-table tbody').innerHTML = '<tr><td colspan="8" class="muted">加载失败: ' + esc(e.message) + '</td></tr>';
    }
  }

  // 用户列表事件(打开详情 / 停用恢复)
  document.querySelector('#users-table tbody').addEventListener('click', async function (ev) {
    var t = ev.target;
    if (t.classList.contains('user-link')) { ev.preventDefault(); openUserDrawer(t.dataset.uid); return; }
    if (t.classList.contains('btn')) {
      var uid = t.dataset.uid;
      var name = t.dataset.name;
      var activate = t.dataset.act === 'activate';
      var action = activate ? '恢复' : '停用';
      if (!confirm('确定' + action + '账号「' + name + '」吗?')) return;
      try {
        await api('/api/admin/users/' + encodeURIComponent(uid) + '/deactivate', { method: 'POST', body: { active: activate } });
        loadUsers();
      } catch (e) { alert('操作失败: ' + e.message); }
    }
  });

  // ---------- 对话 ----------
  async function loadConversations(q) {
    try {
      var path = '/api/admin/conversations?limit=100' + (q ? ('&q=' + encodeURIComponent(q)) : '');
      var data = await api(path);
      var tbody = document.querySelector('#conversations-table tbody');
      tbody.innerHTML = data.conversations.map(function (c) {
        return '<tr>'
          + '<td>' + esc(c.preview || '(无内容)') + '</td>'
          + '<td>' + esc(c.username || c.user_id || '—') + '</td>'
          + '<td>' + esc(c.message_count || 0) + '</td>'
          + '<td class="muted">' + esc(fmtTime(c.last_activity)) + '</td>'
          + '<td>'
            + '<a href="#" class="conv-link" data-id="' + esc(c.conversation_id) + '">查看</a>'
            + ' <a href="#" class="conv-del" data-id="' + esc(c.conversation_id) + '">删除</a>'
          + '</td></tr>';
      }).join('');
    } catch (e) {
      document.querySelector('#conversations-table tbody').innerHTML = '<tr><td colspan="5" class="muted">加载失败: ' + esc(e.message) + '</td></tr>';
    }
  }
  $('conv-search-btn').addEventListener('click', function () { loadConversations($('conv-search').value.trim()); });
  $('conv-search').addEventListener('keydown', function (ev) { if (ev.key === 'Enter') loadConversations($('conv-search').value.trim()); });

  document.querySelector('#conversations-table tbody').addEventListener('click', function (ev) {
    var t = ev.target;
    if (t.classList.contains('conv-link')) { ev.preventDefault(); openConvDrawer(t.dataset.id); }
    if (t.classList.contains('conv-del')) {
      ev.preventDefault();
      if (!confirm('确定删除这条对话吗?不可恢复。')) return;
      api('/api/admin/conversations/' + encodeURIComponent(t.dataset.id) + '/delete', { method: 'POST' })
        .then(function () { loadConversations(); })
        .catch(function (e) { alert('删除失败: ' + e.message); });
    }
  });

  // ---------- 反馈 ----------
  async function loadFeedback() {
    try {
      var type = $('fb-type').value;
      var days = $('fb-days').value;
      var q = '?days=' + days + (type ? ('&type=' + type) : '');
      var data = await api('/api/admin/feedback' + q);
      var s = data.stats || {};
      var cards = [
        ['总反馈', s.total_feedback != null ? s.total_feedback : '—'],
        ['点赞', s.likes != null ? s.likes : '—'],
        ['点踩', s.dislikes != null ? s.dislikes : '—'],
        ['评论', s.comments != null ? s.comments : '—'],
        ['满意度', s.satisfaction_rate != null ? s.satisfaction_rate + '%' : '—'],
      ];
      $('feedback-cards').innerHTML = cards.map(function (c) {
        return '<div class="card"><div class="num">' + esc(c[1]) + '</div><div class="label">' + esc(c[0]) + '</div></div>';
      }).join('');
      renderReasons($('feedback-reasons'), s.dislike_reasons);
      var tbody = document.querySelector('#feedback-table tbody');
      tbody.innerHTML = data.items.map(function (f) {
        var typePill = { like: 'green', dislike: 'red', comment: 'amber' }[f.feedback_type] || 'gray';
        var typeLabel = { like: '点赞', dislike: '点踩', comment: '评论' }[f.feedback_type] || f.feedback_type;
        return '<tr>'
          + '<td class="muted">' + esc(fmtTime(f.created_at)) + '</td>'
          + '<td>' + esc(f.username || f.user_id || '—') + '</td>'
          + '<td><span class="pill ' + typePill + '">' + esc(typeLabel) + '</span></td>'
          + '<td>' + esc(f.reason || '') + '</td>'
          + '<td>' + esc(f.comment || '') + '</td>'
          + '</tr>';
      }).join('');
    } catch (e) {
      document.querySelector('#feedback-table tbody').innerHTML = '<tr><td colspan="5" class="muted">加载失败: ' + esc(e.message) + '</td></tr>';
    }
  }
  $('fb-refresh').addEventListener('click', loadFeedback);
  $('fb-type').addEventListener('change', loadFeedback);
  $('fb-days').addEventListener('change', loadFeedback);

  // ---------- 对话抽屉 ----------
  async function openConvDrawer(convId) {
    try {
      var data = await api('/api/admin/conversations/' + encodeURIComponent(convId));
      $('conv-drawer-title').textContent = '对话 ' + convId;
      var html = '';
      (data.messages || []).forEach(function (m) {
        var role = m.role === 'user' ? 'user' : 'assistant';
        var content = m.content || '';
        html += '<div class="bubble ' + role + '"><div class="msg">' + esc(content) + '</div></div>';
      });
      if (!html) html = '<div class="muted">无消息</div>';
      $('conv-drawer-body').innerHTML = html;
      $('conv-drawer').classList.remove('hidden');
    } catch (e) { alert('加载失败: ' + e.message); }
  }
  $('conv-drawer-close').addEventListener('click', function () { $('conv-drawer').classList.add('hidden'); });

  // ---------- 用户抽屉 ----------
  async function openUserDrawer(uid) {
    try {
      var data = await api('/api/admin/users/' + encodeURIComponent(uid));
      var acct = data.account || {};
      var p = data.profile || {};
      var basic = p.basic_info || {};
      var eco = p.eco_profile || {};
      var stats = p.statistics || {};
      $('user-drawer-title').textContent = '用户 ' + (acct.username || uid);

      var html = '<div class="kv">'
        + '<div class="k">用户名</div><div>' + esc(acct.username || '—') + (acct.is_admin ? ' <span class="pill green">admin</span>' : '') + '</div>'
        + '<div class="k">注册</div><div>' + esc(fmtTime(acct.created_at)) + '</div>'
        + '<div class="k">最近登录</div><div>' + esc(fmtTime(acct.last_login)) + '</div>'
        + '<div class="k">状态</div><div>' + (acct.is_active === false ? '<span class="pill red">已停用</span>' : '<span class="pill green">正常</span>') + '</div>'
        + '<div class="k">城市</div><div>' + esc(basic.region || '—') + '</div>'
        + '<div class="k">家庭</div><div>' + esc(basic.family_type || '—') + '</div>'
        + '<div class="k">阶段</div><div>' + esc(eco.behavior_stage || '—') + '</div>'
        + '<div class="k">知识水平</div><div>' + esc(eco.knowledge_level || '—') + '</div>'
        + '<div class="k">引导</div><div>' + (p.onboarding_completed ? '已完成' : ('第' + (p.onboarding_step || 0) + '步')) + '</div>'
        + '<div class="k">对话数</div><div>' + esc(stats.total_conversations || 0) + '</div>'
        + '<div class="k">消息数</div><div>' + esc(stats.total_messages || 0) + '</div>'
        + '</div>';

      var interests = eco.primary_interests || [];
      if (interests.length) {
        html += '<div class="section-title">兴趣</div><div>' + interests.map(function (i) { return '<span class="chip">' + esc(i) + '</span>'; }).join('') + '</div>';
      }

      html += '<div class="section-title">对话(' + data.conversations.length + ')</div>';
      if (data.conversations.length) {
        html += data.conversations.map(function (c) {
          return '<div style="margin-bottom:6px"><a href="#" class="conv-link" data-id="' + esc(c.conversation_id) + '">'
            + esc(fmtTime(c.last_activity)) + ' · ' + esc(c.message_count) + ' 条</a></div>';
        }).join('');
      } else { html += '<div class="muted">无对话</div>'; }

      html += '<div class="section-title">反馈(' + data.feedback.length + ')</div>';
      if (data.feedback.length) {
        html += data.feedback.map(function (f) {
          return '<div class="neg-item"><div class="meta">' + esc(f.feedback_type) + ' · ' + esc(fmtTime(f.created_at)) + '</div>'
            + esc(f.reason || '') + (f.comment ? ' — ' + esc(f.comment) : '') + '</div>';
        }).join('');
      } else { html += '<div class="muted">无反馈</div>'; }

      html += '<div class="section-title">长期记忆(' + data.memories.length + ')</div>';
      if (data.memories.length) {
        html += data.memories.map(function (m) {
          return '<div class="neg-item"><div class="meta">' + esc(m.memory_type) + ' · ' + esc(fmtTime(m.created_at)) + '</div>'
            + esc(m.content) + '</div>';
        }).join('');
      } else { html += '<div class="muted">无记忆</div>'; }

      $('user-drawer-body').innerHTML = html;
      $('user-drawer').classList.remove('hidden');
    } catch (e) { alert('加载失败: ' + e.message); }
  }
  $('user-drawer-close').addEventListener('click', function () { $('user-drawer').classList.add('hidden'); });

  // 用户抽屉里的对话链接也能打开对话抽屉(事件委托)
  $('user-drawer-body').addEventListener('click', function (ev) {
    if (ev.target.classList.contains('conv-link')) {
      ev.preventDefault();
      openConvDrawer(ev.target.dataset.id);
    }
  });

  boot();
})();
