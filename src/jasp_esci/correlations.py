"""ESCI Correlation analyses (`jasp_estimate_r`, `jasp_estimate_rdiff_two`)."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from pydantic import field_validator

import jasp

from ._common import (
    emit_table,
    AestheticsGroupMixin,
    AestheticsSingleMixin,
    EsciBaseOptions,
    FigureOptionsMixin,
    HeOptionsMixin,
    RawOrSummaryMixin,
    ScatterplotOptionsMixin,
    ci_label,
    coerce_bool,
    coerce_float,
    coerce_int,
    coerce_str,
    col_display,
    emit_summary_dirty_callout,
    has_dataset_columns,
    numeric_fix,
    text_fix,
)
from ._plots import (
    build_esci_scatterplot,
    build_estimation_diff_plot,
    build_single_estimation_plot,
)
from ._stats import (
    ci_cor,
    ci_cor2,
    describe_vector,
    evaluate_hypothesis,
    ols_simple_regression,
)


# ---------------------------------------------------------------------------
# Option Models
# ---------------------------------------------------------------------------

class EstimateROptions(
    EsciBaseOptions,
    RawOrSummaryMixin,
    FigureOptionsMixin,
    ScatterplotOptionsMixin,
    AestheticsSingleMixin,
    HeOptionsMixin,
):
    x: str = ""
    y: str = ""
    r: float = 0.5
    n: float = 20.0
    x_variable_name: str = ""
    y_variable_name: str = ""
    do_regression: bool = False
    show_line: bool = False
    show_line_CI: bool = False
    show_residuals: bool = False
    show_PI: bool = False
    predict_from_x: Any = ""

    # Scatterplot aesthetics controls present in jasp_estimate_r.qml
    sp_shape_raw_reference: str = "circle filled"
    sp_size_raw_reference: Any = 3
    sp_color_raw_reference: str = "black"
    sp_fill_raw_reference: str = "#008DF9"
    sp_alpha_raw_reference: Any = 75
    sp_linetype_summary_reference: str = "solid"
    sp_linetype_PI_reference: str = "dotted"
    sp_linetype_residual_reference: str = "solid"
    sp_size_summary_reference: Any = 3
    sp_size_PI_reference: Any = 2
    sp_size_residual_reference: Any = 1
    sp_color_summary_reference: str = "#008DF9"
    sp_color_PI_reference: str = "#E20134"
    sp_color_residual_reference: str = "#E20134"
    sp_alpha_summary_reference: Any = 75
    sp_alpha_PI_reference: Any = 0
    sp_alpha_residual_reference: Any = 0
    sp_prediction_label: Any = 5
    sp_prediction_color: str = "#E20134"
    sp_linetype_ref: str = "dotted"
    sp_linetype_PI: str = "solid"
    sp_linetype_CI: str = "solid"
    sp_size_ref: Any = 1
    sp_size_PI: Any = 2
    sp_size_CI: Any = 4
    sp_color_ref: str = "gray60"
    sp_color_PI: str = "#E20134"
    sp_color_CI: str = "#008DF9"
    sp_alpha_ref: Any = 0
    sp_alpha_PI: Any = 0
    sp_alpha_CI: Any = 0

    @field_validator("x", "y", "x_variable_name", "y_variable_name", mode="before")
    @classmethod
    def _v_str(cls, v: Any) -> str:
        return coerce_str(v, "")

    @field_validator("r", "n", mode="before")
    @classmethod
    def _v_float(cls, v: Any) -> float:
        return coerce_float(v, 0.0)

    @field_validator("do_regression", "show_line", "show_line_CI", "show_residuals", "show_PI", mode="before")
    @classmethod
    def _v_bool(cls, v: Any) -> bool:
        return coerce_bool(v, False)


class EstimateRDiffTwoOptions(
    EsciBaseOptions,
    RawOrSummaryMixin,
    FigureOptionsMixin,
    ScatterplotOptionsMixin,
    AestheticsGroupMixin,
    HeOptionsMixin,
):
    x: str = ""
    y: str = ""
    grouping_variable: str = ""
    reference_level_name: str = ""
    comparison_level_name: str = ""
    reference_r: float = 0.5
    comparison_r: float = 0.75
    reference_n: float = 20.0
    comparison_n: float = 20.0
    x_variable_name: str = ""
    y_variable_name: str = ""
    grouping_variable_name: str = ""
    show_line: bool = False
    show_line_CI: bool = False

    # Scatterplot aesthetics controls present in jasp_estimate_rdiff_two.qml
    sp_shape_raw_reference: str = "circle filled"
    sp_shape_raw_comparison: str = "circle filled"
    sp_size_raw_reference: Any = 3
    sp_size_raw_comparison: Any = 3
    sp_size_raw_unused: Any = 2
    sp_color_raw_reference: str = "black"
    sp_color_raw_comparison: str = "black"
    sp_color_raw_unused: str = "black"
    sp_fill_raw_reference: str = "#008DF9"
    sp_fill_raw_comparison: str = "#009F81"
    sp_fill_raw_unused: str = "NA"
    sp_alpha_raw_reference: Any = 75
    sp_alpha_raw_comparison: Any = 75
    sp_alpha_raw_unused: Any = 75
    sp_linetype_summary_reference: str = "solid"
    sp_linetype_summary_comparison: str = "solid"
    sp_size_summary_reference: Any = 2
    sp_size_summary_comparison: Any = 2
    sp_color_summary_reference: str = "#008DF9"
    sp_color_summary_comparison: str = "#009F81"
    sp_alpha_summary_reference: Any = 75
    sp_alpha_summary_comparison: Any = 75

    @field_validator(
        "x",
        "y",
        "grouping_variable",
        "reference_level_name",
        "comparison_level_name",
        "x_variable_name",
        "y_variable_name",
        "grouping_variable_name",
        mode="before",
    )
    @classmethod
    def _v_str(cls, v: Any) -> str:
        return coerce_str(v, "")

    @field_validator("reference_r", "comparison_r", "reference_n", "comparison_n", mode="before")
    @classmethod
    def _v_float(cls, v: Any) -> float:
        return coerce_float(v, 0.0)

    @field_validator("show_line", "show_line_CI", mode="before")
    @classmethod
    def _v_bool(cls, v: Any) -> bool:
        return coerce_bool(v, False)


# ---------------------------------------------------------------------------
# Cached computation steps
# ---------------------------------------------------------------------------

@jasp.step(cache="auto")
def _compute_r_raw_step(
    sub: jasp.DatasetView,
    x_col: str,
    y_col: str,
    conf_level: float,
) -> dict[str, Any]:
    df = sub.to_polars(include_row_id=True)
    rids = df["__row_id"].to_list()
    x_name = col_display(sub, x_col)
    y_name = col_display(sub, y_col)

    x_raw = df[x_col].cast(float, strict=False).to_numpy().astype(np.float64, copy=False)
    y_raw = df[y_col].cast(float, strict=False).to_numpy().astype(np.float64, copy=False)
    n_tot = int(x_raw.size)

    x_ok = np.isfinite(x_raw)
    y_ok = np.isfinite(y_raw)
    ov_x = describe_vector(x_raw[x_ok], name=x_name, conf_level=conf_level, missing=n_tot - int(np.sum(x_ok)), order_stat_median_ci=True)
    ov_y = describe_vector(y_raw[y_ok], name=y_name, conf_level=conf_level, missing=n_tot - int(np.sum(y_ok)), order_stat_median_ci=True)

    pair_ok = x_ok & y_ok
    xv = x_raw[pair_ok]
    yv = y_raw[pair_ok]
    valid_rids = [int(rids[i]) for i, ok in enumerate(pair_ok) if ok]
    n_pairs = int(xv.size)

    if n_pairs >= 3 and float(np.std(xv, ddof=1)) > 0 and float(np.std(yv, ddof=1)) > 0:
        r_val = float(np.corrcoef(xv, yv)[0, 1])
    else:
        r_val = float("nan")

    r_info = ci_cor(r_val, n_pairs, conf_level=conf_level)
    reg = ols_simple_regression(xv, yv, conf_level=conf_level)
    r_info["syx"] = reg["syx"] if reg.get("valid") else float("nan")
    r_info["x_variable_name"] = x_name
    r_info["y_variable_name"] = y_name
    r_info["effect"] = f"{x_name} and {y_name}"

    return {
        "overview": [ov_x, ov_y],
        "es_r": r_info,
        "reg": reg,
        "x_vals": xv,
        "y_vals": yv,
        "row_ids": valid_rids,
        "x_name": x_name,
        "y_name": y_name,
    }


@jasp.step(cache="auto")
def _compute_rdiff_two_raw_step(
    sub: jasp.DatasetView,
    x_col: str,
    y_col: str,
    g_col: str,
    conf_level: float,
) -> dict[str, Any]:
    df = sub.to_polars(include_row_id=True)
    rids = df["__row_id"].to_list()
    x_name = col_display(sub, x_col)
    y_name = col_display(sub, y_col)
    g_name = col_display(sub, g_col)

    levels = jasp.factor_levels(df[g_col], observed_only=True)
    if len(levels) < 2:
        return {"error": f"Grouping variable '{g_name}' must have at least 2 observed levels.", "levels": levels}

    ref_lvl, comp_lvl = levels[0], levels[1]
    x_all = df[x_col].cast(float, strict=False).to_numpy().astype(np.float64, copy=False)
    y_all = df[y_col].cast(float, strict=False).to_numpy().astype(np.float64, copy=False)
    g_str = [str(v) if v is not None else "" for v in df[g_col].to_list()]

    overview_rows: list[dict[str, Any]] = []
    for var_name, arr in [(x_name, x_all), (y_name, y_all)]:
        for lvl in (ref_lvl, comp_lvl):
            idx_g = [i for i, gv in enumerate(g_str) if gv == lvl]
            sub_arr = arr[idx_g]
            ok = np.isfinite(sub_arr)
            d_row = describe_vector(
                sub_arr[ok],
                name=var_name,
                conf_level=conf_level,
                missing=int(sub_arr.size - np.sum(ok)),
                order_stat_median_ci=False,
            )
            d_row["grouping_variable_level"] = lvl
            overview_rows.append(d_row)

    # Per-group correlations and OLS fits
    def _group_pair(lvl: str) -> tuple[np.ndarray, np.ndarray, list[int]]:
        idxs = [i for i, gv in enumerate(g_str) if gv == lvl and math.isfinite(x_all[i]) and math.isfinite(y_all[i])]
        return x_all[idxs], y_all[idxs], [int(rids[i]) for i in idxs]

    xr, yr, rids_r = _group_pair(ref_lvl)
    xc, yc, rids_c = _group_pair(comp_lvl)
    r_ref = float(np.corrcoef(xr, yr)[0, 1]) if (xr.size >= 3 and np.std(xr, ddof=1) > 0 and np.std(yr, ddof=1) > 0) else float("nan")
    r_comp = float(np.corrcoef(xc, yc)[0, 1]) if (xc.size >= 3 and np.std(xc, ddof=1) > 0 and np.std(yc, ddof=1) > 0) else float("nan")

    res2 = ci_cor2(r_comp, int(xc.size), r_ref, int(xr.size), conf_level=conf_level)
    reg_ref = ols_simple_regression(xr, yr, conf_level=conf_level)
    reg_comp = ols_simple_regression(xc, yc, conf_level=conf_level)

    # Scatter points across ref and comp (plus any unused levels preserved in order)
    pair_idxs = [i for i in range(len(g_str)) if g_str[i] in levels and math.isfinite(x_all[i]) and math.isfinite(y_all[i])]
    return {
        "error": None,
        "x_name": x_name,
        "y_name": y_name,
        "g_name": g_name,
        "levels": levels,
        "ref_lvl": ref_lvl,
        "comp_lvl": comp_lvl,
        "overview": overview_rows,
        "res2": res2,
        "reg_models": {ref_lvl: reg_ref, comp_lvl: reg_comp},
        "scatter_x": x_all[pair_idxs],
        "scatter_y": y_all[pair_idxs],
        "scatter_g": [g_str[i] for i in pair_idxs],
        "scatter_rids": [int(rids[i]) for i in pair_idxs],
    }


# ---------------------------------------------------------------------------
# Helpers for shared correlation tables
# ---------------------------------------------------------------------------

def _r_overview_columns(conf_level: float, show_details: bool, grouping_title: str | None = None) -> list[jasp.TableColumn]:
    ci_lbl = ci_label(conf_level)
    cols: list[jasp.TableColumn] = [
        jasp.TableColumn(key="outcome_variable_name", label="Outcome variable", type="string", combineAbove=True),
    ]
    if grouping_title is not None:
        cols.append(jasp.TableColumn(key="grouping_variable_level", label=grouping_title, type="string"))
    cols.extend(
        [
            jasp.TableColumn(key="mean", label="M", type="number"),
            jasp.TableColumn(key="mean_LL", label="LL", type="number", overtitle=ci_lbl),
            jasp.TableColumn(key="mean_UL", label="UL", type="number", overtitle=ci_lbl),
        ]
    )
    if show_details:
        cols.extend(
            [
                jasp.TableColumn(key="moe", label="MoE", type="number"),
                jasp.TableColumn(key="mean_SE", label="SE_Mean", type="number"),
            ]
        )
    cols.append(jasp.TableColumn(key="median", label="Mdn", type="number"))
    if show_details:
        cols.extend(
            [
                jasp.TableColumn(key="median_LL", label="LL", type="number", overtitle=ci_lbl),
                jasp.TableColumn(key="median_UL", label="UL", type="number", overtitle=ci_lbl),
                jasp.TableColumn(key="median_SE", label="SE_Median", type="number"),
            ]
        )
    cols.append(jasp.TableColumn(key="sd", label="s", type="number"))
    if show_details:
        cols.extend(
            [
                jasp.TableColumn(key="min", label="Minimum", type="number"),
                jasp.TableColumn(key="max", label="Maximum", type="number"),
                jasp.TableColumn(key="q1", label="25th", type="number", overtitle="Percentile"),
                jasp.TableColumn(key="q3", label="75th", type="number", overtitle="Percentile"),
            ]
        )
    cols.extend(
        [
            jasp.TableColumn(key="n", label="n" if grouping_title else "N", type="int"),
            jasp.TableColumn(key="missing", label="Missing", type="int"),
        ]
    )
    if show_details:
        cols.append(jasp.TableColumn(key="df", label="df", type="int"))
    return cols


def _he_r_columns(is_interval: bool) -> list[jasp.TableColumn]:
    cols: list[jasp.TableColumn] = [
        jasp.TableColumn(key="outcome_variable_name", label="Outcome variable", type="string"),
        jasp.TableColumn(key="effect", label="Effect", type="string"),
    ]
    if is_interval:
        cols.append(jasp.TableColumn(key="rope", label="H₀", type="string"))
        cols.append(jasp.TableColumn(key="CI", label="CI", type="string"))
        cols.append(jasp.TableColumn(key="rope_compare", label="Compare CI with H₀", type="string"))
        cols.append(jasp.TableColumn(key="p_result", label="p, two tailed", type="string"))
    else:
        cols.append(jasp.TableColumn(key="null_words", label="H₀", type="string"))
        cols.append(jasp.TableColumn(key="CI", label="CI", type="string"))
        cols.append(jasp.TableColumn(key="CI_compare", label="Compare CI with H₀", type="string"))
        cols.append(jasp.TableColumn(key="p", label="p, two tailed", type="pvalue"))
        cols.append(jasp.TableColumn(key="null_decision", label="H₀ decision", type="string"))
    cols.append(jasp.TableColumn(key="conclusion", label="Conclusion", type="string"))
    return cols


# ---------------------------------------------------------------------------
# Analysis 7: jasp_estimate_r
# ---------------------------------------------------------------------------

@jasp.analysis("jasp_estimate_r")
def run_jasp_estimate_r(data: jasp.Dataset, opts: EstimateROptions) -> jasp.Report:
    report = jasp.Report()
    from_raw = opts.switch == "from_raw"
    ci_lbl = ci_label(opts.conf_level)

    r_cols: list[jasp.TableColumn] = [
        jasp.TableColumn(key="x_variable_name", label="X variable", type="string", combineAbove=True),
        jasp.TableColumn(key="y_variable_name", label="Y variable", type="string", combineAbove=True),
        jasp.TableColumn(key="effect", label="Effect", type="string"),
        jasp.TableColumn(key="effect_size", label="r", type="number"),
        jasp.TableColumn(key="LL", label="LL", type="number", overtitle=ci_lbl),
        jasp.TableColumn(key="UL", label="UL", type="number", overtitle=ci_lbl),
    ]
    if from_raw:
        r_cols.append(jasp.TableColumn(key="syx", label="s_Y.X", type="number"))
    if opts.show_details:
        r_cols.append(jasp.TableColumn(key="SE", label="SE_r", type="number"))
    r_cols.extend(
        [
            jasp.TableColumn(key="n", label="n_pairs", type="int"),
            jasp.TableColumn(key="df", label="df", type="int"),
        ]
    )

    if from_raw:
        ready = bool(opts.x) and bool(opts.y) and has_dataset_columns(data, [opts.x, opts.y])
        ov_cols = _r_overview_columns(opts.conf_level, opts.show_details)
        if not ready:
            emit_table(report, "overviewTable", "Overview", columns=ov_cols, rows=[])
            emit_table(report, "es_r", "Linear Correlation", columns=r_cols, rows=[])
            return report

        sub = data.select([opts.x, opts.y])
        res = _compute_r_raw_step(sub, opts.x, opts.y, opts.conf_level)
        es_r = res["es_r"]
        if es_r["n"] < 3:
            report.callout(
                "insufficient_obs",
                f"Correlation requires at least 3 complete (X, Y) pairs (found {es_r['n']}).",
                level="warning",
                title="Insufficient Observations",
            )
            emit_table(report, "overviewTable", "Overview", columns=ov_cols, rows=res["overview"])
            emit_table(report, "es_r", "Linear Correlation", columns=r_cols, rows=[])
            return report

        emit_table(report, "overviewTable", "Overview", columns=ov_cols, rows=res["overview"])
        emit_table(report, "es_r", "Linear Correlation", columns=r_cols, rows=[es_r])

        if opts.do_regression:
            reg = res["reg"]
            reg_cols = [
                jasp.TableColumn(key="component", label="Component", type="string"),
                jasp.TableColumn(key="values", label="Value", type="number"),
                jasp.TableColumn(key="LL", label="LL", type="number", overtitle=ci_lbl),
                jasp.TableColumn(key="UL", label="UL", type="number", overtitle=ci_lbl),
            ]
            reg_rows = (
                [
                    {"component": "Intercept (a)", "values": reg["intercept"], "LL": reg["intercept_LL"], "UL": reg["intercept_UL"]},
                    {"component": "Slope (b)", "values": reg["slope"], "LL": reg["slope_LL"], "UL": reg["slope_UL"]},
                ]
                if reg.get("valid")
                else []
            )
            emit_table(report, "regression", "Regression", columns=reg_cols, rows=reg_rows)
    else:
        emit_summary_dirty_callout(report, opts.summary_dirty)
        n_val = int(round(opts.n))
        ready = (-1.0 < opts.r < 1.0) and (n_val > 3)
        if not ready:
            report.callout(
                "invalid_summary",
                "Summary correlation requires -1 < r < 1 and sample size N > 3.",
                level="warning",
                title="Invalid Summary Input",
            )
            emit_table(report, "es_r", "Linear Correlation", columns=r_cols, rows=[])
            return report

        x_name = text_fix(opts.x_variable_name, "X variable")
        y_name = text_fix(opts.y_variable_name, "Y variable")
        es_r = ci_cor(opts.r, n_val, conf_level=opts.conf_level, null_r=opts.null_value if opts.evaluate_hypotheses else 0.0)
        es_r["x_variable_name"] = x_name
        es_r["y_variable_name"] = y_name
        es_r["effect"] = f"{x_name} and {y_name}"
        emit_table(report, "es_r", "Linear Correlation", columns=r_cols, rows=[es_r])
        res = None

    # Hypothesis evaluation
    if opts.evaluate_hypotheses:
        r_for_test = ci_cor(es_r["effect_size"], es_r["n"], conf_level=opts.conf_level, null_r=opts.null_value)
        he_row = evaluate_hypothesis(
            effect_label=es_r["effect"],
            outcome_variable_name=es_r["effect"],
            estimate=es_r["effect_size"],
            ci_ll=es_r["LL"],
            ci_ul=es_r["UL"],
            conf_level=opts.conf_level,
            null_value=opts.null_value,
            null_boundary=opts.null_boundary,
            param_symbol="ρ",
            p_value=r_for_test["p"],
            is_t=False,
        )
        emit_table(report, "heTable", "Hypothesis Evaluation", columns=_he_r_columns(opts.null_boundary > 0), rows=[he_row])

    # Scatterplot (raw mode)
    if from_raw and res is not None:
        pred_x = numeric_fix(opts.predict_from_x, None) if opts.do_regression else None
        sp_w = max(260, min(900, int(opts.sp_plot_width)))
        sp_h = max(240, min(800, int(opts.sp_plot_height)))
        sp_chart = build_esci_scatterplot(
            res["x_vals"],
            res["y_vals"],
            row_ids=res["row_ids"],
            x_label=res["x_name"],
            y_label=res["y_name"],
            reg_models={"_all": res["reg"]},
            show_line=opts.show_line and opts.do_regression,
            show_line_ci=opts.show_line_CI and opts.do_regression,
            show_pi=opts.show_PI and opts.do_regression,
            show_residuals=opts.show_residuals and opts.do_regression,
            show_mean_lines=opts.show_mean_lines,
            plot_as_z=opts.plot_as_z,
            show_r=opts.show_r,
            r_value=es_r["effect_size"],
            predict_from_x=pred_x,
            xlab=opts.sp_xlab,
            ylab=opts.sp_ylab,
            xmin=opts.sp_xmin,
            xmax=opts.sp_xmax,
            ymin=opts.sp_ymin,
            ymax=opts.sp_ymax,
            xbreaks=opts.sp_xbreaks,
            ybreaks=opts.sp_ybreaks,
            width=sp_w,
            height=sp_h,
        )
        report.plot("scatterPlot", "Scatterplot", sp_chart, width=sp_w, height=sp_h)

    # Correlation estimation figure
    rope_tuple = (
        (opts.null_value - opts.null_boundary, opts.null_value + opts.null_boundary)
        if (opts.evaluate_hypotheses and opts.null_boundary > 0)
        else None
    )
    est_w = max(240, min(900, int(opts.width)))
    est_h = max(240, min(700, int(opts.height)))
    est_chart = build_single_estimation_plot(
        [
            {
                "label": es_r["effect"],
                "est": es_r["effect_size"],
                "ll": es_r["LL"],
                "ul": es_r["UL"],
            }
        ],
        y_title="r",
        x_title="",
        y_domain=[-1.0, 1.0],
        ymin=opts.ymin,
        ymax=opts.ymax,
        ybreaks=opts.ybreaks,
        xlab=opts.xlab,
        ylab=opts.ylab,
        error_layout="none",
        rope=rope_tuple,
        null_value=opts.null_value if opts.evaluate_hypotheses else None,
        width=est_w,
        height=est_h,
    )
    report.plot("mdiffPlot", "Estimation Figure", est_chart, width=est_w, height=est_h)
    return report


# ---------------------------------------------------------------------------
# Analysis 8: jasp_estimate_rdiff_two
# ---------------------------------------------------------------------------

@jasp.analysis("jasp_estimate_rdiff_two")
def run_jasp_estimate_rdiff_two(data: jasp.Dataset, opts: EstimateRDiffTwoOptions) -> jasp.Report:
    report = jasp.Report()
    from_raw = opts.switch == "from_raw"
    ci_lbl = ci_label(opts.conf_level)

    if from_raw:
        g_title = col_display(data, opts.grouping_variable) if opts.grouping_variable else "Grouping variable"
    else:
        g_title = text_fix(opts.grouping_variable_name, "Grouping variable")

    r_cols: list[jasp.TableColumn] = [
        jasp.TableColumn(key="x_variable_name", label="X variable", type="string", combineAbove=True),
        jasp.TableColumn(key="y_variable_name", label="Y variable", type="string", combineAbove=True),
        jasp.TableColumn(key="effect", label=g_title, type="string"),
        jasp.TableColumn(key="effect_size", label="r", type="number"),
        jasp.TableColumn(key="LL", label="LL", type="number", overtitle=ci_lbl),
        jasp.TableColumn(key="UL", label="UL", type="number", overtitle=ci_lbl),
    ]
    if opts.show_details:
        r_cols.append(jasp.TableColumn(key="SE", label="SE_r", type="number"))
    r_cols.extend(
        [
            jasp.TableColumn(key="n", label="n_pairs", type="int"),
            jasp.TableColumn(key="df", label="df", type="int"),
        ]
    )

    diff_cols: list[jasp.TableColumn] = [
        jasp.TableColumn(key="x_variable_name", label="X-variable", type="string", combineAbove=True),
        jasp.TableColumn(key="y_variable_name", label="Y-variable", type="string", combineAbove=True),
        jasp.TableColumn(key="effect", label=f"{g_title} Effect", type="string"),
        jasp.TableColumn(key="effect_size", label="r", type="number"),
        jasp.TableColumn(key="LL", label="LL", type="number", overtitle=ci_lbl),
        jasp.TableColumn(key="UL", label="UL", type="number", overtitle=ci_lbl),
        jasp.TableColumn(key="n", label="n_pairs", type="int"),
        jasp.TableColumn(key="df", label="df", type="int"),
    ]

    if from_raw:
        ready = (
            bool(opts.x)
            and bool(opts.y)
            and bool(opts.grouping_variable)
            and has_dataset_columns(data, [opts.x, opts.y, opts.grouping_variable])
        )
        ov_cols = _r_overview_columns(opts.conf_level, opts.show_details, grouping_title=g_title)
        if not ready:
            emit_table(report, "overviewTable", "Overview", columns=ov_cols, rows=[])
            emit_table(report, "es_r", "Correlation", columns=r_cols, rows=[])
            emit_table(report, "es_r_difference", "Difference in Correlation", columns=diff_cols, rows=[])
            return report

        sub = data.select([opts.x, opts.y, opts.grouping_variable])
        res = _compute_rdiff_two_raw_step(sub, opts.x, opts.y, opts.grouping_variable, opts.conf_level)
        if res.get("error"):
            report.callout("group_error", res["error"], level="warning", title="Invalid Grouping Variable")
            emit_table(report, "overviewTable", "Overview", columns=ov_cols, rows=[])
            emit_table(report, "es_r", "Correlation", columns=r_cols, rows=[])
            emit_table(report, "es_r_difference", "Difference in Correlation", columns=diff_cols, rows=[])
            return report

        x_name, y_name = res["x_name"], res["y_name"]
        ref_lvl, comp_lvl = res["ref_lvl"], res["comp_lvl"]
        res2 = res["res2"]
        emit_table(report, "overviewTable", "Overview", columns=ov_cols, rows=res["overview"])
    else:
        emit_summary_dirty_callout(report, opts.summary_dirty)
        n_ref = int(round(opts.reference_n))
        n_comp = int(round(opts.comparison_n))
        ready = (-1.0 < opts.reference_r < 1.0) and (-1.0 < opts.comparison_r < 1.0) and (n_ref > 3) and (n_comp > 3)
        if not ready:
            report.callout(
                "invalid_summary",
                "Summary correlation difference requires -1 < r < 1 and sample sizes N > 3 for both groups.",
                level="warning",
                title="Invalid Summary Input",
            )
            emit_table(report, "es_r", "Correlation", columns=r_cols, rows=[])
            emit_table(report, "es_r_difference", "Difference in Correlation", columns=diff_cols, rows=[])
            return report

        x_name = text_fix(opts.x_variable_name, "X variable")
        y_name = text_fix(opts.y_variable_name, "Y variable")
        ref_lvl = text_fix(opts.reference_level_name, "Reference level")
        comp_lvl = text_fix(opts.comparison_level_name, "Comparison level")
        res2 = ci_cor2(opts.comparison_r, n_comp, opts.reference_r, n_ref, conf_level=opts.conf_level)
        res = None

    c_r = res2["comp"]
    r_r = res2["ref"]
    d_r = res2["diff"]
    diff_label = f"{comp_lvl} ‒ {ref_lvl}"

    es_r_rows = [
        {"x_variable_name": x_name, "y_variable_name": y_name, "effect": comp_lvl, **c_r},
        {"x_variable_name": x_name, "y_variable_name": y_name, "effect": ref_lvl, **r_r},
    ]
    es_rdiff_rows = [
        {"x_variable_name": x_name, "y_variable_name": y_name, "effect": comp_lvl, "effect_size": c_r["effect_size"], "LL": c_r["LL"], "UL": c_r["UL"], "n": c_r["n"], "df": c_r["df"]},
        {"x_variable_name": x_name, "y_variable_name": y_name, "effect": ref_lvl, "effect_size": r_r["effect_size"], "LL": r_r["LL"], "UL": r_r["UL"], "n": r_r["n"], "df": r_r["df"]},
        {"x_variable_name": x_name, "y_variable_name": y_name, "effect": diff_label, "effect_size": d_r["effect_size"], "LL": d_r["LL"], "UL": d_r["UL"], "n": None, "df": None},
    ]

    emit_table(report, "es_r", "Correlation", columns=r_cols, rows=es_r_rows)
    emit_table(report, "es_r_difference", "Difference in Correlation", columns=diff_cols, rows=es_rdiff_rows)

    if opts.evaluate_hypotheses:
        he_row = evaluate_hypothesis(
            effect_label=diff_label,
            outcome_variable_name=f"{x_name} and {y_name}",
            estimate=d_r["effect_size"],
            ci_ll=d_r["LL"],
            ci_ul=d_r["UL"],
            conf_level=opts.conf_level,
            null_value=opts.null_value,
            null_boundary=opts.null_boundary,
            param_symbol="ρ_diff",
            p_value=d_r["p"],
            is_t=False,
        )
        emit_table(report, "heTable", "Hypothesis Evaluation", columns=_he_r_columns(opts.null_boundary > 0), rows=[he_row])

    if from_raw and res is not None:
        sp_w = max(260, min(900, int(opts.sp_plot_width)))
        sp_h = max(240, min(800, int(opts.sp_plot_height)))
        sp_chart = build_esci_scatterplot(
            res["scatter_x"],
            res["scatter_y"],
            row_ids=res["scatter_rids"],
            x_label=x_name,
            y_label=y_name,
            groups=res["scatter_g"],
            group_order=res["levels"],
            group_title=res["g_name"],
            reg_models=res["reg_models"],
            show_line=opts.show_line,
            show_line_ci=opts.show_line_CI,
            show_mean_lines=opts.show_mean_lines,
            plot_as_z=opts.plot_as_z,
            xlab=opts.sp_xlab,
            ylab=opts.sp_ylab,
            xmin=opts.sp_xmin,
            xmax=opts.sp_xmax,
            ymin=opts.sp_ymin,
            ymax=opts.sp_ymax,
            xbreaks=opts.sp_xbreaks,
            ybreaks=opts.sp_ybreaks,
            width=sp_w,
            height=sp_h,
        )
        report.plot("scatterPlot", "Scatterplot", sp_chart, width=sp_w, height=sp_h)

    rope_tuple = (
        (opts.null_value - opts.null_boundary, opts.null_value + opts.null_boundary)
        if (opts.evaluate_hypotheses and opts.null_boundary > 0)
        else None
    )
    est_w = max(340, min(950, int(opts.width)))
    est_h = max(240, min(700, int(opts.height)))
    est_chart = build_estimation_diff_plot(
        [
            {"label": ref_lvl, "est": r_r["effect_size"], "ll": r_r["LL"], "ul": r_r["UL"]},
            {"label": comp_lvl, "est": c_r["effect_size"], "ll": c_r["LL"], "ul": c_r["UL"]},
        ],
        {
            "label": diff_label,
            "est": d_r["effect_size"],
            "ll": d_r["LL"],
            "ul": d_r["UL"],
            "ref_est": r_r["effect_size"],
            "comp_est": c_r["effect_size"],
        },
        y_title="r",
        x_title=g_title,
        diff_title="r_diff",
        y_domain=[-1.0, 1.0],
        ymin=opts.ymin,
        ymax=opts.ymax,
        ybreaks=opts.ybreaks,
        diff_breaks=opts.difference_axis_breaks,
        xlab=opts.xlab,
        ylab=opts.ylab,
        error_layout="none",
        rope=rope_tuple,
        null_value=opts.null_value if opts.evaluate_hypotheses else None,
        width=est_w,
        height=est_h,
    )
    report.plot("mdiffPlot", "Estimation Figure", est_chart, width=est_w, height=est_h)
    return report
