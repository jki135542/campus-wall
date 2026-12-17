const api = require('../../utils/api.js');
const util = require('../../utils/util.js');
const assets = require('../../utils/assets.js');

const MAX_ATTACHMENTS = 4;

Page({
  data: {
    boards: [],
    selectedBoard: '',
    selectedBoardName: '',
    selectedKind: '',
    kinds: [],
    placeholder: '',
    hint: '',
    contactVisible: true,
    content: '',
    charCount: 0,
    contact: '',
    attachments: [],
    maxAttachments: MAX_ATTACHMENTS,
    remaining: MAX_ATTACHMENTS,
    submitting: false,
    loadingBoards: true,
    loadError: '',
    hasToken: false,
  },

  onLoad(options) {
    this.presetBoard = (options && options.board) || '';
    this.presetKind = (options && options.kind) || '';
    this.loadBoards();
  },

  onShow() {
    wx.hideLoading();
    this.setData({ hasToken: !!api.getToken() });
  },

  goLogin() {
    wx.navigateTo({ url: '/pages/me/index?from=compose' });
  },

  loadBoards() {
    api.fetchBoards().then((data) => {
      const boards = util.decorateBoards(data.boards, data.counts || {});
      this.setData({ boards, loadingBoards: false, loadError: '' });
      const preset = this.presetBoard && boards.some((b) => b.key === this.presetBoard)
        ? this.presetBoard
        : (boards.some((b) => b.key === 'dispute') ? 'dispute' : (boards[0] && boards[0].key) || '');
      if (preset) this.applyBoard(preset, this.presetKind || '');
    }).catch((err) => {
      this.setData({
        loadingBoards: false,
        loadError: (err && err.detail) || '加载板块失败',
      });
    });
  },

  applyBoard(boardKey, kindKey) {
    const board = this.data.boards.find((b) => b.key === boardKey);
    if (!board) return;
    const kinds = board.kinds || [];
    let kind = null;
    if (kinds.length > 0) {
      kind = kinds.find((k) => k.key === kindKey) || kinds[0];
    }
    this.setData({
      selectedBoard: board.key,
      selectedBoardName: board.name,
      kinds,
      selectedKind: kind ? kind.key : '',
      placeholder: (kind && kind.placeholder) || board.placeholder || '说说发生了什么…',
      hint: (kind && kind.hint) || board.hint || '',
      contactVisible: board.key !== 'dispute',
    });
  },

  selectBoard(e) {
    const key = e.currentTarget.dataset.key;
    if (key === this.data.selectedBoard) return;
    this.applyBoard(key, '');
  },

  selectKind(e) {
    const key = e.currentTarget.dataset.key;
    const boardKey = e.currentTarget.dataset.board || this.data.selectedBoard;
    if (boardKey !== this.data.selectedBoard) {
      this.applyBoard(boardKey, key);
      return;
    }
    const kind = this.data.kinds.find((k) => k.key === key);
    if (!kind) return;
    this.setData({
      selectedKind: kind.key,
      placeholder: kind.placeholder || '说说发生了什么…',
      hint: kind.hint || '',
    });
  },

  onContentInput(e) {
    const value = e.detail.value || '';
    this.setData({ content: value, charCount: value.length });
  },

  onContactInput(e) {
    this.setData({ contact: e.detail.value || '' });
  },

  appendAttachments(list) {
    if (!list || !list.length) return;
    const merged = this.data.attachments.concat(list).slice(0, MAX_ATTACHMENTS);
    this.setData({
      attachments: merged,
      remaining: MAX_ATTACHMENTS - merged.length,
    });
  },

  addImages() {
    if (this.data.remaining <= 0) {
      wx.showToast({ title: '最多添加 4 个附件', icon: 'none' });
      return;
    }
    assets.pickImages(this.data.remaining).then((list) => {
      this.appendAttachments(list);
    }).catch((err) => api.showError(err));
  },

  addFiles() {
    if (this.data.remaining <= 0) {
      wx.showToast({ title: '最多添加 4 个附件', icon: 'none' });
      return;
    }
    assets.pickFiles(this.data.remaining).then((list) => {
      this.appendAttachments(list);
    }).catch((err) => api.showError(err));
  },

  removeAttachment(e) {
    const index = e.currentTarget.dataset.index;
    const list = this.data.attachments.slice();
    list.splice(index, 1);
    this.setData({
      attachments: list,
      remaining: MAX_ATTACHMENTS - list.length,
    });
  },

  previewAttachment(e) {
    const index = e.currentTarget.dataset.index;
    const item = this.data.attachments[index];
    if (item && item.isImage) {
      wx.previewImage({ urls: [item.fullUrl], current: item.fullUrl });
    }
  },

  retryLoad() {
    this.setData({ loadingBoards: true, loadError: '' });
    this.loadBoards();
  },

  submit() {
    if (this.data.submitting) return;
    if (!api.getToken()) {
      wx.showModal({
        title: '需要登录',
        content: '登录后才能发帖（前台仍匿名展示）。登录后会自动回到这里，已填写的内容不会丢失。',
        confirmText: '去登录',
        cancelText: '取消',
        success: (res) => {
          if (res.confirm) this.goLogin();
        },
      });
      return;
    }
    const content = (this.data.content || '').trim();
    if (content.length < 4) {
      wx.showToast({ title: '内容至少写 4 个字', icon: 'none' });
      return;
    }
    if (content.length > 1200) {
      wx.showToast({ title: '内容不能超过 1200 字', icon: 'none' });
      return;
    }
    if (!this.data.selectedBoard) {
      wx.showToast({ title: '请选择板块', icon: 'none' });
      return;
    }
    const payload = {
      content,
      board: this.data.selectedBoard,
      kind: this.data.selectedKind || '',
      contact: this.data.contactVisible ? (this.data.contact || '').trim() : '',
      attachment_ids: this.data.attachments.map((a) => a.id),
      author_key: api.getAuthorKey(),
    };
    this.setData({ submitting: true });
    wx.showLoading({ title: '发布中，AI 正在分析…', mask: true });
    api.request('/api/posts', { method: 'POST', data: payload, timeout: 60000 }).then((res) => {
      wx.hideLoading();
      wx.showToast({ title: '发布成功', icon: 'success' });
      setTimeout(() => {
        wx.redirectTo({ url: '/pages/post/detail?id=' + res.id });
      }, 500);
    }).catch((err) => {
      wx.hideLoading();
      this.setData({ submitting: false });
      if (err && err.status === 0 && err.raw) {
        wx.showModal({
          title: '发布失败（网络）',
          content: (err.detail || '网络异常') + '\n' + err.raw,
          showCancel: false,
        });
      } else {
        api.showError(err);
      }
    });
  },

  onShareAppMessage() {
    return { title: '校园墙 · 我要投稿', path: '/pages/index/index' };
  },
});
