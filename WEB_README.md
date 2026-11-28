# ReSTAgent Web Preview

基于原版 YIinGit/ReSTAgent v1.0 (2aa164ba4358a5d34bec4f796268194e1d4899f3)。
原版文稿审查、三审规则、文档导出和策划案引擎未重写，仅 PDFium 的 Windows/Linux 加载方式做平台适配。

- 前端：`python -m web_portal.build_frontend --api <HTTPS backend prefix>` 生成 `web-dist`，部署为静态站。
- 后端：`docker compose -f docker-compose.web.yml up -d --build`，以 loopback 端口 18890 提供 API。
- 用户注册：管理员创建成员；首次管理员使用容器内 `python -m web_portal.accounts <username> --role admin`。
- `RESTAGENT_WEB_ORIGINS` 精确限定前端域名；`RESTAGENT_PROVIDER_HOSTS` 控制可信的 HTTPS AI 渠道。
- 每位成员的配置、规则、原稿、历史和结果存放在独立目录，内部分配单独原版进程。
- 启动关闭不会覆盖桌面版。浏览器下载替代桌面自动打开 Word。
- 三审 PDF/IDML 使用磁盘暂存，再交给原版 ThirdJob 和规则引擎处理。
- 生产前需确认真实 AI 通道、完整 IDML+PDF 样本、并发及超大文件压力测试。

## Web 移动端适配

Web 版使用 `web_portal/responsive.css` / `responsive.js` 的独立适配层；桌面端原始 `web/` 资源与审查引擎均未改动。
2026-11-27 的响应式回归覆盖 320/360/375/390/428/768/1024/1440 px，以及真实本地机械审查、意见处理、Word 导出、三审缩放和策划案页面。
`web_portal.mobile_smoke` 为使用一次性本地测试账号的浏览器回归脚本；不连接生产账号或付费模型。

## 内置 OpenCode Go（Web 后端）

在 Web 数据卷的 `private/opencode-go.key` 放置管理员授权的 Go API Key（容器用户须可读，权限 0600）。禁止将此文件加入源码、前端或用户配置。未设置个人 API Key 的成员自动使用内置渠道，已有个人配置和独立视觉配置不受影响。轻/标准使用 DeepSeek V4.1 Flash，严格/极致使用 V4 Pro，原版审稿规则不变。两者均为文本模型；三审视觉功能仍可另行配置支持图像的 API，无视觉配置时沿用原版规则回退。

内置请求使用 `https://opencode.ai/inference/go/openai/v1/chat/completions`、真实 ReSTAgent 客户端标识和每个审查客户端稳定的会话 ID。检查 Go 额度并在受限时停止，不自动切换按量 API。建议在 OpenCode 网页关闭 Extra Usage；若服务端报告按量计费，结束本次调用并提示管理员。界面费用估算按订阅内余额新增扣费 0 显示，实际订阅额度仍会消耗。离线测试：`python -m unittest web_portal.managed_provider_test`。
