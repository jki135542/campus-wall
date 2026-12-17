const api = require('./utils/api.js');

App({
  globalData: {
    config: null,
  },
  onLaunch() {
    api.getAuthorKey();
    api.request('/api/auth/config', { auth: false })
      .then((cfg) => { this.globalData.config = cfg; })
      .catch(() => {});
  },
});
