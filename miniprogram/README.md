# 校园墙 微信小程序端

原生微信小程序（未使用云开发），复用校园墙 FastAPI 后端，与网页端共用同一数据库。

## 页面

- `pages/index/index`：首页（板块筛选、搜索、投稿列表、15 秒静默同步）
- `pages/post/detail`：详情（风险提示、字段卡、匹配、纠纷庭分析、评论与立场、联系方式申请）
- `pages/post/compose`：发帖（板块选择、图片与附件上传、AI 结果展示）
- `pages/me/index`：我的（wx.login 登录、投稿统计、我的投稿）

## 运行

1. 用微信开发者工具导入本目录，AppID 使用测试号或自己的小程序 AppID；
2. `utils/api.js` 中的 `BASE_URL` 改为自己的后端地址（示例占位 `your-domain.example.com`），并在小程序后台配置 request / uploadFile / downloadFile 合法域名；
3. 后端 `.env` 配置 `WX_MINI_APPID` / `WX_MINI_SECRET` 后即可使用 wx.login 登录。

## 说明

- 本目录已脱敏：不含真实 AppID 与线上域名；
- 未登录可以浏览和评论，发帖需先登录；登录后会自动认领本设备此前匿名发布的内容。
