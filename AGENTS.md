# AI 安装与维护指引

## 安装任务

1. 先读 `README.md` 和 `安装实践.md`，克隆完整仓库时执行安装实践的路径 A。路径 B 仅用于只拿到实践文档的情况，不要覆盖仓库现有脚本。
2. 默认使用简体中文交流；Windows 优先 PowerShell。检查 Git、Python 绝对路径、64 位架构、磁盘空间和已有 `.venv`。优先复用兼容 Python；3.14 已验证，无需额外安装 3.11。3.11 至 3.13 需要重新解析并实际验证兼容依赖。
3. 使用项目内 `.venv`、CPU 和固定版本；不要向全局 Python 装包，不修改系统 PATH/执行策略，不自行升级依赖、模型或官方源码。
4. 根据实际 Python 路径执行 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -PythonPath '<Python绝对路径>'`。首次安装允许联网下载依赖、固定官方源码、权重和示例数据，不需要 Hugging Face 登录。
5. 按安装实践第 7、8、11 节检查预测表、图表、运行记录、依赖状态，再用新结果目录完成离线重复预测。路径 A 须检查同目录 `forecast.html` 离线可用：有时间轴时仅显示未来预测均值和具体时间，悬停数据与 CSV 一致；官方示例等无时间轴输入应显示补充时间数据提示。不得仅凭安装命令成功宣称可用。准确报告本机验证结果。
6. 如需配置手动预测，直接编辑项目根目录的 `manual_forecast.local.toml`，根据实际 CSV 路径、列名和采样间隔修改参数；先读取已有参数，保留用户设置。文件不存在时，将根目录的 `manual_forecast.example.toml` 复制为同目录的 `manual_forecast.local.toml`，不要覆盖已有配置。示例随仓库分发，本地文件是唯一参数来源，建议保留全部 12 项；原有 11 项必填，新增 `DECIMAL_PLACES` 省略时默认 2，支持 0～10 的整数。内部程序在 `scripts/manual_forecast.py`，配置读取在 `scripts/manual_config.py`，不要另加 Python 顶部配置入口。模型安装不需要用户提供业务 CSV，不要擅自运行用户数据。

## 修改与分享

- 先读后写；需求涉及文档时，先更新文档，再改代码；修改后审查遗漏、边界、接口与性能，无需编写或运行单元测试。
- 不覆盖未知文件、不回滚用户改动；发现其他进程同时写同一文件时停止写入并汇报。
- 文件使用 UTF-8 无 BOM，`开始预测.cmd` 保持 CRLF。手工编辑使用补丁；临时文件放项目盘的 `\tmp\granite-flowstate`。
- 交互曲线由 `scripts/forecast_html.py` 与 `scripts/forecast_chart.html`、`.css`、`.js` 生成单文件 `forecast.html`；默认标题为“预测结果”，仅包含未来预测均值和具体时间，不包含历史、真实值、基线、分位数或步数。纵轴和悬停值保留原数值列注明的单位，无单位时不猜测。保持离线可用，时间和值与 CSV 一致，无时间轴时明确提示，不编造日期；时间轴复用既有配置。通用预测精度统一由 `DECIMAL_PLACES` 控制，CSV、PNG 及 HTML 预测值保持一致，历史、真实值和误差指标保留原精度。
- 只搜索明确候选文件；不要扫描 `.venv`、`.cache`、`granite-tsfm` 或 `results`。可并行的工作拆分给互不冲突的 worker，避免同时写同一文件。
- 输出修改摘要，避免重复打印完整源码；不要输出凭据或业务 CSV 内容。
- `.venv/`、`.cache/`、`granite-tsfm/`、`results/`、`mytest/`、`data/`、本地参数和权重均只保留在本地。分享前检查暂存列表，不强制添加忽略文件。
- 用户未明确要求时，不创建业务分支、不提交、不推送、不部署外部服务。下载安装所需官方源码属于安装范围。
