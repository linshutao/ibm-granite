"""读取根目录唯一的本地配置，由“开始预测.cmd”调用执行预测。"""

from __future__ import annotations

import csv
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys


PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True

from csv_encoding import detect_csv_encoding
from flowstate_io import OUTPUT_NAMES
from manual_config import ForecastConfig, load_config


def project_path(value: str) -> Path:
    expanded = Path(value).expanduser()
    return (expanded if expanded.is_absolute() else PROJECT_ROOT / expanded).resolve()


def validate_input(config: ForecastConfig) -> tuple[Path, Path, str]:
    source = project_path(config.csv_path)
    if not source.is_file():
        raise ValueError(f"找不到历史文件：{source}")
    output_root = project_path(config.output_root)
    if output_root.exists() and not output_root.is_dir():
        raise ValueError(f"结果父目录不是文件夹：{output_root}")
    selected_encoding = detect_csv_encoding(source, config.csv_encoding)
    with source.open("r", encoding=selected_encoding, newline="") as handle:
        header = next(csv.reader(handle, strict=True), None)
    if not header or len(set(header)) != len(header):
        raise ValueError("CSV 缺少表头或含有重复列名。")
    if config.value_column not in header:
        raise ValueError(f"CSV 中没有列 {config.value_column!r}；现有列为：{', '.join(header)}。读取编码为 {selected_encoding}，若表头乱码可设置 CSV_ENCODING。")
    return source, output_root, selected_encoding


def run(config: ForecastConfig) -> int:
    source, output_root, selected_encoding = validate_input(config)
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
        str(python_exe), str(entry), "--csv", str(source), f"--value-column={config.value_column}",
        f"--csv-encoding={selected_encoding}",
        f"--time-column={config.time_column or 'none'}", f"--date-column={config.date_column}",
        "--prediction-length", str(config.prediction_length), "--context-length", str(config.context_length),
        "--scale-factor", str(config.scale_factor), "--threads", str(config.threads), "--output-dir", str(output),
        "--decimal-places", str(config.decimal_places),
    ]
    if config.auto_interpolate:
        arguments.append("--auto-interpolate")
    print(f"历史文件：{source}\nCSV读取编码：{selected_encoding}\n预测列：{config.value_column}\n未来点数：{config.prediction_length}\n结果目录：{output}", flush=True)
    print(f"预测结果保留小数位：{config.decimal_places}", flush=True)
    mode = "开启，中间线性插值、首尾最近值填充" if config.auto_interpolate else "关闭，任何空值都会报错"
    print(f"自动补值：{mode}。按原始时间标注结果，不做时区转换，不改原 CSV。", flush=True)
    completed = subprocess.run(arguments, cwd=PROJECT_ROOT, env=environment, check=False)
    if completed.returncode:
        print("本次预测失败，请按上方错误检查参数及 CSV；没有生成可用结果。", file=sys.stderr)
        return completed.returncode
    result = output / "forecast.csv"
    info_path = output / "run_info.json"
    if any(not (output / name).is_file() for name in OUTPUT_NAMES):
        raise RuntimeError("预测程序未生成完整的结果文件，请检查上方日志。")
    info = json.loads(info_path.read_text(encoding="utf-8"))
    if info.get("outputs", {}).get("prediction_shape") != [1, config.prediction_length, 1]:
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
        print("未使用时间列，CSV 仅输出步数，HTML 会提示缺少时间数据；请设置 TIME_COLUMN/DATE_COLUMN。", flush=True)
    print(f"曲线图：{output / 'forecast.png'}", flush=True)
    print(f"交互曲线：{output / 'forecast.html'}（双击打开，悬停查看数据）", flush=True)
    return 0


def main() -> int:
    try:
        config = load_config(PROJECT_ROOT)
        print(f"已加载本地参数：{PROJECT_ROOT / 'manual_forecast.local.toml'}", flush=True)
        return run(config)
    except KeyboardInterrupt:
        print("预测已中断。", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"无法完成预测：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
