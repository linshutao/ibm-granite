"""将负载功率正式预测转换为通用交互图表。"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from forecast_html import save_forecast_html

if TYPE_CHECKING:
    import pandas as pd


def save_power_html(output_dir: Path, forecast: pd.DataFrame, target_date: str) -> None:
    # 与功率预测 CSV 的均值及六位小数保持一致。
    save_forecast_html(
        output_dir / "forecast.html",
        title=f"{target_date} 负载功率预测",
        timestamps=[value.strftime("%Y-%m-%d %H:%M:%S") for value in forecast.index],
        values=[float(f"{value:.6f}") for value in forecast["flowstate_kw"]],
        y_label="功率(kW)",
    )
