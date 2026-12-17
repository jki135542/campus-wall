# 校园墙：基于大模型的校园信息服务系统

一个综合性校园墙 Web 应用 + 微信小程序：六个板块（七种帖子类型）共用一套投稿数据，AI 在每条投稿下做三件事——**把口语理成结构化信息（理解层）、把该配对的帖子配起来（连接层）、把风险标出来（守护层）**；纠纷庭板块额外生成可溯源、可改判的案情分析卡。

> 本项目为 AIGC 课程期末作业，仓库内容已做脱敏处理：不含任何密钥、真实用户数据、服务器地址、个人身份信息与备案号，请使用自己的 `.env` 运行。

## 功能概览

- **六个板块**：纠纷庭、寻物启事 / 失物招领、拼车、约玩组局、代课代跑、兼职招聘 / 求兼职
- **AI 三层能力**：字段抽取、可解释跨帖匹配、规则为主的风险识别；模型优先、离线规则兜底
- **纠纷庭**：事实梳理 / 可信度分级 / 规则对照 / 对方视角 / 结论（信息不足时拒判），评论补充事实达阈值自动重分析并保留历史版本
- **用户与治理**：发帖需登录、评论可匿名、联系方式申请审批留痕、举报与管理后台、审计日志
- **双端同步**：网页端（PWA）与微信小程序共用同一后端与数据库

## 目录结构

```
.
├── main.py / db.py / config.py       FastAPI 路由、SQLite 存储、配置
├── llm.py / prompts.py               模型封装与提示词
├── extractor.py / matcher.py / risk.py / analyzer.py    AI 四层能力
├── boards.py                         板块与同义词组定义
├── rules/ knowledge/ cases/          规则库、纠纷庭知识库、评测案例
├── static/                           网页端（原生 HTML/CSS/JS + PWA）
├── seed.py / seed_wall_cases.py      示例数据与匿名化案例导入
├── eval.py / eval_report*.md         自动评测脚本与结果
└── miniprogram/                      原生微信小程序（首页 / 详情 / 发帖 / 我的）
```

## 本地运行

```bash
pip install -r requirements.txt
cp .env.example .env        # 填入自己的 LLM_API_KEY；不填会自动使用离线规则引擎
python seed.py              # 生成示例数据（会清空 data/campus.db）
python seed_wall_cases.py   # 追加匿名化校园墙案例
python main.py              # http://127.0.0.1:8000
```

## 运行小程序

1. 用微信开发者工具导入 `campus-wall/miniprogram`，AppID 使用测试号或自己的小程序 AppID；
2. 将 `miniprogram/utils/api.js` 中的 `BASE_URL` 改为自己的后端地址（需 HTTPS 并加入小程序合法域名）；
3. 如需小程序登录，在 `.env` 配置 `WX_MINI_APPID` / `WX_MINI_SECRET`；未配置时返回 501。

## AI 调用说明

- 支持任意 OpenAI 兼容端点（默认示例为 DeepSeek）；`OFFLINE_MODE=true` 时不调用模型；
- 调用温度 0.3、超时 60 秒、重试 2 次，输出做结构化校验；
- 风险识别以规则为主、模型为辅，保证每条警示可指回原文；
- 模型不可用或超时自动降级到内置离线规则引擎，流程不中断；
- 所有提示词硬约束见 `prompts.py`（禁止人格评价、结论用条件句、信息不足必须拒判、依据必须引用真实条款）。

## 评测

```bash
python eval.py   # 生成 eval_report.md
```

基准案例为自拟脱敏样本（纠纷庭 12 条含 2 条反转案例，三层能力 24 条），评测结果不代表真实分布表现。

## 安全与隐私约定

- 密钥只放 `.env`（已在 `.gitignore` 忽略），仓库只保留 `.env.example`；
- 前台匿名展示，联系方式申请审批与查看留痕；纠纷庭禁止留联系方式；
- 部署时请修改默认管理员口令，并按需配置 HTTPS 与备份策略。

## 参考资料

- 《浙江横店影视职业学院学生手册》官方电子版：[校园守则.pdf](http://www.hcft.edu.cn/__local/1/E6/E8/92FA652C844AD96EBE2DEECF34C_1099AF72_1712F5.pdf?e=.pdf)
- 纠纷庭规则库与知识库中的 20 条本校条款摘自该手册，整理稿见 `rules/rules.json` 与 `knowledge/纠纷庭知识库.md`。
