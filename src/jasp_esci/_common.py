"""Shared QML coercion, base option mixins, D11 helpers, and table utilities for `jasp_esci`."""

from __future__ import annotations

import math
from typing import Any, Sequence

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

import jasp


# ---------------------------------------------------------------------------
# QML envelope unwrapping & coercion
# ---------------------------------------------------------------------------

def unwrap_qml(val: Any) -> Any:
    """Unwrap Qt QML `{value, types}` / `{value, optionKey}` and `$jaspFloat` envelopes."""
    if isinstance(val, dict):
        if "$jaspFloat" in val and len(val) == 1:
            tag = str(val["$jaspFloat"]).strip().lower()
            if tag in ("inf", "+inf", "infinity", "+infinity"):
                return float("inf")
            if tag in ("-inf", "-infinity"):
                return float("-inf")
            if tag == "nan":
                return float("nan")
            try:
                return float(tag)
            except ValueError:
                return val["$jaspFloat"]
        if "value" in val and ("types" in val or "optionKey" in val):
            return unwrap_qml(val["value"])
    return val


def unwrap_dict(data: Any) -> Any:
    """Shallow-unwrap a mapping of QML option envelopes."""
    if not isinstance(data, dict):
        return data
    return {k: unwrap_qml(v) for k, v in data.items()}


def coerce_str(val: Any, default: str = "") -> str:
    v = unwrap_qml(val)
    if v is None:
        return default
    if isinstance(v, list):
        return str(unwrap_qml(v[0])) if v else default
    return str(v)


def coerce_str_list(val: Any) -> list[str]:
    v = unwrap_qml(val)
    if v is None or v == "":
        return []
    if isinstance(v, str):
        return [v] if v else []
    if isinstance(v, list):
        out: list[str] = []
        for item in v:
            u = unwrap_qml(item)
            if isinstance(u, str) and u:
                out.append(u)
            elif isinstance(u, list):
                for sub in u:
                    su = unwrap_qml(sub)
                    if isinstance(su, str) and su:
                        out.append(su)
        return out
    return [str(v)]


def coerce_bool(val: Any, default: bool = False) -> bool:
    v = unwrap_qml(val)
    if v is None:
        return default
    if isinstance(v, list):
        v = unwrap_qml(v[0]) if v else None
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    s = str(v).strip().lower()
    if s in ("true", "1", "yes"):
        return True
    if s in ("false", "0", "no", ""):
        return False
    return bool(v)


def coerce_float(val: Any, default: float = 0.0) -> float:
    v = unwrap_qml(val)
    if isinstance(v, list):
        v = unwrap_qml(v[0]) if v else None
    if v is None or v == "":
        return float(default)
    if isinstance(v, bool):
        return float(int(v))
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip()
    if s.lower() in ("auto", "na", "null", ""):
        return float(default)
    try:
        return float(s)
    except ValueError:
        return float(jasp.parse_formula_num(s, default, "value"))


def coerce_int(val: Any, default: int = 0) -> int:
    fv = coerce_float(val, float(default))
    return int(round(fv)) if math.isfinite(fv) else default


def normalize_conf_level(val: Any, default: float = 0.95) -> float:
    """Normalize QML CIField confidence level (accepts 95 or 0.95 -> 0.95)."""
    fv = coerce_float(val, default)
    if not math.isfinite(fv):
        return default
    if fv > 1.0:
        fv = fv / 100.0
    return min(max(fv, 0.50), 0.9999)


def text_fix(val: Any, default: str) -> str:
    """Mirror Classic jasp_text_fix: return default if blank or 'auto'."""
    s = coerce_str(val, "").strip()
    if s.lower() in ("", "auto"):
        return default
    return s


def numeric_fix(val: Any, default: float | None = None) -> float | None:
    """Mirror Classic jasp_numeric_fix: parse float or return default if blank/'auto'."""
    v = unwrap_qml(val)
    if v is None:
        return default
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v) if math.isfinite(float(v)) else default
    s = str(v).strip()
    if s.lower() in ("", "auto", "na", "null"):
        return default
    try:
        fv = float(s)
        return fv if math.isfinite(fv) else default
    except ValueError:
        return default


def clean_num(val: float | int | None) -> float | None:
    """Keep None as None, finite numbers as float, NaN/Inf preserved per NEO wire contract."""
    if val is None:
        return None
    return float(val)


def ci_label(conf_level: float) -> str:
    pct = 100.0 * conf_level
    if abs(pct - round(pct)) < 1e-6:
        return f"{int(round(pct))}% CI"
    return f"{pct:.1f}% CI"


def pi_label(conf_level: float) -> str:
    pct = 100.0 * conf_level
    if abs(pct - round(pct)) < 1e-6:
        return f"{int(round(pct))}% PI"
    return f"{pct:.1f}% PI"


def make_footnotes(items: Sequence[str | jasp.Footnote | None]) -> list[jasp.Footnote]:
    out: list[jasp.Footnote] = []
    idx = 0
    for item in items:
        if item is None:
            continue
        if isinstance(item, jasp.Footnote):
            out.append(item)
            continue
        txt = str(item).strip()
        if txt:
            idx += 1
            out.append(jasp.Footnote(id=f"fn_{idx}", text=txt))
    return out


def emit_table(
    report: jasp.Report,
    node_id: str,
    title: str,
    *,
    columns: list[jasp.TableColumn],
    rows: Sequence[dict[str, Any]],
    footnotes: list[jasp.Footnote] | None = None,
) -> jasp.TableNode:
    """Emit a strict neo-v2 TableNode containing only keys declared in `columns`."""
    valid_keys = [c.key for c in columns]
    filtered = [{k: row.get(k) for k in valid_keys if k in row} for row in rows]
    return report.table(node_id, title, columns=columns, rows=filtered, footnotes=footnotes)


def emit_summary_dirty_callout(report: jasp.Report, summary_dirty: bool) -> None:
    """Show Classic ESCI reminder callout when sample summary data has not been edited."""
    if not summary_dirty:
        report.callout(
            "summary_replace",
            "For summary data analysis, sample data has been provided. Enter your own values.",
            level="info",
            title="Summary data: Replace sample data with your own values.",
        )


def col_display(data: jasp.Dataset, col: str) -> str:
    """Decode D11 `_end` token to display label safely."""
    if not col:
        return ""
    try:
        return data.display_name(col)
    except Exception:
        return jasp.decode(col)


def safe_node_id(prefix: str, raw: str) -> str:
    """Construct a D11-token-free deterministic node ID."""
    return f"{prefix}_{jasp.slug_node_id(jasp.decode(raw))}"


def has_dataset_columns(data: jasp.Dataset, cols: Sequence[str]) -> bool:
    """Verify all required columns exist in the dataset (handles empty 0-col summary fallback)."""
    if not cols:
        return False
    avail = set(data.columns)
    return all(c in avail for c in cols if c)


# ---------------------------------------------------------------------------
# Base Pydantic models & QML subcomponent option mixins
# ---------------------------------------------------------------------------

class EsciBaseOptions(BaseModel):
    """Base Pydantic model for ESCI options (preserves exact snake_case / mixed QML names)."""

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    conf_level: float = 0.95
    show_details: bool = False

    @model_validator(mode="before")
    @classmethod
    def _unwrap_all(cls, data: Any) -> Any:
        return unwrap_dict(data)

    @field_validator("conf_level", mode="before")
    @classmethod
    def _v_conf_level(cls, v: Any) -> float:
        return normalize_conf_level(v, 0.95)

    @field_validator("show_details", mode="before")
    @classmethod
    def _v_show_details(cls, v: Any) -> bool:
        return coerce_bool(v, False)


class RawOrSummaryMixin(BaseModel):
    switch: str = "from_raw"
    summary_dirty: bool = False

    @field_validator("switch", mode="before")
    @classmethod
    def _v_switch(cls, v: Any) -> str:
        return coerce_str(v, "from_raw")

    @field_validator("summary_dirty", mode="before")
    @classmethod
    def _v_summary_dirty(cls, v: Any) -> bool:
        return coerce_bool(v, False)


class HeOptionsMixin(BaseModel):
    evaluate_hypotheses: bool = False
    null_value: float = 0.0
    null_boundary: float = 0.0
    rope_units: str = "raw"
    null_color: str = "#A40122"

    @field_validator("evaluate_hypotheses", mode="before")
    @classmethod
    def _v_eval_h(cls, v: Any) -> bool:
        return coerce_bool(v, False)

    @field_validator("null_value", "null_boundary", mode="before")
    @classmethod
    def _v_he_float(cls, v: Any) -> float:
        return coerce_float(v, 0.0)

    @field_validator("rope_units", "null_color", mode="before")
    @classmethod
    def _v_he_str(cls, v: Any) -> str:
        return coerce_str(v)


class FigureOptionsMixin(BaseModel):
    width: int = 500
    height: int = 400
    ylab: str = "auto"
    xlab: str = "auto"
    axis_text_y: int = Field(default=14, alias="axis.text.y")
    axis_title_y: int = Field(default=15, alias="axis.title.y")
    axis_text_x: int = Field(default=14, alias="axis.text.x")
    axis_title_x: int = Field(default=15, alias="axis.title.x")
    ymin: Any = "auto"
    ymax: Any = "auto"
    ybreaks: Any = "auto"
    simple_contrast_labels: bool = True
    difference_axis_units: str = "raw"
    difference_axis_breaks: Any = "auto"
    error_scale: float = 0.25
    error_layout: str = "halfeye"
    data_layout: str = "random"
    data_spread: float = 0.25
    error_nudge: float = 0.3

    @field_validator("width", "height", "axis_text_y", "axis_title_y", "axis_text_x", "axis_title_x", mode="before")
    @classmethod
    def _v_fig_int(cls, v: Any) -> int:
        return coerce_int(v, 400)

    @field_validator("error_scale", "data_spread", "error_nudge", mode="before")
    @classmethod
    def _v_fig_float(cls, v: Any) -> float:
        return coerce_float(v, 0.25)

    @field_validator("simple_contrast_labels", mode="before")
    @classmethod
    def _v_fig_bool(cls, v: Any) -> bool:
        return coerce_bool(v, True)


class ScatterplotOptionsMixin(BaseModel):
    sp_plot_width: int = 550
    sp_plot_height: int = 450
    histogram_bins: int = 12
    sp_ylab: str = "auto"
    sp_xlab: str = "auto"
    sp_axis_text_y: int = Field(default=14, alias="sp_axis.text.y")
    sp_axis_title_y: int = Field(default=15, alias="sp_axis.title.y")
    sp_axis_text_x: int = Field(default=14, alias="sp_axis.text.x")
    sp_axis_title_x: int = Field(default=15, alias="sp_axis.title.x")
    sp_ymin: Any = "auto"
    sp_ymax: Any = "auto"
    sp_ybreaks: Any = "auto"
    sp_xmin: Any = "auto"
    sp_xmax: Any = "auto"
    sp_xbreaks: Any = "auto"
    show_mean_lines: bool = False
    plot_as_z: bool = False
    show_r: bool = False

    @field_validator(
        "sp_plot_width",
        "sp_plot_height",
        "histogram_bins",
        "sp_axis_text_y",
        "sp_axis_title_y",
        "sp_axis_text_x",
        "sp_axis_title_x",
        mode="before",
    )
    @classmethod
    def _v_sp_int(cls, v: Any) -> int:
        return coerce_int(v, 14)

    @field_validator("show_mean_lines", "plot_as_z", "show_r", mode="before")
    @classmethod
    def _v_sp_bool(cls, v: Any) -> bool:
        return coerce_bool(v, False)


class AestheticsSingleMixin(BaseModel):
    shape_summary: str = "circle filled"
    size_summary: Any = 4
    color_summary: str = "#008DF9"
    fill_summary: str = "#008DF9"
    alpha_summary: Any = 0.0
    linetype_summary: str = "solid"
    size_interval: Any = 3
    color_interval: str = "black"
    alpha_interval: Any = 0.0
    fill_error: str = "gray75"
    alpha_error: Any = 0.0
    shape_raw: str = "circle filled"
    size_raw: Any = 2
    color_raw: str = "#008DF9"
    fill_raw: str = "NA"
    alpha_raw: Any = 0.0


class AestheticsGroupMixin(BaseModel):
    shape_summary_reference: str = "circle filled"
    shape_summary_comparison: str = "circle filled"
    shape_summary_difference: str = "triangle filled"
    shape_summary_unused: str = "circle filled"
    size_summary_reference: Any = 4
    size_summary_comparison: Any = 4
    size_summary_difference: Any = 4
    size_summary_unused: Any = 4
    color_summary_reference: str = "#008DF9"
    color_summary_comparison: str = "#009F81"
    color_summary_difference: str = "black"
    color_summary_unused: str = "gray65"
    fill_summary_reference: str = "#008DF9"
    fill_summary_comparison: str = "#009F81"
    fill_summary_difference: str = "black"
    fill_summary_unused: str = "gray65"
    alpha_summary_reference: Any = 0.0
    alpha_summary_comparison: Any = 0.0
    alpha_summary_difference: Any = 0.0
    alpha_summary_unused: Any = 0.0
    linetype_summary_reference: str = "solid"
    linetype_summary_comparison: str = "solid"
    linetype_summary_difference: str = "solid"
    linetype_summary_unused: str = "solid"
    size_interval_reference: Any = 3
    size_interval_comparison: Any = 3
    size_interval_difference: Any = 3
    size_interval_unused: Any = 3
    color_interval_reference: str = "black"
    color_interval_comparison: str = "black"
    color_interval_difference: str = "black"
    color_interval_unused: str = "gray65"
    alpha_interval_reference: Any = 0.0
    alpha_interval_comparison: Any = 0.0
    alpha_interval_difference: Any = 0.0
    alpha_interval_unused: Any = 0.0
    fill_error_reference: str = "gray75"
    fill_error_comparison: str = "gray75"
    fill_error_difference: str = "gray75"
    fill_error_unused: str = "gray75"
    alpha_error_reference: Any = 0.0
    alpha_error_comparison: Any = 0.0
    alpha_error_difference: Any = 0.0
    alpha_error_unused: Any = 0.0
    shape_raw_reference: str = "circle filled"
    shape_raw_comparison: str = "circle filled"
    shape_raw_difference: str = "triangle filled"
    shape_raw_unused: str = "circle filled"
    size_raw_reference: Any = 2
    size_raw_comparison: Any = 2
    size_raw_difference: Any = 2
    size_raw_unused: Any = 1
    color_raw_reference: str = "#008DF9"
    color_raw_comparison: str = "#009F81"
    color_raw_difference: str = "#E20134"
    color_raw_unused: str = "gray65"
    fill_raw_reference: str = "NA"
    fill_raw_comparison: str = "NA"
    fill_raw_difference: str = "NA"
    fill_raw_unused: str = "NA"
    alpha_raw_reference: Any = 0.0
    alpha_raw_comparison: Any = 0.0
    alpha_raw_difference: Any = 0.0
    alpha_raw_unused: Any = 0.0


class MetaFigureAndAestheticsMixin(BaseModel):
    # Esci.MetaFigureOptions
    width: int = 600
    height: int = 500
    meta_diamond_height: float = 0.25
    report_CIs: bool = False
    axis_text_y: int = Field(default=14, alias="axis.text.y")
    axis_text_x: int = Field(default=14, alias="axis.text.x")
    axis_title_x: int = Field(default=15, alias="axis.title.x")
    xlab: str = "auto"
    xmin: Any = "auto"
    xmax: Any = "auto"
    xbreaks: Any = "auto"
    mark_zero: bool = False
    dlab: str = "auto"
    dmin: Any = "auto"
    dmax: Any = "auto"
    dbreaks: Any = "auto"
    size_base: float = 2.0
    size_multiplier: float = 3.0

    # Esci.MetaAesthetics
    shape_raw_reference: str = "square filled"
    shape_raw_comparison: str = "square filled"
    shape_summary_difference: str = "triangle filled"
    shape_raw_unused: str = "square filled"
    color_raw_reference: str = "#008DF9"
    color_raw_comparison: str = "#009F81"
    color_summary_difference: str = "black"
    color_raw_unused: str = "gray65"
    fill_raw_reference: str = "#008DF9"
    fill_raw_comparison: str = "#009F81"
    fill_summary_difference: str = "black"
    fill_raw_unused: str = "gray65"
    alpha_raw_reference: Any = 0.0
    alpha_raw_comparison: Any = 0.0
    alpha_summary_difference: Any = 0.0
    alpha_raw_unused: Any = 0.0
    linetype_raw_reference: str = "solid"
    linetype_raw_comparison: str = "solid"
    linetype_summary_difference: str = "solid"
    linetype_raw_unused: str = "solid"
    size_interval_reference: Any = 0.5
    size_interval_comparison: Any = 0.5
    size_interval_difference: Any = 0.5
    size_interval_unused: Any = 0.5
    color_interval_reference: str = "black"
    color_interval_comparison: str = "black"
    color_interval_difference: str = "black"
    color_interval_unused: str = "black"
    alpha_interval_reference: Any = 0.0
    alpha_interval_comparison: Any = 0.0
    alpha_interval_difference: Any = 0.0
    alpha_interval_unused: Any = 0.0
    color_summary_overall: str = "black"
    fill_summary_overall: str = "black"
    alpha_summary_overall: Any = 0.0
    color_summary_reference: str = "#008DF9"
    fill_summary_reference: str = "#008DF9"
    alpha_summary_reference: Any = 0.0
    color_summary_comparison: str = "#009F81"
    fill_summary_comparison: str = "#009F81"
    alpha_summary_comparison: Any = 0.0
    color_summary_unused: str = "gray75"
    fill_summary_unused: str = "gray75"
    alpha_summary_unused: Any = 0.0

    @field_validator("width", "height", "axis_text_y", "axis_text_x", "axis_title_x", mode="before")
    @classmethod
    def _v_mf_int(cls, v: Any) -> int:
        return coerce_int(v, 500)

    @field_validator("meta_diamond_height", "size_base", "size_multiplier", mode="before")
    @classmethod
    def _v_mf_float(cls, v: Any) -> float:
        return coerce_float(v, 1.0)

    @field_validator("report_CIs", "mark_zero", mode="before")
    @classmethod
    def _v_mf_bool(cls, v: Any) -> bool:
        return coerce_bool(v, False)
