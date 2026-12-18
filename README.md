# Granite FlowState 本地时间序列预测

在 Windows 上使用 IBM Granite FlowState，读取历史 CSV，在 CPU 上预测未来数据。使用项目内的独立 Python 环境，无需训练模型或部署服务器。

## 克隆后交给 Codex 安装

```powershell
git clone https://github.com/linshutao/ibm-granite.git
Set-Location .\ibm-granite
```

在此目录打开 Codex，发送：

> 请先阅读 AGENTS.md、README.md 和安装实践.md，检查本机环境，按安装实践.md 的路径 A 安装本项目。复用兼容的现有 Python，使用项目内虚拟环境和 CPU，保持源码、模型及依赖的固定版本。完成官方示例预测、结果检查和离线重复预测后，告诉我安装结果及如何开始使用。不要上传本地配置、业务数据、模型缓存或预测结果。

仓库只包含源码、依赖清单、配置示例和文档。首次安装需要联网下载 Python 依赖、IBM 官方源码、模型和示例数据；这些文件由安装脚本获取，不随仓库上传。缓存完整后可离线预测。

当前自动安装入口面向 **Windows x64**；其他系统需要另行适配和验证。已验证 Python 3.14.6，可直接复用兼容的 Python 3.14，无需额外安装 3.11。脚本接受 3.11 至 3.14，但完整依赖锁只在 3.14 验证过，其他版本会重新解析依赖。

## 手动安装

先准备 Git 和 64 位 Python，进入克隆目录，然后按实际 Python 路径运行：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -PythonPath 'C:\Python314\python.exe'
```

若 `python` 已指向兼容版本，可省略 `-PythonPath`。`Bypass` 只作用于当前进程。脚本创建 `.venv`，下载固定版本官方源码，安装 CPU 依赖，检查依赖并执行官方示例；验证结果保存在 `results\install_时间戳`。建议至少预留 3 GB 空间，完整操作和故障处理见 [安装实践.md](安装实践.md)。

安装成功后运行官方示例：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\start.ps1
```

结果写入 `results\demo`。该目录重复运行会覆盖，保留结果时请指定不同的 `-OutputDir`。

## 预测自己的 CSV

日常使用只有两步：根据实际 CSV 路径、列名和采样间隔等情况，修改根目录的 **`manual_forecast.local.toml`**，再双击 **`开始预测.cmd`**。

仓库根目录提供 **`manual_forecast.example.toml`**，包含全部 12 项参数和中文说明。新环境仅在 `manual_forecast.local.toml` 不存在时，从示例复制为该文件，再按实际情况修改；具体命令见 [使用手册.md](使用手册.md) 第 0 节。已有本地配置时直接编辑，不要复制覆盖。

预测结果默认保留 **2 位小数**。在本地配置中设置 `DECIMAL_PLACES = 2`，可改为 0～10 的整数，0 表示保留整数。通用预测的 `forecast.csv` 均值、分位数及图表统一使用该精度，HTML 悬停值与 CSV 一致并补足末尾零；历史、真实值和误差指标保留原精度。旧配置省略此项时默认 2；命令行可用 `-DecimalPlaces 3` 指定。修改后重新预测生效。

内部程序位于 `scripts/`，无需修改。缺少配置文件、必需参数或填写错误时会明确报错。

也可以直接传命令参数：

```powershell
.\start.ps1 -CsvPath 'D:\data\history.csv' -ValueColumn value -PredictionLength 96 -OutputDir results\my_forecast
```

CSV 需要按时间从旧到新、等间隔排列，每次预测一个数值列。自动识别 UTF-8、常见 GBK/GB18030 和有 BOM 的 Unicode CSV。可识别时间列并输出具体时间；无时间列时输出数字步数。

手动参数入口默认开启空值补齐：中间线性插值、首尾最近值填充；设 `AUTO_INTERPOLATE = false` 则拒绝空值。命令行默认拒绝空值，添加 `-AutoInterpolate` 开启。不修改原始 CSV；非法文字、无穷值以及时间轴缺口仍会报错。

主结果是每次运行目录下的 **`forecast.csv`，看 `mean` 列**；有时间轴时 `timestamp` 是预测时间。`forecast.png` 包含历史与预测曲线，`quantile_0.1` 至 `quantile_0.9` 是分位预测，区间不保证准确率。详细使用、参数和结果解释见 [使用手册.md](使用手册.md)。负载功率专用回测入口及输入约束见手册第 9 节。

预测完成后，同一目录还会自动生成 **`forecast.html`**。页面只展示未来预测均值，横轴和鼠标悬停均显示具体时间，数值与 CSV 一致；纵轴保留原数值列名，列名注明的单位（如 `功率(kW)`）也会显示在悬停值旁。预测时间从历史末行按实际采样间隔顺延；输入没有时间列时，页面会提示补充时间数据。HTML 内嵌数据与交互脚本，双击即可离线查看，随预测结果保存在本地。

## 仓库内容

| 文件或目录 | 用途 |
| --- | --- |
| `AGENTS.md` | Codex 等 AI 的安装和维护指引 |
| `安装实践.md` | 面向 AI 的完整安装、验收和迁移实践 |
| `使用手册.md` | 入门使用、CSV 预测、结果解读 |
| `install.ps1` / `start.ps1` | 安装验证 / 日常预测 |
| `manual_forecast.example.toml` | 根目录的通用参数示例，含全部 12 项，随仓库分发 |
| `manual_forecast.local.toml` | 根目录的手动预测配置，按实际情况修改，仅保留在本机 |
| `开始预测.cmd` | 双击执行手动预测 |
| `scripts/manual_forecast.py` / `scripts/manual_config.py` | 内部执行程序与配置读取，无需编辑 |
| `scripts/` | 预测、CSV 处理、图表和回测源码 |
| `requirements*.txt` | 基础依赖约束和 Python 3.14 实践锁文件 |

以下目录或文件由本地安装、使用产生，已排除，不会上传：`.venv/`、`.cache/`、`.python/`、`granite-tsfm/`、`results/`、`mytest/`、`data/`、本地参数文件、模型权重和部署资料 ZIP。请将业务 CSV 放在这些数据目录或仓库之外，不要强制添加被忽略的文件。Git 克隆不会带来原电脑的环境、模型和业务数据。

## 固定资源

以下为本次实践固定并验证的版本，不表示上游最新版本：

| 资源 | 版本 |
| --- | --- |
| IBM 官方源码 | `4033eaee2c5548016bdb7b19f4ab60e4e0971532` |
| 模型 `ibm-granite/granite-timeseries-flowstate-r1` | `05effc6cb39ee16dce9dd0064ed1a76e4b8ff464` |
| 官方示例数据 | `7d1482216facd15edcfd425bc3450c935209d07e` |
| PyTorch / Transformers | `2.10.0+cpu` / `4.57.6` |

参考来源见 `参考.txt`。IBM 模型及其官方代码的授权以各自上游许可证为准；本仓库不分发模型权重或 IBM 官方源码。
