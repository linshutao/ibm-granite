"""填写本地配置或顶部参数后，双击同目录的“开始预测.cmd”即可预测。"""

from __future__ import annotations

# ========== 只修改这一段参数，保留引号与等号 ==========
# 推荐复制并填写 manual_forecast.local.toml；存在时优先使用其中的同名参数。

# 必填：历史文件路径。示例 r"D:\data\历史数据.csv"；相对路径从本项目目录开始。
# 路径前的 r 用于保留 Windows 反斜杠，建议保留。不要填写结果文件作为历史数据。
CSV_PATH = ""

# 必填：需要预测的数值列名，必须与 CSV 第一行表头完全一致。
VALUE_COLUMN = "value"

# 输入编码：auto自动识别，无需另存文件；通常保持默认。必要时填写gbk、utf-8等。
CSV_ENCODING = "auto"

# 时间列：auto自动识别“日期+时间”或timestamp/time等常见列，无需为当前文件修改。
# 特殊单列可填实际列名；没有时间或只要步数时填空字符串。时间必须递增且等间隔。
TIME_COLUMN = "auto"

# 日期、时间分列且名称特殊时，填写日期列名，并将TIME_COLUMN填写为时间列名。
# 常见“日期+时间”会自动识别，此处保持空字符串即可；不做时区转换。
DATE_COLUMN = ""

# 自动补值：True开启；False遇到任何空值就报错。填写布尔值，不要加引号。
# 中间空缺按等间隔采样点线性插值；首尾空缺用最近有效值填充，不做趋势外推。
# 空白及NaN/NA/N/A/NULL/None视为空值，0仍是有效值；有空值时至少需要两个有效值。
# 仅在内存补值，不改原CSV；非法文字、无穷值仍报错。补值数量会写入运行记录。
# 连续缺失较长或尾部缺失时，补值无法还原真实波动，预测结果需谨慎参考。
AUTO_INTERPOLATE = True

# 未来预测点数，不是天数。预测一天：5分钟288点，15分钟96点，1小时24点。
PREDICTION_LENGTH = 288

# 时间尺度不是单位换算。按日周期：5分钟填1.0/12.0，15分钟填1.0/4.0，小时填1.0。
# 没有明确周期时可先用1.0；不同尺度会影响有效历史窗口和预测效果。
SCALE_FACTOR = 1.0 / 12.0

# 0表示读取全部历史；正整数表示只保留最近N点，仍受模型有效窗口限制。
CONTEXT_LENGTH = 0

# CPU计算线程，只允许1至4；需要兼顾其他程序时可填2。
THREADS = 4

# 结果父目录。每次自动新建子目录，不覆盖已有结果；主结果为forecast.csv的mean列。
OUTPUT_ROOT = r"results\manual"

# =====================================================
# CSV要求：常见中文文本编码、按时间从旧到新、等间隔，数值列不能含非法文字或无穷值。
# 本入口按开关补值，识别到时间列会校验时间轴；不做回测，预测从末行之后开始。
# 下面是执行代码，通常不需要修改。

import csv
from datetime import datetime
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tomllib


PROJECT_ROOT = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from csv_encoding import detect_csv_encoding


def load_local_parameters() -> None:
    path = PROJECT_ROOT / "manual_forecast.local.toml"
    if not path.exists():
        return
    allowed = {
        "CSV_PATH", "VALUE_COLUMN", "CSV_ENCODING", "TIME_COLUMN", "DATE_COLUMN",
        "AUTO_INTERPOLATE", "PREDICTION_LENGTH", "SCALE_FACTOR", "CONTEXT_LENGTH",
        "THREADS", "OUTPUT_ROOT",
    }
    with path.open("rb") as handle:
        parameters = tomllib.load(handle)
    unknown = parameters.keys() - allowed
    if unknown:
        raise ValueError(f"本地配置包含未知参数：{', '.join(sorted(unknown))}")
    # 只允许覆盖约定参数，随后复用原有类型与边界校验。
    globals().update(parameters)
    print(f"已加载本地参数：{path}", flush=True)


def project_path(value: str) -> Path:
    expanded = Path(value).expanduser()
    return (expanded if expanded.is_absolute() else PROJECT_ROOT / expanded).resolve()


def validate_parameters() -> tuple[Path, Path, float, str]:
    if not isinstance(CSV_PATH, str) or not CSV_PATH.strip():
        raise ValueError("请填写本地配置或文件顶部的 CSV_PATH，指定历史 CSV。")
    if not isinstance(VALUE_COLUMN, str) or not VALUE_COLUMN.strip():
        raise ValueError("请填写 VALUE_COLUMN，指定需要预测的列名。")
    if type(AUTO_INTERPOLATE) is not bool:
        raise ValueError("AUTO_INTERPOLATE 必须是布尔值，不加引号；TOML 写 true/false，Python 写 True/False。")
    if not isinstance(TIME_COLUMN, str) or not isinstance(DATE_COLUMN, str):
        raise ValueError("TIME_COLUMN 和 DATE_COLUMN 必须是列名、auto 或注释说明的空字符串。")
    for label, value, minimum, maximum in (
        ("PREDICTION_LENGTH", PREDICTION_LENGTH, 1, None),
        ("CONTEXT_LENGTH", CONTEXT_LENGTH, 0, None),
        ("THREADS", THREADS, 1, 4),
    ):
        if type(value) is not int or value < minimum or (maximum is not None and value > maximum):
            raise ValueError(f"{label} 必须是符合注释范围的整数。")
    if isinstance(SCALE_FACTOR, bool) or not isinstance(SCALE_FACTOR, (int, float)):
        raise ValueError("SCALE_FACTOR 必须是有限正数，不能用引号包成文本。")
    scale = float(SCALE_FACTOR)
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError("SCALE_FACTOR 必须是有限正数。")
    if not isinstance(OUTPUT_ROOT, str) or not OUTPUT_ROOT.strip():
        raise ValueError("请填写 OUTPUT_ROOT，指定结果父目录。")
    source = project_path(CSV_PATH)
    if not source.is_file():
        raise ValueError(f"找不到历史文件：{source}")
    output_root = project_path(OUTPUT_ROOT)
    if output_root.exists() and not output_root.is_dir():
        raise ValueError(f"结果父目录不是文件夹：{output_root}")
    selected_encoding = detect_csv_encoding(source, CSV_ENCODING)
    with source.open("r", encoding=selected_encoding, newline="") as handle:
        header = next(csv.reader(handle, strict=True), None)
    if not header or len(set(header)) != len(header):
        raise ValueError("CSV 缺少表头或含有重复列名。")
    if VALUE_COLUMN not in header:
        raise ValueError(f"CSV 中没有列 {VALUE_COLUMN!r}；现有列为：{', '.join(header)}。读取编码为 {selected_encoding}，若表头乱码可设置 CSV_ENCODING。")
    return source, output_root, scale, selected_encoding


def run() -> int:
    source, output_root, scale, selected_encoding = validate_parameters()
    python_exe = PROJECT_ROOT / ".venv" / "Scripts" / "python.exe"
    entry = PROJECT_ROOT / "scripts" / "run_flowstate.py"
    if not python_exe.is_file() or not entry.is_file():
        raise ValueError("缺少本项目的 Python 环境或预测入口，请先按安装实践文档完成安装。")
    # 使用独占目录，连续运行时也不会覆盖此前结果。
    output_root.mkdir(parents=True, exist_ok=True)
    output = output_root / f"forecast_{datetime.now():%Y%m%d_%H%M%S_%f}"
    output.mkdir(exist_ok=False)
    environment = os.environ.copy()
    environment.update({
        "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1",
        "HF_HOME": str(PROJECT_ROOT / ".cache" / "huggingface"),
        "HF_HUB_DISABLE_XET": "1", "HF_HUB_DISABLE_PROGRESS_BARS": "1",
        "HF_HUB_DISABLE_TELEMETRY": "1", "HF_HUB_DISABLE_SYMLINKS_WARNING": "1",
    })
    environment.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
    temporary = Path(PROJECT_ROOT.anchor) / "tmp" / "granite-flowstate"
    temporary.mkdir(parents=True, exist_ok=True)
    for name in ("TEMP", "TMP", "TMPDIR"):
        environment[name] = str(temporary)
    arguments = [
        str(python_exe), str(entry), "--csv", str(source), f"--value-column={VALUE_COLUMN}",
        f"--csv-encoding={selected_encoding}",
        f"--time-column={TIME_COLUMN or 'none'}", f"--date-column={DATE_COLUMN}",
        "--prediction-length", str(PREDICTION_LENGTH), "--context-length", str(CONTEXT_LENGTH),
        "--scale-factor", str(scale), "--threads", str(THREADS), "--output-dir", str(output),
    ]
    if AUTO_INTERPOLATE:
        arguments.append("--auto-interpolate")
    print(f"历史文件：{source}\nCSV读取编码：{selected_encoding}\n预测列：{VALUE_COLUMN}\n未来点数：{PREDICTION_LENGTH}\n结果目录：{output}", flush=True)
    mode = "开启，中间线性插值、首尾最近值填充" if AUTO_INTERPOLATE else "关闭，任何空值都会报错"
    print(f"自动补值：{mode}。按原始时间标注结果，不做时区转换，不改原 CSV。", flush=True)
    completed = subprocess.run(arguments, cwd=PROJECT_ROOT, env=environment, check=False)
    if completed.returncode:
        print("本次预测失败，请按上方错误检查参数及 CSV；没有生成可用结果。", file=sys.stderr)
        return completed.returncode
    result = output / "forecast.csv"
    info_path = output / "run_info.json"
    if not result.is_file() or not info_path.is_file():
        raise RuntimeError("预测程序未生成完整的结果文件，请检查上方日志。")
    info = json.loads(info_path.read_text(encoding="utf-8"))
    if info.get("outputs", {}).get("prediction_shape") != [1, PREDICTION_LENGTH, 1]:
        raise RuntimeError("预测结果的点数与配置不符，请检查运行记录。")
    print(f"\n本次预测成功。\n主结果：{result}\n请查看 mean 列；step 从 1 开始表示未来第几个采样点。", flush=True)
    time_axis = info.get("data", {}).get("time_axis")
    if time_axis:
        outputs = info["outputs"]
        print(
            f"具体时间请看 timestamp 列：{outputs['forecast_first_timestamp']} 至 "
            f"{outputs['forecast_last_timestamp']}。",
            flush=True,
        )
    else:
        print("未使用时间列，本次仅输出步数；需要具体时间请设置 TIME_COLUMN/DATE_COLUMN。", flush=True)
    print(f"曲线图：{output / 'forecast.png'}", flush=True)
    return 0


def main() -> int:
    try:
        load_local_parameters()
        return run()
    except KeyboardInterrupt:
        print("预测已中断。", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"无法完成预测：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
