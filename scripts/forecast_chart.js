(() => {
  "use strict";
  const byId = id => document.getElementById(id);
  const finite = value => typeof value === "number" && Number.isFinite(value);
  const clamp = (value, min, max) => Math.max(min, Math.min(max, value));
  try {
    const data = JSON.parse(byId("forecast-data").textContent);
    const labels = data.labels, values = data.values, displayValues = data.display_values;
    byId("chart-title").textContent = data.title;
    document.title = data.title;
    if (!Array.isArray(labels) || !Array.isArray(values) || labels.length !== values.length) {
      throw new Error("Invalid forecast data");
    }
    if (displayValues != null && (!Array.isArray(displayValues) || displayValues.length !== values.length
      || displayValues.some(value => typeof value !== "string" || !/^-?(?:0|[1-9]\d*)(?:\.\d+)?$/.test(value)))) {
      throw new Error("Invalid forecast display values");
    }
    if (!labels.length) {
      byId("chart-empty").textContent = data.message || "缺少时间数据，无法展示未来预测曲线。";
      byId("chart-empty").hidden = false; byId("chart-summary").hidden = true;
      return;
    }
    if (labels.some(value => typeof value !== "string" || !value.trim()) || values.some(value => !finite(value))) {
      throw new Error("Invalid forecast time or value");
    }
    const unit = typeof data.unit === "string" ? data.unit.trim() : "";
    const decimalPlaces = data.decimal_places;
    if (decimalPlaces != null && (!Number.isInteger(decimalPlaces) || decimalPlaces < 0 || decimalPlaces > 10)) {
      throw new Error("Invalid decimal places");
    }
    const formatValue = index => (displayValues == null ? String(values[index]) : displayValues[index])
      + (unit ? ` ${unit}` : "");
    const last = labels.length - 1;
    const stage = byId("chart-stage"), base = byId("chart-main"), overlay = byId("chart-overlay");
    const ctx = base.getContext("2d"), hover = overlay.getContext("2d");
    const tooltip = byId("chart-tooltip"), startInput = byId("range-start"), endInput = byId("range-end");
    let from = 0, to = last, selected = -1, width = 0, height = 0, plot, scale, minY, spanY;
    let drawPending = false, hoverPending = false, pendingIndex = -1;
    byId("chart-panel").hidden = false;
    byId("chart-summary").textContent = `${labels[0]} 至 ${labels[last]} · ${data.y_label}`;
    startInput.max = endInput.max = String(last); endInput.value = String(last);
    const x = index => plot.left + (to === from ? .5 : (index - from) / (to - from)) * plot.w;
    const y = value => plot.top + (1 - (value / scale - minY) / spanY) * plot.h;

    // 显示时按像素保留首尾与峰谷，悬停始终读取完整预测数值。
    const sampleIndices = () => {
      const indices = [], stride = Math.max(1, Math.ceil((to - from + 1) / (plot.w * 2)));
      for (let first = from; first <= to; first += stride) {
        const end = Math.min(to, first + stride - 1); let min = first, max = first;
        for (let i = first + 1; i <= end; i++) {
          if (values[i] < values[min]) min = i;
          if (values[i] > values[max]) max = i;
        }
        indices.push(...[...new Set([first, min, max, end])].sort((a, b) => a - b));
      }
      return indices;
    };
    const axisNumber = value => {
      if (decimalPlaces == null) return Math.abs(value) >= 1e7 || (value !== 0 && Math.abs(value) < 1e-4)
        ? value.toExponential(2) : Number(value.toPrecision(6)).toLocaleString("zh-CN", {maximumSignificantDigits: 6});
      if (Math.abs(value) >= 1e7) return value.toExponential(2);
      const number = Number(value.toFixed(decimalPlaces));
      return (number === 0 ? 0 : number).toLocaleString("zh-CN", {
        minimumFractionDigits: decimalPlaces, maximumFractionDigits: decimalPlaces,
      });
    };
    const fitText = (text, maxWidth) => {
      let result = String(text);
      while (result.length > 1 && ctx.measureText(result).width > maxWidth) result = result.slice(0, -2) + "…";
      return result;
    };
    const drawTimeTick = (label, px, maxWidth) => {
      const parts = String(label).match(/^(\d{4}[-/]\d{1,2}[-/]\d{1,2})[ T](.*)$/);
      ctx.fillText(fitText(parts ? parts[1] : label, maxWidth), px, plot.top + plot.h + 21);
      if (parts) ctx.fillText(fitText(parts[2], maxWidth), px, plot.top + plot.h + 38);
    };
    const drawSelection = index => {
      hover.clearRect(0, 0, width, height);
      if (index < from || index > to) { tooltip.hidden = true; return; }
      const px = x(index), py = y(values[index]);
      hover.save(); hover.strokeStyle = "#8b9bac"; hover.lineWidth = 1; hover.setLineDash([4, 4]);
      hover.beginPath(); hover.moveTo(px, plot.top); hover.lineTo(px, plot.top + plot.h); hover.stroke();
      hover.setLineDash([3, 5]); hover.strokeStyle = "#b2bdc9"; hover.beginPath();
      hover.moveTo(plot.left, py); hover.lineTo(plot.left + plot.w, py); hover.stroke(); hover.setLineDash([]);
      hover.beginPath(); hover.arc(px, py, 3.5, 0, Math.PI * 2); hover.fillStyle = "#177d70";
      hover.fill(); hover.strokeStyle = "#fff"; hover.stroke(); hover.restore();
      const value = formatValue(index);
      byId("tooltip-label").textContent = labels[index]; byId("tooltip-value").textContent = value;
      byId("point-summary").textContent = `${labels[index]}，预测值 ${value}`; tooltip.hidden = false;
      tooltip.style.top = "8px";
      tooltip.style.left = `${clamp(px + 18, 8, Math.max(8, width - tooltip.offsetWidth - 8))}px`;
    };
    const render = () => {
      drawPending = false; width = stage.clientWidth; height = stage.clientHeight;
      if (width < 1 || height < 1) return;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      [base, overlay].forEach(canvas => { canvas.width = Math.round(width * dpr); canvas.height = Math.round(height * dpr); });
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0); hover.setTransform(dpr, 0, 0, dpr, 0, 0);
      let bottom = Infinity, top = -Infinity;
      for (let i = from; i <= to; i++) { bottom = Math.min(bottom, values[i]); top = Math.max(top, values[i]); }
      scale = Math.max(Math.abs(bottom), Math.abs(top)) || 1;
      const padding = (top / scale - bottom / scale || .1) * .08;
      minY = bottom / scale - padding; spanY = top / scale - minY + padding;
      ctx.clearRect(0, 0, width, height); ctx.font = '11px "Segoe UI", "Microsoft YaHei", sans-serif';
      ctx.lineWidth = 1; ctx.textBaseline = "middle";
      const yTicks = Array.from({length: 6}, (_, tick) => {
        const value = clamp((minY + spanY * (1 - tick / 5)) * scale, -Number.MAX_VALUE, Number.MAX_VALUE);
        return {tick, label: axisNumber(value)};
      });
      const left = Math.max(width < 500 ? 64 : 82, ...yTicks.map(tick => ctx.measureText(tick.label).width + 18));
      plot = {left, top: 25, w: Math.max(20, width - left - (width < 500 ? 16 : 24)), h: height - 104};
      // 舍入后相同的刻度只标一次，优先保留靠近曲线中心的位置。
      const labeledTicks = new Set(), visibleTicks = new Set();
      [...yTicks].sort((a, b) => Math.abs(a.tick - 2.5) - Math.abs(b.tick - 2.5)).forEach(tick => {
        if (!labeledTicks.has(tick.label)) { labeledTicks.add(tick.label); visibleTicks.add(tick.tick); }
      });
      for (const tick of yTicks) {
        const py = plot.top + plot.h * tick.tick / 5;
        ctx.strokeStyle = "#e9eef3"; ctx.beginPath(); ctx.moveTo(plot.left, py); ctx.lineTo(plot.left + plot.w, py); ctx.stroke();
        ctx.fillStyle = "#65768a"; ctx.textAlign = "right";
        if (visibleTicks.has(tick.tick)) ctx.fillText(tick.label, plot.left - 9, py);
      }
      const ticks = Math.min(to - from, width < 600 ? 2 : 4);
      for (let tick = 0; tick <= ticks; tick++) {
        const index = ticks ? Math.round(from + (to - from) * tick / ticks) : from;
        ctx.textAlign = tick === 0 && ticks ? "left" : tick === ticks && ticks ? "right" : "center";
        drawTimeTick(labels[index], x(index), plot.w / Math.max(1, ticks) - 8);
      }
      ctx.textAlign = "left"; ctx.fillStyle = "#40586f"; ctx.fillText(fitText(data.y_label, width - plot.left - 10), plot.left, 9);
      ctx.textAlign = "center"; ctx.fillText("时间", plot.left + plot.w / 2, height - 12);
      ctx.save(); ctx.beginPath(); ctx.rect(plot.left - 4, plot.top - 4, plot.w + 8, plot.h + 8); ctx.clip();
      ctx.beginPath(); ctx.strokeStyle = "#177d70"; ctx.lineWidth = 1.7;
      sampleIndices().forEach((index, n) => n ? ctx.lineTo(x(index), y(values[index])) : ctx.moveTo(x(index), y(values[index])));
      ctx.stroke();
      if (from === to) { ctx.beginPath(); ctx.arc(x(from), y(values[from]), 3, 0, Math.PI * 2); ctx.fillStyle = "#177d70"; ctx.fill(); }
      ctx.restore(); drawSelection(selected);
    };
    const scheduleRender = () => { if (!drawPending) { drawPending = true; requestAnimationFrame(render); } };
    const updateWindow = (start, end) => {
      from = clamp(start, 0, last); to = clamp(end, from, last);
      startInput.value = String(from); endInput.value = String(to);
      startInput.setAttribute("aria-valuetext", labels[from]); endInput.setAttribute("aria-valuetext", labels[to]);
      byId("range-summary").textContent = `${labels[from]} 至 ${labels[to]}`;
      if (selected >= 0) selected = clamp(selected, from, to);
      scheduleRender();
    };
    byId("reset-range").addEventListener("click", () => updateWindow(0, last));
    startInput.addEventListener("input", () => updateWindow(Number(startInput.value), Math.max(Number(startInput.value), to)));
    endInput.addEventListener("input", () => updateWindow(Math.min(from, Number(endInput.value)), Number(endInput.value)));
    const queuePointer = event => {
      if (!plot) return;
      const rect = overlay.getBoundingClientRect(), px = event.clientX - rect.left, py = event.clientY - rect.top;
      pendingIndex = px < plot.left || px > plot.left + plot.w || py < plot.top || py > plot.top + plot.h
        ? -1 : clamp(Math.round(from + (px - plot.left) / plot.w * (to - from)), from, to);
      if (!hoverPending) requestAnimationFrame(() => {
        hoverPending = false; if (selected !== pendingIndex) { selected = pendingIndex; drawSelection(selected); }
      });
      hoverPending = true;
    };
    overlay.addEventListener("pointermove", queuePointer); overlay.addEventListener("pointerdown", queuePointer);
    overlay.addEventListener("pointerleave", () => { pendingIndex = selected = -1; if (plot) drawSelection(-1); });
    overlay.addEventListener("keydown", event => {
      if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key) || !plot) return;
      event.preventDefault();
      selected = event.key === "Home" ? from : event.key === "End" ? to : selected < 0
        ? (event.key === "ArrowLeft" ? to : from) : clamp(selected + (event.key === "ArrowLeft" ? -1 : 1), from, to);
      drawSelection(selected);
    });
    if (typeof ResizeObserver === "function") new ResizeObserver(scheduleRender).observe(stage);
    else window.addEventListener("resize", scheduleRender);
    updateWindow(0, last);
  } catch (error) {
    byId("chart-panel").hidden = true; byId("chart-error").hidden = false;
    console.error("Forecast chart could not be displayed.", error);
  }
})();
