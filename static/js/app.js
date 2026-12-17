/* ============================================================
   校园墙 —— 前端逻辑
   无框架、无构建依赖。哈希路由 + fetch + 手写渲染。

   板块差异全部由后端 /api/boards 返回的定义驱动，
   前端不写死板块列表 —— 后端加板块，前端自动适配。
   ============================================================ */

(function () {
  'use strict';

  // ------------------------------------------------------------ 工具

  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

  function esc(str) {
    if (str === null || str === undefined) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function icon(name, cls) {
    return '<svg class="icon' + (cls ? ' ' + cls : '') + '" aria-hidden="true"><use href="#i-' + name + '"/></svg>';
  }

  function toLines(text) {
    if (!text) return [];
    return String(text)
      .split('\n')
      .map((l) => l.replace(/^[·•\-*\s]+/, '').trim())
      .filter(Boolean);
  }

  function fmtTime(iso) {
    if (!iso) return '';
    const d = new Date(iso);
    if (isNaN(d.getTime())) return iso.slice(0, 16);
    const pad = (n) => String(n).padStart(2, '0');
    return (
      d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()) +
      ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes())
    );
  }

  function getKey(name) {
    let k = localStorage.getItem('cw_' + name);
    if (!k) {
      k = name[0] + Math.random().toString(36).slice(2) + Date.now().toString(36);
      localStorage.setItem('cw_' + name, k);
    }
    return k;
  }

  let toastTimer = null;
  function toast(msg) {
    const el = $('#toast');
    if (!el) return;
    el.textContent = msg;
    el.classList.add('is-on');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove('is-on'), 2800);
  }

  // ------------------------------------------------------------ API

  function sessionToken() {
    return localStorage.getItem('cw_token') || '';
  }

  async function api(path, options) {
    const opts = Object.assign({ headers: {} }, options || {});
    // 匿名身份随每个请求走：发布人判定、联系方式申请都靠它
    opts.headers['X-Author-Key'] = getKey('author_key');
    const token = sessionToken();
    if (token) opts.headers['Authorization'] = 'Bearer ' + token;
    if (opts.body && typeof opts.body !== 'string') {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(opts.body);
    }
    const resp = await fetch(path, opts);
    let data = null;
    try {
      data = await resp.json();
    } catch (e) {
      data = null;
    }
    if (!resp.ok) {
      if (resp.status === 401 && path.indexOf('/api/auth/') !== 0) {
        localStorage.removeItem('cw_token');
        state.user = null;
        if (typeof renderAccount === 'function') renderAccount();
      }
      const msg = (data && data.detail) || ('请求失败（' + resp.status + '）');
      throw new Error(typeof msg === 'string' ? msg : JSON.stringify(msg));
    }
    return data;
  }

  // ------------------------------------------------------------ 状态

  const state = {
    health: null,
    boards: [],          // 后端返回的板块定义
    boardMap: {},
    kindMap: {},         // 帖子类型定义（key → {label,color,fields,match,...}）
    counts: {},
    board: 'all',        // 当前板块；all 表示全部
    kind: 'all',         // 当前板块内的类型筛选；all 表示不限
    keyword: '',
    posts: [],
    current: null,
    selectedVersion: null,
    openSections: { facts: true }, // 纠纷庭分析卡折叠状态
    stance: 'support',
    composerKind: '',    // 投稿器里选中的类型
    postAttachments: [],   // 投稿器里已上传、待发布的附件
    commentAttachments: [], // 评论框里已上传、待发布的附件
    admin: null,          // 后台举报数据
    adminHidden: [],      // 后台已隐藏投稿
    authConfig: null,     // 登录方式配置
    user: null,           // 当前登录用户
    authTab: 'login',     // login / register / admin
    adminTab: 'overview', // overview / reports / users / posts / audit
    adminData: {},        // 后台各页数据
  };

  function boardDef(key) {
    return state.boardMap[key] || null;
  }

  function boardName(key) {
    const b = boardDef(key);
    return b ? b.name : key;
  }

  function boardIcon(key) {
    const b = boardDef(key);
    return b ? b.icon : 'grid';
  }

  function kindDef(key) {
    return state.kindMap[key] || null;
  }

  function kindLabel(key) {
    const k = kindDef(key);
    return k ? k.label : key;
  }

  function kindColor(key) {
    const k = kindDef(key);
    return k ? k.color : 'ink';
  }

  function tagHtml(key, label) {
    const color = key ? kindColor(key) : 'ink';
    return '<span class="tag tag--' + esc(color) + '">' +
           esc(label || (key ? kindLabel(key) : '')) + '</span>';
  }

  function isDispute(key) {
    return key === 'dispute';
  }

  // ------------------------------------------------------------ 用户认证

  function applyAuth(user, token) {
    state.user = user || null;
    if (token) localStorage.setItem('cw_token', token);
    renderAccount();
  }

  function clearAuth() {
    localStorage.removeItem('cw_token');
    state.user = null;
    renderAccount();
  }

  function renderAccount() {
    const btn = $('#accountBtn');
    const avatar = $('#accountAvatar');
    const label = $('#accountLabel');
    if (!btn || !avatar || !label) return;
    if (state.user) {
      const name = state.user.nickname || state.user.username || '用户';
      avatar.innerHTML = esc(name.slice(0, 1).toUpperCase());
      label.textContent = state.user.role === 'admin' ? name + ' · 管理' : name;
      btn.classList.add('account-btn--in');
      btn.setAttribute('aria-label', '打开用户中心：' + name);
    } else {
      avatar.innerHTML = icon('user');
      label.textContent = '登录 / 注册';
      btn.classList.remove('account-btn--in');
      btn.setAttribute('aria-label', '登录或注册');
    }
  }

  async function loadAuth() {
    try {
      state.authConfig = await api('/api/auth/config');
    } catch (e) {
      state.authConfig = { local_enabled: true, wechat_enabled: false };
    }
    // 本地 token 或微信回调（URL 带 login=wechat）才探测登录态，
    // 避免匿名访问时 /api/me 401 在控制台留下噪音。
    const wechatReturn = (location.hash || '').indexOf('login=wechat') !== -1;
    if (sessionToken() || wechatReturn) {
      try {
        const data = await api('/api/me');
        applyAuth(data.user, null);
        if (wechatReturn) history.replaceState(null, '', location.pathname + '#/me');
      } catch (e) {
        if (sessionToken()) localStorage.removeItem('cw_token');
        state.user = null;
      }
    } else {
      state.user = null;
    }
    renderAccount();
    renderAuthTab();
  }

  function openAuth(tab) {
    state.authTab = tab || 'login';
    const overlay = $('#authOverlay');
    if (!overlay) return;
    overlay.hidden = false;
    renderAuthTab();
    const first = $('#authUsername');
    if (first) setTimeout(function () { first.focus(); }, 40);
  }

  function closeAuth() {
    const overlay = $('#authOverlay');
    if (overlay) overlay.hidden = true;
    const notice = $('#authNotice');
    if (notice) notice.hidden = true;
  }

  function renderAuthTab() {
    const tabs = $$('#authTabs [data-auth-tab]');
    if (!tabs.length) return;
    tabs.forEach(function (btn) {
      btn.classList.toggle('is-active', btn.dataset.authTab === state.authTab);
      btn.setAttribute('aria-selected', btn.dataset.authTab === state.authTab ? 'true' : 'false');
    });
    const tab = state.authTab;
    const isRegister = tab === 'register';
    const isAdmin = tab === 'admin';
    const nickWrap = $('#authNickWrap');
    const passWrap = $('#authPassWrap');
    const tokenWrap = $('#authAdminTokenWrap');
    const userLabel = $('#authUserLabel');
    const username = $('#authUsername');
    if (nickWrap) nickWrap.hidden = !isRegister;
    if (passWrap) passWrap.hidden = isRegister;
    if (tokenWrap) tokenWrap.hidden = true;
    if (userLabel) userLabel.textContent = isAdmin ? '管理员账号' : '用户名';
    if (username) {
      username.placeholder = isAdmin ? '固定管理员账号' : '3~24 位字母、数字或下划线';
      username.disabled = false;
      if (isAdmin) username.value = 'admin';
    }
    const title = $('#authTitle');
    const submitLabel = $('#authSubmitLabel');
    if (title) title.textContent = isRegister ? '注册校园墙账号' : (isAdmin ? '管理员登录' : '登录校园墙');
    if (submitLabel) submitLabel.textContent = isRegister ? '注册并登录' : (isAdmin ? '进入后台' : '登录');
    const wechatBtn = $('#wechatLoginBtn');
    const wechatHint = $('#wechatHint');
    const enabled = !!(state.authConfig && state.authConfig.wechat_enabled);
    if (wechatBtn) wechatBtn.disabled = !enabled || isAdmin;
    if (wechatHint) {
      wechatHint.textContent = enabled
        ? (isAdmin ? '管理员请使用固定账号和密码登录。' : '微信登录会跳转到微信授权页面。')
        : '微信登录未配置，可先使用本地账号。';
    }
    const notice = $('#authNotice');
    if (notice) notice.hidden = true;
  }

  async function submitAuth(ev) {
    if (ev) ev.preventDefault();
    const notice = $('#authNotice');
    const submit = $('#authSubmit');
    const tab = state.authTab;
    let body = { author_key: getKey('author_key') };
    let path = '/api/auth/login';
    if (tab === 'register') {
      path = '/api/auth/register';
      body.username = $('#authUsername').value.trim().toLowerCase();
      body.nickname = $('#authNickname').value.trim();
      body.password = $('#authPassword').value;
    } else if (tab === 'admin') {
      path = '/api/auth/admin-login';
      body.username = ($('#authUsername').value || 'admin').trim().toLowerCase();
      body.password = $('#authPassword').value;
      localStorage.removeItem('cw_admin_token');
    } else {
      body.username = $('#authUsername').value.trim().toLowerCase();
      body.password = $('#authPassword').value;
    }
    if (notice) notice.hidden = true;
    if (submit) submit.disabled = true;
    try {
      const data = await api(path, { method: 'POST', body: body });
      applyAuth(data.user, data.token);
      closeAuth();
      if (data.claimed_posts) toast('已认领 ' + data.claimed_posts + ' 条旧投稿');
      else toast(tab === 'register' ? '注册成功' : '登录成功');
      if (tab === 'admin') {
        state.adminTab = 'overview';
        location.hash = '#/admin';
      } else if (location.hash === '#/me') {
        loadMe();
      }
    } catch (e) {
      if (notice) {
        notice.textContent = e.message;
        notice.hidden = false;
      }
    } finally {
      if (submit) submit.disabled = false;
    }
  }

  async function bindAuthUI() {
    const btn = $('#accountBtn');
    const overlay = $('#authOverlay');
    if (btn) {
      btn.addEventListener('click', function () {
        if (state.user) location.hash = '#/me';
        else openAuth('login');
      });
    }
    if ($('#authClose')) $('#authClose').addEventListener('click', closeAuth);
    if (overlay) {
      overlay.addEventListener('click', function (ev) {
        if (ev.target === overlay) closeAuth();
      });
    }
    $$('#authTabs [data-auth-tab]').forEach(function (tab) {
      tab.addEventListener('click', function () {
        state.authTab = tab.dataset.authTab;
        renderAuthTab();
      });
    });
    const form = $('#authForm');
    if (form) form.addEventListener('submit', submitAuth);
    if ($('#wechatLoginBtn')) {
      $('#wechatLoginBtn').addEventListener('click', async function () {
        if (!state.authConfig || !state.authConfig.wechat_enabled) {
          toast('微信登录未配置，请先用本地账号登录');
          return;
        }
        try {
          const redirect = location.hash && location.hash !== '#/' ? location.hash.slice(1) : '/';
          const res = await api('/api/auth/wechat/url?redirect=' + encodeURIComponent(redirect));
          location.href = res.url;
        } catch (e) {
          toast(e.message);
        }
      });
    }
    document.addEventListener('keydown', function (ev) {
      if (ev.key === 'Escape' && overlay && !overlay.hidden) closeAuth();
    });
  }

  async function logoutUser() {
    try {
      await api('/api/auth/logout', { method: 'POST' });
    } catch (e) { /* 退出以本地清理为准 */ }
    localStorage.removeItem('cw_token');
    localStorage.removeItem('cw_admin_token');
    state.user = null;
    state.admin = null;
    state.adminData = {};
    renderAccount();
    toast('已退出登录');
    location.hash = '#/';
  }

  // ------------------------------------------------------------ 附件

  const UPLOAD_MAX_MB = 5;
  const MAX_ATTACH = 4;

  function fmtSize(n) {
    if (!n && n !== 0) return '';
    if (n < 1024) return n + ' B';
    if (n < 1024 * 1024) return (n / 1024).toFixed(0) + ' KB';
    return (n / 1024 / 1024).toFixed(1) + ' MB';
  }

  // 单文件上传：走 multipart，不能用 api() 的 JSON 分支
  async function uploadFile(file) {
    if (file.size > UPLOAD_MAX_MB * 1024 * 1024) {
      throw new Error(file.name + ' 超过 ' + UPLOAD_MAX_MB + ' MB');
    }
    const fd = new FormData();
    fd.append('file', file);
    const uploadHeaders = { 'X-Author-Key': getKey('author_key') };
    if (sessionToken()) uploadHeaders['Authorization'] = 'Bearer ' + sessionToken();
    const res = await fetch('/api/upload', {
      method: 'POST',
      headers: uploadHeaders,
      body: fd,
    });
    const data = await res.json().catch(function () { return {}; });
    if (!res.ok) throw new Error(data.detail || '上传失败');
    return data;
  }

  // 附件展示：图片出缩略图，其它出文件条
  function renderAttachments(list, compact) {
    if (!list || !list.length) return '';
    const imgs = list.filter(function (a) { return a.is_image; });
    const files = list.filter(function (a) { return !a.is_image; });
    let html = '<div class="attach-view' + (compact ? ' attach-view--compact' : '') + '">';
    if (imgs.length) {
      html += '<div class="attach-view__imgs">' +
        imgs.map(function (a) {
          return '<a class="attach-thumb" href="' + esc(a.url) + '" target="_blank" rel="noopener" ' +
                 'title="' + esc(a.name) + '">' +
                 '<img src="' + esc(a.url) + '" alt="' + esc(a.name) + '" loading="lazy"></a>';
        }).join('') + '</div>';
    }
    if (files.length) {
      html += '<div class="attach-view__files">' +
        files.map(function (a) {
          return '<a class="attach-file" href="' + esc(a.url) + '" target="_blank" rel="noopener">' +
                 icon('file') + '<span class="attach-file__name">' + esc(a.name) + '</span>' +
                 '<span class="attach-file__size">' + esc(fmtSize(a.size)) + '</span></a>';
        }).join('') + '</div>';
    }
    return html + '</div>';
  }

  // 待发布列表里的可删除条目（缩略图或文件条 + 移除按钮）
  function renderPendingFiles(list, target) {
    if (!list.length) return '';
    return list.map(function (a, i) {
      return '<div class="attach-item">' +
        (a.is_image
          ? '<img class="attach-item__thumb" src="' + esc(a.url) + '" alt="">'
          : '<span class="attach-item__ico">' + icon('file') + '</span>') +
        '<div class="attach-item__meta">' +
        '<span class="attach-item__name">' + esc(a.name) + '</span>' +
        '<span class="attach-item__size">' + esc(fmtSize(a.size)) + '</span>' +
        '</div>' +
        '<button type="button" class="attach-item__x" data-remove="' + i +
        '" data-target="' + target + '" aria-label="移除">' + icon('x') + '</button>' +
        '</div>';
    }).join('');
  }

  // 把一组文件输入框 + 待发布列表接起来（投稿器与评论框共用）
  function wireAttachmentPicker(opts) {
    const store = opts.store;
    const listEl = $(opts.listSel);
    const imgInput = $(opts.imageSel);
    const fileInput = $(opts.fileSel);

    function repaint() {
      listEl.innerHTML = renderPendingFiles(store, opts.target);
      listEl.hidden = store.length === 0;
      if (opts.hintSel) {
        const hint = $(opts.hintSel);
        if (hint) hint.textContent = store.length + ' / ' + MAX_ATTACH + ' 个 · 单个不超过 ' + UPLOAD_MAX_MB + ' MB';
      }
    }

    async function handle(files) {
      const picked = Array.from(files || []);
      if (!picked.length) return;
      for (const f of picked) {
        if (store.length >= MAX_ATTACH) {
          toast('最多只能添加 ' + MAX_ATTACH + ' 个附件');
          break;
        }
        try {
          const res = await uploadFile(f);
          store.push(res);
          repaint();
        } catch (e) {
          toast(e.message);
        }
      }
    }

    if (opts.pickImageSel) {
      $(opts.pickImageSel).addEventListener('click', function () { imgInput.click(); });
    }
    if (opts.pickFileSel) {
      $(opts.pickFileSel).addEventListener('click', function () { fileInput.click(); });
    }
    imgInput.addEventListener('change', function () { handle(imgInput.files); imgInput.value = ''; });
    fileInput.addEventListener('change', function () { handle(fileInput.files); fileInput.value = ''; });

    listEl.addEventListener('click', function (ev) {
      const btn = ev.target.closest('[data-remove]');
      if (!btn) return;
      store.splice(Number(btn.dataset.remove), 1);
      repaint();
    });

    repaint();
    return { repaint: repaint };
  }

  // ------------------------------------------------------------ 板块导航

  function renderBoards() {
    const nav = $('#boards');
    if (!nav) return;
    const total = Object.values(state.counts).reduce((a, b) => a + b, 0);
    let html =
      '<button type="button" class="board-tab' + (state.board === 'all' ? ' board-tab--on' : '') +
      '" data-board="all">' + icon('grid') + '<span>全部</span>' +
      '<span class="board-tab__count">' + total + '</span></button>';

    state.boards.forEach(function (b) {
      const n = state.counts[b.key] || 0;
      html +=
        '<button type="button" class="board-tab' + (state.board === b.key ? ' board-tab--on' : '') +
        '" data-board="' + esc(b.key) + '">' + icon(b.icon) + '<span>' + esc(b.name) + '</span>' +
        '<span class="board-tab__count">' + n + '</span></button>';
    });
    nav.innerHTML = html;

    $$('.board-tab', nav).forEach(function (btn) {
      btn.addEventListener('click', function () {
        state.board = btn.dataset.board;
        state.kind = 'all';
        state.keyword = '';
        $('#searchInput').value = '';
        $('#searchClear').hidden = true;
        syncBoardUI();
        loadFeed();
        renderBoards();
        renderKinds();
      });
    });
  }

  // 板块里有两种类型时（失物招领 / 兼职），显示类型筛选条
  function renderKinds() {
    const bar = $('#kinds');
    if (!bar) return;
    const def = boardDef(state.board);
    const kinds = (def && def.kinds) || [];
    if (!def || kinds.length < 2) {
      bar.hidden = true;
      bar.innerHTML = '';
      return;
    }
    let html =
      '<span class="kinds__label">只看</span>' +
      '<button type="button" class="kind-chip' + (state.kind === 'all' ? ' is-on' : '') +
      '" data-kind="all"><span class="kind-chip__dot kind-chip__dot--ink"></span>全部</button>';
    kinds.forEach(function (k) {
      html +=
        '<button type="button" class="kind-chip kind-chip--' + esc(k.color) +
        (state.kind === k.key ? ' is-on' : '') + '" data-kind="' + esc(k.key) + '">' +
        '<span class="kind-chip__dot kind-chip__dot--' + esc(k.color) + '"></span>' +
        esc(k.label) + '</button>';
    });
    bar.innerHTML = html;
    bar.hidden = false;

    $$('.kind-chip', bar).forEach(function (btn) {
      btn.addEventListener('click', function () {
        state.kind = btn.dataset.kind;
        renderKinds();
        loadFeed();
      });
    });
  }

  function syncBoardUI() {
    // 投稿器随板块变化：提示语、占位符、联系方式栏
    const hint = $('#composerHint');
    const input = $('#postInput');
    const contactBox = $('#contactBox');
    const sel = $('#boardSelect');

    const targetBoard = state.board === 'all' ? 'dispute' : state.board;
    if (sel && sel.value !== targetBoard) sel.value = targetBoard;
    renderComposerKinds(targetBoard);
    syncBoardPickerTrigger(targetBoard);
    renderBoardPicker();

    const def = boardDef(targetBoard);
    if (def) {
      contactBox.hidden = isDispute(def.key);
    }

    // 板块说明条
    const intro = $('#boardIntro');
    const introText = $('#boardIntroText');
    if (state.board === 'all') {
      intro.hidden = true;
    } else if (def) {
      intro.hidden = false;
      introText.textContent = def.desc;
    }

    let title = state.board === 'all' ? '全部投稿' : boardName(state.board) + ' · 投稿';
    if (state.kind !== 'all') title = kindLabel(state.kind) + ' · 投稿';
    if (state.keyword) title += '（搜索：' + state.keyword + '）';
    $('#feedTitle').textContent = title;
  }

  // 投稿器里的类型选择器：一个板块有多种类型时必须先选类型
  function renderComposerKinds(boardKey) {
    const box = $('#composerKinds');
    if (!box) return;
    const def = boardDef(boardKey);
    const kinds = (def && def.kinds) || [];
    if (!def || kinds.length < 2) {
      box.hidden = true;
      box.innerHTML = '';
      state.composerKind = '';
      applyComposerKind(boardKey, null);
      return;
    }
    if (!kinds.some((k) => k.key === state.composerKind)) {
      state.composerKind = kinds[0].key;
    }
    box.hidden = false;
    box.innerHTML =
      '<span class="composer__kinds-label">类型</span>' +
      kinds
        .map(function (k) {
          return (
            '<button type="button" class="kind-chip kind-chip--' + esc(k.color) +
            (k.key === state.composerKind ? ' is-on' : '') + '" data-ckind="' + esc(k.key) + '">' +
            '<span class="kind-chip__dot kind-chip__dot--' + esc(k.color) + '"></span>' +
            esc(k.label) + '</button>'
          );
        })
        .join('');

    $$('[data-ckind]', box).forEach(function (btn) {
      btn.addEventListener('click', function () {
        state.composerKind = btn.dataset.ckind;
        renderComposerKinds(boardKey);
        syncBoardPickerTrigger(boardKey);
        renderBoardPicker();
      });
    });
    applyComposerKind(boardKey, state.composerKind);
    syncBoardPickerTrigger(boardKey);
  }

  function applyComposerKind(boardKey, kindKey) {
    const hint = $('#composerHint');
    const input = $('#postInput');
    const def = boardDef(boardKey);
    const k = kindKey ? kindDef(kindKey) : null;
    hint.textContent = (k && k.hint) || (def && def.hint) || '';
    input.placeholder = (k && k.placeholder) || (def && def.placeholder) || '';
  }

  function fillBoardSelect() {
    const sel = $('#boardSelect');
    sel.innerHTML = state.boards
      .map(function (b) {
        return '<option value="' + esc(b.key) + '">' + esc(b.name) + '</option>';
      })
      .join('');
    sel.value = 'dispute';
    syncBoardPickerTrigger('dispute');
    renderBoardPicker();
    sel.addEventListener('change', function () {
      renderComposerKinds(sel.value);
      $('#contactBox').hidden = isDispute(sel.value);
      syncBoardPickerTrigger(sel.value);
    });
  }

  // 自定义板块选择器：桌面是弹层，手机是底部抽屉
  function renderBoardPicker() {
    const grid = $('#boardPickerGrid');
    if (!grid || !state.boards.length) return;
    const current = $('#boardSelect').value || 'dispute';

    grid.innerHTML = state.boards.map(function (b) {
      const on = b.key === current;
      const kindsHtml = (b.kinds || []).map(function (k) {
        const kindOn = on && state.composerKind === k.key;
        return '<button type="button" class="board-picker__kind board-picker__kind--' + esc(k.color) +
          (kindOn ? ' is-on' : '') + '" data-pk-board="' + esc(b.key) +
          '" data-pk-kind="' + esc(k.key) + '">' +
          '<span class="kind-chip__dot kind-chip__dot--' + esc(k.color) + '"></span>' +
          esc(k.label) + '</button>';
      }).join('');

      return '<div class="board-picker__item' + (on ? ' is-on' : '') + '">' +
        '<button type="button" class="board-picker__board" data-pk-board="' + esc(b.key) + '">' +
        '<span class="board-picker__board-icon board-picker__board-icon--' + esc(b.color || 'ink') + '">' +
        icon(b.icon) + '</span>' +
        '<span class="board-picker__board-text">' +
        '<strong>' + esc(b.name) + '</strong>' +
        '<small>' + esc(b.desc || '') + '</small>' +
        '</span>' +
        (on ? '<span class="board-picker__check">' + icon('check') + '</span>' : '') +
        '</button>' +
        (kindsHtml ? '<div class="board-picker__kinds">' + kindsHtml + '</div>' : '') +
        '</div>';
    }).join('');

    $$('[data-pk-board]', grid).forEach(function (btn) {
      btn.addEventListener('click', function () {
        choosePickerBoard(btn.dataset.pkBoard, btn.dataset.pkKind || '');
      });
    });
  }

  function choosePickerBoard(boardKey, kindKey) {
    const sel = $('#boardSelect');
    if (!sel || !boardDef(boardKey)) return;
    sel.value = boardKey;
    state.composerKind = kindKey || '';
    renderComposerKinds(boardKey);
    $('#contactBox').hidden = isDispute(boardKey);
    syncBoardPickerTrigger(boardKey);
    renderBoardPicker();
    closeBoardPicker();
  }

  function syncBoardPickerTrigger(boardKey) {
    const def = boardDef(boardKey);
    if (!def) return;
    const trigger = $('#boardPickerTrigger');
    const iconEl = trigger && trigger.querySelector('.board-picker__icon use');
    const nameEl = $('#boardPickerName');
    const descEl = $('#boardPickerDesc');
    if (iconEl) iconEl.setAttribute('href', '#i-' + boardIcon(boardKey));
    if (nameEl) nameEl.textContent = def.name;
    if (descEl) {
      descEl.textContent = state.composerKind
        ? boardName(boardKey) + ' · ' + kindLabel(state.composerKind)
        : '选板块与类型';
    }
  }

  function openBoardPicker() {
    const picker = $('#boardPicker');
    const backdrop = $('#boardPickerBackdrop');
    const trigger = $('#boardPickerTrigger');
    if (!picker || !trigger) return;
    renderBoardPicker();
    picker.hidden = false;
    if (backdrop) backdrop.hidden = false;
    trigger.setAttribute('aria-expanded', 'true');
    const first = $('#boardPickerGrid .is-on .board-picker__board');
    if (first) first.focus();
  }

  function closeBoardPicker() {
    const picker = $('#boardPicker');
    const backdrop = $('#boardPickerBackdrop');
    const trigger = $('#boardPickerTrigger');
    if (picker) picker.hidden = true;
    if (backdrop) backdrop.hidden = true;
    if (trigger) trigger.setAttribute('aria-expanded', 'false');
  }

  function bindBoardPicker() {
    const trigger = $('#boardPickerTrigger');
    const close = $('#boardPickerClose');
    const backdrop = $('#boardPickerBackdrop');
    const picker = $('#boardPicker');
    if (trigger) {
      trigger.addEventListener('click', function () {
        if (picker && picker.hidden) openBoardPicker(); else closeBoardPicker();
      });
    }
    if (close) close.addEventListener('click', closeBoardPicker);
    if (backdrop) backdrop.addEventListener('click', closeBoardPicker);
    document.addEventListener('keydown', function (ev) {
      if (ev.key === 'Escape' && picker && !picker.hidden) closeBoardPicker();
    });
  }

  // ------------------------------------------------------------ 渲染：纠纷分析卡

  const LEVEL_LABEL = {
    verified: '有佐证',
    unilateral: '单方陈述',
    emotional: '情绪化',
  };

  const SCORE_LABEL = {
    clarity: '叙述清晰度',
    evidence: '佐证强度',
    impact: '影响程度',
    malice: '主观恶意',
  };

  const TRIGGER_LABEL = {
    initial: '首次分析',
    auto_fact: '评论区出现补充事实，自动重分析',
    manual: '手动触发重分析',
  };

  function renderFacts(a) {
    const f = a.facts || {};
    const rows = [
      ['时间', f.time],
      ['地点', f.place],
      ['行为', f.action],
      ['后果', f.result],
    ];
    const summary = f.summary
      ? '<p class="summary-line">' + esc(f.summary) + '</p>'
      : '';
    return (
      summary +
      '<dl class="facts">' +
      rows.map((r) => '<dt>' + r[0] + '</dt><dd>' + esc(r[1] || '') + '</dd>').join('') +
      '</dl>'
    );
  }

  function renderCredibility(a) {
    const items = a.credibility || [];
    if (!items.length) {
      return '<p class="empty-note">未能从投稿中提取出可核查的主张。</p>';
    }
    const body = items
      .map(function (c) {
        const lv = c.level in LEVEL_LABEL ? c.level : 'unilateral';
        return (
          '<div class="cred__item">' +
          '<span class="level level--' + lv + '"><span class="level__dot"></span>' + LEVEL_LABEL[lv] + '</span>' +
          '<div><p class="cred__claim">' + esc(c.claim) + '</p>' +
          (c.note ? '<p class="cred__note">' + esc(c.note) + '</p>' : '') +
          '</div></div>'
        );
      })
      .join('');

    const legend =
      '<div class="legend">' +
      '<span class="level level--verified"><span class="level__dot"></span>有佐证</span>' +
      '<span class="level level--unilateral"><span class="level__dot"></span>仅单方陈述</span>' +
      '<span class="level level--emotional"><span class="level__dot"></span>情绪化表述</span>' +
      '</div>';

    return '<div class="cred">' + body + '</div>' + legend;
  }

  function renderRules(a) {
    const rules = a.rules || [];
    if (!rules.length) {
      return '<p class="empty-note">规则库中无明确可对照的条款，该情形属同学间协商范畴。</p>';
    }
    return rules
      .map(function (r) {
        return (
          '<div class="rule">' +
          '<p class="rule__clause">' + icon('scale') + esc(r.clause) + '</p>' +
          (r.content ? '<p class="rule__content">' + esc(r.content) + '</p>' : '') +
          (r.reason ? '<p class="rule__reason">关联原因：' + esc(r.reason) + '</p>' : '') +
          '</div>'
        );
      })
      .join('');
  }

  function renderOtherSide(a) {
    const lines = toLines(a.other_side);
    if (!lines.length) {
      return '<p class="empty-note">暂无对方视角的合理推测。</p>';
    }
    return (
      '<ul class="otherside">' +
      lines.map((l) => '<li>' + esc(l) + '</li>').join('') +
      '</ul>' +
      '<p class="caveat">以上为系统基于常见情形的推测，并非对方实际说法，仅用于提醒存在另一种可能。</p>'
    );
  }

  function renderConclusion(a) {
    if (a.confidence === 'sufficient' && a.conclusion) {
      return '<p class="conclusion">' + esc(a.conclusion) + '</p>';
    }
    const needs = toLines(a.need_more);
    return (
      '<div class="refusal">' +
      '<p class="refusal__title">信息不足，暂不作判断</p>' +
      (needs.length
        ? '<ul>' + needs.map((n) => '<li>' + esc(n) + '</li>').join('') + '</ul>'
        : '<p style="margin:0;font-size:14px">当前仅有单方陈述，缺少可核查的佐证。</p>') +
      '</div>'
    );
  }

  function renderScores(a) {
    const s = a.scores || {};
    const keys = Object.keys(SCORE_LABEL);
    if (!keys.some((k) => s[k] !== undefined)) return '';
    return (
      '<div class="scores">' +
      keys
        .map(function (k) {
          const v = Math.max(0, Math.min(5, Number(s[k]) || 0));
          return (
            '<div class="score">' +
            '<span class="score__label">' + SCORE_LABEL[k] + '</span>' +
            '<div class="score__bar"><div class="score__fill" style="width:' + v * 20 + '%"></div></div>' +
            '<span class="score__val">' + v + ' / 5</span>' +
            '</div>'
          );
        })
        .join('') +
      '</div>'
    );
  }

  function renderAnalysisCard(a, versions, selectedVersion) {
    const opened = state.openSections || {};
    const block = function (key, no, title, note, body) {
      const open = !!opened[key];
      return (
        '<section class="block analysis-block">' +
        '<div class="block__head analysis-toggle" data-sec="' + key + '" role="button" tabindex="0"' +
        ' aria-expanded="' + (open ? 'true' : 'false') + '">' +
        '<span class="block__no">' + no + '</span>' +
        '<h3 class="block__title">' + title + '</h3>' +
        (note ? '<span class="block__note">' + note + '</span>' : '') +
        '<span class="analysis-chevron' + (open ? ' is-open' : '') + '" aria-hidden="true"></span>' +
        '</div>' +
        '<div class="analysis-body"' + (open ? '' : ' hidden') + '>' + body + '</div>' +
        '</section>'
      );
    };

    let versionBar = '';
    if (versions && versions.length > 1) {
      versionBar =
        '<div class="versions">' +
        '<span class="versions__label">分析版本</span>' +
        versions
          .map(function (v) {
            const on = v.version === selectedVersion;
            return (
              '<button type="button" class="ver-btn' + (on ? ' ver-btn--on' : '') +
              '" data-version="' + v.version + '">v' + v.version + '</button>'
            );
          })
          .join('') +
        '<span class="versions__hint">' + esc(TRIGGER_LABEL[a.trigger] || '') + '</span>' +
        '</div>';
    }

    return (
      versionBar +
      block('facts', '01', '事实梳理', '剥离情绪后剩下什么', renderFacts(a)) +
      block('cred', '02', '可信度分级', '哪些有佐证，哪些只是说说', renderCredibility(a)) +
      block('rules', '03', '规则对照', '有没有明确条款', renderRules(a)) +
      block('other', '04', '对方视角', '被遮住的另一半', renderOtherSide(a)) +
      block('conclusion', '05', '结论', a.confidence === 'sufficient' ? '条件句，非认定' : '信息不足',
            renderConclusion(a) + renderScores(a))
    );
  }

  // ------------------------------------------------------------ 渲染：结构化信息卡

  function renderFieldsCard(post) {
    const fields = post.fields || {};
    const k = kindDef(post.kind);
    const schema = (k && k.fields) || [];
    if (!schema.length) return '';

    const rows = schema
      .map(function (spec) {
        const val = fields[spec.key];
        if (val) {
          return '<dt>' + esc(spec.label) + '</dt><dd>' + esc(val) + '</dd>';
        }
        return '<dt>' + esc(spec.label) + '</dt><dd class="is-empty">未提及</dd>';
      })
      .join('');

    return (
      '<section class="block">' +
      '<div class="block__head">' +
      '<span class="block__no">01</span><h3 class="block__title">关键信息</h3>' +
      '<span class="block__note">从正文自动提取</span></div>' +
      '<dl class="fields-grid">' + rows + '</dl></section>'
    );
  }

  // ------------------------------------------------------------ 渲染：风险卡

  const RISK_LABEL = { high: '高风险', medium: '需要留意', low: '轻微提示' };

  function renderRiskCard(risk) {
    if (!risk || risk.level === 'none' || !(risk.flags || []).length) return '';

    const flags = risk.flags
      .map(function (f) {
        const hits = (f.hits || []).length
          ? '<ul class="risk__hits">' + f.hits.map((h) => '<li>原文：「' + esc(h) + '」</li>').join('') + '</ul>'
          : '';
        return (
          '<div class="risk__flag">' +
          '<p class="risk__flag-title">' + esc(f.title) + '</p>' +
          '<p class="risk__flag-detail">' + esc(f.detail) + '</p>' +
          '<p class="risk__flag-advice">' + icon('shield') + ' ' + esc(f.advice) + '</p>' +
          hits + '</div>'
        );
      })
      .join('');

    return (
      '<section class="block">' +
      '<div class="block__head">' +
      '<span class="block__no">02</span><h3 class="block__title">风险提示</h3>' +
      '<span class="block__note">' + esc(RISK_LABEL[risk.level] || '') + '</span></div>' +
      '<div class="risk risk--' + esc(risk.level) + '">' +
      '<p class="risk__head">' + icon('alert') + esc(RISK_LABEL[risk.level] || '提示') + '</p>' +
      flags + '</div></section>'
    );
  }

  // ------------------------------------------------------------ 渲染：匹配卡

  function renderMatchCard(matches) {
    if (!matches || !matches.length) return '';
    const items = matches
      .map(function (m) {
        const reasons = (m.reasons || [])
          .map((r) => '<li>' + esc(r) + '</li>')
          .join('');
        const excerpt = String(m.t_content || '').slice(0, 70);
        return (
          '<article class="match" data-target="' + m.target_id + '" tabindex="0" role="button">' +
          '<div class="match__head">' +
          tagHtml(m.t_kind, m.t_kind ? kindLabel(m.t_kind) : boardName(m.t_board)) +
          '<span class="match__score">' + m.score + ' 分</span></div>' +
          '<p class="match__title">' + esc(m.t_title || excerpt.slice(0, 20)) + '</p>' +
          '<p class="match__excerpt">' + esc(excerpt) + '…</p>' +
          '<ul class="match__reasons">' + reasons + '</ul></article>'
        );
      })
      .join('');

    return (
      '<section class="block">' +
      '<div class="block__head">' +
      '<span class="block__no">03</span><h3 class="block__title">可能配对</h3>' +
      '<span class="block__note">' + matches.length + ' 条</span></div>' +
      '<div class="match-list">' + items + '</div>' +
      '<p class="caveat">匹配由系统按关键信息自动比对得出，仅作提示。请自行核实后再联系。</p>' +
      '</section>'
    );
  }

  // ------------------------------------------------------------ 渲染：联系方式
  //
  // 状态机（后端 contact_state）：
  //   mine     你是发布人，可直接查看
  //   approved 申请已通过，可查看
  //   pending  已申请，等发布人处理
  //   rejected 被拒绝，可补充说明重新申请
  //   locked   还没申请 → 显示申请表单（必须写备注）
  //   none     帖子没留联系方式（不渲染本块）

  const revealed = {};   // postId → 已查看到的联系方式（本次会话内保留）

  function renderContactBlock(post) {
    if (!post.has_contact) return '';
    const st = post.contact_state;
    const views = post.contact_views || 0;
    const viewsHtml = '<span class="contact-box__views">已被查看 ' + views + ' 次</span>';

    let inner = '';
    if (revealed[post.id]) {
      inner =
        '<div class="contact-box__revealed">' +
        icon('key') + '<span class="contact-box__value mono">' + esc(revealed[post.id]) + '</span>' +
        '<button class="btn btn--sm btn--ghost" type="button" id="contactHideBtn">' +
        '<span>收起</span></button></div>' + viewsHtml;
    } else if (st === 'mine') {
      inner =
        '<div class="contact-box__row">' +
        '<span class="contact-box__label">你是发布人</span>' +
        '<span class="contact-box__value mono">' + esc(post.contact_masked) + '</span>' +
        '<button class="btn btn--sm" type="button" id="contactBtn">' +
        icon('eye') + '<span>查看完整联系方式</span></button></div>' + viewsHtml;
    } else if (st === 'approved') {
      inner =
        '<div class="contact-box__row">' +
        icon('check-circle', 'contact-box__ico contact-box__ico--ok') +
        '<span class="contact-box__label">发布人已同意</span>' +
        '<span class="contact-box__value mono">' + esc(post.contact_masked) + '</span>' +
        '<button class="btn btn--sm btn--primary" type="button" id="contactBtn">' +
        icon('eye') + '<span>查看联系方式</span></button></div>' + viewsHtml;
    } else if (st === 'pending') {
      inner =
        '<div class="contact-box__state">' +
        icon('clock', 'contact-box__ico') +
        '<div><p class="contact-box__title">已申请，等待发布人同意</p>' +
        '<p class="contact-box__note">你的备注：「' +
        esc((post.my_request && post.my_request.note) || '（未填）') +
        '」</p></div></div>';
    } else if (st === 'rejected') {
      inner =
        '<div class="contact-box__state">' +
        icon('x', 'contact-box__ico contact-box__ico--no') +
        '<div><p class="contact-box__title">发布人没有同意这次申请</p>' +
        '<p class="contact-box__note">可以补充说明后重新申请。</p></div></div>' +
        renderRequestForm('重新申请');
    } else {
      inner =
        '<div class="contact-box__state">' +
        icon('lock', 'contact-box__ico') +
        '<div><p class="contact-box__title">联系方式不直接公开</p>' +
        '<p class="contact-box__note">写一句备注告诉发布人你是谁、想做什么，对方同意后你才能看到。</p></div></div>' +
        renderRequestForm('申请查看');
    }

    return (
      '<section class="block">' +
      '<div class="block__head">' +
      '<span class="block__no">04</span><h3 class="block__title">联系方式</h3>' +
      '<span class="block__note">需申请 · 查看会留记录</span></div>' +
      '<div class="contact-box">' + inner + '</div>' +
      renderOwnerRequests(post) +
      '</section>'
    );
  }

  function renderRequestForm(submitLabel) {
    return (
      '<form class="contact-req" id="contactReqForm">' +
      '<textarea id="contactNote" maxlength="100" placeholder="例：我是三教的同学，那个保温杯是我丢的，想确认一下特征。"></textarea>' +
      '<div class="contact-req__foot">' +
      '<span class="counter" id="contactNoteCounter">0 / 100</span>' +
      '<button class="btn btn--primary btn--sm" type="submit" id="contactReqSubmit">' +
      icon('send') + '<span>' + submitLabel + '</span></button>' +
      '</div>' +
      '<div class="notice" id="contactReqNotice" hidden></div>' +
      '</form>'
    );
  }

  // 发布人视角：谁申请了看我的联系方式
  function renderOwnerRequests(post) {
    const reqs = post.pending_contact_requests || [];
    if (!post.can_manage || !reqs.length) return '';
    return (
      '<div class="req-list">' +
      '<p class="req-list__title">' + icon('inbox') + ' 待你处理的申请（' + reqs.length + '）</p>' +
      reqs
        .map(function (r) {
          return (
            '<div class="req-item" data-req="' + r.id + '">' +
            '<p class="req-item__note">「' + esc(r.note || '（未填备注）') + '」</p>' +
            '<div class="req-item__actions">' +
            '<button class="btn btn--sm btn--primary" type="button" data-decide="approve" data-id="' + r.id + '">' +
            icon('check') + '<span>同意</span></button>' +
            '<button class="btn btn--sm btn--ghost" type="button" data-decide="reject" data-id="' + r.id + '">' +
            icon('x') + '<span>拒绝</span></button>' +
            '</div></div>'
          );
        })
        .join('') +
      '</div>'
    );
  }

  // ------------------------------------------------------------ 渲染：投票与评论

  function renderVote(votes) {
    const total = votes.support + votes.oppose;
    const pct = total ? Math.round((votes.support / total) * 100) : 0;
    return (
      '<section class="block">' +
      '<div class="block__head">' +
      '<span class="block__no">06</span><h3 class="block__title">你站哪边</h3>' +
      '<span class="block__note">可随时改票</span></div>' +
      '<div class="vote">' +
      '<button type="button" class="vote__btn vote__btn--support' +
      (votes.mine === 'support' ? ' is-on' : '') + '" data-vote="support">' +
      icon('thumbs-up') + '<span>支持投稿人</span>' +
      '<span class="vote__count">' + votes.support + '</span></button>' +
      '<button type="button" class="vote__btn vote__btn--oppose' +
      (votes.mine === 'oppose' ? ' is-on' : '') + '" data-vote="oppose">' +
      icon('thumbs-down') + '<span>不支持</span>' +
      '<span class="vote__count">' + votes.oppose + '</span></button>' +
      '</div>' +
      '<div class="vote__result">' +
      '<span>' + pct + '% 支持</span>' +
      '<div class="vote__track"><div class="vote__fill" style="width:' + pct + '%"></div></div>' +
      '<span>共 ' + total + ' 票</span>' +
      '</div></section>'
    );
  }

  const STANCE_LABEL = {
    support: '支持',
    oppose: '反对',
    fact: '补充事实',
    party: '我是当事人',
    neutral: '留言',
  };

  function renderClusters(clusters) {
    if (!clusters || !clusters.length) return '';
    const groups = [
      { side: 'party', title: '当事人发声' },
      { side: 'fact', title: '评论区补充的事实' },
      { side: 'support', title: '支持方主要理由' },
      { side: 'oppose', title: '反对方主要理由' },
    ];
    let html = '<div class="clusters">';
    groups.forEach(function (g) {
      const items = clusters.filter((c) => c.side === g.side);
      if (!items.length) return;
      html += '<div class="cluster-group"><p class="cluster-group__title">' + g.title + '</p>';
      items.forEach(function (c) {
        html +=
          '<div class="cluster-chip cluster-chip--' + g.side + '">' +
          '<span>' + esc(c.label) + '</span>' +
          '<span class="cluster-chip__count">' + c.count + ' 条</span></div>';
      });
      html += '</div>';
    });
    html += '</div>';
    return html;
  }

  function renderComments(comments, dispute) {
    if (!comments.length) {
      return '<p class="empty-note">还没有评论。' +
        (dispute ? '补充你知道的情况，或说说你的理由。' : '有线索或想搭话都可以留言。') + '</p>';
    }
    return (
      '<div class="comment-list">' +
      comments
        .map(function (c) {
          const st = c.stance in STANCE_LABEL ? c.stance : 'neutral';
          return (
            '<article class="comment">' +
            '<div class="comment__head">' +
            '<span class="stance-mark stance-mark--' + st + '">' + STANCE_LABEL[st] + '</span>' +
            '<span>' + fmtTime(c.created_at) + '</span></div>' +
            '<p class="comment__body">' + esc(c.content) + '</p>' +
            renderAttachments(c.attachments) + '</article>'
          );
        })
        .join('') +
      '</div>'
    );
  }

  function renderCommentForm(dispute) {
    const chips = [
      ['support', '支持投稿人'],
      ['oppose', '不支持'],
      ['fact', '我补充事实'],
      ['party', '我是当事人'],
      ['neutral', '只是说说'],
    ];
    const stanceBar = dispute
      ? '<div class="comment-form__stance">' +
        chips
          .map(function (c) {
            return (
              '<button type="button" class="stance-chip' +
              (state.stance === c[0] ? ' is-on' : '') +
              '" data-stance="' + c[0] + '">' + c[1] + '</button>'
            );
          })
          .join('') +
        '</div>'
      : '';

    return (
      '<form class="comment-form" id="commentForm">' +
      stanceBar +
      '<textarea id="commentInput" maxlength="300" placeholder="' +
      (dispute ? '说理由，或补充你知道的实际情况。不要写姓名、学号、宿舍号。'
               : '有线索或想搭话都可以写。不要写姓名、学号、宿舍号。') +
      '"></textarea>' +
      '<div class="attach-bar attach-bar--comment">' +
      '<button class="btn btn--ghost btn--sm attach-btn" id="commentPickImage" type="button">' +
      icon('image') + '<span>添加图片</span></button>' +
      '<button class="btn btn--ghost btn--sm attach-btn" id="commentPickFile" type="button">' +
      icon('paperclip') + '<span>添加附件</span></button>' +
      '<span class="attach-hint" id="commentAttachHint"></span>' +
      '<input id="commentImageInput" type="file" accept="image/png,image/jpeg,image/webp,image/gif" multiple hidden>' +
      '<input id="commentFileInput" type="file" accept=".pdf,.txt,.md,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.zip" multiple hidden>' +
      '</div>' +
      '<div class="attach-list" id="commentFiles" hidden></div>' +
      '<div class="comment-form__foot">' +
      '<span class="counter" id="commentCounter">0 / 300</span>' +
      '<button class="btn btn--primary btn--sm" type="submit" id="commentSubmit">' +
      icon('send') + '<span>发表评论</span></button>' +
      '</div>' +
      '<div class="notice" id="commentNotice" hidden></div>' +
      '</form>'
    );
  }

  // ------------------------------------------------------------ 渲染：详情

  const REPORT_REASONS = ['垃圾广告', '人身攻击', '泄露隐私', '虚假信息', '其他'];

  function renderDossier() {
    const d = state.current;
    if (!d) return;
    const post = d.post;
    const dispute = isDispute(post.board);
    const versions = d.analyses || [];
    const current = versions.find((v) => v.version === state.selectedVersion) || versions[0];
    const latestVersion = versions.length ? versions[0].version : 0;
    const isLatest = current && current.version === latestVersion;
    const closed = post.status === 'closed';
    const canToggleClose = closed ? !!post.can_reopen : !!post.can_manage;

    let html =
      '<div class="dossier__head' + (closed ? ' dossier__head--closed' : '') + '">' +
      '<div class="dossier__kicker">' +
      tagHtml(post.kind, post.kind_label) +
      (post.kind ? '<span class="kicker-board">' + esc(post.board_name) + '</span>' : '') +
      (closed ? '<span class="badge badge--closed">' + icon('check') + '已完结</span>' : '') +
      (post.is_mine ? '<span class="badge badge--mine">我发布的</span>' : '') +
      '<span class="mono" style="font-size:12px;color:var(--ink-3)">' + fmtTime(post.created_at) + '</span>' +
      (dispute
        ? (versions.length > 1
            ? '<span class="ver-badge ver-badge--multi">已更新至 v' + latestVersion + '</span>'
            : '<span class="ver-badge">v1</span>')
        : '') +
      '</div>' +
      (post.title ? '<h2 class="entry__title">' + esc(post.title) + '</h2>' : '') +
      '<p class="dossier__content">' + esc(post.content) + '</p>' +
      renderAttachments(post.attachments) +
      '</div>';

    if (dispute) {
      if (current) {
        html += renderAnalysisCard(current, versions, state.selectedVersion);
        if (current.source === 'offline') {
          html +=
            '<div class="notice">当前为<strong>离线规则引擎</strong>生成的兜底分析（模型不可用）。结论仅供演示流程参考。</div>';
        }
      } else {
        html += '<p class="empty-note">该投稿暂无分析结果。</p>';
      }
      if (d.votes) html += renderVote(d.votes);
    } else {
      html += renderFieldsCard(post);
      html += renderRiskCard(post.risk);
      html += renderMatchCard(d.matches);
      html += renderContactBlock(post);
    }

    const noBase = dispute ? 7 : 5;
    html +=
      '<section class="block">' +
      '<div class="block__head">' +
      '<span class="block__no">0' + noBase + '</span><h3 class="block__title">评论区</h3>' +
      '<span class="block__note">' + d.comments.length + ' 条</span></div>' +
      renderCommentForm(dispute) +
      (dispute ? renderClusters(d.clusters) : '') +
      renderComments(d.comments, dispute) +
      '</section>';

    // 底部操作区
    html +=
      '<section class="block">' +
      '<div class="block__head">' +
      '<span class="block__no">0' + (noBase + 1) + '</span><h3 class="block__title">操作</h3></div>' +
      '<div style="display:flex;gap:var(--s2);flex-wrap:wrap">';

    if (dispute) {
      html +=
        '<button class="btn btn--sm" type="button" id="reanalyzeBtn">' +
        icon('refresh') + '<span>立即重分析</span></button>';
    } else {
      html +=
        '<button class="btn btn--sm" type="button" id="rematchBtn">' +
        icon('link') + '<span>重新匹配</span></button>';
    }
    if (canToggleClose) {
      html +=
        '<button class="btn btn--sm ' + (closed ? 'btn--ghost' : 'btn--done') +
        '" type="button" id="closeBtn">' +
        icon('check') + '<span>' + (closed ? '取消已完结' : '标记为已完结') + '</span></button>';
    }
    html +=
      '<button class="btn btn--sm btn--ghost" type="button" id="reportBtn">' +
      icon('flag') + '<span>举报</span></button>' +
      '</div>' +
      (closed
        ? '<p class="caveat">' +
          (post.can_reopen
            ? '已完结的帖子只能由发帖人本人或管理员取消已完结。'
            : '已完结的帖子只有发帖人和管理员可以取消。') +
          '</p>'
        : (post.can_manage
          ? '<p class="caveat">' +
            (post.is_mine
              ? '事情办完了、或者已经不需要了，就点「标记为已完结」。已完结的帖子会带上标签，并且不再参与配对。'
              : '这是示例帖，答辩演示时可以代为操作。真实用户发的帖子只有发布人自己能标记。') +
            '</p>'
          : '<p class="caveat">「已完结」只能由发布人自己标记。</p>')) +
      '<div class="report-box" id="reportBox" hidden>' +
      '<p class="report-box__title">举报这条投稿</p>' +
      '<div class="report-box__reasons" id="reportReasons">' +
      REPORT_REASONS.map(function (r, i) {
        return '<button type="button" class="stance-chip' + (i === 0 ? ' is-on' : '') +
               '" data-reason="' + esc(r) + '">' + esc(r) + '</button>';
      }).join('') +
      '</div>' +
      '<textarea id="reportDetail" maxlength="200" placeholder="补充说明（选填）。不要写姓名、学号等个人信息。"></textarea>' +
      '<div class="comment-form__foot">' +
      '<span class="counter" id="reportCounter">0 / 200</span>' +
      '<button class="btn btn--primary btn--sm" type="button" id="reportSubmit">' +
      icon('send') + '<span>提交举报</span></button>' +
      '</div>' +
      '<div class="notice" id="reportNotice" hidden></div>' +
      '</div>';

    if (dispute) {
      html +=
        '<p style="margin:var(--s3) 0 0;font-size:14px;color:var(--ink-2)">' +
        '评论区累计出现 <strong class="mono">' +
        (d.clusters || []).filter((c) => c.side === 'fact').length +
        '</strong> 类补充事实时，系统会自动重分析并生成新版本。</p>';
      if (!isLatest) {
        html += '<p class="caveat">正在查看历史版本 v' + state.selectedVersion +
                '，最新为 v' + latestVersion + '。</p>';
      }
    }
    html += '</section>';

    $('#dossier').innerHTML = html;
    bindDossierEvents(dispute);
  }

  function bindDossierEvents(dispute) {
    const root = $('#dossier');
    const postId = state.current.post.id;

    // 纠纷庭分析卡：折叠 / 展开
    $$('.analysis-toggle', root).forEach(function (btn) {
      const toggle = function () {
        const key = btn.dataset.sec;
        const opened = Object.assign({}, state.openSections || {});
        opened[key] = !opened[key];
        state.openSections = opened;
        const body = btn.parentNode.querySelector('.analysis-body');
        const chev = btn.querySelector('.analysis-chevron');
        if (body) body.hidden = !opened[key];
        btn.setAttribute('aria-expanded', opened[key] ? 'true' : 'false');
        if (chev) chev.classList.toggle('is-open', !!opened[key]);
      };
      btn.addEventListener('click', toggle);
      btn.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter' || ev.key === ' ') {
          ev.preventDefault();
          toggle();
        }
      });
    });

    // 版本切换
    $$('.ver-btn', root).forEach(function (btn) {
      btn.addEventListener('click', function () {
        state.selectedVersion = Number(btn.dataset.version);
        renderDossier();
      });
    });

    // 投票
    $$('[data-vote]', root).forEach(function (btn) {
      btn.addEventListener('click', async function () {
        btn.disabled = true;
        try {
          await api('/api/posts/' + postId + '/vote', {
            method: 'POST',
            body: { stance: btn.dataset.vote, voter_key: getKey('voter_key') },
          });
          await loadDetail(postId, true);
        } catch (e) {
          toast(e.message);
        } finally {
          btn.disabled = false;
        }
      });
    });

    // 立场切换
    $$('.stance-chip', root).forEach(function (chip) {
      chip.addEventListener('click', function () {
        state.stance = chip.dataset.stance;
        $$('.stance-chip', root).forEach((c) => c.classList.toggle('is-on', c === chip));
      });
    });

    // 匹配卡片跳转
    $$('.match', root).forEach(function (el) {
      const go = function () { location.hash = '#/p/' + el.dataset.target; };
      el.addEventListener('click', go);
      el.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); go(); }
      });
    });

    // 查看联系方式（发布人本人，或申请已获同意）
    const cb = $('#contactBtn');
    if (cb) {
      cb.addEventListener('click', async function () {
        cb.disabled = true;
        try {
          const res = await api('/api/posts/' + postId + '/contact', { method: 'POST' });
          revealed[postId] = res.contact;
          await loadDetail(postId, true);
          toast('联系方式：' + res.contact);
        } catch (e) {
          toast(e.message);
          cb.disabled = false;
        }
      });
    }

    const hideBtn = $('#contactHideBtn');
    if (hideBtn) {
      hideBtn.addEventListener('click', function () {
        delete revealed[postId];
        renderDossier();
      });
    }

    // 申请查看联系方式（必须写备注）
    const reqForm = $('#contactReqForm');
    if (reqForm) {
      const note = $('#contactNote');
      const counter = $('#contactNoteCounter');
      const notice = $('#contactReqNotice');
      const submit = $('#contactReqSubmit');
      note.addEventListener('input', function () {
        counter.textContent = note.value.length + ' / 100';
      });
      reqForm.addEventListener('submit', async function (ev) {
        ev.preventDefault();
        const text = note.value.trim();
        if (text.length < 2) {
          notice.className = 'notice notice--error';
          notice.textContent = '请先写一句备注，告诉发布人你是谁、想做什么';
          notice.hidden = false;
          return;
        }
        submit.disabled = true;
        notice.hidden = true;
        try {
          await api('/api/posts/' + postId + '/contact/request', {
            method: 'POST',
            body: { note: text, requester_key: getKey('author_key') },
          });
          toast('申请已发出，发布人同意后即可查看');
          await loadDetail(postId, true);
        } catch (e) {
          notice.className = 'notice notice--error';
          notice.textContent = e.message;
          notice.hidden = false;
          submit.disabled = false;
        }
      });
    }

    // 发布人处理申请
    $$('[data-decide]', root).forEach(function (btn) {
      btn.addEventListener('click', async function () {
        btn.disabled = true;
        try {
          await api('/api/posts/' + postId + '/contact/requests/' + btn.dataset.id + '/decide', {
            method: 'POST',
            body: { action: btn.dataset.decide },
          });
          toast(btn.dataset.decide === 'approve' ? '已同意，对方可以看到联系方式' : '已拒绝');
          await loadDetail(postId, true);
        } catch (e) {
          toast(e.message);
          btn.disabled = false;
        }
      });
    });

    // 评论字数
    const ci = $('#commentInput');
    if (ci) {
      ci.addEventListener('input', function () {
        $('#commentCounter').textContent = ci.value.length + ' / 300';
      });
    }

    // 评论附件
    state.commentAttachments = [];
    if ($('#commentForm')) {
      wireAttachmentPicker({
        store: state.commentAttachments,
        listSel: '#commentFiles',
        imageSel: '#commentImageInput',
        fileSel: '#commentFileInput',
        pickImageSel: '#commentPickImage',
        pickFileSel: '#commentPickFile',
        hintSel: '#commentAttachHint',
        target: 'comment',
      });
    }

    // 提交评论
    const form = $('#commentForm');
    if (form) {
      form.addEventListener('submit', async function (ev) {
        ev.preventDefault();
        const input = $('#commentInput');
        const notice = $('#commentNotice');
        const submit = $('#commentSubmit');
        const content = input.value.trim();
        if (content.length < 2) {
          notice.className = 'notice notice--error';
          notice.textContent = '评论至少 2 个字';
          notice.hidden = false;
          return;
        }
        submit.disabled = true;
        submit.querySelector('span').textContent = '发送中…';
        notice.hidden = true;
        try {
          const res = await api('/api/posts/' + postId + '/comments', {
            method: 'POST',
            body: {
              content: content,
              stance: dispute ? state.stance : 'neutral',
              author_key: getKey('author_key'),
              attachment_ids: state.commentAttachments.map(function (a) { return a.id; }),
            },
          });
          input.value = '';
          state.commentAttachments.length = 0;
          $('#commentCounter').textContent = '0 / 300';
          if (res.reanalyzed) {
            toast('评论区出现新事实，已自动重分析 → v' + res.version);
            state.selectedVersion = res.version;
          } else {
            toast('评论已发布');
          }
          await loadDetail(postId, true);
        } catch (e) {
          notice.className = 'notice notice--error';
          notice.textContent = e.message;
          notice.hidden = false;
        } finally {
          submit.disabled = false;
          submit.querySelector('span').textContent = '发表评论';
        }
      });
    }

    // 重分析
    const rb = $('#reanalyzeBtn');
    if (rb) {
      rb.addEventListener('click', async function () {
        rb.disabled = true;
        rb.querySelector('span').textContent = '分析中…';
        try {
          const res = await api('/api/posts/' + postId + '/reanalyze', { method: 'POST' });
          state.selectedVersion = res.version;
          toast('已生成 v' + res.version);
          await loadDetail(postId, true);
        } catch (e) {
          toast(e.message);
        } finally {
          rb.disabled = false;
          rb.querySelector('span').textContent = '立即重分析';
        }
      });
    }

    // 重新匹配
    const mb = $('#rematchBtn');
    if (mb) {
      mb.addEventListener('click', async function () {
        mb.disabled = true;
        mb.querySelector('span').textContent = '匹配中…';
        try {
          const res = await api('/api/posts/' + postId + '/matches');
          toast(res.matches.length ? '找到 ' + res.matches.length + ' 条可能配对' : '暂无配对');
          await loadDetail(postId, true);
        } catch (e) {
          toast(e.message);
        } finally {
          mb.disabled = false;
          mb.querySelector('span').textContent = '重新匹配';
        }
      });
    }

    // 标记已完结（仅发布人）
    const cl = $('#closeBtn');
    if (cl) {
      cl.addEventListener('click', async function () {
        cl.disabled = true;
        const closing = state.current.post.status !== 'closed';
        try {
          await api('/api/posts/' + postId + (closing ? '/close' : '/reopen'), { method: 'POST' });
          toast(closing ? '已标记为已完结' : '已取消已完结');
          await loadDetail(postId, true);
          loadFeed();
          loadBoards();
        } catch (e) {
          toast(e.message);
          cl.disabled = false;
        }
      });
    }

    // 举报
    const repBtn = $('#reportBtn');
    const repBox = $('#reportBox');
    if (repBtn && repBox) {
      let repReason = REPORT_REASONS[0];
      repBtn.addEventListener('click', function () {
        repBox.hidden = !repBox.hidden;
      });
      $$('#reportReasons .stance-chip', root).forEach(function (chip) {
        chip.addEventListener('click', function () {
          repReason = chip.dataset.reason;
          $$('#reportReasons .stance-chip', root).forEach(function (c) {
            c.classList.toggle('is-on', c === chip);
          });
        });
      });
      const repDetail = $('#reportDetail');
      repDetail.addEventListener('input', function () {
        $('#reportCounter').textContent = repDetail.value.length + ' / 200';
      });
      const repSubmit = $('#reportSubmit');
      repSubmit.addEventListener('click', async function () {
        const notice = $('#reportNotice');
        notice.hidden = true;
        repSubmit.disabled = true;
        try {
          await api('/api/posts/' + postId + '/report', {
            method: 'POST',
            body: {
              reason: repReason,
              detail: repDetail.value.trim(),
              reporter_key: getKey('reporter_key'),
            },
          });
          toast('举报已提交，等待管理员处理');
          repBox.hidden = true;
          repBtn.disabled = true;
          repBtn.querySelector('span').textContent = '已举报';
        } catch (e) {
          notice.className = 'notice notice--error';
          notice.textContent = e.message;
          notice.hidden = false;
        } finally {
          repSubmit.disabled = false;
        }
      });
    }
  }

  // ------------------------------------------------------------ 渲染：列表

  function riskBadge(risk) {
    if (!risk || risk.level === 'none' || risk.level === 'low') return '';
    return '<span class="badge badge--risk-' + esc(risk.level) + '">' +
           icon('alert') + esc(RISK_LABEL[risk.level] || '') + '</span>';
  }

  function renderFeed() {
    const feed = $('#feed');
    if (!state.posts.length) {
      feed.innerHTML =
        '<div class="empty"><p class="empty__title">这里还没有内容</p>' +
        '<p style="margin:0">在上面写第一条试试。</p></div>';
      $('#feedCount').textContent = '0 条';
      return;
    }

    feed.innerHTML = state.posts
      .map(function (p) {
        const k = kindDef(p.kind);
        const schema = (k && k.fields) || [];
        const fields = p.fields || {};
        const dispute = isDispute(p.board);
        const a = p.analysis;
        const v = p.votes || { support: 0, oppose: 0 };
        const total = v.support + v.oppose;
        const pct = total ? Math.round((v.support / total) * 100) : 0;
        const version = a ? a.version : 1;
        const summary = a && a.facts && a.facts.summary ? a.facts.summary : '';
        const confidence = a ? a.confidence : 'insufficient';
        const closed = p.status === 'closed';

        // 结构化字段：只展示有值的，最多 4 个
        const chips = schema
          .filter((s) => fields[s.key])
          .slice(0, 4)
          .map(function (s) {
            return '<span class="field-chip"><span class="field-chip__label">' +
                   esc(s.label) + '</span><span class="field-chip__value">' +
                   esc(fields[s.key]) + '</span></span>';
          })
          .join('');

        return (
          '<article class="entry entry--' + esc(p.kind_color || 'ink') +
          (closed ? ' entry--closed' : '') +
          '" data-id="' + p.id + '" tabindex="0" role="button">' +
          '<div class="entry__head">' +
          tagHtml(p.kind, p.kind_label) +
          (closed ? '<span class="badge badge--closed">' + icon('check') + '已完结</span>' : '') +
          (p.is_mine ? '<span class="badge badge--mine">我的</span>' : '') +
          (dispute
            ? '<span class="ver-badge' + (version > 1 ? ' ver-badge--multi' : '') + '">v' + version + '</span>'
            : '') +
          (p.match_count > 0
            ? '<span class="badge badge--match">' + icon('link') + p.match_count + ' 条配对</span>'
            : '') +
          riskBadge(p.risk) +
          '<span class="entry__time">' + fmtTime(p.created_at) + '</span>' +
          '</div>' +
          (p.title ? '<h3 class="entry__title">' + esc(p.title) + '</h3>' : '') +
          '<p class="entry__content">' + esc(p.content) + '</p>' +
          renderAttachments(p.attachments, true) +
          (chips ? '<div class="entry__fields">' + chips + '</div>' : '') +
          (dispute && summary ? '<p class="entry__summary">' + esc(summary) + '</p>' : '') +
          '<div class="entry__foot">' +
          '<span class="meta-item">' + icon('message') + p.comment_count + ' 条评论</span>' +
          (dispute
            ? '<span class="meta-item">' +
              (confidence === 'sufficient' ? icon('info') + '可给出条件结论'
                                           : icon('shield') + '信息不足，暂不判断') +
              '</span>' +
              '<span class="votebar" style="margin-left:auto">' +
              '<span>' + v.support + ' 支</span>' +
              '<span class="votebar__track"><span class="votebar__fill" style="width:' + pct + '%"></span></span>' +
              '<span>' + v.oppose + ' 反</span></span>'
            : (p.has_contact
                ? '<span class="meta-item" style="margin-left:auto">' + icon('lock') + '联系方式需申请</span>'
                : '')) +
          '</div></article>'
        );
      })
      .join('');

    $('#feedCount').textContent = state.posts.length + ' 条';

    $$('.entry', feed).forEach(function (el) {
      const go = function () { location.hash = '#/p/' + el.dataset.id; };
      el.addEventListener('click', go);
      el.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); go(); }
      });
    });
  }

  // ------------------------------------------------------------ 数据加载

  async function loadBoards() {
    try {
      const res = await api('/api/boards');
      state.boards = res.boards || [];
      state.boardMap = {};
      state.kindMap = {};
      state.boards.forEach(function (b) {
        state.boardMap[b.key] = b;
        (b.kinds || []).forEach(function (k) { state.kindMap[k.key] = k; });
      });
      state.counts = res.counts || {};
      fillBoardSelect();
      renderBoards();
      renderKinds();
      syncBoardUI();
    } catch (e) {
      toast('板块加载失败：' + e.message);
    }
  }

  async function loadHealth() {
    try {
      const h = await api('/api/health');
      state.health = h;
      const now = new Date();
      $('#mastheadMeta').textContent =
        now.getFullYear() + '.' + String(now.getMonth() + 1).padStart(2, '0') +
        '.' + String(now.getDate()).padStart(2, '0') + ' · ' + h.stats.posts + ' 条';
    } catch (e) {
      $('#mastheadMeta').textContent = '无法连接服务器';
    }
  }

  async function loadFeed() {
    try {
      const params = new URLSearchParams({ limit: '50' });
      if (state.board !== 'all') params.set('board', state.board);
      if (state.kind !== 'all') params.set('kind', state.kind);
      if (state.keyword) params.set('keyword', state.keyword);
      const res = await api('/api/posts?' + params.toString());
      state.posts = res.posts || [];
      renderFeed();
    } catch (e) {
      $('#feed').innerHTML =
        '<div class="empty"><p class="empty__title">读取失败</p><p style="margin:0">' +
        esc(e.message) + '</p></div>';
    }
  }

  async function loadDetail(postId, keepVersion) {
    try {
      const data = await api('/api/posts/' + postId);
      state.current = data;
      if (!keepVersion) {
        state.selectedVersion = data.analyses.length ? data.analyses[0].version : null;
      }
      renderDossier();
    } catch (e) {
      $('#dossier').innerHTML =
        '<div class="empty"><p class="empty__title">读取失败</p><p style="margin:0">' +
        esc(e.message) + '</p></div>';
    }
  }

  // ------------------------------------------------------------ 投稿

  function syncSearchPlaceholder() {
    const input = $('#searchInput');
    if (!input) return;
    input.placeholder = window.matchMedia('(max-width: 640px)').matches
      ? '搜关键词'
      : '搜关键词：物品、地点、岗位…';
  }

  function bindComposer() {
    bindBoardPicker();
    syncSearchPlaceholder();
    window.addEventListener('resize', syncSearchPlaceholder);
    const input = $('#postInput');
    const counter = $('#postCounter');
    const notice = $('#postNotice');
    const submit = $('#postSubmit');
    const contactInput = $('#contactInput');

    // 投稿器附件（图片 / 文件），上传后暂存在 state.postAttachments
    state.postAttachments = [];
    const postPicker = wireAttachmentPicker({
      store: state.postAttachments,
      listSel: '#postFiles',
      imageSel: '#postImageInput',
      fileSel: '#postFileInput',
      pickImageSel: '#postPickImage',
      pickFileSel: '#postPickFile',
      hintSel: '#postAttachHint',
      target: 'post',
    });

    input.addEventListener('input', function () {
      const n = input.value.length;
      counter.textContent = n + ' / 1200';
      counter.classList.toggle('counter--over', n > 1200);
    });

    submit.addEventListener('click', async function () {
      const content = input.value.trim();
      const board = $('#boardSelect').value;
      const kind = state.composerKind || '';
      notice.hidden = true;

      if (!state.user) {
        notice.className = 'notice notice--error';
        notice.textContent = '请先登录后再发帖';
        notice.hidden = false;
        openAuth('login');
        return;
      }

      if (content.length < 4) {
        notice.className = 'notice notice--error';
        notice.textContent = '请至少写清内容（4 个字以上）';
        notice.hidden = false;
        return;
      }

      submit.disabled = true;
      const label = submit.querySelector('span');
      const old = label.textContent;
      label.textContent = '正在处理…';

      try {
        const res = await api('/api/posts', {
          method: 'POST',
          body: {
            content: content,
            board: board,
            kind: kind,
            contact: isDispute(board) ? '' : contactInput.value.trim(),
            author_key: getKey('author_key'),
            attachment_ids: state.postAttachments.map(function (a) { return a.id; }),
          },
        });
        input.value = '';
        contactInput.value = '';
        counter.textContent = '0 / 1200';
        state.postAttachments.length = 0;
        postPicker.repaint();

        let msg = '已发布到' + (res.kind_label || boardName(board));
        if (res.matches && res.matches.length) msg += '，找到 ' + res.matches.length + ' 条可能配对';
        if (res.risk && res.risk.level !== 'none') msg += '，有风险提示';
        toast(msg);

        await Promise.all([loadHealth(), loadBoards()]);
        if (state.board !== 'all' && state.board !== board) {
          state.board = board;
          state.kind = 'all';
          syncBoardUI();
          renderBoards();
          renderKinds();
        }
        location.hash = '#/p/' + res.id;
      } catch (e) {
        notice.className = 'notice notice--error';
        notice.textContent = e.message;
        notice.hidden = false;
      } finally {
        submit.disabled = false;
        label.textContent = old;
      }
    });

    // 搜索：独立按钮触发（回车等同点按钮），不再输入即搜
    const form = $('#searchForm');
    const search = $('#searchInput');
    const clear = $('#searchClear');

    function runSearch() {
      state.keyword = search.value.trim();
      clear.hidden = !state.keyword;
      syncBoardUI();
      loadFeed();
    }

    form.addEventListener('submit', function (ev) {
      ev.preventDefault();
      runSearch();
    });

    clear.addEventListener('click', function () {
      search.value = '';
      runSearch();
      search.focus();
    });
  }

  // ------------------------------------------------------------ 用户中心

  async function loadMe() {
    const panel = $('#mePanel');
    if (!state.user && !sessionToken()) {
      openAuth('login');
      location.hash = '#/';
      return;
    }
    try {
      const data = await api('/api/me');
      applyAuth(data.user, null);
      const posts = await api('/api/me/posts?limit=20');
      renderMe(data, posts.posts || []);
    } catch (e) {
      if (panel) {
        panel.innerHTML =
          '<div class="empty"><p class="empty__title">无法读取用户中心</p>' +
          '<p style="margin:0">' + esc(e.message) + '</p></div>';
      }
    }
  }

  function renderMe(data, posts) {
    const panel = $('#mePanel');
    if (!panel) return;
    const user = data.user || {};
    const counts = data.counts || {};
    let html =
      '<section class="block profile-card">' +
      '<div class="block__head"><span class="block__no">我</span>' +
      '<h3 class="block__title">我的校园墙</h3>' +
      '<span class="block__note">' + esc(user.role === 'admin' ? '管理员账号' : '本地账号') + '</span></div>' +
      '<div class="profile-card__id">' +
      '<span class="profile-card__avatar">' + esc((user.nickname || '?').slice(0, 1)) + '</span>' +
      '<div><strong>' + esc(user.nickname || user.username) + '</strong>' +
      '<p>@' + esc(user.username) + ' · ' + esc(user.status === 'active' ? '正常' : '已停用') + '</p></div>' +
      '</div>' +
      '<div class="admin-stats">' +
      '<span class="field-chip"><span class="field-chip__label">我的投稿</span>' +
      '<span class="field-chip__value mono">' + (counts.posts || 0) + '</span></span>' +
      '<span class="field-chip"><span class="field-chip__label">我的评论</span>' +
      '<span class="field-chip__value mono">' + (counts.comments || 0) + '</span></span>' +
      '<span class="field-chip"><span class="field-chip__label">注册时间</span>' +
      '<span class="field-chip__value">' + fmtTime(user.created_at).slice(0, 10) + '</span></span>' +
      '</div>' +
      '<div class="profile-card__actions">' +
      (user.role === 'admin' ? '<a class="btn btn--sm" href="#/admin">' + icon('cog') + '<span>进入管理后台</span></a>' : '') +
      '<button class="btn btn--ghost btn--sm" type="button" data-me-act="logout">' +
      icon('log-out') + '<span>退出登录</span></button>' +
      '</div>' +
      '</section>';

    html +=
      '<section class="block">' +
      '<div class="block__head"><span class="block__no">01</span>' +
      '<h3 class="block__title">我的投稿</h3>' +
      '<span class="block__note">' + posts.length + ' 条</span></div>';
    if (!posts.length) {
      html += '<p class="empty-note">还没有投稿。回到首页发布第一条吧。</p>';
    } else {
      html += '<div class="report-list">';
      posts.forEach(function (p) {
        html +=
          '<article class="report-card">' +
          '<div class="report-card__head">' +
          tagHtml(p.kind, p.kind_label || boardName(p.board)) +
          '<span class="badge">' + esc(p.status === 'open' ? '进行中' : (p.status === 'closed' ? '已完结' : '已隐藏')) + '</span>' +
          '<span class="mono report-card__time">' + fmtTime(p.created_at) + '</span>' +
          '</div>' +
          '<p class="report-card__post">' + esc(p.title ? p.title + '｜' : '') + esc(p.content) + '</p>' +
          '<div class="report-card__actions"><a class="btn btn--sm btn--ghost" href="#/p/' + p.id + '">查看详情</a></div>' +
          '</article>';
      });
      html += '</div>';
    }
    html += '</section>';
    panel.innerHTML = html;
    $$('[data-me-act="logout"]', panel).forEach(function (btn) {
      btn.addEventListener('click', logoutUser);
    });
  }

  // ------------------------------------------------------------ 管理后台

  function adminToken() {
    return localStorage.getItem('cw_admin_token') || '';
  }

  async function adminApi(path, options) {
    const opts = Object.assign({ headers: {} }, options || {});
    // 优先用管理员账号会话；兼容旧版后台口令。
    if (adminToken()) opts.headers['X-Admin-Token'] = adminToken();
    return api(path, opts);
  }

  function isAdminSession() {
    return !!(state.user && state.user.role === 'admin');
  }

  function renderAdminLogin(message) {
    const panel = $('#adminPanel');
    panel.innerHTML =
      '<section class="block admin-login">' +
      '<div class="block__head"><span class="block__no">A</span>' +
      '<h3 class="block__title">管理后台</h3>' +
      '<span class="block__note">概览 · 用户 · 投稿 · 举报 · 审计</span></div>' +
      '<p class="admin-login__hint">使用固定管理员账号登录。账号与密码配置在服务端 <code>.env</code> 的 ' +
      '<code>ADMIN_USERNAME</code> / <code>ADMIN_PASSWORD</code>（默认 <code>admin</code> / <code>change-me-password</code>）。</p>' +
      '<form class="admin-login__form" id="adminLoginForm">' +
      '<input type="text" id="adminUsernameInput" placeholder="管理员账号" autocomplete="username" value="admin">' +
      '<input type="password" id="adminPasswordInput" placeholder="管理员密码" autocomplete="current-password">' +
      '<button class="btn btn--primary btn--sm" type="submit">进入后台</button>' +
      '</form>' +
      (message ? '<div class="notice notice--error">' + esc(message) + '</div>' : '') +
      '</section>';
    $('#adminLoginForm').addEventListener('submit', async function (ev) {
      ev.preventDefault();
      const username = ($('#adminUsernameInput').value || 'admin').trim().toLowerCase();
      const password = $('#adminPasswordInput').value;
      if (!password) return;
      try {
        const res = await api('/api/auth/admin-login', {
          method: 'POST',
          body: { username: username, password: password, author_key: getKey('author_key') },
        });
        localStorage.removeItem('cw_admin_token');
        applyAuth(res.user, res.token);
        state.adminTab = 'overview';
        await loadAdmin();
      } catch (e) {
        renderAdminLogin(e.message);
      }
    });
  }

  async function loadAdmin() {
    if (!isAdminSession() && !adminToken()) {
      renderAdminLogin();
      return;
    }
    const nav = $('#adminNav');
    if (nav) nav.hidden = false;
    renderAdminNav();
    try {
      if (state.adminTab === 'overview') {
        state.adminData.overview = await adminApi('/api/admin/overview');
      } else if (state.adminTab === 'users') {
        state.adminData.users = await adminApi('/api/admin/users?limit=200');
      } else if (state.adminTab === 'posts') {
        state.adminData.posts = await adminApi('/api/admin/posts?limit=200');
      } else if (state.adminTab === 'audit') {
        state.adminData.audit = await adminApi('/api/admin/audit?limit=200');
      } else {
        state.admin = await adminApi('/api/admin/reports?status=open');
        state.adminHidden = (await adminApi('/api/admin/hidden')).posts || [];
      }
      renderAdmin();
    } catch (e) {
      if (e.message.indexOf('管理员') !== -1 || e.message.indexOf('口令') !== -1) {
        renderAdminLogin(e.message);
      } else {
        const panel = $('#adminPanel');
        if (panel) panel.innerHTML = '<div class="notice notice--error">' + esc(e.message) + '</div>';
      }
    }
  }

  function renderAdminNav() {
    const nav = $('#adminNav');
    if (!nav) return;
    const tabs = [
      ['overview', '概览', 'grid'],
      ['users', '用户管理', 'users'],
      ['posts', '投稿管理', 'inbox'],
      ['reports', '举报处理', 'flag'],
      ['audit', '审计日志', 'clock'],
    ];
    nav.innerHTML = tabs.map(function (t) {
      return '<button type="button" class="admin-nav__item' +
        (state.adminTab === t[0] ? ' is-active' : '') + '" data-admin-tab="' + t[0] + '">' +
        icon(t[2]) + '<span>' + t[1] + '</span></button>';
    }).join('');
    $$('[data-admin-tab]', nav).forEach(function (btn) {
      btn.addEventListener('click', function () {
        state.adminTab = btn.dataset.adminTab;
        renderAdminNav();
        loadAdmin();
      });
    });
  }

  // AI 引擎信息只在后台显示，前台页面不暴露模型名与规则库规模
  function renderEngineStatus() {
    const h = state.health;
    if (!h) return '';
    const mode = h.llm
      ? '<span class="status-dot status-dot--on"></span>模型模式 · <strong>' + esc(h.model) + '</strong>'
      : '<span class="status-dot status-dot--off"></span>离线规则引擎（未配置模型）';
    return (
      '<div class="engine-status">' +
      '<div class="engine-status__row">' +
      '<span class="engine-status__label">AI 引擎</span>' +
      '<span class="engine-status__value">' + mode + '</span>' +
      '</div>' +
      '<div class="engine-status__row">' +
      '<span class="engine-status__label">规则库</span>' +
      '<span class="engine-status__value mono">' + h.rules + ' 条</span>' +
      '</div>' +
      '<div class="engine-status__row">' +
      '<span class="engine-status__label">板块 / 类型</span>' +
      '<span class="engine-status__value mono">' + h.boards + ' / ' + h.kinds + '</span>' +
      '</div>' +
      '</div>'
    );
  }

  function renderAdminReports() {
    const panel = $('#adminPanel');
    const data = state.admin || { reports: [], stats: {} };
    const stats = data.stats || {};
    const reports = data.reports || [];
    const hidden = state.adminHidden || [];

    let html =
      '<section class="block">' +
      '<div class="block__head"><span class="block__no">A</span>' +
      '<h3 class="block__title">管理后台</h3>' +
      '<span class="block__note">待处理举报 ' + reports.length + ' 条</span></div>' +
      renderEngineStatus() +
      '<div class="admin-stats">' +
      '<span class="field-chip"><span class="field-chip__label">待处理</span>' +
      '<span class="field-chip__value mono">' + (stats.open || 0) + '</span></span>' +
      '<span class="field-chip"><span class="field-chip__label">已隐藏帖子</span>' +
      '<span class="field-chip__value mono">' + (stats.hidden_posts || 0) + '</span></span>' +
      '<span class="field-chip"><span class="field-chip__label">已处理</span>' +
      '<span class="field-chip__value mono">' + (stats.resolved || 0) + '</span></span>' +
      '<span class="field-chip"><span class="field-chip__label">已驳回</span>' +
      '<span class="field-chip__value mono">' + (stats.dismissed || 0) + '</span></span>' +
      '<button class="btn btn--ghost btn--sm" type="button" id="adminLogout" style="margin-left:auto">退出</button>' +
      '</div>';

    if (!reports.length) {
      html += '<p class="empty-note" style="margin-top:var(--s4)">目前没有待处理的举报。</p>';
    } else {
      html += '<div class="report-list">';
      reports.forEach(function (r) {
        html +=
          '<article class="report-card" data-report="' + r.id + '">' +
          '<div class="report-card__head">' +
          '<span class="tag">' + esc(boardName(r.p_board)) + '</span>' +
          '<span class="badge badge--risk-high">' + esc(r.reason) + '</span>' +
          '<span class="mono report-card__time">' + fmtTime(r.created_at) + '</span>' +
          '<span class="report-card__count">该帖累计被举报 ' + r.post_report_count + ' 次</span>' +
          '</div>' +
          '<p class="report-card__post">' + esc(r.p_title ? r.p_title + '｜' : '') + esc(r.p_content) + '</p>' +
          (r.detail ? '<p class="report-card__detail">举报说明：' + esc(r.detail) + '</p>' : '') +
          '<div class="report-card__actions">' +
          '<a class="btn btn--sm btn--ghost" href="#/p/' + r.post_id + '">查看帖子</a>' +
          '<button class="btn btn--sm" type="button" data-admin-act="hide" data-id="' + r.id + '">' +
          icon('eye') + '<span>隐藏帖子</span></button>' +
          '<button class="btn btn--sm btn--ghost" type="button" data-admin-act="dismiss" data-id="' + r.id + '">' +
          '<span>驳回举报</span></button>' +
          '</div></article>';
      });
      html += '</div>';
    }
    html += '</section>';

    html +=
      '<section class="block">' +
      '<div class="block__head"><span class="block__no">B</span>' +
      '<h3 class="block__title">已隐藏的投稿</h3>' +
      '<span class="block__note">' + hidden.length + ' 条</span></div>';
    if (!hidden.length) {
      html += '<p class="empty-note">暂无被隐藏的投稿。</p>';
    } else {
      html += '<div class="report-list">';
      hidden.forEach(function (p) {
        html +=
          '<article class="report-card">' +
          '<div class="report-card__head">' +
          '<span class="tag">' + esc(boardName(p.board)) + '</span>' +
          '<span class="mono report-card__time">' + fmtTime(p.created_at) + '</span>' +
          '</div>' +
          '<p class="report-card__post">' + esc(p.title ? p.title + '｜' : '') + esc(p.content) + '</p>' +
          '<div class="report-card__actions">' +
          '<button class="btn btn--sm" type="button" data-admin-restore="' + p.id + '">' +
          icon('refresh') + '<span>恢复显示</span></button>' +
          '</div></article>';
      });
      html += '</div>';
    }
    html += '</section>';

    panel.innerHTML = html;

    const logout = $('#adminLogout');
    if (logout) {
      logout.addEventListener('click', logoutUser);
    }
    $$('[data-admin-act]', panel).forEach(function (btn) {
      btn.addEventListener('click', async function () {
        btn.disabled = true;
        try {
          await adminApi('/api/admin/reports/' + btn.dataset.id + '/resolve', {
            method: 'POST',
            body: { action: btn.dataset.adminAct },
          });
          toast(btn.dataset.adminAct === 'hide' ? '帖子已隐藏' : '举报已驳回');
          await loadAdmin();
          loadFeed();
          loadBoards();
        } catch (e) {
          toast(e.message);
          btn.disabled = false;
        }
      });
    });
    $$('[data-admin-restore]', panel).forEach(function (btn) {
      btn.addEventListener('click', async function () {
        btn.disabled = true;
        try {
          await adminApi('/api/admin/posts/' + btn.dataset.adminRestore + '/restore', { method: 'POST' });
          toast('帖子已恢复显示');
          await loadAdmin();
          loadFeed();
          loadBoards();
        } catch (e) {
          toast(e.message);
          btn.disabled = false;
        }
      });
    });
  }

  function renderAdmin() {
    const panel = $('#adminPanel');
    if (!panel) return;
    if (state.adminTab === 'reports') {
      renderAdminReports();
      return;
    }
    if (state.adminTab === 'users') {
      renderAdminUsers(panel);
      return;
    }
    if (state.adminTab === 'posts') {
      renderAdminPosts(panel);
      return;
    }
    if (state.adminTab === 'audit') {
      renderAdminAudit(panel);
      return;
    }
    renderAdminOverview(panel);
  }

  function adminHeader(no, title, note, body) {
    return '<section class="block">' +
      '<div class="block__head"><span class="block__no">' + no + '</span>' +
      '<h3 class="block__title">' + esc(title) + '</h3>' +
      '<span class="block__note">' + esc(note) + '</span></div>' + body + '</section>';
  }

  function renderAdminOverview(panel) {
    const d = state.adminData.overview || {};
    const posts = d.posts || {};
    const reports = d.reports || {};
    const users = d.users || {};
    const daily = d.daily_posts || [];
    const max = Math.max(1, daily.reduce(function (m, x) { return Math.max(m, x.count || 0); }, 0));
    const bars = daily.length
      ? '<div class="daily-bars">' + daily.map(function (x) {
          return '<div class="daily-bar" title="' + esc(x.day) + '：' + x.count + ' 条">' +
            '<span class="daily-bar__fill" style="height:' + Math.max(6, Math.round(x.count / max * 100)) + '%"></span>' +
            '<small>' + esc(x.day.slice(5)) + '</small></div>';
        }).join('') + '</div>'
      : '<p class="empty-note">最近 7 天没有新投稿。</p>';

    const body =
      renderEngineStatus() +
      '<div class="admin-stats">' +
      '<span class="field-chip"><span class="field-chip__label">投稿总数</span>' +
      '<span class="field-chip__value mono">' + ((posts.open || 0) + (posts.closed || 0) + (posts.hidden || 0)) + '</span></span>' +
      '<span class="field-chip"><span class="field-chip__label">进行中</span>' +
      '<span class="field-chip__value mono">' + (posts.open || 0) + '</span></span>' +
      '<span class="field-chip"><span class="field-chip__label">用户</span>' +
      '<span class="field-chip__value mono">' + (users.total || 0) + '</span></span>' +
      '<span class="field-chip"><span class="field-chip__label">待处理举报</span>' +
      '<span class="field-chip__value mono">' + (reports.open || 0) + '</span></span>' +
      '</div>' +
      '<h4 class="admin-subtitle">近 7 天投稿</h4>' + bars;
    panel.innerHTML = adminHeader('A', '站点概览', '数据每页重新读取', body);
  }

  function renderAdminUsers(panel) {
    const d = state.adminData.users || {};
    const users = d.users || [];
    const stats = d.stats || {};
    let body =
      '<div class="admin-stats">' +
      '<span class="field-chip"><span class="field-chip__label">全部账号</span>' +
      '<span class="field-chip__value mono">' + (stats.total || 0) + '</span></span>' +
      '<span class="field-chip"><span class="field-chip__label">正常</span>' +
      '<span class="field-chip__value mono">' + (stats.active || 0) + '</span></span>' +
      '<span class="field-chip"><span class="field-chip__label">管理员</span>' +
      '<span class="field-chip__value mono">' + (stats.admins || 0) + '</span></span>' +
      '<span class="field-chip"><span class="field-chip__label">7 天新增</span>' +
      '<span class="field-chip__value mono">' + (stats.new_7d || 0) + '</span></span>' +
      '</div>';
    if (!users.length) {
      body += '<p class="empty-note">暂时没有用户。用户注册后会显示在这里。</p>';
    } else {
      body += '<div class="admin-table-wrap"><table class="admin-table"><thead><tr>' +
        '<th>用户</th><th>角色</th><th>状态</th><th>内容</th><th>最近登录</th><th>操作</th>' +
        '</tr></thead><tbody>';
      users.forEach(function (u) {
        body += '<tr>' +
          '<td><strong>' + esc(u.nickname) + '</strong><br><small class="mono">@' + esc(u.username) + '</small></td>' +
          '<td><span class="badge' + (u.role === 'admin' ? ' badge--risk-high' : '') + '">' +
          (u.role === 'admin' ? '管理员' : '普通用户') + '</span></td>' +
          '<td>' + esc(u.status === 'active' ? '正常' : '已停用') + '</td>' +
          '<td class="mono">' + (u.post_count || 0) + ' / ' + (u.comment_count || 0) + '</td>' +
          '<td class="mono">' + fmtTime(u.last_login_at) + '</td>' +
          '<td class="admin-table__actions">' +
          '<button class="btn btn--ghost btn--sm" type="button" data-user-act="role" data-id="' + u.id + '" data-value="' +
          (u.role === 'admin' ? 'user' : 'admin') + '">' + (u.role === 'admin' ? '取消管理' : '设为管理') + '</button>' +
          '<button class="btn btn--ghost btn--sm" type="button" data-user-act="status" data-id="' + u.id + '" data-value="' +
          (u.status === 'active' ? 'disabled' : 'active') + '">' + (u.status === 'active' ? '停用' : '启用') + '</button>' +
          '<button class="btn btn--ghost btn--sm" type="button" data-user-act="nickname" data-id="' + u.id + '">改昵称</button>' +
          '</td></tr>';
      });
      body += '</tbody></table></div>';
    }
    panel.innerHTML = adminHeader('B', '用户管理', users.length + ' 个账号', body);
    bindAdminUserActions(panel);
  }

  function bindAdminUserActions(panel) {
    $$('[data-user-act]', panel).forEach(function (btn) {
      btn.addEventListener('click', async function () {
        let value = btn.dataset.value || '';
        if (btn.dataset.userAct === 'nickname') {
          value = window.prompt('新的昵称', btn.closest('tr').querySelector('strong').textContent) || '';
          if (!value) return;
        }
        btn.disabled = true;
        try {
          await adminApi('/api/admin/users/' + btn.dataset.id, {
            method: 'POST',
            body: { action: btn.dataset.userAct, value: value },
          });
          toast('用户已更新');
          await loadAdmin();
        } catch (e) {
          toast(e.message);
          btn.disabled = false;
        }
      });
    });
  }

  function renderAdminPosts(panel) {
    const d = state.adminData.posts || {};
    const posts = d.posts || [];
    const counts = d.counts || {};
    let body =
      '<div class="admin-stats">' +
      '<span class="field-chip"><span class="field-chip__label">进行中</span>' +
      '<span class="field-chip__value mono">' + (counts.open || 0) + '</span></span>' +
      '<span class="field-chip"><span class="field-chip__label">已完结</span>' +
      '<span class="field-chip__value mono">' + (counts.closed || 0) + '</span></span>' +
      '<span class="field-chip"><span class="field-chip__label">已隐藏</span>' +
      '<span class="field-chip__value mono">' + (counts.hidden || 0) + '</span></span>' +
      '</div>';
    if (!posts.length) {
      body += '<p class="empty-note">没有投稿。</p>';
    } else {
      body += '<div class="admin-table-wrap"><table class="admin-table"><thead><tr>' +
        '<th>ID</th><th>板块 / 类型</th><th>内容</th><th>发布者</th><th>状态</th><th>时间</th><th>操作</th>' +
        '</tr></thead><tbody>';
      posts.forEach(function (p) {
        const summary = p.title ? p.title + '｜' + p.content : p.content;
        body += '<tr>' +
          '<td class="mono">#' + p.id + '</td>' +
          '<td>' + esc(boardName(p.board)) + '<br><small>' + esc(p.kind_label || kindLabel(p.kind) || '—') + '</small></td>' +
          '<td class="admin-table__content">' + esc(summary.length > 80 ? summary.slice(0, 80) + '…' : summary) + '</td>' +
          '<td>' + esc(p.user_nickname || '匿名') + '</td>' +
          '<td>' + esc(p.status === 'open' ? '进行中' : (p.status === 'closed' ? '已完结' : '已隐藏')) + '</td>' +
          '<td class="mono">' + fmtTime(p.created_at) + '</td>' +
          '<td class="admin-table__actions">' +
          '<a class="btn btn--ghost btn--sm" href="#/p/' + p.id + '">查看</a>' +
          ['open', 'closed', 'hidden'].map(function (s) {
            return '<button class="btn btn--ghost btn--sm" type="button" data-post-status="' + s + '" data-id="' + p.id + '"' +
              (p.status === s ? ' disabled' : '') + '>' +
              (s === 'open' ? '恢复' : (s === 'closed' ? '完结' : '隐藏')) + '</button>';
          }).join('') +
          '</td></tr>';
      });
      body += '</tbody></table></div>';
    }
    panel.innerHTML = adminHeader('C', '投稿管理', posts.length + ' 条投稿', body);
    $$('[data-post-status]', panel).forEach(function (btn) {
      btn.addEventListener('click', async function () {
        btn.disabled = true;
        try {
          await adminApi('/api/admin/posts/' + btn.dataset.id + '/status', {
            method: 'POST',
            body: { status: btn.dataset.postStatus },
          });
          toast('状态已更新');
          await loadAdmin();
          loadFeed();
        } catch (e) {
          toast(e.message);
          btn.disabled = false;
        }
      });
    });
  }

  function renderAdminAudit(panel) {
    const logs = (state.adminData.audit || {}).logs || [];
    let body;
    if (!logs.length) {
      body = '<p class="empty-note">暂无操作记录。</p>';
    } else {
      body = '<div class="audit-list">' + logs.map(function (l) {
        return '<div class="audit-row">' +
          '<span class="mono audit-row__time">' + fmtTime(l.created_at) + '</span>' +
          '<strong>' + esc(l.actor_name || '系统') + '</strong>' +
          '<span class="badge">' + esc(l.action) + '</span>' +
          '<span class="audit-row__detail">' + esc(l.detail || (l.target_type + ' #' + l.target_id)) + '</span>' +
          '</div>';
      }).join('') + '</div>';
    }
    panel.innerHTML = adminHeader('D', '审计日志', logs.length + ' 条记录', body);
  }

  // ------------------------------------------------------------ 路由

  function route() {
    const hash = location.hash || '#/';
    const m = hash.match(/^#\/p\/(\d+)/);
    $('#viewList').hidden = true;
    $('#viewDetail').hidden = true;
    $('#viewAdmin').hidden = true;
    $('#viewMe').hidden = true;

    if (m) {
      $('#viewDetail').hidden = false;
      window.scrollTo({ top: 0, behavior: 'instant' in window ? 'instant' : 'auto' });
      loadDetail(Number(m[1]));
    } else if (hash.indexOf('#/admin') === 0) {
      $('#viewAdmin').hidden = false;
      window.scrollTo({ top: 0, behavior: 'instant' in window ? 'instant' : 'auto' });
      loadAdmin();
    } else if (hash.indexOf('#/me') === 0) {
      $('#viewMe').hidden = false;
      window.scrollTo({ top: 0, behavior: 'instant' in window ? 'instant' : 'auto' });
      loadMe();
    } else {
      $('#viewList').hidden = false;
      state.current = null;
      loadFeed();
    }
  }

  // ------------------------------------------------------------ 启动

  function registerSW() {
    if ('serviceWorker' in navigator) {
      window.addEventListener('load', function () {
        navigator.serviceWorker.register('/sw.js').catch(function () { /* 忽略 */ });
      });
    }
  }

  document.addEventListener('DOMContentLoaded', async function () {
    bindComposer();
    bindAuthUI();
    $('#backBtn').addEventListener('click', function () { location.hash = '#/'; });
    $('#adminBackBtn').addEventListener('click', function () { location.hash = '#/'; });
    $('#meBackBtn').addEventListener('click', function () { location.hash = '#/'; });
    window.addEventListener('hashchange', route);
    await loadBoards();
    loadHealth();
    await loadAuth();
    route();
    registerSW();
  });
})();
