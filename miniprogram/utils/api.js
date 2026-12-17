/**
 * 校园墙小程序 · 网络层
 * 后端复用 https://your-domain.example.com（FastAPI），统一携带匿名设备标识与登录 token。
 */
const BASE_URL = 'https://your-domain.example.com';

const AUTHOR_KEY_STORAGE = 'cw_author_key';
const TOKEN_STORAGE = 'cw_token';
const USER_STORAGE = 'cw_user';

let boardsCache = null;

function getAuthorKey() {
  let key = wx.getStorageSync(AUTHOR_KEY_STORAGE);
  if (!key) {
    key = 'mp' + Date.now().toString(16) +
      Math.random().toString(16).slice(2, 10) +
      Math.random().toString(16).slice(2, 10);
    wx.setStorageSync(AUTHOR_KEY_STORAGE, key);
  }
  return key;
}

function getToken() {
  return wx.getStorageSync(TOKEN_STORAGE) || '';
}

function getUser() {
  return wx.getStorageSync(USER_STORAGE) || null;
}

function setAuth(token, user) {
  wx.setStorageSync(TOKEN_STORAGE, token || '');
  wx.setStorageSync(USER_STORAGE, user || null);
}

function clearAuth() {
  wx.removeStorageSync(TOKEN_STORAGE);
  wx.removeStorageSync(USER_STORAGE);
}

function resolveUrl(url) {
  if (!url) return '';
  if (/^https?:\/\//i.test(url)) return url;
  return BASE_URL + (url.charAt(0) === '/' ? url : '/' + url);
}

function buildUploadHeader() {
  const header = { 'X-Author-Key': getAuthorKey() };
  const token = getToken();
  if (token) header.Authorization = 'Bearer ' + token;
  return header;
}

function buildHeader(auth) {
  const header = {
    'content-type': 'application/json',
    'X-Author-Key': getAuthorKey(),
  };
  const token = getToken();
  if (auth !== false && token) {
    header.Authorization = 'Bearer ' + token;
  }
  return header;
}

function detailFromBody(body, status) {
  if (!body) return '请求失败（' + status + '）';
  if (typeof body === 'string') return body;
  if (typeof body.detail === 'string') return body.detail;
  if (Array.isArray(body.detail)) {
    return body.detail.map((d) => (d && d.msg) || '').filter(Boolean).join('；') || '请求参数有误';
  }
  if (body.error) return String(body.error);
  return '请求失败（' + status + '）';
}

function request(path, options) {
  const opt = options || {};
  const method = opt.method || 'GET';
  const auth = opt.auth;
  return new Promise((resolve, reject) => {
    wx.request({
      url: BASE_URL + path,
      method,
      data: opt.data || {},
      timeout: opt.timeout || 30000,
      header: buildHeader(auth),
      success(res) {
        const status = res.statusCode;
        if (status >= 200 && status < 300) {
          resolve(res.data);
        } else {
          reject({ status, detail: detailFromBody(res.data, status) });
        }
      },
      fail(err) {
        const raw = (err && err.errMsg) || 'request:fail';
        let detail = '网络异常，请检查网络后重试';
        if (/domain list|not in domain/i.test(raw)) {
          detail = '域名未生效：后台已配置 your-domain.example.com，请删除手机上的小程序并重启微信后重新扫码预览';
        } else if (/ssl|handshake|certificate|cert/i.test(raw)) {
          detail = 'HTTPS 证书校验失败，请检查手机时间是否正确或切换网络';
        } else if (/timeout|timed out/i.test(raw)) {
          detail = '请求超时，请切换 Wi-Fi / 流量后重试';
        } else if (/abort/i.test(raw)) {
          detail = '请求被中断';
        } else if (/url not in/i.test(raw)) {
          detail = '域名未配置：https://your-domain.example.com';
        }
        reject({ status: 0, detail, raw, url: BASE_URL + path });
      },
    });
  });
}

/** 上传图片 / 附件：文件先复制为带正确扩展名的本地路径，再走 wx.uploadFile */
function uploadFile(filePath, originalName) {
  const extMatch = /\.([a-zA-Z0-9]+)$/.exec(originalName || '');
  const ext = extMatch ? extMatch[0].toLowerCase() : '';
  const uploadPath = (cb) => {
    if (!ext) return cb(filePath);
    const dest = wx.env.USER_DATA_PATH + '/up_' + Date.now() + '_' +
      Math.floor(Math.random() * 1e6) + ext;
    wx.getFileSystemManager().copyFile({
      srcPath: filePath,
      destPath: dest,
      success: () => cb(dest),
      fail: () => cb(filePath),
    });
  };
  return new Promise((resolve, reject) => {
    uploadPath((path) => {
      wx.uploadFile({
        url: BASE_URL + '/api/upload',
        filePath: path,
        name: 'file',
        timeout: 60000,
        header: buildUploadHeader(),
        success(res) {
          let parsed = null;
          try {
            parsed = typeof res.data === 'string' ? JSON.parse(res.data) : res.data;
          } catch (e) {
            parsed = null;
          }
          if (res.statusCode >= 200 && res.statusCode < 300 && parsed && parsed.id) {
            resolve(parsed);
          } else {
            reject({ status: res.statusCode, detail: detailFromBody(parsed, res.statusCode) });
          }
        },
        fail(err) {
          reject({ status: 0, detail: '上传失败，请检查网络后重试', raw: (err && err.errMsg) || '', url: BASE_URL + '/api/upload' });
        },
      });
    });
  });
}

function fetchBoards(force) {
  if (boardsCache && !force) return Promise.resolve(boardsCache);
  return request('/api/boards', { auth: false }).then((data) => {
    boardsCache = data;
    return data;
  });
}

function showError(err) {
  const msg = (err && err.detail) || '操作失败，请稍后重试';
  wx.showToast({ title: String(msg).slice(0, 40), icon: 'none', duration: 2800 });
}

/** 错误诊断文本：包含接口地址与底层 errMsg，便于真机排查 */
function debugText(err, stage) {
  if (!err) return '';
  const lines = [];
  if (stage) lines.push('阶段：' + stage);
  lines.push('接口：' + (err.url || BASE_URL));
  lines.push('错误：' + (err.raw || err.detail || err));
  return lines.join('\n');
}

module.exports = {
  BASE_URL,
  getAuthorKey,
  getToken,
  getUser,
  setAuth,
  clearAuth,
  resolveUrl,
  request,
  uploadFile,
  fetchBoards,
  showError,
  debugText,
};
