const api = require('../../utils/api.js');
const util = require('../../utils/util.js');

const BOARD_NAMES = {
  dispute: '纠纷庭',
  lostfound: '失物招领',
  carpool: '拼车',
  hangout: '约玩组局',
  proxy: '代课代跑',
  job: '兼职',
};

const KIND_COLORS = {
  lost: 'red',
  found: 'green',
  carpool: 'blue',
  hangout: 'violet',
  proxy: 'amber',
  job: 'green',
  jobseek: 'red',
};

Page({
  data: {
    hasToken: false,
    loading: false,
    loggingIn: false,
    error: '',
    errorRaw: '',
    user: null,
    counts: { posts: 0, comments: 0 },
    posts: [],
    avatarChar: '我',
  },

  onLoad(options) {
    this.fromCompose = !!(options && options.from === 'compose');
  },

  onShow() {
    wx.hideLoading();
    const token = api.getToken();
    this.setData({ hasToken: !!token });
    if (token) this.loadMe();
  },

  onPullDownRefresh() {
    const done = () => wx.stopPullDownRefresh();
    if (!api.getToken()) return done();
    this.loadMe().then(done, done);
  },

  loadMe() {
    this.setData({ loading: true, error: '', errorRaw: '' });
    return Promise.all([
      api.request('/api/me'),
      api.request('/api/me/posts?limit=100'),
    ]).then((results) => {
      const me = results[0] || {};
      const mine = results[1] || {};
      const user = me.user || null;
      api.setAuth(api.getToken(), user);
      const nickname = (user && user.nickname) || '我';
      this.setData({
        loading: false,
        hasToken: true,
        user,
        counts: me.counts || { posts: 0, comments: 0 },
        posts: (mine.posts || []).map((p) => this.decoratePost(p)),
        avatarChar: nickname.slice(0, 1),
      });
    }).catch((err) => {
      if (err && err.status === 401) {
        api.clearAuth();
        this.setData({
          loading: false,
          hasToken: false,
          user: null,
          posts: [],
          error: '',
        });
        return;
      }
      this.setData({
        loading: false,
        error: (err && err.detail) || '加载失败，请稍后重试',
        errorRaw: api.debugText(err, '加载我的信息'),
      });
    });
  },

  decoratePost(p) {
    const closed = p.status === 'closed';
    const kindLabel = p.kind
      ? (util.KIND_LABELS[p.kind] || p.kind)
      : (BOARD_NAMES[p.board] || p.board);
    const color = p.kind ? (KIND_COLORS[p.kind] || 'ink') : 'ink';
    return {
      id: p.id,
      kindLabel,
      kindClass: 'k-' + color,
      content: p.content || '',
      timeText: util.formatTime(p.created_at),
      closed,
    };
  },

  login() {
    if (this.data.loggingIn) return;
    this.setData({ loggingIn: true });
    wx.login({
      success: (res) => {
        if (!res.code) {
          this.setData({ loggingIn: false });
          wx.showToast({ title: '微信登录失败，请重试', icon: 'none' });
          return;
        }
        api.request('/api/auth/wx-mini-login', {
          method: 'POST',
          auth: false,
          timeout: 30000,
          data: { code: res.code, author_key: api.getAuthorKey() },
        }).then((data) => {
          api.setAuth(data.token, data.user);
          this.setData({ loggingIn: false, hasToken: true });
          const claimed = data.claimed_posts || 0;
          wx.showToast({
            title: claimed > 0 ? '登录成功，已认领 ' + claimed + ' 条投稿' : '登录成功',
            icon: 'success',
          });
          if (this.fromCompose) {
            this.fromCompose = false;
            setTimeout(() => {
              const pages = getCurrentPages();
              if (pages.length > 1) wx.navigateBack();
              else wx.reLaunch({ url: '/pages/index/index' });
            }, 700);
            return;
          }
          this.loadMe();
        }).catch((err) => {
          this.setData({ loggingIn: false });
          api.showError(err);
        });
      },
      fail: () => {
        this.setData({ loggingIn: false });
        wx.showToast({ title: '微信登录失败，请重试', icon: 'none' });
      },
    });
  },

  logout() {
    api.request('/api/auth/logout', { method: 'POST' }).then(() => {
      this.finishLogout();
    }).catch(() => {
      this.finishLogout();
    });
  },

  finishLogout() {
    api.clearAuth();
    this.setData({
      hasToken: false,
      user: null,
      counts: { posts: 0, comments: 0 },
      posts: [],
      error: '',
      avatarChar: '我',
    });
    wx.showToast({ title: '已退出登录', icon: 'success' });
  },

  retry() {
    if (api.getToken()) this.loadMe();
  },

  copyDiagnostics() {
    const text = this.data.errorRaw || this.data.error || '';
    if (!text) return;
    wx.setClipboardData({ data: text });
  },

  goPost(e) {
    const id = e.currentTarget.dataset.id;
    wx.navigateTo({ url: '/pages/post/detail?id=' + id });
  },

  goCompose() {
    wx.navigateTo({ url: '/pages/post/compose' });
  },

  goHome() {
    const pages = getCurrentPages();
    if (pages.length > 1) {
      wx.navigateBack();
    } else {
      wx.reLaunch({ url: '/pages/index/index' });
    }
  },

  onShareAppMessage() {
    return { title: '校园墙 · 我的', path: '/pages/index/index' };
  },
});
