const api = require('../../utils/api.js');
const util = require('../../utils/util.js');

const PAGE_SIZE = 10;

Page({
  data: {
    boards: [],
    totalCount: 0,
    activeBoard: '',
    activeBoardName: '全部',
    kinds: [],
    activeKind: '',
    keywordInput: '',
    keyword: '',
    allPosts: [],
    posts: [],
    total: 0,
    listTitle: '全部投稿',
    visibleCount: PAGE_SIZE,
    hasMore: false,
    loading: true,
    error: '',
    errorRaw: '',
    hasToken: false,
    composerBoard: { name: '纠纷庭', shortChar: '纠', hint: '' },
  },

  onLoad() {
    this.fieldDefs = {};
    this.loadBoards();
  },

  onShow() {
    wx.hideLoading();
    this.setData({ hasToken: !!api.getToken() });
    if (this.boardsLoaded) this.loadBoards(true);
    this.startPolling();
  },

  onHide() {
    this.stopPolling();
  },

  onUnload() {
    this.stopPolling();
  },

  onPullDownRefresh() {
    const done = () => wx.stopPullDownRefresh();
    this.loadBoards(true).then(done, done);
  },

  /** 与网页端共用同一后端数据库：停留首页时每 15 秒静默同步一次 */
  startPolling() {
    this.stopPolling();
    this.pollTimer = setInterval(() => {
      if (this.boardsLoaded) this.loadBoards(true);
    }, 15000);
  },

  stopPolling() {
    if (this.pollTimer) {
      clearInterval(this.pollTimer);
      this.pollTimer = null;
    }
  },

  onReachBottom() {
    this.showMore();
  },

  loadBoards(silent) {
    return api.fetchBoards(!!silent).then((data) => {
      const boards = util.decorateBoards(data.boards, data.counts || {});
      this.fieldDefs = util.buildFieldDefs(data.boards);
      this.boardsLoaded = true;
      const totalCount = boards.reduce((sum, b) => sum + (b.count || 0), 0);
      const active = boards.find((b) => b.key === this.data.activeBoard) || null;
      this.setData({ boards, totalCount });
      this.updateComposer(active);
      return this.loadPosts(!!silent);
    }).catch((err) => {
      if (silent) return;
      this.setData({
        loading: false,
        error: (err && err.detail) || '加载失败，请下拉重试',
        errorRaw: api.debugText(err, '加载板块'),
      });
    });
  },

  updateComposer(activeBoard) {
    const boards = this.data.boards || [];
    const board = activeBoard || boards.find((b) => b.key === 'dispute') || boards[0];
    if (!board) return;
    const kind = (board.kinds || [])[0] || null;
    this.setData({
      composerBoard: {
        key: board.key,
        name: board.name,
        shortChar: board.shortChar,
        hint: (kind && kind.hint) || board.hint || '',
      },
    });
  },

  loadPosts(silent) {
    const params = { limit: 100 };
    if (this.data.activeBoard) params.board = this.data.activeBoard;
    if (this.data.activeKind) params.kind = this.data.activeKind;
    if (this.data.keyword) params.keyword = this.data.keyword;
    const query = Object.keys(params).map((k) => k + '=' + encodeURIComponent(params[k])).join('&');

    if (!silent) this.setData({ loading: true, error: '', errorRaw: '' });
    return api.request('/api/posts?' + query).then((res) => {
      const list = (res.posts || []).map((p) => this.decoratePost(p));
      const visibleCount = Math.max(PAGE_SIZE, this.data.visibleCount || PAGE_SIZE);
      this.setData({
        allPosts: list,
        total: list.length,
        visibleCount,
        posts: list.slice(0, visibleCount),
        hasMore: list.length > visibleCount,
        loading: false,
        error: '',
        errorRaw: '',
      });
    }).catch((err) => {
      if (silent) return;
      this.setData({
        loading: false,
        error: (err && err.detail) || '加载失败，请稍后重试',
        errorRaw: api.debugText(err, '加载投稿列表'),
      });
    });
  },

  decoratePost(p) {
    const level = (p.risk && p.risk.level) || 'none';
    const attachments = p.attachments || [];
    return {
      id: p.id,
      board: p.board,
      kind: p.kind,
      kindLabel: p.kind_label || p.board_name || '',
      kindClass: 'k-' + (p.kind_color || 'ink'),
      barClass: 'bar-' + (p.kind_color || 'ink'),
      title: p.title || '',
      content: p.content || '',
      timeText: util.formatTime(p.created_at),
      statusClosed: p.status === 'closed',
      riskText: util.RISK_LEVEL_TEXT[level] || '',
      riskClass: level === 'high' ? 'risk-high' : (level === 'medium' ? 'risk-medium' : 'risk-low'),
      commentCount: p.comment_count || 0,
      matchCount: p.match_count || 0,
      hasContact: !!p.has_contact,
      imageCount: attachments.filter((a) => a.is_image).length,
      fileCount: attachments.filter((a) => !a.is_image).length,
    };
  },

  selectBoard(e) {
    const key = e.currentTarget.dataset.key || '';
    if (key === this.data.activeBoard) return;
    const board = this.data.boards.find((b) => b.key === key) || null;
    this.setData({
      activeBoard: key,
      activeBoardName: board ? board.name : '全部',
      kinds: board ? board.kinds : [],
      activeKind: '',
    });
    this.updateComposer(board);
    this.loadPosts();
  },

  selectKind(e) {
    const key = e.currentTarget.dataset.key || '';
    this.setData({ activeKind: key });
    this.loadPosts();
  },

  onKeywordInput(e) {
    this.setData({ keywordInput: e.detail.value });
  },

  doSearch() {
    this.setData({ keyword: this.data.keywordInput.trim() });
    this.loadPosts();
  },

  clearKeyword() {
    this.setData({ keywordInput: '', keyword: '' });
    this.loadPosts();
  },

  showMore() {
    if (!this.data.hasMore) return;
    const visibleCount = this.data.visibleCount + PAGE_SIZE;
    this.setData({
      visibleCount,
      posts: this.data.allPosts.slice(0, visibleCount),
      hasMore: this.data.allPosts.length > visibleCount,
    });
  },

  goDetail(e) {
    const id = e.currentTarget.dataset.id;
    wx.navigateTo({ url: '/pages/post/detail?id=' + id });
  },

  goCompose(e) {
    const boardKey = (e && e.currentTarget && e.currentTarget.dataset && e.currentTarget.dataset.board) || '';
    let url = '/pages/post/compose';
    if (boardKey) {
      url += '?board=' + boardKey;
    } else if (this.data.activeBoard) {
      url += '?board=' + this.data.activeBoard;
      if (this.data.activeKind) url += '&kind=' + this.data.activeKind;
    }
    wx.navigateTo({ url });
  },

  goMe() {
    wx.navigateTo({ url: '/pages/me/index' });
  },

  retry() {
    this.setData({ loading: true, error: '', errorRaw: '' });
    this.loadBoards();
  },

  copyDiagnostics() {
    const text = this.data.errorRaw || this.data.error || '';
    if (!text) return;
    wx.setClipboardData({ data: text });
  },

  onShareAppMessage() {
    return {
      title: '校园墙 · 失物招领 / 拼车 / 兼职 / 纠纷庭',
      path: '/pages/index/index',
    };
  },
});
