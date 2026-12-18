"""负载功率预测的表格、图表与中文评估报告输出。"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pandas as pd

from power_html import save_power_html


_QUANTILES = [f"q0_{level}_kw" for level in range(1, 10)]
_FORECAST_LABELS = {
    "flowstate_kw": "FlowState均值(kW)",
    **{column: f"P{level * 10}(kW)" for level, column in enumerate(_QUANTILES, 1)},
    "yesterday_kw": "昨日同刻(kW)",
    "last_week_kw": "上周同刻(kW)",
}
_BACKTEST_LABELS = {
    **_FORECAST_LABELS,
    "actual_kw": "原始实测功率(kW)",
    "actual_observed": "原始实测点",
    "target_date": "目标日期",
    "origin": "预测起点",
}
_METRIC_LABELS = {
    "date": "日期",
    "method": "方法",
    "n": "有效点数",
    "mae_kw": "MAE(kW)",
    "rmse_kw": "RMSE(kW)",
    "wape_pct": "WAPE(%)",
    "bias_kw": "偏差(kW)",
    "coverage_10_90_pct": "P10-P90覆盖率(%)",
}
_HISTORY_LABELS = {
    "raw_kw": "原始功率(kW)",
    "prepared_kw": "处理后功率(kW)",
    "was_imputed": "是否插值",
    "status": "处理状态",
}
_METHODS = ("FlowState", "昨日同刻", "上周同刻")


def _finite_number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _number(value: Any, digits: int = 6) -> str:
    number = _finite_number(value)
    return f"{number:.{digits}f}" if number is not None else "不可计算"


def _cell(value: Any) -> str:
    return str(value).replace("\\", "\\\\").replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def _table(headers: list[str], rows: list[list[Any]]) -> list[str]:
    return [
        "| " + " | ".join(_cell(value) for value in headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
        *["| " + " | ".join(_cell(value) for value in row) + " |" for row in rows],
    ]


def _metric_rows(metrics: pd.DataFrame, dates: list[str]) -> list[list[Any]]:
    rows: list[list[Any]] = []
    for date in dates:
        daily = metrics.loc[metrics["date"].eq(date)]
        for method in _METHODS:
            for _, row in daily.loc[daily["method"].eq(method)].iterrows():
                rows.append([
                    "整体" if date == "overall" else date,
                    method,
                    _number(row["n"], 0),
                    *[_number(row[key]) for key in ("mae_kw", "rmse_kw", "wape_pct", "bias_kw")],
                    _number(row["coverage_10_90_pct"]) if method == "FlowState" else "不适用",
                ])
    return rows


def _comparison(metrics: pd.DataFrame, date: str, baseline: str) -> str:
    daily = metrics.loc[metrics["date"].eq(date)]
    model = daily.loc[daily["method"].eq("FlowState")]
    reference = daily.loc[daily["method"].eq(baseline)]
    if len(model) != 1 or len(reference) != 1:
        return "指标缺失或重复，无法判断"
    model_row, baseline_row = model.iloc[0], reference.iloc[0]
    model_n, baseline_n = _finite_number(model_row["n"]), _finite_number(baseline_row["n"])
    if model_n is None or baseline_n is None or model_n <= 0 or model_n != baseline_n:
        return "有效计分点不足或不一致，无法判断"

    outcomes: list[int | None] = []
    details: list[str] = []
    for key, label in (("mae_kw", "MAE"), ("rmse_kw", "RMSE"), ("wape_pct", "WAPE")):
        value, other = _finite_number(model_row[key]), _finite_number(baseline_row[key])
        if value is None or other is None:
            outcome, text = None, "不可比较"
        elif math.isclose(value, other, rel_tol=1e-9, abs_tol=1e-12):
            outcome, text = 0, "相当"
        elif value < other:
            outcome, text = -1, "更低"
        else:
            outcome, text = 1, "更高"
        outcomes.append(outcome)
        details.append(f"{label}{text}")

    if any(outcome is None for outcome in outcomes):
        verdict = "指标不完整，不认定综合优于基线"
    elif all(outcome == 0 for outcome in outcomes):
        verdict = "三项误差相当"
    elif all(outcome <= 0 for outcome in outcomes):
        verdict = "三项误差综合优于基线"
    elif all(outcome >= 0 for outcome in outcomes):
        verdict = "三项误差综合不优于基线"
    else:
        verdict = "指标优劣不一致，不认定全面优于基线"
    return "、".join(details) + "；" + verdict


def _interval_note(forecast: pd.DataFrame, run_info: dict) -> str | None:
    quantiles = forecast.loc[:, _QUANTILES]
    if quantiles.diff(axis=1).lt(0).any(axis=1).any():
        return "检测到分位交叉，不填充区间"
    if run_info["forecast_summary"]["quantile_crossing_rows"] != 0:
        return "运行信息记录分位交叉，不填充区间"
    if not all(_finite_number(value) is not None for value in quantiles.to_numpy().flat):
        return "分位数包含非有限值，不填充区间"
    return None


def _write_csv(path: Path, frame: pd.DataFrame, labels: dict[str, str], *, timed: bool) -> None:
    frame.rename(columns=labels).to_csv(
        path,
        encoding="utf-8",
        index=timed,
        index_label="时间" if timed else None,
        float_format="%.6f",
        date_format="%Y-%m-%d %H:%M:%S",
        na_rep="",
        lineterminator="\n",
    )


def _write_report(
    output_dir: Path,
    forecast: pd.DataFrame,
    backtests: pd.DataFrame,
    metrics: pd.DataFrame,
    history: pd.DataFrame,
    run_info: dict,
) -> None:
    source = run_info["source"]
    preprocessing = run_info["preprocessing"]
    model = run_info["model"]
    backtest = run_info["backtest"]
    summary = run_info["forecast_summary"]
    dates = [str(date) for date in backtest["dates"]]
    target_date = str(run_info["target_date"])
    imputed = preprocessing["final_imputed_points"]
    trailing = preprocessing["final_trailing_unfilled_points"]
    metric_headers = ["日期", "方法", "有效点数", "MAE(kW)", "RMSE(kW)", "WAPE(%)", "偏差(kW)", "P10-P90覆盖率(%)"]
    interval_note = _interval_note(forecast, run_info)
    lines = [
        "# 负载功率预测评估报告",
        "",
        f"目标日期：{_cell(target_date)}；采样频率：{_cell(run_info['frequency'])}；预测点数：{len(forecast)}。",
        "时间沿用输入时间轴，不转换时区。正式预测尚无真实目标值，不提供该日准确率或误差。",
        "",
        "## 正式预测摘要",
        "",
        *_table(["项目", "数值"], [
            ["预测日均功率(kW)", _number(summary["mean_kw"])],
            ["预测最低均值(kW)", _number(summary["min_kw"])],
            ["预测最高均值(kW)", _number(summary["max_kw"])],
            ["预测均值峰值时刻", summary["peak_timestamp"]],
            ["负均值预测点数", _number(summary["negative_mean_points"], 0)],
            ["负分位数值数量", _number(summary["negative_quantile_points"], 0)],
            ["官方排序后输出交叉行数", _number(summary["quantile_crossing_rows"], 0)],
        ]),
        "",
        "沿用官方模型返回的均值和分位数，不截断负值，也不额外排序。官方实现已在返回前排序分位数，交叉检查只针对返回结果，不代表排序前原始分位数没有交叉。",
        (interval_note + "。") if interval_note else "官方排序后的返回分位数未检测到交叉，预测图填充 P10-P90 区间。",
        "P10-P90 是模型预测区间，不是实际功率必然落入其中的保证，也不保证未来覆盖率为 80%。",
        "",
        "## 数据与预处理",
        "",
        *_table(["项目", "记录"], [
            ["数据来源", source["path"]],
            ["原文件SHA256", source["sha256"]],
            ["原始行数", source["rows"]],
            ["历史明细输出行数", len(history)],
            ["原始缺失点数", source["missing_count"]],
            ["首个时间戳", source["first_timestamp"]],
            ["末个时间戳", source["last_timestamp"]],
            ["最后实测时刻", source["last_valid_timestamp"]],
            ["预处理方法", preprocessing["method"]],
            ["最终模型上下文点数", preprocessing["final_context_points"]],
            ["最终上下文插值点数", imputed],
            ["尾部未填充点数", trailing],
        ]),
        "",
        f"本次历史内部补值 {_cell(imputed)} 点，尾部 {_cell(trailing)} 点未填充。",
        "每次先截取预测起点及以前的历史，仅在历史实测点之间按时间线性插值；不补零，不删除时间点，不用目标日实测值补历史。",
        "尾部不填充，从最后实测点发起预测；预测须跨越该点后的尾部缺口，再截取目标日完整的 288 点。",
        "历史明细保留原始值、处理值、补值标记；状态 observed 为实测，interpolated 为内部插值，trailing_unfilled 为尾部未填充。",
        "已在读取时及预测结束后核对原文件 SHA256，原始数据未修改。",
        "",
        "## 回测口径",
        "",
        f"固定回测日期：{'、'.join(_cell(date) for date in dates)}，共 {len(dates)} 天。",
        "各次回测均固定在目标日前一天 23:00 发起预测，与正式预测起点保持一致；不会利用 23:00 之后的实测值。",
        "固定起点缺少实测值时停止执行，不静默改变回测起点。",
        "昨日同刻与上周同刻均循环预测起点前最近已知的 24 小时或 7 天序列。",
        f"昨日基线尾部 {_cell(trailing)} 点超出已知昨日范围时，循环最近已知日周期，不偷看起点后数据；上周基线同样只使用起点前已知序列。",
        "仅在所有方法共同覆盖的原始实测目标点计分，不对目标缺失值插值后评分；回测图中的实测线保留缺口。",
        "整体指标按全部有效实测点合并计算，不对每日指标作简单平均。",
        "WAPE 在分母为零等不可计算情形标注为不可计算，不替换为零；偏差保留传入正负号；基线不报告模型区间覆盖率。",
        "模型参数预先固定，没有训练或调参，也未根据回测结果挑选参数或有利日期。",
        "",
        "## 逐日指标",
        "",
        *_table(metric_headers, _metric_rows(metrics, dates)),
        "",
        "## 整体指标",
        "",
        *_table(metric_headers, _metric_rows(metrics, ["overall"])),
        "",
        "## 与基线比较",
        "",
        "以下逐日与整体结论只比较相同有效点数的实际指标，MAE、RMSE、WAPE 越低越好。",
        "三项误差均不高于基线且至少一项更低，才记为三项误差综合优于；数值相当采用极小浮点容差，不代表统计显著。",
        "偏差和区间覆盖率另见指标表；不将误差指标优势等同于所有方面占优。",
        "",
        *_table(["日期", "FlowState 对比昨日同刻", "FlowState 对比上周同刻"], [
            [
                "整体" if date == "overall" else date,
                _comparison(metrics, date, "昨日同刻"),
                _comparison(metrics, date, "上周同刻"),
            ]
            for date in [*dates, "overall"]
        ]),
        "",
        "## 局限与风险",
        "",
        f"- 仅 {len(dates)} 天回测，样本量小且相邻日期相关，不能据此保证未来精度或认定统计显著优势。",
        f"- 历史末日存在缺失，内部 {_cell(imputed)} 点补值会平滑峰谷、削弱异常变化；尾部 {_cell(trailing)} 点未观测，模型需跨越缺口，预测不确定性增加。",
        "- 末日缺失目标不参与评分，实测点上的指标不能代表缺失时段表现，可能低估困难时段的误差。",
        "- 朴素基线采用起点前可用周期循环，起点附近存在额外缺口时只能依赖已有信息；本报告不将其描述为完整昨日实测。",
        "- 预测区间仅反映模型给出的分位数，实际覆盖率由回测实测点估计，不是未来保证；负值与分位交叉均须结合业务审慎解读。",
        "",
        "## 模型与运行记录",
        "",
        *_table(["项目", "记录"], [
            ["模型仓库", model["repo_id"]],
            ["模型版本", model["revision"]],
            ["源码版本", model["code_revision"]],
            ["周期尺度", _number(model["scale_factor"], 12)],
            ["推理及计算耗时(秒，不含图表写入)", _number(run_info["runtime"]["elapsed_seconds"])],
            ["输出目录", str(output_dir)],
        ]),
        "",
        "模型沿用预先验证版本和固定参数，不重新训练；运行约定为 CPU、float32、最多 4 线程、推理模式及固定随机种子。",
        "运行依赖版本、逐折起点及相关明细完整保存在 run_info.json 的 runtime.dependencies 与 backtest.folds 中。",
        "",
        "## 输出文件",
        "",
        f"- forecast_{_cell(target_date)}.csv：目标日均值、P10 至 P90 与两条基线。",
        "- backtest_predictions.csv：回测全部预测、原始目标、实测标记及预测起点。",
        "- backtest_metrics.csv：逐日及整体指标，未定义数值留空。",
        "- history_prepared.csv：完整历史处理明细，原始缺失及尾部缺口留空。",
        "- run_info.json：严格 JSON 运行记录，不允许 NaN 或 Infinity。",
        "- forecast.png：正式预测均值、分位边界、可用时的区间填充及两条基线。",
        "- forecast.html：仅展示正式预测均值，按实际时间悬停查看功率(kW)。",
        "- backtest.png：逐日实测与三种方法的对比图。",
        "- 评估报告.md：本报告。",
        "",
        "CSV 均为 UTF-8 无 BOM，浮点数保留六位小数，时间索引名为时间；仅映射列名为中文，不删除任何列。",
    ]
    (output_dir / "评估报告.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_plots(
    output_dir: Path,
    forecast: pd.DataFrame,
    backtests: pd.DataFrame,
    run_info: dict,
) -> None:
    import matplotlib
    from matplotlib import dates as mdates, font_manager
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    installed = {font.name for font in font_manager.fontManager.ttflist}
    preferred = ("Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "WenQuanYi Micro Hei")
    fonts = [name for name in preferred if name in installed] + ["DejaVu Sans"]
    styles = {
        "font.family": "sans-serif",
        "font.sans-serif": fonts,
        "axes.unicode_minus": False,
        "font.size": 10,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "savefig.bbox": None,
    }

    def plot_values(values: pd.Series) -> Any:
        return values.to_numpy(dtype=float, na_value=math.nan)

    def style_axis(axis: Any, start: pd.Timestamp, end: pd.Timestamp) -> None:
        axis.set_xlim(start, end)
        axis.set_ylabel("功率 (kW)")
        axis.xaxis.set_major_locator(mdates.HourLocator(byhour=[0, 6, 12, 18], tz=forecast.index.tz))
        axis.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M", tz=forecast.index.tz))
        axis.grid(alpha=0.22)

    with matplotlib.rc_context(styles):
        # 直接绑定 Agg 画布，不改变调用者的交互后端或创建 GUI 窗口。
        figure = Figure(figsize=(14, 5.5), dpi=120, constrained_layout=True)
        FigureCanvasAgg(figure)
        try:
            axis = figure.subplots()
            interval_note = _interval_note(forecast, run_info)
            if interval_note is None:
                axis.fill_between(
                    forecast.index,
                    forecast["q0_1_kw"].to_numpy(dtype=float, na_value=math.nan),
                    forecast["q0_9_kw"].to_numpy(dtype=float, na_value=math.nan),
                    color="#167d8d", alpha=0.17, label="P10-P90 区间",
                )
            for column, label in (("q0_1_kw", "P10"), ("q0_9_kw", "P90")):
                axis.plot(forecast.index, plot_values(forecast[column]), color="#167d8d", linewidth=0.8,
                          linestyle=":", label=label if interval_note else "_nolegend_")
            axis.plot(forecast.index, plot_values(forecast["flowstate_kw"]), color="#167d8d", linewidth=1.7, label="FlowState 均值")
            axis.plot(forecast.index, plot_values(forecast["yesterday_kw"]), color="#d17c12", linewidth=1.1, linestyle="--", label="昨日同刻")
            axis.plot(forecast.index, plot_values(forecast["last_week_kw"]), color="#9b4d91", linewidth=1.1, linestyle="-.", label="上周同刻")
            title = f"{run_info['target_date']} 负载功率预测"
            axis.set_title(title if interval_note is None else f"{title}（{interval_note}）")
            axis.set_xlabel("时间")
            style_axis(axis, forecast.index[0], forecast.index[-1])
            axis.legend(loc="best", ncol=3, frameon=False)
            figure.savefig(output_dir / "forecast.png", dpi=120)
        finally:
            figure.clear()

        dates = [str(date) for date in run_info["backtest"]["dates"]]
        figure = Figure(figsize=(14, 3 * len(dates)), dpi=120, constrained_layout=True)
        FigureCanvasAgg(figure)
        try:
            axes = figure.subplots(nrows=len(dates), ncols=1, squeeze=False)[:, 0]
            figure.suptitle("逐日回测：仅绘制原始实测目标，缺失处保留缺口", fontsize=13)
            for axis, date in zip(axes, dates):
                daily = backtests.loc[backtests["target_date"].eq(date)].sort_index()
                start = pd.Timestamp(date, tz=backtests.index.tz)
                time_index = pd.date_range(start, periods=288, freq="5min")
                # 补全绘图时间轴而不补数值，防止线条跨越缺失目标点。
                observed = daily["actual_kw"].where(daily["actual_observed"].fillna(False))
                axis.plot(time_index, plot_values(observed.reindex(time_index)), color="#252525", linewidth=1.3, label="原始实测")
                for column, label, color, linestyle in (
                    ("flowstate_kw", "FlowState", "#167d8d", "-"),
                    ("yesterday_kw", "昨日同刻", "#d17c12", "--"),
                    ("last_week_kw", "上周同刻", "#9b4d91", "-."),
                ):
                    axis.plot(time_index, plot_values(daily[column].reindex(time_index)), color=color,
                              linewidth=1.0, linestyle=linestyle, label=label)
                origin = str(daily["origin"].iloc[0]) if not daily.empty else "无记录"
                axis.set_title(f"{date}  |  预测起点：{origin}", fontsize=10, loc="left")
                style_axis(axis, time_index[0], time_index[-1])
            axes[0].legend(loc="best", ncol=4, frameon=False, fontsize=9)
            axes[-1].set_xlabel("时间")
            figure.savefig(output_dir / "backtest.png", dpi=120)
        finally:
            figure.clear()


def save_power_outputs(
    output_dir: Path,
    forecast: pd.DataFrame,
    backtests: pd.DataFrame,
    metrics: pd.DataFrame,
    history: pd.DataFrame,
    run_info: dict,
) -> None:
    """将已校验结果写入已创建的空目录，不读取业务数据或执行推理。"""
    # 先做严格序列化，避免不合法 JSON 在输出过程中留下半个文件。
    metadata = json.dumps(run_info, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    target_date = str(run_info["target_date"])
    _write_csv(output_dir / f"forecast_{target_date}.csv", forecast, _FORECAST_LABELS, timed=True)
    _write_csv(output_dir / "backtest_predictions.csv", backtests, _BACKTEST_LABELS, timed=True)
    _write_csv(output_dir / "backtest_metrics.csv", metrics, _METRIC_LABELS, timed=False)
    _write_csv(output_dir / "history_prepared.csv", history, _HISTORY_LABELS, timed=True)
    (output_dir / "run_info.json").write_text(metadata, encoding="utf-8")
    _write_report(output_dir, forecast, backtests, metrics, history, run_info)
    _write_plots(output_dir, forecast, backtests, run_info)
    save_power_html(output_dir, forecast, target_date)
