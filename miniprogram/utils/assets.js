/** 选图 / 选文件并上传，返回可直接放进 data 的附件对象 */
const api = require('./api.js');
const util = require('./util.js');

const MAX_MB = 5;

function decorateUploaded(att) {
  return {
    id: att.id,
    url: att.url,
    fullUrl: api.resolveUrl(att.url),
    name: att.name || '附件',
    size: att.size || 0,
    sizeText: util.formatSize(att.size || 0),
    mime: att.mime || '',
    isImage: !!att.is_image,
  };
}

function uploadAll(files) {
  const out = [];
  let chain = Promise.resolve();
  files.forEach((f) => {
    chain = chain.then(() => api.uploadFile(f.path, f.name)).then((att) => {
      out.push(decorateUploaded(att));
    });
  });
  return chain.then(() => out);
}

/** 选图片并上传，maxCount 为本次最多可选数量（>=1） */
function pickImages(maxCount) {
  if (maxCount <= 0) return Promise.resolve([]);
  return new Promise((resolve, reject) => {
    wx.chooseMedia({
      count: Math.min(maxCount, 4),
      mediaType: ['image'],
      sourceType: ['album', 'camera'],
      sizeType: ['compressed'],
      success(res) {
        const files = (res.tempFiles || []).map((f, i) => ({
          path: f.tempFilePath,
          name: 'image_' + Date.now() + '_' + i + '.jpg',
        }));
        wx.showLoading({ title: '上传中…', mask: true });
        uploadAll(files).then((list) => {
          wx.hideLoading();
          resolve(list);
        }).catch((err) => {
          wx.hideLoading();
          reject(err);
        });
      },
      fail(err) {
        if (err && /cancel/i.test(err.errMsg || '')) return resolve([]);
        reject({ detail: '选择图片失败' });
      },
    });
  });
}

/** 从聊天记录选文件并上传 */
function pickFiles(maxCount) {
  if (maxCount <= 0) return Promise.resolve([]);
  return new Promise((resolve, reject) => {
    wx.chooseMessageFile({
      count: Math.min(maxCount, 4),
      type: 'file',
      success(res) {
        const picked = res.tempFiles || [];
        const valid = [];
        let skipped = 0;
        picked.forEach((f) => {
          const size = f.size || 0;
          const okExt = /\.(png|jpe?g|webp|gif|pdf|txt|md|docx?|xlsx?|pptx?|zip)$/i.test(f.name || '');
          if (size > MAX_MB * 1024 * 1024 || !okExt) {
            skipped += 1;
          } else {
            valid.push({ path: f.path, name: f.name || 'file' });
          }
        });
        if (skipped > 0) {
          wx.showToast({ title: '已跳过 ' + skipped + ' 个不支持或超过 5MB 的文件', icon: 'none' });
        }
        if (!valid.length) return resolve([]);
        wx.showLoading({ title: '上传中…', mask: true });
        uploadAll(valid).then((list) => {
          wx.hideLoading();
          resolve(list);
        }).catch((err) => {
          wx.hideLoading();
          reject(err);
        });
      },
      fail(err) {
        if (err && /cancel/i.test(err.errMsg || '')) return resolve([]);
        reject({ detail: '选择文件失败' });
      },
    });
  });
}

module.exports = { decorateUploaded, pickImages, pickFiles, MAX_MB };
