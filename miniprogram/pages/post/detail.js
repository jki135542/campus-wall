const api = require('../../utils/api.js');
const util = require('../../utils/util.js');
const assets = require('../../utils/assets.js');

const MAX_ATTACHMENTS = 4;

const CLUSTER_SIDE = {
  support: '支持',
  oppose: '反对',
  fact: '补充事实',
  party: '当事人',
  neutral: '其他',
};

const CRED_CLASS = {
  verified: 'cred-verified',
  unilateral: 'cred-unilateral',
  emotional: 'cred-emotional',
};

Page({
  data: {
    id: 0,
    loading: true,
    error: '',
    errorRaw: '',
    post: null,
    fields: [],
    riskFlags: [],
    riskLevel: 'none',
    riskLevelText: '',
    riskLevelClass: 'risk-low',
    images: [],
    files: [],
    isDispute: false,
    analyses: [],
    analysisIndex: 0,
    currentAnalysis: null,
    comments: [],
    clusters: [],
    votes: null,
    matches: [],
    disclaimer: '',
    // 联系方式
    contactRevealed: false,
    contactValue: '',
    contactViews: 0,
    requestModal: false,
    requestNote: '',
    requestSubmitting: false,
    // 举报
    reportOpen: false,
    reportReason: '垃圾广告',
    reportDetail: '',
    reportReasons: ['垃圾广告', '人身攻击', '泄露隐私', '虚假信息', '其他'],
    reportSubmitting: false,
    // 评论
    commentText: '',
    commentCharCount: 0,
    commentStance: 'neutral',
    commentStances: [
      { key: 'neutral', label: '留言' },
      { key: 'support', label: '支持' },
      { key: 'oppose', label: '反对' },
      { key: 'fact', label: '补充事实' },
      { key: 'party', label: '我是当事人' },
    ],
    commentAttachments: [],
    commentRemaining: MAX_ATTACHMENTS,
    commentSubmitting: false,
    // 分析卡折叠状态（默认展开第一块）
    openSections: {
      facts: true,
      cred: false,
      rules: false,
      other: false,
      conclusion: false,
    },
    // 其他
    actionBusy: false,
    reanalyzing: false,
    refreshingMatches: false,
  },

  onLoad(options) {
    const id = Number((options && options.id) || 0);
    this.setData({ id });
  },

  onShow() {
    wx.hideLoading();
    if (this.data.id) this.loadDetail();
  },

  onPullDownRefresh() {
    const done = () => wx.stopPullDownRefresh();
    this.loadDetail().then(done, done);
  },

  loadDetail(extra) {
    return api.request('/api/posts/' + this.data.id).then((det) => {
      this.applyDetail(det, extra || {});
    }).catch((err) => {
      this.setData({
        loading: false,
        error: (err && err.detail) || '加载失败，请稍后重试',
        errorRaw: api.debugText(err, '加载帖子详情'),
      });
    });
  },

  applyDetail(det, extra) {
    const post = det.post || {};
    const board = det.board || { kinds: [] };
    const kind = det.kind || null;

    // 结构化字段（按类型字段表顺序显示，空值不显示）
    let defs = (kind && kind.fields) || [];
    if (!defs.length) {
      const kd = (board.kinds || []).find((k) => k.key === post.kind) ||
        ((board.kinds || []).length === 1 ? board.kinds[0] : null);
      defs = (kd && kd.fields) || [];
    }
    const postFields = post.fields || {};
    const fields = [];
    defs.forEach((d) => {
      const v = postFields[d.key];
      if (v !== undefined && v !== null && String(v).trim() !== '') {
        fields.push({ label: d.label, value: String(v) });
      }
    });

    const risk = post.risk || { level: 'none', flags: [] };
    const riskFlags = (risk.flags || []).map((f) => ({
      title: f.title || '风险提示',
      detail: f.detail || '',
      advice: f.advice || '',
      level: f.level || 'low',
      levelText: util.RISK_LEVEL_TEXT[f.level || 'low'] || '',
      levelClass: 'risk-' + (f.level || 'low'),
    }));
    const riskLevel = risk.level || 'none';
    const riskLevelClass = riskLevel === 'high' ? 'risk-high' : (riskLevel === 'medium' ? 'risk-medium' : 'risk-low');

    const att = util.splitAttachments(post.attachments);

    const analyses = (det.analyses || []).map((a) => this.buildAnalysisView(a));
    let analysisIndex = 0;
    const prev = this.data.currentAnalysis;
    if (!extra.preferLatest && prev && prev.version) {
      const idx = analyses.findIndex((a) => a.version === prev.version);
      if (idx >= 0) analysisIndex = idx;
    }

    const comments = (det.comments || []).map((c) => this.buildCommentView(c));
    const clusters = (det.clusters || []).map((c) => ({
      side: c.side,
      label: c.label,
      count: c.count,
      sideLabel: CLUSTER_SIDE[c.side] || c.side || '',
      sideClass: 'cl-' + (c.side || 'neutral'),
    }));
    const matches = (det.matches || []).map((m) => this.buildMatchView(m));

    const state = post.contact_state || 'none';
    const keepRevealed = this.data.contactRevealed && (state === 'approved' || state === 'mine') &&
      this.data.contactValue;
    const decoratedPost = Object.assign({}, post, {
      kindClass: 'k-' + (post.kind_color || 'ink'),
      statusClosed: post.status === 'closed',
      statusText: post.status === 'closed' ? '已完结' : '',
      can_reopen: !!post.can_reopen,
      canToggleClose: post.status === 'closed' ? !!post.can_reopen : !!post.can_manage,
      timeText: util.formatTime(post.created_at),
      pendingRequests: (post.pending_contact_requests || []).map((r) => ({
        id: r.id,
        note: r.note || '',
        timeText: util.formatTime(r.created_at),
      })),
      myRequestNote: (post.my_request && post.my_request.note) || '',
    });

    this.setData({
      loading: false,
      error: '',
      errorRaw: '',
      post: decoratedPost,
      fields,
      riskFlags,
      riskLevel,
      riskLevelText: util.RISK_LEVEL_TEXT[riskLevel] || '提示',
      riskLevelClass,
      images: att.images,
      files: att.files,
      isDispute: post.board === 'dispute',
      analyses,
      analysisIndex,
      currentAnalysis: analyses[analysisIndex] || null,
      comments,
      clusters,
      votes: det.votes || null,
      matches,
      disclaimer: det.disclaimer || '',
      contactRevealed: !!keepRevealed,
      contactValue: keepRevealed ? this.data.contactValue : '',
      contactViews: post.contact_views || 0,
    });
  },

  buildAnalysisView(a) {
    const facts = a.facts || {};
    const factsRows = [];
    const summaryText = facts.summary ? String(facts.summary).trim() : '';
    const map = [
      ['time', '时间'],
      ['place', '地点'],
      ['action', '行为'],
      ['result', '后果'],
    ];
    map.forEach((pair) => {
      const v = facts[pair[0]];
      if (v && String(v).trim()) factsRows.push({ label: pair[1], value: String(v) });
    });

    const credibility = (a.credibility || []).map((c) => ({
      claim: c.claim || '',
      note: c.note || '',
      levelLabel: util.CRED_LABELS[c.level] || c.level || '未分类',
      levelClass: CRED_CLASS[c.level] || 'cred-unilateral',
    }));

    const rules = (a.rules || []).map((r) => ({
      clause: r.clause || '',
      content: r.content || '',
      reason: r.reason || '',
      matched: !!r.matched,
    }));

    const otherLines = util.splitLines(a.other_side);
    const needLines = util.splitLines(a.need_more);
    const sufficient = a.confidence === 'sufficient';
    const conclusion = sufficient ? (a.conclusion || '') : '';

    return {
      version: a.version,
      summaryText,
      factsRows,
      credibility,
      rules,
      otherLines,
      needLines,
      sufficient,
      confidenceLabel: sufficient ? '信息基本充分' : '信息不足，暂不下结论',
      conclusion,
      scores: a.scores || {},
      sourceLabel: a.source === 'llm' ? '模型分析' : (a.source === 'offline' ? '离线规则引擎' : (a.source || '')),
      triggerLabel: util.TRIGGER_LABELS[a.trigger] || a.trigger || '',
      createdText: util.formatTime(a.created_at),
    };
  },

  buildCommentView(c) {
    const att = util.splitAttachments(c.attachments);
    const stance = c.stance || 'neutral';
    return {
      id: c.id,
      content: c.content || '',
      timeText: util.formatTime(c.created_at),
      stance,
      stanceLabel: util.STANCE_LABELS[stance] || '',
      showStance: stance !== 'neutral',
      stanceClass: 'st-' + stance,
      images: att.images,
      files: att.files,
    };
  },

  buildMatchView(m) {
    const title = m.t_title || String(m.t_content || '').slice(0, 28) || '帖子 #' + m.target_id;
    return {
      targetId: m.target_id,
      title,
      content: m.t_content || '',
      score: (Number(m.score) || 0).toFixed(1),
      kindLabel: util.KIND_LABELS[m.t_kind] || m.t_kind || '',
      reasons: m.reasons || [],
      timeText: util.formatTime(m.t_created_at),
    };
  },

  retry() {
    this.setData({ loading: true, error: '', errorRaw: '' });
    this.loadDetail();
  },

  goBack() {
    const pages = getCurrentPages();
    if (pages.length > 1) {
      wx.navigateBack();
    } else {
      wx.reLaunch({ url: '/pages/index/index' });
    }
  },

  copyDiagnostics() {
    const text = this.data.errorRaw || this.data.error || '';
    if (!text) return;
    wx.setClipboardData({ data: text });
  },

  /* ---------------- 附件预览 ---------------- */
  previewImage(e) {
    const current = e.currentTarget.dataset.src;
    const urls = this.data.images.map((i) => i.fullUrl);
    wx.previewImage({ urls, current });
  },

  previewSingle(e) {
    const src = e.currentTarget.dataset.src;
    if (!src) return;
    wx.previewImage({ urls: [src], current: src });
  },

  openFile(e) {
    const index = e.currentTarget.dataset.index;
    const item = this.data.files[index];
    if (!item) return;
    wx.showLoading({ title: '下载中…', mask: true });
    wx.downloadFile({
      url: item.fullUrl,
      success(res) {
        wx.hideLoading();
        if (res.statusCode !== 200) {
          wx.showToast({ title: '下载失败', icon: 'none' });
          return;
        }
        wx.openDocument({
          filePath: res.tempFilePath,
          showMenu: true,
          fail() {
            wx.showToast({ title: '已下载，但无法直接打开该类型', icon: 'none' });
          },
        });
      },
      fail() {
        wx.hideLoading();
        wx.showModal({
          title: '无法下载附件',
          content: '需要在小程序后台添加 downloadFile 合法域名 https://your-domain.example.com，或复制链接到浏览器打开。',
          confirmText: '复制链接',
          success(r) {
            if (r.confirm) wx.setClipboardData({ data: item.fullUrl });
          },
        });
      },
    });
  },

  /* ---------------- 联系方式 ---------------- */
  openRequestModal() {
    const note = (this.data.post && this.data.post.myRequestNote) || '';
    this.setData({ requestModal: true, requestNote: note });
  },
  closeRequestModal() {
    this.setData({ requestModal: false });
  },
  onRequestNoteInput(e) {
    this.setData({ requestNote: e.detail.value || '' });
  },
  submitContactRequest() {
    if (this.data.requestSubmitting) return;
    const note = (this.data.requestNote || '').trim();
    if (!note) {
      wx.showToast({ title: '请写一句申请说明', icon: 'none' });
      return;
    }
    this.setData({ requestSubmitting: true });
    api.request('/api/posts/' + this.data.id + '/contact/request', {
      method: 'POST',
      data: { note, requester_key: api.getAuthorKey() },
    }).then(() => {
      this.setData({ requestSubmitting: false, requestModal: false });
      wx.showToast({ title: '申请已提交，等待发布人同意', icon: 'none' });
      this.loadDetail();
    }).catch((err) => {
      this.setData({ requestSubmitting: false });
      api.showError(err);
    });
  },
  decideRequest(e) {
    if (this.data.actionBusy) return;
    const requestId = e.currentTarget.dataset.id;
    const action = e.currentTarget.dataset.action;
    this.setData({ actionBusy: true });
    api.request('/api/posts/' + this.data.id + '/contact/requests/' + requestId + '/decide', {
      method: 'POST',
      data: { action },
    }).then(() => {
      this.setData({ actionBusy: false });
      wx.showToast({ title: action === 'approve' ? '已同意' : '已拒绝', icon: 'success' });
      this.loadDetail();
    }).catch((err) => {
      this.setData({ actionBusy: false });
      api.showError(err);
    });
  },
  revealContact() {
    if (this.data.actionBusy) return;
    this.setData({ actionBusy: true });
    api.request('/api/posts/' + this.data.id + '/contact', { method: 'POST' }).then((res) => {
      this.setData({
        actionBusy: false,
        contactRevealed: true,
        contactValue: res.contact || '',
        contactViews: res.views || 0,
      });
    }).catch((err) => {
      this.setData({ actionBusy: false });
      api.showError(err);
    });
  },
  copyContact() {
    if (!this.data.contactValue) return;
    wx.setClipboardData({ data: this.data.contactValue });
  },

  /* ---------------- 帖子操作 ---------------- */
  toggleSection(e) {
    const sec = e.currentTarget.dataset.sec;
    if (!sec) return;
    const openSections = Object.assign({}, this.data.openSections);
    openSections[sec] = !openSections[sec];
    this.setData({ openSections });
  },

  toggleClose() {
    if (this.data.actionBusy || !this.data.post) return;
    const closed = this.data.post.statusClosed;
    if (closed && !this.data.post.can_reopen) {
      wx.showToast({ title: '只有管理员或发帖人可以取消已完结', icon: 'none' });
      return;
    }
    const path = closed ? 'reopen' : 'close';
    this.setData({ actionBusy: true });
    api.request('/api/posts/' + this.data.id + '/' + path, { method: 'POST' }).then(() => {
      this.setData({ actionBusy: false });
      wx.showToast({ title: closed ? '已取消完结' : '已标记为已完结', icon: 'success' });
      this.loadDetail();
    }).catch((err) => {
      this.setData({ actionBusy: false });
      api.showError(err);
    });
  },

  toggleReport() {
    this.setData({ reportOpen: !this.data.reportOpen });
  },
  selectReportReason(e) {
    this.setData({ reportReason: e.currentTarget.dataset.reason });
  },
  onReportDetailInput(e) {
    this.setData({ reportDetail: e.detail.value || '' });
  },
  submitReport() {
    if (this.data.reportSubmitting) return;
    this.setData({ reportSubmitting: true });
    api.request('/api/posts/' + this.data.id + '/report', {
      method: 'POST',
      data: {
        reason: this.data.reportReason,
        detail: (this.data.reportDetail || '').trim(),
        reporter_key: api.getAuthorKey(),
      },
    }).then(() => {
      this.setData({ reportSubmitting: false, reportOpen: false, reportDetail: '' });
      wx.showToast({ title: '举报已提交，后台会统一处理', icon: 'none' });
    }).catch((err) => {
      this.setData({ reportSubmitting: false });
      api.showError(err);
    });
  },

  /* ---------------- 配对 ---------------- */
  refreshMatches() {
    if (this.data.refreshingMatches) return;
    this.setData({ refreshingMatches: true });
    api.request('/api/posts/' + this.data.id + '/matches').then((res) => {
      const matches = (res.matches || []).map((m) => this.buildMatchView(m));
      this.setData({ refreshingMatches: false, matches });
      wx.showToast({ title: matches.length ? '已刷新配对' : (res.note || '暂无新配对'), icon: 'none' });
    }).catch((err) => {
      this.setData({ refreshingMatches: false });
      api.showError(err);
    });
  },
  goMatch(e) {
    const id = e.currentTarget.dataset.id;
    if (!id) return;
    wx.navigateTo({ url: '/pages/post/detail?id=' + id });
  },

  /* ---------------- 纠纷庭：投票 / 版本 / 重分析 ---------------- */
  vote(e) {
    if (this.data.actionBusy) return;
    const stance = e.currentTarget.dataset.stance;
    this.setData({ actionBusy: true });
    api.request('/api/posts/' + this.data.id + '/vote', {
      method: 'POST',
      data: { stance, voter_key: api.getAuthorKey() },
    }).then((votes) => {
      this.setData({
        actionBusy: false,
        votes: votes && votes.support !== undefined ? votes : this.data.votes,
      });
      this.loadDetail();
    }).catch((err) => {
      this.setData({ actionBusy: false });
      api.showError(err);
    });
  },
  selectVersion(e) {
    const idx = Number(e.currentTarget.dataset.idx);
    const analyses = this.data.analyses || [];
    if (idx < 0 || idx >= analyses.length) return;
    this.setData({ analysisIndex: idx, currentAnalysis: analyses[idx] });
  },
  reanalyze() {
    if (this.data.reanalyzing) return;
    this.setData({ reanalyzing: true });
    wx.showLoading({ title: 'AI 重新分析中…', mask: true });
    api.request('/api/posts/' + this.data.id + '/reanalyze', { method: 'POST', timeout: 90000 }).then(() => {
      wx.hideLoading();
      this.setData({ reanalyzing: false });
      wx.showToast({ title: '已重新分析', icon: 'success' });
      this.loadDetail({ preferLatest: true });
    }).catch((err) => {
      wx.hideLoading();
      this.setData({ reanalyzing: false });
      api.showError(err);
    });
  },

  /* ---------------- 评论 ---------------- */
  onCommentInput(e) {
    const value = e.detail.value || '';
    this.setData({ commentText: value, commentCharCount: value.length });
  },
  selectStance(e) {
    this.setData({ commentStance: e.currentTarget.dataset.stance });
  },
  appendCommentAttachments(list) {
    if (!list || !list.length) return;
    const merged = this.data.commentAttachments.concat(list).slice(0, MAX_ATTACHMENTS);
    this.setData({
      commentAttachments: merged,
      commentRemaining: MAX_ATTACHMENTS - merged.length,
    });
  },
  addCommentImages() {
    if (this.data.commentRemaining <= 0) {
      wx.showToast({ title: '最多添加 4 个附件', icon: 'none' });
      return;
    }
    assets.pickImages(this.data.commentRemaining).then((list) => {
      this.appendCommentAttachments(list);
    }).catch((err) => api.showError(err));
  },
  addCommentFiles() {
    if (this.data.commentRemaining <= 0) {
      wx.showToast({ title: '最多添加 4 个附件', icon: 'none' });
      return;
    }
    assets.pickFiles(this.data.commentRemaining).then((list) => {
      this.appendCommentAttachments(list);
    }).catch((err) => api.showError(err));
  },
  removeCommentAttachment(e) {
    const index = e.currentTarget.dataset.index;
    const list = this.data.commentAttachments.slice();
    list.splice(index, 1);
    this.setData({
      commentAttachments: list,
      commentRemaining: MAX_ATTACHMENTS - list.length,
    });
  },
  previewCommentImage(e) {
    const index = e.currentTarget.dataset.index;
    const item = this.data.commentAttachments[index];
    if (item && item.isImage) {
      const urls = this.data.commentAttachments.filter((a) => a.isImage).map((a) => a.fullUrl);
      wx.previewImage({ urls, current: item.fullUrl });
    }
  },
  submitComment() {
    if (this.data.commentSubmitting) return;
    const content = (this.data.commentText || '').trim();
    if (content.length < 2) {
      wx.showToast({ title: '评论至少写 2 个字', icon: 'none' });
      return;
    }
    if (content.length > 300) {
      wx.showToast({ title: '评论不能超过 300 字', icon: 'none' });
      return;
    }
    this.setData({ commentSubmitting: true });
    api.request('/api/posts/' + this.data.id + '/comments', {
      method: 'POST',
      data: {
        content,
        stance: this.data.isDispute ? this.data.commentStance : 'neutral',
        attachment_ids: this.data.commentAttachments.map((a) => a.id),
        author_key: api.getAuthorKey(),
      },
    }).then((res) => {
      this.setData({
        commentSubmitting: false,
        commentText: '',
        commentCharCount: 0,
        commentStance: 'neutral',
        commentAttachments: [],
        commentRemaining: MAX_ATTACHMENTS,
      });
      wx.showToast({
        title: res && res.reanalyzed ? '评论成功，AI 已自动改判' : '评论成功',
        icon: 'success',
      });
      this.loadDetail({ preferLatest: !!(res && res.reanalyzed) });
    }).catch((err) => {
      this.setData({ commentSubmitting: false });
      api.showError(err);
    });
  },

  onShareAppMessage() {
    const post = this.data.post;
    const title = post
      ? String(post.title || post.content || '校园墙帖子').slice(0, 30)
      : '校园墙帖子';
    return {
      title,
      path: '/pages/post/detail?id=' + this.data.id,
    };
  },
});
