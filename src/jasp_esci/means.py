"""ESCI Means & Medians analyses (`mdiff_one`, `mdiff_two`, `mdiff_paired`, `mdiff_ind_contrast`, `mdiff_2x2`)."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import polars as pl
from pydantic import field_validator
from scipy import stats

import jasp

from ._common import (
    emit_table,
    AestheticsGroupMixin,
    AestheticsSingleMixin,
    EsciBaseOptions,
    FigureOptionsMixin,
    HeOptionsMixin,
    RawOrSummaryMixin,
    ci_label,
    coerce_bool,
    coerce_float,
    coerce_int,
    coerce_str,
    coerce_str_list,
    col_display,
    emit_summary_dirty_callout,
    has_dataset_columns,
    make_footnotes,
    safe_node_id,
    text_fix,
)
from ._plots import (
    build_estimation_diff_plot,
    build_interaction_plot,
    build_single_estimation_plot,
)
from ._stats import (
    ci_cor,
    ci_median_bonett_price,
    contrast_means,
    contrast_medians_independent,
    describe_summary_one,
    describe_vector,
    evaluate_hypothesis,
    median_diff_paired,
    ratio_means_independent,
    ratio_means_paired,
    ratio_medians_independent,
    ratio_medians_paired,
    smd_independent_contrast,
    smd_one_group,
    smd_paired,
)


# ---------------------------------------------------------------------------
# Shared Table Builders
# ---------------------------------------------------------------------------

def _add_overview_table(
    report: jasp.Report,
    rows: list[dict[str, Any]],
    *,
    conf_level: float,
    effect_size: str,
    from_raw: bool,
    show_details: bool,
    show_calculations: bool = False,
    grouping_col_title: str | None = None,
    paired: bool = False,
    assume_equal_variance: bool | None = None,
    show_s_pooled: bool = False,
    footnotes: list[str] | None = None,
) -> None:
    is_mean = effect_size in ("mean", "mean_difference")
    ci_ot = ci_label(conf_level)
    cols: list[jasp.TableColumn] = [
        jasp.TableColumn(key="outcome_variable_name", label="Outcome variable", type="string", combineAbove=True),
    ]
    if grouping_col_title is not None:
        cols.append(jasp.TableColumn(key="grouping_variable_level", label=grouping_col_title, type="string"))

    if is_mean:
        cols.extend(
            [
                jasp.TableColumn(key="mean", label="M", type="number"),
                jasp.TableColumn(key="mean_LL", label="LL", type="number", overtitle=ci_ot),
                jasp.TableColumn(key="mean_UL", label="UL", type="number", overtitle=ci_ot),
            ]
        )
        if show_details:
            cols.extend(
                [
                    jasp.TableColumn(key="moe", label="MoE", type="number"),
                    jasp.TableColumn(key="mean_SE", label="SE_Mean", type="number"),
                ]
            )
        if from_raw:
            cols.append(jasp.TableColumn(key="median", label="Mdn", type="number"))
    else:
        cols.extend(
            [
                jasp.TableColumn(key="median", label="Mdn", type="number"),
                jasp.TableColumn(key="median_LL", label="LL", type="number", overtitle=ci_ot),
                jasp.TableColumn(key="median_UL", label="UL", type="number", overtitle=ci_ot),
            ]
        )
        if show_details:
            cols.append(jasp.TableColumn(key="median_SE", label="SE_Median", type="number"))
        cols.append(jasp.TableColumn(key="mean", label="M", type="number"))

    cols.append(jasp.TableColumn(key="sd", label="s", type="number"))

    if show_details and from_raw:
        cols.extend(
            [
                jasp.TableColumn(key="min", label="Minimum", type="number"),
                jasp.TableColumn(key="max", label="Maximum", type="number"),
                jasp.TableColumn(key="q1", label="25th", type="number", overtitle="Percentile"),
                jasp.TableColumn(key="q3", label="75th", type="number", overtitle="Percentile"),
            ]
        )

    if not paired:
        n_title = "N" if effect_size == "mean" else "n"
        cols.append(jasp.TableColumn(key="n", label=n_title, type="int"))
        if from_raw:
            cols.append(jasp.TableColumn(key="missing", label="Missing", type="int"))

    if show_details and is_mean:
        df_kind = "int" if (assume_equal_variance is None or assume_equal_variance) else "number"
        cols.append(jasp.TableColumn(key="df", label="df", type=df_kind))

    if is_mean and show_s_pooled:
        cols.append(jasp.TableColumn(key="s_pooled", label="s_p", type="number"))

    if show_calculations and effect_size == "mean":
        cols.extend(
            [
                jasp.TableColumn(key="t_multiplier", label="t", type="number", overtitle="Calculation component"),
                jasp.TableColumn(key="s_component", label="Variability", type="number", overtitle="Calculation component"),
                jasp.TableColumn(key="n_component", label="Sample size", type="number", overtitle="Calculation component"),
            ]
        )

    emit_table(report, "overviewTable", "Overview", columns=cols, rows=rows,
        footnotes=make_footnotes(footnotes or []),
    )


def _add_mdiff_table(
    report: jasp.Report,
    rows: list[dict[str, Any]],
    *,
    conf_level: float,
    is_mean: bool,
    show_details: bool,
    show_calculations: bool = False,
    assume_equal_variance: bool = True,
    paired: bool = False,
    is_complex: bool = False,
    is_mixed: bool = False,
    effect_col_title: str = "Effect",
    footnotes: list[str] | None = None,
) -> None:
    ci_ot = ci_label(conf_level)
    cols: list[jasp.TableColumn] = []
    if not paired:
        cols.append(jasp.TableColumn(key="outcome_variable_name", label="Outcome variable", type="string", combineAbove=True))
    if is_complex:
        cols.append(jasp.TableColumn(key="effect_type", label="Effect type", type="string", combineAbove=True))
    cols.append(
        jasp.TableColumn(
            key="effects_complex" if is_complex else "effect",
            label=effect_col_title,
            type="string",
        )
    )
    cols.extend(
        [
            jasp.TableColumn(key="effect_size", label="M" if is_mean else "Mdn", type="number"),
            jasp.TableColumn(key="LL", label="LL", type="number", overtitle=ci_ot),
            jasp.TableColumn(key="UL", label="UL", type="number", overtitle=ci_ot),
        ]
    )
    if show_details and is_mean:
        cols.append(jasp.TableColumn(key="moe", label="MoE", type="number"))
    if show_details:
        cols.append(jasp.TableColumn(key="SE", label="SE", type="number"))
    if show_details and is_mean:
        df_kind = "int" if (assume_equal_variance and not is_mixed) else "number"
        cols.append(jasp.TableColumn(key="df", label="df", type=df_kind))
    if show_calculations and is_mean and (assume_equal_variance or paired):
        cols.extend(
            [
                jasp.TableColumn(key="t_multiplier", label="t", type="number", overtitle="Calculation component"),
                jasp.TableColumn(key="s_component", label="Variability", type="number", overtitle="Calculation component"),
                jasp.TableColumn(key="n_component", label="Sample size", type="number", overtitle="Calculation component"),
            ]
        )
    if is_complex and is_mean and show_details and assume_equal_variance and not is_mixed:
        cols.append(jasp.TableColumn(key="s_component", label="s_p", type="number"))

    emit_table(report, "es_m_differenceTable", "Mean Difference" if is_mean else "Median Difference", columns=cols, rows=rows,
        footnotes=make_footnotes(footnotes or []),
    )


def _add_smd_table(
    report: jasp.Report,
    rows: list[dict[str, Any]],
    *,
    conf_level: float,
    show_details: bool,
    one_group: bool = False,
    is_paired: bool = False,
    is_complex: bool = False,
    effect_col_title: str = "Effect",
    denom_title: str = "s",
    es_title: str = "d",
    assume_equal_variance: bool = True,
) -> None:
    ci_ot = ci_label(conf_level)
    cols: list[jasp.TableColumn] = []
    if not one_group and not is_paired:
        cols.append(jasp.TableColumn(key="outcome_variable_name", label="Outcome variable", type="string", combineAbove=True))
    if is_complex:
        cols.append(jasp.TableColumn(key="effect_type", label="Effect type", type="string", combineAbove=True))
    cols.append(
        jasp.TableColumn(
            key="effects_complex" if is_complex else "effect",
            label=effect_col_title,
            type="string",
        )
    )
    if one_group:
        cols.extend(
            [
                jasp.TableColumn(key="mean", label="M", type="number"),
                jasp.TableColumn(key="reference_value", label="Reference value", type="number"),
            ]
        )
    cols.extend(
        [
            jasp.TableColumn(key="numerator", label="M - Reference" if one_group else "M_diff", type="number", overtitle="Numerator"),
            jasp.TableColumn(key="denominator", label=denom_title, type="number", overtitle="Standardizer"),
            jasp.TableColumn(key="effect_size", label=es_title, type="number"),
            jasp.TableColumn(key="LL", label="LL", type="number", overtitle=ci_ot),
            jasp.TableColumn(key="UL", label="UL", type="number", overtitle=ci_ot),
        ]
    )
    if show_details:
        df_kind = "int" if (one_group or is_paired or assume_equal_variance) else "number"
        cols.extend(
            [
                jasp.TableColumn(key="SE", label="SE", type="number"),
                jasp.TableColumn(key="df", label="df", type=df_kind),
            ]
        )
    cols.append(jasp.TableColumn(key="d_biased", label=f"{es_title}.biased", type="number"))

    emit_table(report, "smdTable", "Standardized Mean Difference", columns=cols, rows=rows,
        footnotes=make_footnotes(
            [
                "Bonett, D. G. (2008). Confidence intervals for standardized linear contrasts of means. Psychological Methods, 13, 99–109.",
            ]
        ),
    )


def _add_ratio_table(
    report: jasp.Report,
    rows: list[dict[str, Any]],
    *,
    conf_level: float,
    is_mean: bool,
    ref_label: str,
    comp_label: str,
    is_paired: bool = False,
    effect_col_title: str = "Effect",
) -> None:
    ci_ot = ci_label(conf_level)
    sym = "M" if is_mean else "Mdn"
    c_key = "comparison_mean" if is_mean else "comparison_median"
    r_key = "reference_mean" if is_mean else "reference_median"
    cols: list[jasp.TableColumn] = []
    if not is_paired:
        cols.append(jasp.TableColumn(key="outcome_variable_name", label="Outcome variable", type="string", combineAbove=True))
    cols.extend(
        [
            jasp.TableColumn(key="effect", label=effect_col_title, type="string"),
            jasp.TableColumn(key=c_key, label=f"{sym} ({comp_label})", type="number"),
            jasp.TableColumn(key=r_key, label=f"{sym} ({ref_label})", type="number"),
            jasp.TableColumn(key="effect_size", label=f"{sym}_{comp_label} / {sym}_{ref_label}", type="number"),
            jasp.TableColumn(key="LL", label="LL", type="number", overtitle=ci_ot),
            jasp.TableColumn(key="UL", label="UL", type="number", overtitle=ci_ot),
        ]
    )
    emit_table(report, "es_m_ratioTable", "Ratio of Means" if is_mean else "Ratio of Medians", columns=cols, rows=rows,
        footnotes=make_footnotes(
            [
                "This effect-size measure is appropriate only for true ratio scales.",
                "Bonett, D. G., & Price, R. M. (2020). Confidence intervals for ratios of means and medians. Journal of Educational and Behavioral Statistics, 45, 750–770.",
            ]
        ),
    )


def _add_he_table(
    report: jasp.Report,
    rows: list[dict[str, Any]],
    *,
    is_mean: bool,
    is_interval: bool,
    show_outcome_variable: bool = True,
    is_complex: bool = False,
) -> None:
    cols: list[jasp.TableColumn] = []
    if show_outcome_variable:
        cols.append(jasp.TableColumn(key="outcome_variable_name", label="Outcome variable", type="string", combineAbove=is_complex))
    if is_complex:
        cols.append(jasp.TableColumn(key="effect_type", label="Effect type", type="string", combineAbove=True))
    cols.append(jasp.TableColumn(key="effects_complex" if is_complex else "effect", label="Effect", type="string"))

    if is_interval:
        cols.extend(
            [
                jasp.TableColumn(key="rope", label="H₀", type="string"),
                jasp.TableColumn(key="CI", label="CI", type="string"),
                jasp.TableColumn(key="rope_compare", label="Compare CI with H₀", type="string"),
                jasp.TableColumn(key="p_result", label="p, two tailed", type="string"),
                jasp.TableColumn(key="conclusion", label="Conclusion", type="string"),
            ]
        )
    else:
        cols.extend(
            [
                jasp.TableColumn(key="null_words", label="H₀", type="string"),
                jasp.TableColumn(key="CI", label="CI", type="string"),
                jasp.TableColumn(key="CI_compare", label="Compare CI with H₀", type="string"),
            ]
        )
        if is_mean:
            cols.extend(
                [
                    jasp.TableColumn(key="t", label="t", type="number"),
                    jasp.TableColumn(key="df", label="df", type="number"),
                    jasp.TableColumn(key="p", label="p, two tailed", type="pvalue"),
                ]
            )
        else:
            cols.append(jasp.TableColumn(key="p_result", label="p, two tailed", type="pvalue"))
        cols.extend(
            [
                jasp.TableColumn(key="null_decision", label="H₀ decision", type="string"),
                jasp.TableColumn(key="conclusion", label="Conclusion", type="string"),
            ]
        )

    emit_table(report, "heTable", "Hypothesis Evaluation", columns=cols, rows=rows)


# ===========================================================================
# 1. jasp_estimate_mdiff_one
# ===========================================================================

class EstimateMDiffOneOptions(
    EsciBaseOptions,
    RawOrSummaryMixin,
    FigureOptionsMixin,
    AestheticsSingleMixin,
    HeOptionsMixin,
):
    outcome_variable: list[str] = []
    mean: float = 10.1
    sd: float = 3.0
    n: int = 20
    outcome_variable_name: str = ""
    effect_size: str = "mean"
    show_calculations: bool = False

    @field_validator("outcome_variable", mode="before")
    @classmethod
    def _v_vars(cls, v: Any) -> list[str]:
        return coerce_str_list(v)

    @field_validator("mean", "sd", mode="before")
    @classmethod
    def _v_flt(cls, v: Any) -> float:
        return coerce_float(v, 0.0)

    @field_validator("n", mode="before")
    @classmethod
    def _v_int(cls, v: Any) -> int:
        return coerce_int(v, 20)

    @field_validator("outcome_variable_name", "effect_size", mode="before")
    @classmethod
    def _v_str(cls, v: Any) -> str:
        return coerce_str(v, "")

    @field_validator("show_calculations", mode="before")
    @classmethod
    def _v_bool(cls, v: Any) -> bool:
        return coerce_bool(v, False)


@jasp.step(cache="auto")
def _compute_mdiff_one_var(
    data: jasp.DatasetView,
    var: str,
    label: str,
    conf_level: float,
) -> dict[str, Any]:
    df = data.to_polars(include_row_id=True)
    s_raw = df[var].cast(pl.Float64, strict=False)
    rids_all = df["__row_id"].to_list()
    n_total = int(s_raw.len())
    vals_list: list[float] = []
    row_ids: list[int] = []
    for idx, v in zip(rids_all, s_raw.to_list()):
        if v is not None and math.isfinite(float(v)):
            vals_list.append(float(v))
            row_ids.append(idx)
    arr = np.asarray(vals_list, dtype=np.float64)
    missing = n_total - int(arr.size)
    desc = describe_vector(arr, name=label, conf_level=conf_level, missing=missing, order_stat_median_ci=True)
    return {
        "desc": desc,
        "values": vals_list,
        "row_ids": row_ids,
        "label": label,
    }


@jasp.analysis("jasp_estimate_mdiff_one")
def run_jasp_estimate_mdiff_one(
    data: jasp.Dataset,
    opts: EstimateMDiffOneOptions,
) -> jasp.Report:
    report = jasp.Report()
    from_raw = opts.switch == "from_raw"
    eff_type = "mean" if not from_raw else (opts.effect_size or "mean")
    is_mean = eff_type == "mean"

    if not from_raw:
        emit_summary_dirty_callout(report, opts.summary_dirty)
        if opts.n < 2 or opts.sd <= 0.0 or not math.isfinite(opts.mean):
            report.callout(
                "summary_invalid",
                "Summary data requires N ≥ 2, standard deviation s > 0, and finite mean M.",
                level="warning",
                title="Invalid summary input",
            )
            return report
        label = text_fix(opts.outcome_variable_name, "Outcome variable")
        desc = describe_summary_one(opts.mean, opts.sd, opts.n, name=label, conf_level=opts.conf_level)
        results_list = [{"desc": desc, "values": None, "row_ids": None, "label": label}]
    else:
        if not opts.outcome_variable or not has_dataset_columns(data, opts.outcome_variable):
            return report
        results_list = []
        for var in opts.outcome_variable:
            lbl = col_display(data, var)
            res_v = _compute_mdiff_one_var(data.select([var]), var, lbl, opts.conf_level)
            if res_v["desc"]["n"] < 3:
                report.callout(
                    safe_node_id("err_obs", var),
                    f"Outcome variable '{lbl}' has fewer than 3 valid observations (n = {res_v['desc']['n']}).",
                    level="error",
                    title="Insufficient observations",
                )
                return report
            results_list.append(res_v)

    overview_rows = [r["desc"] for r in results_list]
    _add_overview_table(
        report,
        overview_rows,
        conf_level=opts.conf_level,
        effect_size=eff_type,
        from_raw=from_raw,
        show_details=opts.show_details,
        show_calculations=opts.show_calculations,
    )

    if opts.evaluate_hypotheses:
        null_v = opts.null_value
        if is_mean:
            smd_rows = [
                smd_one_group(
                    r["desc"]["mean"],
                    r["desc"]["sd"],
                    r["desc"]["n"],
                    reference_mean=null_v,
                    conf_level=opts.conf_level,
                    effect_label=r["label"],
                )
                for r in results_list
            ]
            _add_smd_table(
                report,
                smd_rows,
                conf_level=opts.conf_level,
                show_details=opts.show_details,
                one_group=True,
                denom_title="s",
                es_title="d₁",
            )

        he_rows: list[dict[str, Any]] = []
        for r in results_list:
            d = r["desc"]
            est = d["mean"] if is_mean else d["median"]
            ll = d["mean_LL"] if is_mean else d["median_LL"]
            ul = d["mean_UL"] if is_mean else d["median_UL"]
            se = d["mean_SE"] if is_mean else d["median_SE"]
            df_v = float(d["df"]) if is_mean else None
            he_rows.append(
                evaluate_hypothesis(
                    effect_label=r["label"],
                    estimate=est,
                    ci_ll=ll,
                    ci_ul=ul,
                    conf_level=opts.conf_level,
                    null_value=null_v,
                    null_boundary=opts.null_boundary,
                    rope_units=opts.rope_units,
                    standardizer=d["sd"],
                    param_symbol="μ" if is_mean else "η",
                    se=se,
                    df=df_v,
                    is_t=is_mean,
                )
            )
        _add_he_table(
            report,
            he_rows,
            is_mean=is_mean,
            is_interval=opts.null_boundary > 0.0,
            show_outcome_variable=False,
        )

    # Single Estimation Figure (all variables together)
    summaries: list[dict[str, Any]] = []
    raw_frames: list[pl.DataFrame] = []
    for r in results_list:
        d = r["desc"]
        summaries.append(
            {
                "label": r["label"],
                "est": d["mean"] if is_mean else d["median"],
                "ll": d["mean_LL"] if is_mean else d["median_LL"],
                "ul": d["mean_UL"] if is_mean else d["median_UL"],
                "se": d["mean_SE"] if is_mean else d["median_SE"],
                "df": float(d["df"]) if is_mean else None,
            }
        )
        if r["values"] is not None:
            raw_frames.append(
                pl.DataFrame(
                    {
                        "group": [r["label"]] * len(r["values"]),
                        "y": r["values"],
                        "_row_id": r["row_ids"],
                    }
                )
            )

    raw_df = pl.concat(raw_frames) if raw_frames else None
    rope_pair: tuple[float, float] | None = None
    null_line: float | None = None
    if opts.evaluate_hypotheses:
        null_line = opts.null_value
        if opts.null_boundary > 0.0:
            scale = results_list[0]["desc"]["sd"] if opts.rope_units == "sd" else 1.0
            rope_pair = (opts.null_value - opts.null_boundary * scale, opts.null_value + opts.null_boundary * scale)

    chart = build_single_estimation_plot(
        summaries,
        raw_points=raw_df,
        y_title=results_list[0]["label"] if len(results_list) == 1 else "Outcome",
        x_title="",
        ymin=opts.ymin,
        ymax=opts.ymax,
        ybreaks=opts.ybreaks,
        xlab=opts.xlab,
        ylab=opts.ylab,
        data_layout=opts.data_layout if from_raw else "none",
        data_spread=opts.data_spread,
        error_layout=opts.error_layout if is_mean else "none",
        error_scale=opts.error_scale,
        error_nudge=opts.error_nudge,
        rope=rope_pair,
        null_value=null_line,
        width=opts.width,
        height=opts.height,
    )
    report.plot("mdiffPlot", "Estimation Figure", chart)


    return report

# ===========================================================================
# 2. jasp_estimate_mdiff_two
# ===========================================================================

class EstimateMDiffTwoOptions(
    EsciBaseOptions,
    RawOrSummaryMixin,
    FigureOptionsMixin,
    AestheticsGroupMixin,
    HeOptionsMixin,
):
    outcome_variable: list[str] = []
    grouping_variable: str = ""
    switch_comparison_order: bool = False
    reference_level_name: str = ""
    comparison_level_name: str = ""
    reference_mean: float = 10.0
    comparison_mean: float = 12.0
    reference_sd: float = 3.0
    comparison_sd: float = 3.0
    reference_n: int = 20
    comparison_n: int = 20
    outcome_variable_name: str = ""
    grouping_variable_name: str = ""
    effect_size: str = "mean_difference"
    assume_equal_variance: bool = True
    show_calculations: bool = False
    show_ratio: bool = False

    @field_validator("outcome_variable", mode="before")
    @classmethod
    def _v_vars(cls, v: Any) -> list[str]:
        return coerce_str_list(v)

    @field_validator(
        "grouping_variable",
        "reference_level_name",
        "comparison_level_name",
        "outcome_variable_name",
        "grouping_variable_name",
        "effect_size",
        mode="before",
    )
    @classmethod
    def _v_str(cls, v: Any) -> str:
        return coerce_str(v, "")

    @field_validator("reference_mean", "comparison_mean", "reference_sd", "comparison_sd", mode="before")
    @classmethod
    def _v_flt(cls, v: Any) -> float:
        return coerce_float(v, 0.0)

    @field_validator("reference_n", "comparison_n", mode="before")
    @classmethod
    def _v_int(cls, v: Any) -> int:
        return coerce_int(v, 20)

    @field_validator("switch_comparison_order", "assume_equal_variance", "show_calculations", "show_ratio", mode="before")
    @classmethod
    def _v_bool(cls, v: Any) -> bool:
        return coerce_bool(v, False)


@jasp.step(cache="auto")
def _compute_mdiff_two_var(
    data: jasp.DatasetView,
    var: str,
    grp: str,
    var_label: str,
    conf_level: float,
    assume_equal_variance: bool,
    switch_comparison_order: bool,
) -> dict[str, Any]:
    df = data.to_polars(include_row_id=True)
    levels = jasp.factor_levels(df[grp], observed_only=True)
    if len(levels) < 2:
        return {"error": f"Grouping variable must have at least 2 levels (found {len(levels)}).", "n_levels": len(levels)}
    used_levels = levels[:2]
    ref_lvl, comp_lvl = (used_levels[1], used_levels[0]) if switch_comparison_order else (used_levels[0], used_levels[1])

    y_col = df[var].cast(pl.Float64, strict=False).to_list()
    g_col = df[grp].cast(pl.String).to_list()
    rids_all = df["__row_id"].to_list()

    y_ref: list[float] = []
    rid_ref: list[int] = []
    miss_ref = 0
    y_comp: list[float] = []
    rid_comp: list[int] = []
    miss_comp = 0
    has_neg = False

    for idx, yv, gv in zip(rids_all, y_col, g_col):
        if gv == ref_lvl:
            if yv is not None and math.isfinite(float(yv)):
                fv = float(yv)
                y_ref.append(fv)
                rid_ref.append(idx)
                if fv < 0.0:
                    has_neg = True
            else:
                miss_ref += 1
        elif gv == comp_lvl:
            if yv is not None and math.isfinite(float(yv)):
                fv = float(yv)
                y_comp.append(fv)
                rid_comp.append(idx)
                if fv < 0.0:
                    has_neg = True
            else:
                miss_comp += 1

    arr_ref = np.asarray(y_ref, dtype=np.float64)
    arr_comp = np.asarray(y_comp, dtype=np.float64)
    if arr_ref.size < 3 or arr_comp.size < 3:
        return {
            "error": f"Each group of '{var_label}' requires at least 3 valid observations (got {arr_ref.size} and {arr_comp.size}).",
            "n_levels": len(levels),
        }

    desc_ref = describe_vector(arr_ref, name=var_label, conf_level=conf_level, missing=miss_ref, order_stat_median_ci=False)
    desc_comp = describe_vector(arr_comp, name=var_label, conf_level=conf_level, missing=miss_comp, order_stat_median_ci=False)
    desc_ref["grouping_variable_level"] = ref_lvl
    desc_comp["grouping_variable_level"] = comp_lvl

    means = [desc_ref["mean"], desc_comp["mean"]]
    sds = [desc_ref["sd"], desc_comp["sd"]]
    ns = [desc_ref["n"], desc_comp["n"]]

    c_comp = contrast_means(means, sds, ns, [0.0, 1.0], conf_level=conf_level, assume_equal_variance=assume_equal_variance)
    c_ref = contrast_means(means, sds, ns, [1.0, 0.0], conf_level=conf_level, assume_equal_variance=assume_equal_variance)
    c_diff = contrast_means(means, sds, ns, [-1.0, 1.0], conf_level=conf_level, assume_equal_variance=assume_equal_variance)

    # Overview rows match Classic: equal-variance uses pooled s_p & df; unequal uses own group SE & df
    for desc_g, cg in ((desc_ref, c_ref), (desc_comp, c_comp)):
        desc_g["mean_LL"] = cg["LL"]
        desc_g["mean_UL"] = cg["UL"]
        desc_g["moe"] = cg["moe"]
        desc_g["mean_SE"] = cg["SE"]
        desc_g["df"] = int(round(cg["df"])) if assume_equal_variance else float(cg["df"])
        desc_g["s_pooled"] = cg["s_pooled"]

    diff_lbl = f"{comp_lvl} ‒ {ref_lvl}"
    mean_diff_rows = [
        {"outcome_variable_name": var_label, "effect": comp_lvl, **c_comp},
        {"outcome_variable_name": var_label, "effect": ref_lvl, **c_ref},
        {"outcome_variable_name": var_label, "effect": diff_lbl, **c_diff},
    ]

    # Median difference (Bonett-Price)
    m_comp = contrast_medians_independent([arr_ref, arr_comp], [0.0, 1.0], conf_level=conf_level)
    m_ref = contrast_medians_independent([arr_ref, arr_comp], [1.0, 0.0], conf_level=conf_level)
    m_diff = contrast_medians_independent([arr_ref, arr_comp], [-1.0, 1.0], conf_level=conf_level)
    med_diff_rows = [
        {"outcome_variable_name": var_label, "effect": comp_lvl, **m_comp},
        {"outcome_variable_name": var_label, "effect": ref_lvl, **m_ref},
        {"outcome_variable_name": var_label, "effect": diff_lbl, **m_diff},
    ]

    smd = smd_independent_contrast(
        means,
        sds,
        ns,
        [-1.0, 1.0],
        conf_level=conf_level,
        assume_equal_variance=assume_equal_variance,
        effect_label=diff_lbl,
        outcome_name=var_label,
    )

    r_mean = ratio_means_independent(
        desc_comp["mean"], desc_comp["sd"], desc_comp["n"],
        desc_ref["mean"], desc_ref["sd"], desc_ref["n"],
        conf_level=conf_level,
    )
    r_mean["outcome_variable_name"] = var_label
    r_mean["effect"] = f"{comp_lvl} / {ref_lvl}"

    r_med = ratio_medians_independent(arr_comp, arr_ref, conf_level=conf_level)
    r_med["outcome_variable_name"] = var_label
    r_med["effect"] = f"{comp_lvl} / {ref_lvl}"

    return {
        "error": None,
        "n_levels": len(levels),
        "var_label": var_label,
        "ref_lvl": ref_lvl,
        "comp_lvl": comp_lvl,
        "has_neg": has_neg,
        "overview": [desc_ref, desc_comp],
        "mean_diff": mean_diff_rows,
        "median_diff": med_diff_rows,
        "smd": smd,
        "ratio_mean": r_mean,
        "ratio_median": r_med,
        "raw_ref": y_ref,
        "rid_ref": rid_ref,
        "raw_comp": y_comp,
        "rid_comp": rid_comp,
    }


def _compute_mdiff_two_summary(opts: EstimateMDiffTwoOptions) -> dict[str, Any]:
    var_label = text_fix(opts.outcome_variable_name, "Outcome variable")
    ref_lvl = text_fix(opts.reference_level_name, "Reference group")
    comp_lvl = text_fix(opts.comparison_level_name, "Comparison group")
    means = [opts.reference_mean, opts.comparison_mean]
    sds = [opts.reference_sd, opts.comparison_sd]
    ns = [opts.reference_n, opts.comparison_n]
    aev = opts.assume_equal_variance

    desc_ref = describe_summary_one(means[0], sds[0], ns[0], name=var_label, conf_level=opts.conf_level)
    desc_comp = describe_summary_one(means[1], sds[1], ns[1], name=var_label, conf_level=opts.conf_level)
    desc_ref["grouping_variable_level"] = ref_lvl
    desc_comp["grouping_variable_level"] = comp_lvl

    c_comp = contrast_means(means, sds, ns, [0.0, 1.0], conf_level=opts.conf_level, assume_equal_variance=aev)
    c_ref = contrast_means(means, sds, ns, [1.0, 0.0], conf_level=opts.conf_level, assume_equal_variance=aev)
    c_diff = contrast_means(means, sds, ns, [-1.0, 1.0], conf_level=opts.conf_level, assume_equal_variance=aev)

    for desc_g, cg in ((desc_ref, c_ref), (desc_comp, c_comp)):
        desc_g["mean_LL"] = cg["LL"]
        desc_g["mean_UL"] = cg["UL"]
        desc_g["moe"] = cg["moe"]
        desc_g["mean_SE"] = cg["SE"]
        desc_g["df"] = int(round(cg["df"])) if aev else float(cg["df"])
        desc_g["s_pooled"] = cg["s_pooled"]

    diff_lbl = f"{comp_lvl} ‒ {ref_lvl}"
    mean_diff_rows = [
        {"outcome_variable_name": var_label, "effect": comp_lvl, **c_comp},
        {"outcome_variable_name": var_label, "effect": ref_lvl, **c_ref},
        {"outcome_variable_name": var_label, "effect": diff_lbl, **c_diff},
    ]
    smd = smd_independent_contrast(
        means,
        sds,
        ns,
        [-1.0, 1.0],
        conf_level=opts.conf_level,
        assume_equal_variance=aev,
        effect_label=diff_lbl,
        outcome_name=var_label,
    )
    return {
        "error": None,
        "n_levels": 2,
        "var_label": var_label,
        "ref_lvl": ref_lvl,
        "comp_lvl": comp_lvl,
        "has_neg": False,
        "overview": [desc_ref, desc_comp],
        "mean_diff": mean_diff_rows,
        "median_diff": None,
        "smd": smd,
        "ratio_mean": None,
        "ratio_median": None,
        "raw_ref": None,
        "rid_ref": None,
        "raw_comp": None,
        "rid_comp": None,
    }


@jasp.analysis("jasp_estimate_mdiff_two")
def run_jasp_estimate_mdiff_two(
    data: jasp.Dataset,
    opts: EstimateMDiffTwoOptions,
) -> jasp.Report:
    report = jasp.Report()
    from_raw = opts.switch == "from_raw"
    eff_type = "mean_difference" if not from_raw else (opts.effect_size or "mean_difference")
    is_mean = eff_type == "mean_difference"

    if not from_raw:
        emit_summary_dirty_callout(report, opts.summary_dirty)
        if opts.reference_n < 2 or opts.comparison_n < 2 or opts.reference_sd <= 0.0 or opts.comparison_sd <= 0.0:
            report.callout(
                "summary_invalid",
                "Both groups require n ≥ 2 and standard deviation s > 0.",
                level="warning",
                title="Invalid summary input",
            )
            return report
        grp_title = text_fix(opts.grouping_variable_name, "Grouping variable")
        per_var = [_compute_mdiff_two_summary(opts)]
        var_keys = [per_var[0]["var_label"]]
    else:
        if not opts.outcome_variable or not opts.grouping_variable:
            return report
        if not has_dataset_columns(data, [*opts.outcome_variable, opts.grouping_variable]):
            return report
        grp_title = col_display(data, opts.grouping_variable)
        per_var = []
        var_keys = []
        warned_levels = False
        for var in opts.outcome_variable:
            v_lbl = col_display(data, var)
            res = _compute_mdiff_two_var(
                data.select([var, opts.grouping_variable]),
                var,
                opts.grouping_variable,
                v_lbl,
                opts.conf_level,
                opts.assume_equal_variance,
                opts.switch_comparison_order,
            )
            if res["error"] is not None:
                report.callout(safe_node_id("err", var), res["error"], level="error", title="Analysis error")
                return report
            if res["n_levels"] > 2 and not warned_levels:
                report.callout(
                    "level_errors",
                    f"The grouping variable ({grp_title}) had {res['n_levels']} levels. Only the first 2 levels were used for effect-size calculations.",
                    level="warning",
                    title="Warning!",
                )
                warned_levels = True
            per_var.append(res)
            var_keys.append(var)

    # Overview table
    ov_rows = [row for r in per_var for row in r["overview"]]
    ov_notes: list[str] = []
    if is_mean:
        ov_notes.append(
            "Variances are assumed equal, so s_p was used to calculate each CI."
            if opts.assume_equal_variance
            else "Variances are not assumed equal, and so the CI was calculated separately for each mean."
        )
    _add_overview_table(
        report,
        ov_rows,
        conf_level=opts.conf_level,
        effect_size=eff_type,
        from_raw=from_raw,
        show_details=opts.show_details,
        grouping_col_title=grp_title,
        assume_equal_variance=opts.assume_equal_variance,
        show_s_pooled=opts.assume_equal_variance,
        footnotes=ov_notes,
    )

    # Difference table
    diff_rows = [row for r in per_var for row in (r["mean_diff"] if is_mean else r["median_diff"])]
    diff_notes: list[str] = []
    if is_mean:
        diff_notes.append(
            "Variances are assumed equal, so s_p was used to calculate each CI."
            if opts.assume_equal_variance
            else "Variances are not assumed equal, so the Welch method was used to calculate each CI on a difference."
        )
    _add_mdiff_table(
        report,
        diff_rows,
        conf_level=opts.conf_level,
        is_mean=is_mean,
        show_details=opts.show_details,
        show_calculations=opts.show_calculations,
        assume_equal_variance=opts.assume_equal_variance,
        effect_col_title=f"{grp_title} Effect",
        footnotes=diff_notes,
    )

    # SMD table (mean only)
    if is_mean:
        smd_rows = [r["smd"] for r in per_var]
        _add_smd_table(
            report,
            smd_rows,
            conf_level=opts.conf_level,
            show_details=opts.show_details,
            effect_col_title=f"{grp_title} Effect",
            denom_title="s_p" if opts.assume_equal_variance else "s_avg",
            es_title="d_s" if opts.assume_equal_variance else "d_avg",
            assume_equal_variance=opts.assume_equal_variance,
        )

    # Ratio table (raw only, non-negative)
    if opts.show_ratio and from_raw:
        if any(r["has_neg"] for r in per_var):
            report.callout(
                "neg_errors",
                "The ratio between groups effect size is appropriate only for true ratio scales where values < 0 are impossible. One or more outcome variables include negative values, so the ratio table is omitted.",
                level="warning",
                title="Warning!",
            )
        else:
            ratio_rows = [r["ratio_mean"] if is_mean else r["ratio_median"] for r in per_var]
            _add_ratio_table(
                report,
                ratio_rows,
                conf_level=opts.conf_level,
                is_mean=is_mean,
                ref_label=per_var[0]["ref_lvl"],
                comp_label=per_var[0]["comp_lvl"],
                effect_col_title=f"{grp_title} Effect",
            )

    # Hypothesis evaluation table
    if opts.evaluate_hypotheses:
        he_rows: list[dict[str, Any]] = []
        for r in per_var:
            d_row = (r["mean_diff"] if is_mean else r["median_diff"])[2]
            he_rows.append(
                evaluate_hypothesis(
                    effect_label=d_row["effect"],
                    estimate=d_row["effect_size"],
                    ci_ll=d_row["LL"],
                    ci_ul=d_row["UL"],
                    conf_level=opts.conf_level,
                    null_value=opts.null_value,
                    null_boundary=opts.null_boundary,
                    rope_units=opts.rope_units,
                    standardizer=r["smd"]["denominator"],
                    param_symbol="μ_diff" if is_mean else "η_diff",
                    se=d_row["SE"],
                    df=d_row.get("df") if is_mean else None,
                    is_t=is_mean,
                    outcome_variable_name=r["var_label"],
                )
            )
        _add_he_table(
            report,
            he_rows,
            is_mean=is_mean,
            is_interval=opts.null_boundary > 0.0,
            show_outcome_variable=True,
        )

    # Estimation plots (one per outcome variable)
    for var_key, r in zip(var_keys, per_var):
        d_rows = r["mean_diff"] if is_mean else r["median_diff"]
        comp_r, ref_r, diff_r = d_rows[0], d_rows[1], d_rows[2]
        groups_info = [
            {
                "label": r["ref_lvl"],
                "est": ref_r["effect_size"],
                "ll": ref_r["LL"],
                "ul": ref_r["UL"],
                "se": ref_r["SE"],
                "df": ref_r.get("df") if is_mean else None,
            },
            {
                "label": r["comp_lvl"],
                "est": comp_r["effect_size"],
                "ll": comp_r["LL"],
                "ul": comp_r["UL"],
                "se": comp_r["SE"],
                "df": comp_r.get("df") if is_mean else None,
            },
        ]
        diff_info = {
            "label": "Difference" if opts.simple_contrast_labels else diff_r["effect"],
            "est": diff_r["effect_size"],
            "ll": diff_r["LL"],
            "ul": diff_r["UL"],
            "se": diff_r["SE"],
            "df": diff_r.get("df") if is_mean else None,
            "ref_est": ref_r["effect_size"],
            "comp_est": comp_r["effect_size"],
        }
        raw_df: pl.DataFrame | None = None
        if r["raw_ref"] is not None and r["raw_comp"] is not None:
            raw_df = pl.DataFrame(
                {
                    "group": [r["ref_lvl"]] * len(r["raw_ref"]) + [r["comp_lvl"]] * len(r["raw_comp"]),
                    "y": r["raw_ref"] + r["raw_comp"],
                    "_row_id": r["rid_ref"] + r["rid_comp"],
                }
            )
        rope_pair: tuple[float, float] | None = None
        null_line: float | None = None
        if opts.evaluate_hypotheses:
            null_line = opts.null_value
            if opts.null_boundary > 0.0:
                scale = r["smd"]["denominator"] if opts.rope_units == "sd" else 1.0
                rope_pair = (opts.null_value - opts.null_boundary * scale, opts.null_value + opts.null_boundary * scale)

        chart = build_estimation_diff_plot(
            groups_info,
            diff_info,
            raw_points=raw_df,
            y_title=r["var_label"],
            x_title=grp_title,
            diff_title="Mean Difference" if is_mean else "Median Difference",
            ymin=opts.ymin,
            ymax=opts.ymax,
            ybreaks=opts.ybreaks,
            diff_breaks=opts.difference_axis_breaks,
            xlab=opts.xlab,
            ylab=opts.ylab,
            data_layout=opts.data_layout if from_raw else "none",
            data_spread=opts.data_spread,
            error_layout=opts.error_layout if is_mean else "none",
            error_scale=opts.error_scale,
            error_nudge=opts.error_nudge,
            rope=rope_pair,
            null_value=null_line,
            width=opts.width,
            height=opts.height,
        )
        report.plot(
            safe_node_id("mdiffPlot", var_key),
            f"Estimation Figure - {r['var_label']}",
            chart,
        )


    return report

# ===========================================================================
# 3. jasp_estimate_mdiff_paired
# ===========================================================================

class EstimateMDiffPairedOptions(
    EsciBaseOptions,
    RawOrSummaryMixin,
    FigureOptionsMixin,
    AestheticsGroupMixin,
    HeOptionsMixin,
):
    reference_measure: str = ""
    comparison_measure: str = ""
    reference_measure_name: str = ""
    comparison_measure_name: str = ""
    reference_mean: float = 10.0
    comparison_mean: float = 12.0
    reference_sd: float = 2.1
    comparison_sd: float = 2.2
    n: int = 20
    enter_r_or_sdiff: str = "enter_r"
    correlation: float = 0.7
    sdiff: float = 1.67
    effect_size: str = "mean_difference"
    show_calculations: bool = False
    show_ratio: bool = False

    @field_validator(
        "reference_measure",
        "comparison_measure",
        "reference_measure_name",
        "comparison_measure_name",
        "enter_r_or_sdiff",
        "effect_size",
        mode="before",
    )
    @classmethod
    def _v_str(cls, v: Any) -> str:
        return coerce_str(v, "")

    @field_validator("reference_mean", "comparison_mean", "reference_sd", "comparison_sd", "correlation", "sdiff", mode="before")
    @classmethod
    def _v_flt(cls, v: Any) -> float:
        return coerce_float(v, 0.0)

    @field_validator("n", mode="before")
    @classmethod
    def _v_int(cls, v: Any) -> int:
        return coerce_int(v, 20)

    @field_validator("show_calculations", "show_ratio", mode="before")
    @classmethod
    def _v_bool(cls, v: Any) -> bool:
        return coerce_bool(v, False)


@jasp.step(cache="auto")
def _compute_mdiff_paired_raw(
    data: jasp.DatasetView,
    ref_col: str,
    comp_col: str,
    ref_label: str,
    comp_label: str,
    conf_level: float,
) -> dict[str, Any]:
    df = data.to_polars(include_row_id=True)
    y1_all = df[ref_col].cast(pl.Float64, strict=False).to_list()
    y2_all = df[comp_col].cast(pl.Float64, strict=False).to_list()
    rids_all = df["__row_id"].to_list()
    y_ref: list[float] = []
    y_comp: list[float] = []
    rids: list[int] = []
    has_neg = False
    for idx, v1, v2 in zip(rids_all, y1_all, y2_all):
        if v1 is not None and v2 is not None and math.isfinite(float(v1)) and math.isfinite(float(v2)):
            f1, f2 = float(v1), float(v2)
            y_ref.append(f1)
            y_comp.append(f2)
            rids.append(idx)
            if f1 < 0.0 or f2 < 0.0:
                has_neg = True

    arr_ref = np.asarray(y_ref, dtype=np.float64)
    arr_comp = np.asarray(y_comp, dtype=np.float64)
    n = int(arr_ref.size)
    if n < 3:
        return {"error": f"Paired analysis requires at least 3 complete pairs (found {n})."}

    missing = len(y1_all) - n
    d_ref = describe_vector(arr_ref, name=ref_label, conf_level=conf_level, missing=missing, order_stat_median_ci=True)
    d_comp = describe_vector(arr_comp, name=comp_label, conf_level=conf_level, missing=missing, order_stat_median_ci=True)
    diffs = arr_comp - arr_ref
    d_diff = describe_vector(diffs, name=f"{comp_label} ‒ {ref_label}", conf_level=conf_level, missing=0, order_stat_median_ci=True)

    r_val = float(np.corrcoef(arr_ref, arr_comp)[0, 1]) if (d_ref["sd"] > 0 and d_comp["sd"] > 0) else 0.0
    r_val = max(-0.999999, min(0.999999, r_val))
    r_info = ci_cor(r_val, n, conf_level=conf_level)
    r_info["x_variable_name"] = ref_label
    r_info["y_variable_name"] = comp_label
    r_info["effect"] = f"{ref_label} and {comp_label}"

    diff_lbl = f"{comp_label} ‒ {ref_label}"
    mean_diff_rows = [
        {
            "effect": comp_label,
            "effect_size": d_comp["mean"],
            "LL": d_comp["mean_LL"],
            "UL": d_comp["mean_UL"],
            "moe": d_comp["moe"],
            "SE": d_comp["mean_SE"],
            "df": d_comp["df"],
            "t_multiplier": d_comp["t_multiplier"],
            "s_component": d_comp["s_component"],
            "n_component": d_comp["n_component"],
        },
        {
            "effect": ref_label,
            "effect_size": d_ref["mean"],
            "LL": d_ref["mean_LL"],
            "UL": d_ref["mean_UL"],
            "moe": d_ref["moe"],
            "SE": d_ref["mean_SE"],
            "df": d_ref["df"],
            "t_multiplier": d_ref["t_multiplier"],
            "s_component": d_ref["s_component"],
            "n_component": d_ref["n_component"],
        },
        {
            "effect": diff_lbl,
            "effect_size": d_diff["mean"],
            "LL": d_diff["mean_LL"],
            "UL": d_diff["mean_UL"],
            "moe": d_diff["moe"],
            "SE": d_diff["mean_SE"],
            "df": d_diff["df"],
            "t_multiplier": d_diff["t_multiplier"],
            "s_component": d_diff["s_component"],
            "n_component": d_diff["n_component"],
        },
    ]

    med_res = median_diff_paired(arr_ref, arr_comp, conf_level=conf_level)
    med_diff_rows = [
        {
            "effect": comp_label,
            "effect_size": med_res["comp"]["median"],
            "LL": med_res["comp"]["median_LL"],
            "UL": med_res["comp"]["median_UL"],
            "SE": med_res["comp"]["median_SE"],
        },
        {
            "effect": ref_label,
            "effect_size": med_res["ref"]["median"],
            "LL": med_res["ref"]["median_LL"],
            "UL": med_res["ref"]["median_UL"],
            "SE": med_res["ref"]["median_SE"],
        },
        {
            "effect": diff_lbl,
            "effect_size": med_res["diff"]["effect_size"],
            "LL": med_res["diff"]["LL"],
            "UL": med_res["diff"]["UL"],
            "SE": med_res["diff"]["SE"],
        },
    ]

    smd = smd_paired(
        d_ref["mean"], d_ref["sd"],
        d_comp["mean"], d_comp["sd"],
        n, r_val,
        conf_level=conf_level,
        effect_label=diff_lbl,
    )
    r_mean = ratio_means_paired(arr_comp, arr_ref, conf_level=conf_level)
    r_mean["effect"] = f"{comp_label} / {ref_label}"
    r_med = ratio_medians_paired(arr_comp, arr_ref, conf_level=conf_level)
    r_med["effect"] = f"{comp_label} / {ref_label}"

    return {
        "error": None,
        "n": n,
        "ref_label": ref_label,
        "comp_label": comp_label,
        "has_neg": has_neg,
        "s_diff": d_diff["sd"],
        "overview": [d_ref, d_comp],
        "es_r": [r_info],
        "mean_diff": mean_diff_rows,
        "median_diff": med_diff_rows,
        "smd": smd,
        "ratio_mean": r_mean,
        "ratio_median": r_med,
        "raw_ref": y_ref,
        "raw_comp": y_comp,
        "row_ids": rids,
    }


def _compute_mdiff_paired_summary(opts: EstimateMDiffPairedOptions) -> dict[str, Any]:
    ref_label = text_fix(opts.reference_measure_name, "Reference measure")
    comp_label = text_fix(opts.comparison_measure_name, "Comparison measure")
    n = int(opts.n)
    m1, s1 = opts.reference_mean, opts.reference_sd
    m2, s2 = opts.comparison_mean, opts.comparison_sd
    if opts.enter_r_or_sdiff == "enter_sdiff" and s1 > 0 and s2 > 0:
        r_val = (s1 * s1 + s2 * s2 - opts.sdiff * opts.sdiff) / (2.0 * s1 * s2)
        r_val = max(-0.9999, min(0.9999, r_val))
        s_diff = max(1e-9, abs(opts.sdiff))
    else:
        r_val = max(-0.9999, min(0.9999, opts.correlation))
        s_diff = math.sqrt(max(1e-12, s1 * s1 + s2 * s2 - 2.0 * r_val * s1 * s2))

    d_ref = describe_summary_one(m1, s1, n, name=ref_label, conf_level=opts.conf_level)
    d_comp = describe_summary_one(m2, s2, n, name=comp_label, conf_level=opts.conf_level)
    diff_lbl = f"{comp_label} ‒ {ref_label}"
    d_diff = describe_summary_one(m2 - m1, s_diff, n, name=diff_lbl, conf_level=opts.conf_level)

    r_info = ci_cor(r_val, n, conf_level=opts.conf_level)
    r_info["x_variable_name"] = ref_label
    r_info["y_variable_name"] = comp_label
    r_info["effect"] = f"{ref_label} and {comp_label}"

    mean_diff_rows = [
        {
            "effect": comp_label,
            "effect_size": d_comp["mean"],
            "LL": d_comp["mean_LL"],
            "UL": d_comp["mean_UL"],
            "moe": d_comp["moe"],
            "SE": d_comp["mean_SE"],
            "df": d_comp["df"],
            "t_multiplier": d_comp["t_multiplier"],
            "s_component": d_comp["s_component"],
            "n_component": d_comp["n_component"],
        },
        {
            "effect": ref_label,
            "effect_size": d_ref["mean"],
            "LL": d_ref["mean_LL"],
            "UL": d_ref["mean_UL"],
            "moe": d_ref["moe"],
            "SE": d_ref["mean_SE"],
            "df": d_ref["df"],
            "t_multiplier": d_ref["t_multiplier"],
            "s_component": d_ref["s_component"],
            "n_component": d_ref["n_component"],
        },
        {
            "effect": diff_lbl,
            "effect_size": d_diff["mean"],
            "LL": d_diff["mean_LL"],
            "UL": d_diff["mean_UL"],
            "moe": d_diff["moe"],
            "SE": d_diff["mean_SE"],
            "df": d_diff["df"],
            "t_multiplier": d_diff["t_multiplier"],
            "s_component": d_diff["s_component"],
            "n_component": d_diff["n_component"],
        },
    ]

    smd = smd_paired(m1, s1, m2, s2, n, r_val, conf_level=opts.conf_level, effect_label=diff_lbl)
    return {
        "error": None,
        "n": n,
        "ref_label": ref_label,
        "comp_label": comp_label,
        "has_neg": False,
        "s_diff": s_diff,
        "overview": [d_ref, d_comp],
        "es_r": [r_info],
        "mean_diff": mean_diff_rows,
        "median_diff": None,
        "smd": smd,
        "ratio_mean": None,
        "ratio_median": None,
        "raw_ref": None,
        "raw_comp": None,
        "row_ids": None,
    }


@jasp.analysis("jasp_estimate_mdiff_paired")
def run_jasp_estimate_mdiff_paired(
    data: jasp.Dataset,
    opts: EstimateMDiffPairedOptions,
) -> jasp.Report:
    report = jasp.Report()
    from_raw = opts.switch == "from_raw"
    eff_type = "mean_difference" if not from_raw else (opts.effect_size or "mean_difference")
    is_mean = eff_type == "mean_difference"

    if not from_raw:
        emit_summary_dirty_callout(report, opts.summary_dirty)
        if opts.n < 3 or opts.reference_sd <= 0.0 or opts.comparison_sd <= 0.0:
            report.callout(
                "summary_invalid",
                "Paired summary analysis requires N ≥ 3 and positive standard deviations.",
                level="warning",
                title="Invalid summary input",
            )
            return report
        res = _compute_mdiff_paired_summary(opts)
    else:
        if not opts.reference_measure or not opts.comparison_measure:
            return report
        if not has_dataset_columns(data, [opts.reference_measure, opts.comparison_measure]):
            return report
        ref_lbl = col_display(data, opts.reference_measure)
        comp_lbl = col_display(data, opts.comparison_measure)
        res = _compute_mdiff_paired_raw(
            data.select([opts.reference_measure, opts.comparison_measure]),
            opts.reference_measure,
            opts.comparison_measure,
            ref_lbl,
            comp_lbl,
            opts.conf_level,
        )
        if res["error"] is not None:
            report.callout("err_paired", res["error"], level="error", title="Analysis error")
            return report

    _add_overview_table(
        report,
        res["overview"],
        conf_level=opts.conf_level,
        effect_size=eff_type,
        from_raw=from_raw,
        show_details=opts.show_details,
        paired=True,
        footnotes=[f"N_pairs = {res['n']}."],
    )

    # Paired correlation table
    ci_ot = ci_label(opts.conf_level)
    r_cols: list[jasp.TableColumn] = [
        jasp.TableColumn(key="x_variable_name", label="X variable", type="string"),
        jasp.TableColumn(key="y_variable_name", label="Y variable", type="string"),
        jasp.TableColumn(key="effect_size", label="r", type="number"),
        jasp.TableColumn(key="LL", label="LL", type="number", overtitle=ci_ot),
        jasp.TableColumn(key="UL", label="UL", type="number", overtitle=ci_ot),
    ]
    if opts.show_details:
        r_cols.extend(
            [
                jasp.TableColumn(key="SE", label="SE", type="number"),
                jasp.TableColumn(key="n", label="N", type="int"),
                jasp.TableColumn(key="df", label="df", type="int"),
            ]
        )
    emit_table(report, "es_r", "Correlation", columns=r_cols, rows=res["es_r"])

    # Mean or median difference table
    d_rows = res["mean_diff"] if is_mean else res["median_diff"]
    _add_mdiff_table(
        report,
        d_rows,
        conf_level=opts.conf_level,
        is_mean=is_mean,
        show_details=opts.show_details,
        show_calculations=opts.show_calculations,
        assume_equal_variance=True,
        paired=True,
        footnotes=[f"s_diff = {res['s_diff']:.5g}"] if is_mean else [],
    )

    if is_mean:
        _add_smd_table(
            report,
            [res["smd"]],
            conf_level=opts.conf_level,
            show_details=opts.show_details,
            is_paired=True,
            denom_title="s_avg",
            es_title="d_avg",
        )

    if opts.show_ratio and from_raw:
        if res["has_neg"]:
            report.callout(
                "neg_errors",
                "The ratio effect size is appropriate only for true ratio scales where values < 0 are impossible. Negative values were found, so the ratio table is omitted.",
                level="warning",
                title="Warning!",
            )
        else:
            _add_ratio_table(
                report,
                [res["ratio_mean"] if is_mean else res["ratio_median"]],
                conf_level=opts.conf_level,
                is_mean=is_mean,
                ref_label=res["ref_label"],
                comp_label=res["comp_label"],
                is_paired=True,
            )

    if opts.evaluate_hypotheses:
        diff_r = d_rows[2]
        he_row = evaluate_hypothesis(
            effect_label=diff_r["effect"],
            estimate=diff_r["effect_size"],
            ci_ll=diff_r["LL"],
            ci_ul=diff_r["UL"],
            conf_level=opts.conf_level,
            null_value=opts.null_value,
            null_boundary=opts.null_boundary,
            rope_units=opts.rope_units,
            standardizer=res["smd"]["denominator"],
            param_symbol="μ_diff" if is_mean else "η_diff",
            se=diff_r["SE"],
            df=diff_r.get("df") if is_mean else None,
            is_t=is_mean,
        )
        _add_he_table(
            report,
            [he_row],
            is_mean=is_mean,
            is_interval=opts.null_boundary > 0.0,
            show_outcome_variable=False,
        )

    # Paired Estimation Plot (with connecting slope lines when raw!)
    comp_r, ref_r, diff_r = d_rows[0], d_rows[1], d_rows[2]
    groups_info = [
        {
            "label": res["ref_label"],
            "est": ref_r["effect_size"],
            "ll": ref_r["LL"],
            "ul": ref_r["UL"],
            "se": ref_r["SE"],
            "df": ref_r.get("df") if is_mean else None,
        },
        {
            "label": res["comp_label"],
            "est": comp_r["effect_size"],
            "ll": comp_r["LL"],
            "ul": comp_r["UL"],
            "se": comp_r["SE"],
            "df": comp_r.get("df") if is_mean else None,
        },
    ]
    diff_info = {
        "label": "Difference" if opts.simple_contrast_labels else diff_r["effect"],
        "est": diff_r["effect_size"],
        "ll": diff_r["LL"],
        "ul": diff_r["UL"],
        "se": diff_r["SE"],
        "df": diff_r.get("df") if is_mean else None,
        "ref_est": ref_r["effect_size"],
        "comp_est": comp_r["effect_size"],
    }
    raw_df: pl.DataFrame | None = None
    paired_df: pl.DataFrame | None = None
    if res["raw_ref"] is not None and res["raw_comp"] is not None:
        raw_df = pl.DataFrame(
            {
                "group": [res["ref_label"]] * len(res["raw_ref"]) + [res["comp_label"]] * len(res["raw_comp"]),
                "y": res["raw_ref"] + res["raw_comp"],
                "_row_id": res["row_ids"] + res["row_ids"],
            }
        )
        paired_df = pl.DataFrame({"y_ref": res["raw_ref"], "y_comp": res["raw_comp"]})

    rope_pair: tuple[float, float] | None = None
    null_line: float | None = None
    if opts.evaluate_hypotheses:
        null_line = opts.null_value
        if opts.null_boundary > 0.0:
            scale = res["smd"]["denominator"] if opts.rope_units == "sd" else 1.0
            rope_pair = (opts.null_value - opts.null_boundary * scale, opts.null_value + opts.null_boundary * scale)

    chart = build_estimation_diff_plot(
        groups_info,
        diff_info,
        raw_points=raw_df,
        paired_lines=paired_df,
        y_title="Score",
        x_title="Measure",
        diff_title="Mean Difference" if is_mean else "Median Difference",
        ymin=opts.ymin,
        ymax=opts.ymax,
        ybreaks=opts.ybreaks,
        diff_breaks=opts.difference_axis_breaks,
        xlab=opts.xlab,
        ylab=opts.ylab,
        data_layout=opts.data_layout if from_raw else "none",
        data_spread=opts.data_spread,
        error_layout=opts.error_layout if is_mean else "none",
        error_scale=opts.error_scale,
        error_nudge=opts.error_nudge,
        rope=rope_pair,
        null_value=null_line,
        width=opts.width,
        height=opts.height,
    )
    report.plot("mdiffPlot", "Estimation Figure", chart)


    return report

# ===========================================================================
# 4. jasp_estimate_mdiff_ind_contrast
# ===========================================================================

class EstimateMDiffIndContrastOptions(
    EsciBaseOptions,
    RawOrSummaryMixin,
    FigureOptionsMixin,
    AestheticsGroupMixin,
    HeOptionsMixin,
):
    outcome_variable: list[str] = []
    grouping_variable: str = ""
    grouping_variable_levels: str = ""
    means: str = ""
    sds: str = ""
    ns: str = ""
    outcome_variable_name: str = ""
    grouping_variable_name: str = ""
    reference_labels: str = ""
    comparison_labels: str = ""
    effect_size: str = "mean_difference"
    assume_equal_variance: bool = True
    mixed: bool = False

    @field_validator("outcome_variable", mode="before")
    @classmethod
    def _v_vars(cls, v: Any) -> list[str]:
        return coerce_str_list(v)

    @field_validator(
        "grouping_variable",
        "grouping_variable_levels",
        "means",
        "sds",
        "ns",
        "outcome_variable_name",
        "grouping_variable_name",
        "reference_labels",
        "comparison_labels",
        "effect_size",
        mode="before",
    )
    @classmethod
    def _v_str(cls, v: Any) -> str:
        return coerce_str(v, "")

    @field_validator("assume_equal_variance", "mixed", mode="before")
    @classmethod
    def _v_bool(cls, v: Any) -> bool:
        return coerce_bool(v, False)


def _parse_contrast_subset(raw_str: str, valid_levels: list[str]) -> tuple[list[str], list[str]]:
    parts = [p.strip() for p in raw_str.split(",") if p.strip()]
    invalid = [p for p in parts if p not in valid_levels]
    return parts, invalid


@jasp.step(cache="auto")
def _compute_ind_contrast_raw_var(
    data: jasp.DatasetView,
    var: str,
    grp: str,
    var_label: str,
    conf_level: float,
    assume_equal_variance: bool,
    ref_subset: tuple[str, ...],
    comp_subset: tuple[str, ...],
) -> dict[str, Any]:
    df = data.to_polars(include_row_id=True)
    levels = jasp.factor_levels(df[grp], observed_only=True)
    if len(levels) < 2:
        return {"error": f"Grouping variable must have at least 2 levels (found {len(levels)})."}

    y_col = df[var].cast(pl.Float64, strict=False).to_list()
    g_col = df[grp].cast(pl.String).to_list()
    rids_all = df["__row_id"].to_list()

    group_vals: dict[str, list[float]] = {lvl: [] for lvl in levels}
    group_rids: dict[str, list[int]] = {lvl: [] for lvl in levels}
    group_miss: dict[str, int] = {lvl: 0 for lvl in levels}
    for idx, yv, gv in zip(rids_all, y_col, g_col):
        if gv in group_vals:
            if yv is not None and math.isfinite(float(yv)):
                group_vals[gv].append(float(yv))
                group_rids[gv].append(idx)
            else:
                group_miss[gv] += 1

    arrays: list[np.ndarray] = []
    overview_rows: list[dict[str, Any]] = []
    means: list[float] = []
    sds: list[float] = []
    ns: list[int] = []
    for lvl in levels:
        arr = np.asarray(group_vals[lvl], dtype=np.float64)
        if arr.size < 3:
            return {"error": f"Group '{lvl}' of '{var_label}' requires at least 3 valid observations (found {arr.size})."}
        arrays.append(arr)
        d = describe_vector(arr, name=var_label, conf_level=conf_level, missing=group_miss[lvl], order_stat_median_ci=False)
        d["grouping_variable_level"] = lvl
        overview_rows.append(d)
        means.append(d["mean"])
        sds.append(d["sd"])
        ns.append(d["n"])

    # Update group CIs in overview according to assume_equal_variance
    for idx, d in enumerate(overview_rows):
        w = [1.0 if j == idx else 0.0 for j in range(len(levels))]
        cg = contrast_means(means, sds, ns, w, conf_level=conf_level, assume_equal_variance=assume_equal_variance)
        d["mean_LL"] = cg["LL"]
        d["mean_UL"] = cg["UL"]
        d["moe"] = cg["moe"]
        d["mean_SE"] = cg["SE"]
        d["df"] = int(round(cg["df"])) if assume_equal_variance else float(cg["df"])
        d["s_pooled"] = cg["s_pooled"]

    has_contrast = len(ref_subset) > 0 and len(comp_subset) > 0
    mean_diff_rows: list[dict[str, Any]] | None = None
    med_diff_rows: list[dict[str, Any]] | None = None
    smd_row: dict[str, Any] | None = None

    if has_contrast:
        w_comp = [1.0 / len(comp_subset) if lvl in comp_subset else 0.0 for lvl in levels]
        w_ref = [1.0 / len(ref_subset) if lvl in ref_subset else 0.0 for lvl in levels]
        w_diff = [wc - wr for wc, wr in zip(w_comp, w_ref)]

        comp_lbl = ", ".join(comp_subset) if len(comp_subset) == 1 else f"({', '.join(comp_subset)})"
        ref_lbl = ", ".join(ref_subset) if len(ref_subset) == 1 else f"({', '.join(ref_subset)})"
        diff_lbl = f"{comp_lbl} ‒ {ref_lbl}"

        c_comp = contrast_means(means, sds, ns, w_comp, conf_level=conf_level, assume_equal_variance=assume_equal_variance)
        c_ref = contrast_means(means, sds, ns, w_ref, conf_level=conf_level, assume_equal_variance=assume_equal_variance)
        c_diff = contrast_means(means, sds, ns, w_diff, conf_level=conf_level, assume_equal_variance=assume_equal_variance)
        mean_diff_rows = [
            {"outcome_variable_name": var_label, "effect": comp_lbl, **c_comp},
            {"outcome_variable_name": var_label, "effect": ref_lbl, **c_ref},
            {"outcome_variable_name": var_label, "effect": diff_lbl, **c_diff},
        ]

        m_comp = contrast_medians_independent(arrays, w_comp, conf_level=conf_level)
        m_ref = contrast_medians_independent(arrays, w_ref, conf_level=conf_level)
        m_diff = contrast_medians_independent(arrays, w_diff, conf_level=conf_level)
        med_diff_rows = [
            {"outcome_variable_name": var_label, "effect": comp_lbl, **m_comp},
            {"outcome_variable_name": var_label, "effect": ref_lbl, **m_ref},
            {"outcome_variable_name": var_label, "effect": diff_lbl, **m_diff},
        ]

        smd_row = smd_independent_contrast(
            means, sds, ns, w_diff,
            conf_level=conf_level,
            assume_equal_variance=assume_equal_variance,
            effect_label=diff_lbl,
            outcome_name=var_label,
        )

    return {
        "error": None,
        "var_label": var_label,
        "levels": levels,
        "overview": overview_rows,
        "mean_diff": mean_diff_rows,
        "median_diff": med_diff_rows,
        "smd": smd_row,
        "group_vals": group_vals,
        "group_rids": group_rids,
    }


@jasp.step(cache="auto")
def _compute_ind_contrast_summary(
    data: jasp.DatasetView,
    lvl_col: str,
    m_col: str,
    sd_col: str,
    n_col: str,
    var_label: str,
    conf_level: float,
    assume_equal_variance: bool,
    ref_subset: tuple[str, ...],
    comp_subset: tuple[str, ...],
) -> dict[str, Any]:
    df = data.to_polars()
    l_raw = df[lvl_col].cast(pl.String).to_list()
    m_raw = df[m_col].cast(pl.Float64, strict=False).to_list()
    s_raw = df[sd_col].cast(pl.Float64, strict=False).to_list()
    n_raw = df[n_col].cast(pl.Float64, strict=False).to_list()

    levels: list[str] = []
    means: list[float] = []
    sds: list[float] = []
    ns: list[int] = []
    dropped = 0
    for lv, mv, sv, nv in zip(l_raw, m_raw, s_raw, n_raw):
        if lv is None or str(lv).strip() == "":
            dropped += 1
            continue
        if mv is None or sv is None or nv is None:
            return {"error": "Summary columns contain missing numeric values."}
        mf, sf, nf = float(mv), float(sv), float(nv)
        if not (math.isfinite(mf) and math.isfinite(sf) and math.isfinite(nf)):
            return {"error": "Summary columns contain non-finite values."}
        if sf <= 0.0 or nf < 3.0 or abs(nf - round(nf)) > 1e-6:
            return {"error": "Summary standard deviations must be > 0 and sample sizes must be integers ≥ 3."}
        levels.append(str(lv))
        means.append(mf)
        sds.append(sf)
        ns.append(int(round(nf)))

    if len(set(levels)) != len(levels):
        return {"error": "Grouping variable levels column contains duplicate condition labels."}
    if len(levels) < 2:
        return {"error": "At least 2 groups are required for independent contrast analysis."}

    overview_rows: list[dict[str, Any]] = []
    for idx, lvl in enumerate(levels):
        d = describe_summary_one(means[idx], sds[idx], ns[idx], name=var_label, conf_level=conf_level)
        d["grouping_variable_level"] = lvl
        w = [1.0 if j == idx else 0.0 for j in range(len(levels))]
        cg = contrast_means(means, sds, ns, w, conf_level=conf_level, assume_equal_variance=assume_equal_variance)
        d["mean_LL"] = cg["LL"]
        d["mean_UL"] = cg["UL"]
        d["moe"] = cg["moe"]
        d["mean_SE"] = cg["SE"]
        d["df"] = int(round(cg["df"])) if assume_equal_variance else float(cg["df"])
        d["s_pooled"] = cg["s_pooled"]
        overview_rows.append(d)

    has_contrast = len(ref_subset) > 0 and len(comp_subset) > 0
    mean_diff_rows: list[dict[str, Any]] | None = None
    smd_row: dict[str, Any] | None = None
    if has_contrast:
        w_comp = [1.0 / len(comp_subset) if lvl in comp_subset else 0.0 for lvl in levels]
        w_ref = [1.0 / len(ref_subset) if lvl in ref_subset else 0.0 for lvl in levels]
        w_diff = [wc - wr for wc, wr in zip(w_comp, w_ref)]

        comp_lbl = ", ".join(comp_subset) if len(comp_subset) == 1 else f"({', '.join(comp_subset)})"
        ref_lbl = ", ".join(ref_subset) if len(ref_subset) == 1 else f"({', '.join(ref_subset)})"
        diff_lbl = f"{comp_lbl} ‒ {ref_lbl}"

        c_comp = contrast_means(means, sds, ns, w_comp, conf_level=conf_level, assume_equal_variance=assume_equal_variance)
        c_ref = contrast_means(means, sds, ns, w_ref, conf_level=conf_level, assume_equal_variance=assume_equal_variance)
        c_diff = contrast_means(means, sds, ns, w_diff, conf_level=conf_level, assume_equal_variance=assume_equal_variance)
        mean_diff_rows = [
            {"outcome_variable_name": var_label, "effect": comp_lbl, **c_comp},
            {"outcome_variable_name": var_label, "effect": ref_lbl, **c_ref},
            {"outcome_variable_name": var_label, "effect": diff_lbl, **c_diff},
        ]
        smd_row = smd_independent_contrast(
            means, sds, ns, w_diff,
            conf_level=conf_level,
            assume_equal_variance=assume_equal_variance,
            effect_label=diff_lbl,
            outcome_name=var_label,
        )

    return {
        "error": None,
        "dropped": dropped,
        "var_label": var_label,
        "levels": levels,
        "overview": overview_rows,
        "mean_diff": mean_diff_rows,
        "median_diff": None,
        "smd": smd_row,
        "group_vals": None,
        "group_rids": None,
    }


@jasp.analysis("jasp_estimate_mdiff_ind_contrast")
def run_jasp_estimate_mdiff_ind_contrast(
    data: jasp.Dataset,
    opts: EstimateMDiffIndContrastOptions,
) -> jasp.Report:
    report = jasp.Report()
    from_raw = opts.switch == "from_raw"
    eff_type = "mean_difference" if not from_raw else (opts.effect_size or "mean_difference")
    is_mean = eff_type == "mean_difference"

    if from_raw:
        if not opts.outcome_variable or not opts.grouping_variable:
            return report
        if not has_dataset_columns(data, [*opts.outcome_variable, opts.grouping_variable]):
            return report
        grp_title = col_display(data, opts.grouping_variable)
        valid_levels = jasp.factor_levels(data.select([opts.grouping_variable]).to_polars()[opts.grouping_variable], observed_only=True)
    else:
        req_cols = [opts.grouping_variable_levels, opts.means, opts.sds, opts.ns]
        if any(not c for c in req_cols) or not has_dataset_columns(data, req_cols):
            return report
        grp_title = text_fix(opts.grouping_variable_name, "Grouping variable")
        valid_levels = [
            str(v)
            for v in data.select([opts.grouping_variable_levels]).to_polars()[opts.grouping_variable_levels].cast(pl.String).to_list()
            if v is not None and str(v).strip() != ""
        ]

    # Validate contrast subsets (allow overview & groups plot even if contrast is empty/invalid)
    ref_list, ref_bad = _parse_contrast_subset(opts.reference_labels, valid_levels)
    comp_list, comp_bad = _parse_contrast_subset(opts.comparison_labels, valid_levels)
    overlap = [x for x in ref_list if x in comp_list]

    contrast_valid = True
    if not ref_list:
        contrast_valid = False
        report.callout(
            "reference_error",
            f"Type one or more group labels separated by commas for the Reference subset. Available levels: {', '.join(valid_levels)}.",
            level="info",
            title="Reference subset",
        )
    elif ref_bad:
        contrast_valid = False
        report.callout(
            "reference_error",
            f"Reference group(s) not found: {', '.join(ref_bad)}. Available levels: {', '.join(valid_levels)}.",
            level="warning",
            title="Reference subset error",
        )

    if not comp_list:
        contrast_valid = False
        report.callout(
            "comparison_error",
            f"Type one or more group labels separated by commas for the Comparison subset. Available levels: {', '.join(valid_levels)}.",
            level="info",
            title="Comparison subset",
        )
    elif comp_bad:
        contrast_valid = False
        report.callout(
            "comparison_error",
            f"Comparison group(s) not found: {', '.join(comp_bad)}. Available levels: {', '.join(valid_levels)}.",
            level="warning",
            title="Comparison subset error",
        )

    if overlap:
        contrast_valid = False
        report.callout(
            "overlap_error",
            f"Reference and comparison subsets must be distinct, but {', '.join(overlap)} appeared in both.",
            level="warning",
            title="Contrast overlap error",
        )

    ref_tup = tuple(ref_list) if contrast_valid else ()
    comp_tup = tuple(comp_list) if contrast_valid else ()

    per_var: list[dict[str, Any]] = []
    var_keys: list[str] = []
    if from_raw:
        for var in opts.outcome_variable:
            v_lbl = col_display(data, var)
            res = _compute_ind_contrast_raw_var(
                data.select([var, opts.grouping_variable]),
                var,
                opts.grouping_variable,
                v_lbl,
                opts.conf_level,
                opts.assume_equal_variance,
                ref_tup,
                comp_tup,
            )
            if res["error"] is not None:
                report.callout(safe_node_id("err", var), res["error"], level="error", title="Analysis error")
                return report
            per_var.append(res)
            var_keys.append(var)
    else:
        v_lbl = text_fix(opts.outcome_variable_name, "Outcome variable")
        res = _compute_ind_contrast_summary(
            data.select([opts.grouping_variable_levels, opts.means, opts.sds, opts.ns]),
            opts.grouping_variable_levels,
            opts.means,
            opts.sds,
            opts.ns,
            v_lbl,
            opts.conf_level,
            opts.assume_equal_variance,
            ref_tup,
            comp_tup,
        )
        if res["error"] is not None:
            report.callout("err_summary", res["error"], level="error", title="Analysis error")
            return report
        if res.get("dropped", 0) > 0:
            report.callout(
                "blank_error",
                f"Dropped {res['dropped']} row(s) with empty group labels.",
                level="info",
                title="Empty group label rows",
            )
        per_var.append(res)
        var_keys.append(v_lbl)

    ov_rows = [row for r in per_var for row in r["overview"]]
    ov_notes = [
        "Variances are assumed equal, so s_p was used to calculate each CI."
        if opts.assume_equal_variance
        else "Variances are not assumed equal, and so the CI was calculated separately for each mean."
    ] if is_mean else []
    _add_overview_table(
        report,
        ov_rows,
        conf_level=opts.conf_level,
        effect_size=eff_type,
        from_raw=from_raw,
        show_details=opts.show_details,
        grouping_col_title=grp_title,
        assume_equal_variance=opts.assume_equal_variance,
        show_s_pooled=False,
        footnotes=ov_notes,
    )

    if contrast_valid:
        diff_rows = [row for r in per_var for row in (r["mean_diff"] if is_mean else r["median_diff"])]
        diff_notes = [
            "Variances are assumed equal, so s_p was used to calculate each CI."
            if opts.assume_equal_variance
            else "Variances are not assumed equal, so the Welch method was used to calculate each CI on a difference."
        ] if is_mean else []
        _add_mdiff_table(
            report,
            diff_rows,
            conf_level=opts.conf_level,
            is_mean=is_mean,
            show_details=opts.show_details,
            assume_equal_variance=opts.assume_equal_variance,
            effect_col_title=f"{grp_title} Effect",
            footnotes=diff_notes,
        )

        if is_mean:
            _add_smd_table(
                report,
                [r["smd"] for r in per_var],
                conf_level=opts.conf_level,
                show_details=opts.show_details,
                effect_col_title=f"{grp_title} Effect",
                denom_title="s_p" if opts.assume_equal_variance else "s_avg",
                es_title="d_s" if opts.assume_equal_variance else "d_avg",
                assume_equal_variance=opts.assume_equal_variance,
            )

        if opts.evaluate_hypotheses:
            he_rows: list[dict[str, Any]] = []
            for r in per_var:
                d_row = (r["mean_diff"] if is_mean else r["median_diff"])[2]
                he_rows.append(
                    evaluate_hypothesis(
                        effect_label=d_row["effect"],
                        estimate=d_row["effect_size"],
                        ci_ll=d_row["LL"],
                        ci_ul=d_row["UL"],
                        conf_level=opts.conf_level,
                        null_value=opts.null_value,
                        null_boundary=opts.null_boundary,
                        rope_units=opts.rope_units,
                        standardizer=r["smd"]["denominator"],
                        param_symbol="μ_diff" if is_mean else "η_diff",
                        se=d_row["SE"],
                        df=d_row.get("df") if is_mean else None,
                        is_t=is_mean,
                        outcome_variable_name=r["var_label"],
                    )
                )
            _add_he_table(
                report,
                he_rows,
                is_mean=is_mean,
                is_interval=opts.null_boundary > 0.0,
                show_outcome_variable=True,
            )

    # Plots per outcome variable
    for var_key, r in zip(var_keys, per_var):
        groups_info = [
            {
                "label": ov["grouping_variable_level"],
                "est": ov["mean"] if is_mean else ov["median"],
                "ll": ov["mean_LL"] if is_mean else ov["median_LL"],
                "ul": ov["mean_UL"] if is_mean else ov["median_UL"],
                "se": ov["mean_SE"] if is_mean else ov["median_SE"],
                "df": float(ov["df"]) if is_mean else None,
            }
            for ov in r["overview"]
        ]
        diff_info: dict[str, Any] | None = None
        rope_pair: tuple[float, float] | None = None
        null_line: float | None = None
        if contrast_valid:
            d_rows = r["mean_diff"] if is_mean else r["median_diff"]
            comp_r, ref_r, diff_r = d_rows[0], d_rows[1], d_rows[2]
            diff_info = {
                "label": "Difference" if opts.simple_contrast_labels else diff_r["effect"],
                "est": diff_r["effect_size"],
                "ll": diff_r["LL"],
                "ul": diff_r["UL"],
                "se": diff_r["SE"],
                "df": diff_r.get("df") if is_mean else None,
                "ref_est": ref_r["effect_size"],
                "comp_est": comp_r["effect_size"],
            }
            if opts.evaluate_hypotheses:
                null_line = opts.null_value
                if opts.null_boundary > 0.0:
                    scale = r["smd"]["denominator"] if opts.rope_units == "sd" else 1.0
                    rope_pair = (opts.null_value - opts.null_boundary * scale, opts.null_value + opts.null_boundary * scale)

        raw_df: pl.DataFrame | None = None
        if r["group_vals"] is not None:
            g_col_pts: list[str] = []
            y_col_pts: list[float] = []
            rid_pts: list[int] = []
            for lvl in r["levels"]:
                vs = r["group_vals"][lvl]
                g_col_pts.extend([lvl] * len(vs))
                y_col_pts.extend(vs)
                rid_pts.extend(r["group_rids"][lvl])
            raw_df = pl.DataFrame({"group": g_col_pts, "y": y_col_pts, "_row_id": rid_pts})

        chart = build_estimation_diff_plot(
            groups_info,
            diff_info,
            raw_points=raw_df,
            y_title=r["var_label"],
            x_title=grp_title,
            diff_title="Mean Difference" if is_mean else "Median Difference",
            ymin=opts.ymin,
            ymax=opts.ymax,
            ybreaks=opts.ybreaks,
            diff_breaks=opts.difference_axis_breaks,
            xlab=opts.xlab,
            ylab=opts.ylab,
            data_layout=opts.data_layout if from_raw else "none",
            data_spread=opts.data_spread,
            error_layout=opts.error_layout if is_mean else "none",
            error_scale=opts.error_scale,
            error_nudge=opts.error_nudge,
            rope=rope_pair,
            null_value=null_line,
            width=opts.width,
            height=opts.height,
        )
        report.plot(
            safe_node_id("mdiffPlot", var_key),
            f"Estimation Figure - {r['var_label']}",
            chart,
        )


    return report

# ===========================================================================
# 5. jasp_estimate_mdiff_2x2 (Fully Between & Mixed RCT)
# ===========================================================================

class EstimateMDiff2x2Options(
    EsciBaseOptions,
    RawOrSummaryMixin,
    FigureOptionsMixin,
    AestheticsGroupMixin,
    HeOptionsMixin,
):
    design: str = "fully_between"
    outcome_variable: str = ""
    grouping_variable_A: str = ""
    grouping_variable_B: str = ""
    A_label: str = ""
    B_label: str = ""
    A1_label: str = ""
    A2_label: str = ""
    B1_label: str = ""
    B2_label: str = ""
    A1B1_mean: float = 10.0
    A2B1_mean: float = 10.0
    A1B1_sd: float = 2.1
    A2B1_sd: float = 2.2
    A1B1_n: int = 20
    A2B1_n: int = 20
    A1B2_mean: float = 15.0
    A2B2_mean: float = 10.0
    A1B2_sd: float = 2.3
    A2B2_sd: float = 2.4
    A1B2_n: int = 20
    A2B2_n: int = 20
    outcome_variable_name_bs: str = ""
    outcome_variable_level1: str = ""
    outcome_variable_level2: str = ""
    grouping_variable: str = ""
    repeated_measures_name: str = ""
    outcome_variable_name: str = ""
    effect_size: str = "mean_difference"
    assume_equal_variance: bool = True
    show_interaction_plot: bool = False
    show_CI: bool = False

    @field_validator(
        "design",
        "outcome_variable",
        "grouping_variable_A",
        "grouping_variable_B",
        "A_label",
        "B_label",
        "A1_label",
        "A2_label",
        "B1_label",
        "B2_label",
        "outcome_variable_name_bs",
        "outcome_variable_level1",
        "outcome_variable_level2",
        "grouping_variable",
        "repeated_measures_name",
        "outcome_variable_name",
        "effect_size",
        mode="before",
    )
    @classmethod
    def _v_str(cls, v: Any) -> str:
        return coerce_str(v, "")

    @field_validator(
        "A1B1_mean", "A2B1_mean", "A1B1_sd", "A2B1_sd",
        "A1B2_mean", "A2B2_mean", "A1B2_sd", "A2B2_sd",
        mode="before",
    )
    @classmethod
    def _v_flt(cls, v: Any) -> float:
        return coerce_float(v, 0.0)

    @field_validator("A1B1_n", "A2B1_n", "A1B2_n", "A2B2_n", mode="before")
    @classmethod
    def _v_int(cls, v: Any) -> int:
        return coerce_int(v, 20)

    @field_validator("assume_equal_variance", "show_interaction_plot", "show_CI", mode="before")
    @classmethod
    def _v_bool(cls, v: Any) -> bool:
        return coerce_bool(v, False)


def _build_2x2_between_result(
    cell_descs: list[dict[str, Any]],
    cell_arrays: list[np.ndarray] | None,
    *,
    a_name: str,
    b_name: str,
    a_levels: list[str],
    b_levels: list[str],
    var_label: str,
    conf_level: float,
    assume_equal_variance: bool,
    raw_cells: list[tuple[list[float], list[int]]] | None = None,
) -> dict[str, Any]:
    """Compute all 5 contrasts (15 rows), SMDs, and overview for a 2x2 fully between-subjects design.

    Cell order: [A1B1, A1B2, A2B1, A2B2].
    """
    a1, a2 = a_levels[0], a_levels[1]
    b1, b2 = b_levels[0], b_levels[1]
    means = [d["mean"] for d in cell_descs]
    sds = [d["sd"] for d in cell_descs]
    ns = [d["n"] for d in cell_descs]

    # Update overview CIs for equal vs unequal variance
    for idx, d in enumerate(cell_descs):
        w = [1.0 if j == idx else 0.0 for j in range(4)]
        cg = contrast_means(means, sds, ns, w, conf_level=conf_level, assume_equal_variance=assume_equal_variance)
        d["mean_LL"] = cg["LL"]
        d["mean_UL"] = cg["UL"]
        d["moe"] = cg["moe"]
        d["mean_SE"] = cg["SE"]
        d["df"] = int(round(cg["df"])) if assume_equal_variance else float(cg["df"])
        d["s_pooled"] = cg["s_pooled"]

    # 5 contrasts (exact esci order):
    # 1. Main effect of A: A2 - A1
    # 2. Main effect of B: B2 - B1
    # 3. Simple effect of B at A: A2
    # 4. Simple effect of B at A: A1
    # 5. Interaction of A and B: (A2: B2 - B1) - (A1: B2 - B1)
    specs = [
        (
            "main_effect_A",
            f"Main effect of {a_name}",
            a2, a1, f"{a2} ‒ {a1}",
            [0.0, 0.0, 0.5, 0.5], [0.5, 0.5, 0.0, 0.0], [-0.5, -0.5, 0.5, 0.5],
        ),
        (
            "main_effect_B",
            f"Main effect of {b_name}",
            b2, b1, f"{b2} ‒ {b1}",
            [0.0, 0.5, 0.0, 0.5], [0.5, 0.0, 0.5, 0.0], [-0.5, 0.5, -0.5, 0.5],
        ),
        (
            "simple_B_at_A2",
            f"Simple effect of {b_name} at {a_name}: {a2}",
            f"{a2}: {b2}", f"{a2}: {b1}", f"{a2}: {b2} ‒ {b1}",
            [0.0, 0.0, 0.0, 1.0], [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, -1.0, 1.0],
        ),
        (
            "simple_B_at_A1",
            f"Simple effect of {b_name} at {a_name}: {a1}",
            f"{a1}: {b2}", f"{a1}: {b1}", f"{a1}: {b2} ‒ {b1}",
            [0.0, 1.0, 0.0, 0.0], [1.0, 0.0, 0.0, 0.0], [-1.0, 1.0, 0.0, 0.0],
        ),
        (
            "interaction",
            f"Interaction of {a_name} and {b_name}",
            f"{a2}: {b2} ‒ {b1}", f"{a1}: {b2} ‒ {b1}", f"({a2}: {b2} ‒ {b1}) ‒ ({a1}: {b2} ‒ {b1})",
            [0.0, 0.0, -1.0, 1.0], [-1.0, 1.0, 0.0, 0.0], [1.0, -1.0, -1.0, 1.0],
        ),
    ]

    mean_diff_rows: list[dict[str, Any]] = []
    med_diff_rows: list[dict[str, Any]] = []
    smd_rows: list[dict[str, Any]] = []
    by_key: dict[str, dict[str, Any]] = {}

    for key, etype, c_lbl, r_lbl, d_lbl, wc, wr, wd in specs:
        cc = contrast_means(means, sds, ns, wc, conf_level=conf_level, assume_equal_variance=assume_equal_variance)
        cr = contrast_means(means, sds, ns, wr, conf_level=conf_level, assume_equal_variance=assume_equal_variance)
        cd = contrast_means(means, sds, ns, wd, conf_level=conf_level, assume_equal_variance=assume_equal_variance)
        m_triplet = [
            {"outcome_variable_name": var_label, "effect_type": etype, "effects_complex": c_lbl, **cc},
            {"outcome_variable_name": var_label, "effect_type": etype, "effects_complex": r_lbl, **cr},
            {"outcome_variable_name": var_label, "effect_type": etype, "effects_complex": d_lbl, **cd},
        ]
        mean_diff_rows.extend(m_triplet)

        smd_r = smd_independent_contrast(
            means, sds, ns, wd,
            conf_level=conf_level,
            assume_equal_variance=assume_equal_variance,
            effect_label=d_lbl,
            outcome_name=var_label,
        )
        smd_r["effect_type"] = etype
        smd_r["effects_complex"] = d_lbl
        smd_rows.append(smd_r)

        med_triplet: list[dict[str, Any]] | None = None
        if cell_arrays is not None:
            mc = contrast_medians_independent(cell_arrays, wc, conf_level=conf_level)
            mr = contrast_medians_independent(cell_arrays, wr, conf_level=conf_level)
            md = contrast_medians_independent(cell_arrays, wd, conf_level=conf_level)
            med_triplet = [
                {"outcome_variable_name": var_label, "effect_type": etype, "effects_complex": c_lbl, **mc},
                {"outcome_variable_name": var_label, "effect_type": etype, "effects_complex": r_lbl, **mr},
                {"outcome_variable_name": var_label, "effect_type": etype, "effects_complex": d_lbl, **md},
            ]
            med_diff_rows.extend(med_triplet)

        by_key[key] = {
            "effect_type": etype,
            "mean": m_triplet,
            "median": med_triplet,
            "smd": smd_r,
        }

    return {
        "error": None,
        "is_mixed": False,
        "a_name": a_name,
        "b_name": b_name,
        "a_levels": a_levels,
        "b_levels": b_levels,
        "var_label": var_label,
        "overview": cell_descs,
        "mean_diff": mean_diff_rows,
        "median_diff": med_diff_rows if cell_arrays is not None else None,
        "smd": smd_rows,
        "by_key": by_key,
        "raw_cells": raw_cells,
    }


@jasp.step(cache="auto")
def _compute_2x2_between_raw(
    data: jasp.DatasetView,
    y_col: str,
    a_col: str,
    b_col: str,
    var_label: str,
    a_name: str,
    b_name: str,
    conf_level: float,
    assume_equal_variance: bool,
) -> dict[str, Any]:
    df = data.to_polars(include_row_id=True)
    a_levels = jasp.factor_levels(df[a_col], observed_only=True)
    b_levels = jasp.factor_levels(df[b_col], observed_only=True)
    if len(a_levels) < 2 or len(b_levels) < 2:
        return {"error": "Both grouping variables A and B must have at least 2 levels."}
    a_use = a_levels[:2]
    b_use = b_levels[:2]

    ys = df[y_col].cast(pl.Float64, strict=False).to_list()
    ga = df[a_col].cast(pl.String).to_list()
    gb = df[b_col].cast(pl.String).to_list()
    rids_all = df["__row_id"].to_list()

    cell_keys = [(a_use[0], b_use[0]), (a_use[0], b_use[1]), (a_use[1], b_use[0]), (a_use[1], b_use[1])]
    buckets: dict[tuple[str, str], list[float]] = {k: [] for k in cell_keys}
    rids: dict[tuple[str, str], list[int]] = {k: [] for k in cell_keys}
    for idx, yv, av, bv in zip(rids_all, ys, ga, gb):
        k = (av, bv)
        if k in buckets and yv is not None and math.isfinite(float(yv)):
            buckets[k].append(float(yv))
            rids[k].append(idx)

    cell_descs: list[dict[str, Any]] = []
    cell_arrays: list[np.ndarray] = []
    raw_cells: list[tuple[list[float], list[int]]] = []
    for av, bv in cell_keys:
        arr = np.asarray(buckets[(av, bv)], dtype=np.float64)
        if arr.size < 2:
            return {"error": f"Cell ({av}, {bv}) has fewer than 2 valid observations (found {arr.size})."}
        d = describe_vector(arr, name=var_label, conf_level=conf_level, order_stat_median_ci=False)
        d["grouping_variable_A_level"] = av
        d["grouping_variable_B_level"] = bv
        cell_descs.append(d)
        cell_arrays.append(arr)
        raw_cells.append((buckets[(av, bv)], rids[(av, bv)]))

    return _build_2x2_between_result(
        cell_descs,
        cell_arrays,
        a_name=a_name,
        b_name=b_name,
        a_levels=a_use,
        b_levels=b_use,
        var_label=var_label,
        conf_level=conf_level,
        assume_equal_variance=assume_equal_variance,
        raw_cells=raw_cells,
    )


def _compute_2x2_between_summary(opts: EstimateMDiff2x2Options) -> dict[str, Any]:
    a_name = text_fix(opts.A_label, "Variable A")
    b_name = text_fix(opts.B_label, "Variable B")
    a1 = text_fix(opts.A1_label, "A1 level")
    a2 = text_fix(opts.A2_label, "A2 level")
    b1 = text_fix(opts.B1_label, "B1 level")
    b2 = text_fix(opts.B2_label, "B2 level")
    var_label = text_fix(opts.outcome_variable_name_bs, "My outcome variable")

    cells_in = [
        (a1, b1, opts.A1B1_mean, opts.A1B1_sd, opts.A1B1_n),
        (a1, b2, opts.A1B2_mean, opts.A1B2_sd, opts.A1B2_n),
        (a2, b1, opts.A2B1_mean, opts.A2B1_sd, opts.A2B1_n),
        (a2, b2, opts.A2B2_mean, opts.A2B2_sd, opts.A2B2_n),
    ]
    cell_descs: list[dict[str, Any]] = []
    for av, bv, mv, sv, nv in cells_in:
        if nv < 2 or sv <= 0.0:
            return {"error": f"Cell ({av}, {bv}) requires n ≥ 2 and standard deviation s > 0."}
        d = describe_summary_one(mv, sv, nv, name=var_label, conf_level=opts.conf_level)
        d["grouping_variable_A_level"] = av
        d["grouping_variable_B_level"] = bv
        cell_descs.append(d)

    return _build_2x2_between_result(
        cell_descs,
        None,
        a_name=a_name,
        b_name=b_name,
        a_levels=[a1, a2],
        b_levels=[b1, b2],
        var_label=var_label,
        conf_level=opts.conf_level,
        assume_equal_variance=opts.assume_equal_variance,
        raw_cells=None,
    )


@jasp.step(cache="auto")
def _compute_2x2_mixed_raw(
    data: jasp.DatasetView,
    b1_col: str,
    b2_col: str,
    g_col: str,
    a_name: str,
    b_name: str,
    b1_label: str,
    b2_label: str,
    var_label: str,
    conf_level: float,
) -> dict[str, Any]:
    df = data.to_polars(include_row_id=True)
    a_levels = jasp.factor_levels(df[g_col], observed_only=True)
    if len(a_levels) < 2:
        return {"error": f"Grouping variable '{a_name}' must have at least 2 levels (found {len(a_levels)})."}
    a1, a2 = a_levels[0], a_levels[1]

    y1_all = df[b1_col].cast(pl.Float64, strict=False).to_list()
    y2_all = df[b2_col].cast(pl.Float64, strict=False).to_list()
    g_all = df[g_col].cast(pl.String).to_list()
    rids_all = df["__row_id"].to_list()

    a1_b1: list[float] = []
    a1_b2: list[float] = []
    a1_rids: list[int] = []
    a2_b1: list[float] = []
    a2_b2: list[float] = []
    a2_rids: list[int] = []

    for idx, v1, v2, gv in zip(rids_all, y1_all, y2_all, g_all):
        if v1 is None or v2 is None or not (math.isfinite(float(v1)) and math.isfinite(float(v2))):
            continue
        if gv == a1:
            a1_b1.append(float(v1))
            a1_b2.append(float(v2))
            a1_rids.append(idx)
        elif gv == a2:
            a2_b1.append(float(v1))
            a2_b2.append(float(v2))
            a2_rids.append(idx)

    arr_a1_b1, arr_a1_b2 = np.asarray(a1_b1, dtype=np.float64), np.asarray(a1_b2, dtype=np.float64)
    arr_a2_b1, arr_a2_b2 = np.asarray(a2_b1, dtype=np.float64), np.asarray(a2_b2, dtype=np.float64)
    if arr_a1_b1.size < 3 or arr_a2_b1.size < 3:
        return {"error": f"Each group requires at least 3 complete paired observations (got {arr_a1_b1.size} and {arr_a2_b1.size})."}

    # Cell overviews: [A1B1, A1B2, A2B1, A2B2]
    d_a1_b1 = describe_vector(arr_a1_b1, name=var_label, conf_level=conf_level)
    d_a1_b2 = describe_vector(arr_a1_b2, name=var_label, conf_level=conf_level)
    d_a2_b1 = describe_vector(arr_a2_b1, name=var_label, conf_level=conf_level)
    d_a2_b2 = describe_vector(arr_a2_b2, name=var_label, conf_level=conf_level)
    for d_c, av, bv in (
        (d_a1_b1, a1, b1_label),
        (d_a1_b2, a1, b2_label),
        (d_a2_b1, a2, b1_label),
        (d_a2_b2, a2, b2_label),
    ):
        d_c["grouping_variable_A_level"] = av
        d_c["grouping_variable_B_level"] = bv

    # 1. Main effect of A: subject means across repeated measures -> Welch 2-sample
    avg1 = 0.5 * (arr_a1_b1 + arr_a1_b2)
    avg2 = 0.5 * (arr_a2_b1 + arr_a2_b2)
    m_avg = [float(np.mean(avg1)), float(np.mean(avg2))]
    s_avg = [float(np.std(avg1, ddof=1)), float(np.std(avg2, ddof=1))]
    n_ab = [int(avg1.size), int(avg2.size)]
    ma_comp = contrast_means(m_avg, s_avg, n_ab, [0.0, 1.0], conf_level=conf_level, assume_equal_variance=False)
    ma_ref = contrast_means(m_avg, s_avg, n_ab, [1.0, 0.0], conf_level=conf_level, assume_equal_variance=False)
    ma_diff = contrast_means(m_avg, s_avg, n_ab, [-1.0, 1.0], conf_level=conf_level, assume_equal_variance=False)

    # 2. Main effect of B: unweighted average across A1 & A2
    diff1 = arr_a1_b2 - arr_a1_b1
    diff2 = arr_a2_b2 - arr_a2_b1
    m_diff_g = [float(np.mean(diff1)), float(np.mean(diff2))]
    s_diff_g = [float(np.std(diff1, ddof=1)), float(np.std(diff2, ddof=1))]

    mb_comp = contrast_means(
        [d_a1_b2["mean"], d_a2_b2["mean"]],
        [d_a1_b2["sd"], d_a2_b2["sd"]],
        n_ab, [0.5, 0.5], conf_level=conf_level, assume_equal_variance=False,
    )
    mb_ref = contrast_means(
        [d_a1_b1["mean"], d_a2_b1["mean"]],
        [d_a1_b1["sd"], d_a2_b1["sd"]],
        n_ab, [0.5, 0.5], conf_level=conf_level, assume_equal_variance=False,
    )
    mb_diff = contrast_means(m_diff_g, s_diff_g, n_ab, [0.5, 0.5], conf_level=conf_level, assume_equal_variance=False)

    # 3. Simple effect of B at A2 (paired within A2)
    dd2 = describe_vector(diff2, name=var_label, conf_level=conf_level)
    sa2_comp = {"effect_size": d_a2_b2["mean"], "LL": d_a2_b2["mean_LL"], "UL": d_a2_b2["mean_UL"], "moe": d_a2_b2["moe"], "SE": d_a2_b2["mean_SE"], "df": float(d_a2_b2["df"])}
    sa2_ref = {"effect_size": d_a2_b1["mean"], "LL": d_a2_b1["mean_LL"], "UL": d_a2_b1["mean_UL"], "moe": d_a2_b1["moe"], "SE": d_a2_b1["mean_SE"], "df": float(d_a2_b1["df"])}
    sa2_diff = {"effect_size": dd2["mean"], "LL": dd2["mean_LL"], "UL": dd2["mean_UL"], "moe": dd2["moe"], "SE": dd2["mean_SE"], "df": float(dd2["df"])}

    # 4. Simple effect of B at A1 (paired within A1)
    dd1 = describe_vector(diff1, name=var_label, conf_level=conf_level)
    sa1_comp = {"effect_size": d_a1_b2["mean"], "LL": d_a1_b2["mean_LL"], "UL": d_a1_b2["mean_UL"], "moe": d_a1_b2["moe"], "SE": d_a1_b2["mean_SE"], "df": float(d_a1_b2["df"])}
    sa1_ref = {"effect_size": d_a1_b1["mean"], "LL": d_a1_b1["mean_LL"], "UL": d_a1_b1["mean_UL"], "moe": d_a1_b1["moe"], "SE": d_a1_b1["mean_SE"], "df": float(d_a1_b1["df"])}
    sa1_diff = {"effect_size": dd1["mean"], "LL": dd1["mean_LL"], "UL": dd1["mean_UL"], "moe": dd1["moe"], "SE": dd1["mean_SE"], "df": float(dd1["df"])}

    # 5. Interaction of A and B: Welch 2-sample difference on change scores (diff2 - diff1)
    int_diff = contrast_means(m_diff_g, s_diff_g, n_ab, [-1.0, 1.0], conf_level=conf_level, assume_equal_variance=False)

    # Pooled SD across cells for ROPE sd-unit scaling if requested
    s_avg_all = math.sqrt(0.25 * (d_a1_b1["sd"]**2 + d_a1_b2["sd"]**2 + d_a2_b1["sd"]**2 + d_a2_b2["sd"]**2))

    triplets_spec = [
        ("main_effect_A", f"Main effect of {a_name}", a2, a1, f"{a2} ‒ {a1}", ma_comp, ma_ref, ma_diff),
        ("main_effect_B", f"Main effect of {b_name}", b2_label, b1_label, f"{b2_label} ‒ {b1_label}", mb_comp, mb_ref, mb_diff),
        ("simple_B_at_A2", f"Simple effect of {b_name} at {a_name}: {a2}", f"{a2}: {b2_label}", f"{a2}: {b1_label}", f"{a2}: {b2_label} ‒ {b1_label}", sa2_comp, sa2_ref, sa2_diff),
        ("simple_B_at_A1", f"Simple effect of {b_name} at {a_name}: {a1}", f"{a1}: {b2_label}", f"{a1}: {b1_label}", f"{a1}: {b2_label} ‒ {b1_label}", sa1_comp, sa1_ref, sa1_diff),
        ("interaction", f"Interaction of {a_name} and {b_name}", f"{a2}: {b2_label} ‒ {b1_label}", f"{a1}: {b2_label} ‒ {b1_label}", f"({a2}: {b2_label} ‒ {b1_label}) ‒ ({a1}: {b2_label} ‒ {b1_label})", sa2_diff, sa1_diff, int_diff),
    ]

    mean_diff_rows: list[dict[str, Any]] = []
    by_key: dict[str, dict[str, Any]] = {}
    for key, etype, c_lbl, r_lbl, d_lbl, cc, cr, cd in triplets_spec:
        m_triplet = [
            {"outcome_variable_name": var_label, "effect_type": etype, "effects_complex": c_lbl, **cc},
            {"outcome_variable_name": var_label, "effect_type": etype, "effects_complex": r_lbl, **cr},
            {"outcome_variable_name": var_label, "effect_type": etype, "effects_complex": d_lbl, **cd},
        ]
        mean_diff_rows.extend(m_triplet)
        by_key[key] = {"effect_type": etype, "mean": m_triplet, "median": None, "smd": {"denominator": s_avg_all}}

    return {
        "error": None,
        "is_mixed": True,
        "a_name": a_name,
        "b_name": b_name,
        "a_levels": [a1, a2],
        "b_levels": [b1_label, b2_label],
        "var_label": var_label,
        "overview": [d_a1_b1, d_a1_b2, d_a2_b1, d_a2_b2],
        "mean_diff": mean_diff_rows,
        "median_diff": None,
        "smd": None,
        "by_key": by_key,
        "raw_cells": [(a1_b1, a1_rids), (a1_b2, a1_rids), (a2_b1, a2_rids), (a2_b2, a2_rids)],
    }


@jasp.analysis("jasp_estimate_mdiff_2x2")
def run_jasp_estimate_mdiff_2x2(
    data: jasp.Dataset,
    opts: EstimateMDiff2x2Options,
) -> jasp.Report:
    report = jasp.Report()
    is_mixed = opts.design == "mixed"
    from_raw = True if is_mixed else (opts.switch == "from_raw")
    eff_type = "mean_difference" if (is_mixed or not from_raw) else (opts.effect_size or "mean_difference")
    is_mean = eff_type == "mean_difference"

    if is_mixed:
        req = [opts.outcome_variable_level1, opts.outcome_variable_level2, opts.grouping_variable]
        if any(not c for c in req) or not has_dataset_columns(data, req):
            return report
        a_name = col_display(data, opts.grouping_variable)
        b_name = text_fix(opts.repeated_measures_name, "Time")
        b1_lbl = col_display(data, opts.outcome_variable_level1)
        b2_lbl = col_display(data, opts.outcome_variable_level2)
        v_lbl = text_fix(opts.outcome_variable_name, "My outcome variable")
        res = _compute_2x2_mixed_raw(
            data.select(req),
            opts.outcome_variable_level1,
            opts.outcome_variable_level2,
            opts.grouping_variable,
            a_name,
            b_name,
            b1_lbl,
            b2_lbl,
            v_lbl,
            opts.conf_level,
        )
    elif from_raw:
        req = [opts.outcome_variable, opts.grouping_variable_A, opts.grouping_variable_B]
        if any(not c for c in req) or not has_dataset_columns(data, req):
            return report
        v_lbl = col_display(data, opts.outcome_variable)
        a_name = col_display(data, opts.grouping_variable_A)
        b_name = col_display(data, opts.grouping_variable_B)
        res = _compute_2x2_between_raw(
            data.select(req),
            opts.outcome_variable,
            opts.grouping_variable_A,
            opts.grouping_variable_B,
            v_lbl,
            a_name,
            b_name,
            opts.conf_level,
            opts.assume_equal_variance,
        )
    else:
        emit_summary_dirty_callout(report, opts.summary_dirty)
        res = _compute_2x2_between_summary(opts)

    if res["error"] is not None:
        report.callout("err_2x2", res["error"], level="error", title="Analysis error")
        return report

    # 2x2 Overview table (A and B level columns)
    ci_ot = ci_label(opts.conf_level)
    ov_cols: list[jasp.TableColumn] = [
        jasp.TableColumn(key="outcome_variable_name", label="Outcome variable", type="string", combineAbove=True),
        jasp.TableColumn(key="grouping_variable_A_level", label=res["a_name"], type="string"),
        jasp.TableColumn(key="grouping_variable_B_level", label=res["b_name"], type="string"),
    ]
    if is_mean:
        ov_cols.extend(
            [
                jasp.TableColumn(key="mean", label="M", type="number"),
                jasp.TableColumn(key="mean_LL", label="LL", type="number", overtitle=ci_ot),
                jasp.TableColumn(key="mean_UL", label="UL", type="number", overtitle=ci_ot),
            ]
        )
        if opts.show_details:
            ov_cols.extend([jasp.TableColumn(key="moe", label="MoE", type="number"), jasp.TableColumn(key="mean_SE", label="SE_Mean", type="number")])
        if from_raw:
            ov_cols.append(jasp.TableColumn(key="median", label="Mdn", type="number"))
    else:
        ov_cols.extend(
            [
                jasp.TableColumn(key="median", label="Mdn", type="number"),
                jasp.TableColumn(key="median_LL", label="LL", type="number", overtitle=ci_ot),
                jasp.TableColumn(key="median_UL", label="UL", type="number", overtitle=ci_ot),
            ]
        )
        if opts.show_details:
            ov_cols.append(jasp.TableColumn(key="median_SE", label="SE_Median", type="number"))
        ov_cols.append(jasp.TableColumn(key="mean", label="M", type="number"))
    ov_cols.append(jasp.TableColumn(key="sd", label="s", type="number"))
    if opts.show_details and from_raw:
        ov_cols.extend(
            [
                jasp.TableColumn(key="min", label="Minimum", type="number"),
                jasp.TableColumn(key="max", label="Maximum", type="number"),
                jasp.TableColumn(key="q1", label="25th", type="number", overtitle="Percentile"),
                jasp.TableColumn(key="q3", label="75th", type="number", overtitle="Percentile"),
            ]
        )
    ov_cols.append(jasp.TableColumn(key="n", label="n", type="int"))
    if opts.show_details and is_mean:
        ov_cols.append(jasp.TableColumn(key="df", label="df", type="int" if (not is_mixed and opts.assume_equal_variance) else "number"))
    if is_mean and not is_mixed and opts.assume_equal_variance:
        ov_cols.append(jasp.TableColumn(key="s_pooled", label="s_p", type="number"))

    ov_notes: list[str] = []
    if is_mean and not is_mixed:
        ov_notes.append(
            "Variances are assumed equal, so s_p was used to calculate each CI."
            if opts.assume_equal_variance
            else "Variances are not assumed equal, and so the CI was calculated separately for each mean."
        )
    emit_table(report, "overviewTable", "Overview", columns=ov_cols, rows=res["overview"], footnotes=make_footnotes(ov_notes))

    # 15-row Mean/Median Difference table
    diff_rows = res["mean_diff"] if is_mean else res["median_diff"]
    diff_notes: list[str] = []
    if is_mean and not is_mixed:
        diff_notes.append(
            "Variances are assumed equal, so s_p was used to calculate each CI."
            if opts.assume_equal_variance
            else "Variances are not assumed equal, and so the Welch method was used to calculate each CI on a difference."
        )
    _add_mdiff_table(
        report,
        diff_rows,
        conf_level=opts.conf_level,
        is_mean=is_mean,
        show_details=opts.show_details,
        assume_equal_variance=opts.assume_equal_variance,
        is_complex=True,
        is_mixed=is_mixed,
        footnotes=diff_notes,
    )

    # SMD table (between-subjects mean only)
    if is_mean and not is_mixed and res["smd"] is not None:
        _add_smd_table(
            report,
            res["smd"],
            conf_level=opts.conf_level,
            show_details=opts.show_details,
            is_complex=True,
            denom_title="s_p" if opts.assume_equal_variance else "s_avg",
            es_title="d_s" if opts.assume_equal_variance else "d_avg",
            assume_equal_variance=opts.assume_equal_variance,
        )

    # Hypothesis evaluation (5 rows, one per contrast)
    if opts.evaluate_hypotheses:
        he_rows: list[dict[str, Any]] = []
        for key in ("main_effect_A", "main_effect_B", "simple_B_at_A2", "simple_B_at_A1", "interaction"):
            entry = res["by_key"][key]
            d_row = (entry["mean"] if is_mean else entry["median"])[2]
            param_sym = ("μ_diffdiff" if key == "interaction" else "μ_diff") if is_mean else ("η_diffdiff" if key == "interaction" else "η_diff")
            he_rows.append(
                evaluate_hypothesis(
                    effect_label=d_row["effects_complex"],
                    estimate=d_row["effect_size"],
                    ci_ll=d_row["LL"],
                    ci_ul=d_row["UL"],
                    conf_level=opts.conf_level,
                    null_value=opts.null_value,
                    null_boundary=opts.null_boundary,
                    rope_units=opts.rope_units,
                    standardizer=entry["smd"]["denominator"],
                    param_symbol=param_sym,
                    se=d_row["SE"],
                    df=d_row.get("df") if is_mean else None,
                    is_t=is_mean,
                    outcome_variable_name=res["var_label"],
                    effect_type=entry["effect_type"],
                    effects_complex=d_row["effects_complex"],
                )
            )
        _add_he_table(
            report,
            he_rows,
            is_mean=is_mean,
            is_interval=opts.null_boundary > 0.0,
            show_outcome_variable=True,
            is_complex=True,
        )

    # 3 Estimation Figures: Main Effect of A, Main Effect of B, Interaction
    cell_labels = [
        f"{ov['grouping_variable_A_level']}: {ov['grouping_variable_B_level']}"
        for ov in res["overview"]
    ]
    cell_groups_info = [
        {
            "label": cell_labels[i],
            "est": ov["mean"] if is_mean else ov["median"],
            "ll": ov["mean_LL"] if is_mean else ov["median_LL"],
            "ul": ov["mean_UL"] if is_mean else ov["median_UL"],
            "se": ov["mean_SE"] if is_mean else ov["median_SE"],
            "df": float(ov["df"]) if is_mean else None,
        }
        for i, ov in enumerate(res["overview"])
    ]
    raw_df_cells: pl.DataFrame | None = None
    if res["raw_cells"] is not None:
        rg: list[str] = []
        ry: list[float] = []
        rr: list[int] = []
        for idx, (vals_c, rids_c) in enumerate(res["raw_cells"]):
            rg.extend([cell_labels[idx]] * len(vals_c))
            ry.extend(vals_c)
            rr.extend(rids_c)
        raw_df_cells = pl.DataFrame({"group": rg, "y": ry, "_row_id": rr})

    plot_specs = [
        ("main_effect_A", f"Main Effect of {res['a_name']}"),
        ("main_effect_B", f"Main Effect of {res['b_name']}"),
        ("interaction", f"Interaction of {res['a_name']} and {res['b_name']}"),
    ]
    for pkey, ptitle in plot_specs:
        entry = res["by_key"][pkey]
        trip = entry["mean"] if is_mean else entry["median"]
        comp_r, ref_r, diff_r = trip[0], trip[1], trip[2]
        if pkey == "interaction":
            # Compare the two simple effects + their difference of differences
            p_groups = [
                {
                    "label": ref_r["effects_complex"],
                    "est": ref_r["effect_size"],
                    "ll": ref_r["LL"],
                    "ul": ref_r["UL"],
                    "se": ref_r["SE"],
                    "df": ref_r.get("df") if is_mean else None,
                },
                {
                    "label": comp_r["effects_complex"],
                    "est": comp_r["effect_size"],
                    "ll": comp_r["LL"],
                    "ul": comp_r["UL"],
                    "se": comp_r["SE"],
                    "df": comp_r.get("df") if is_mean else None,
                },
            ]
            p_raw = None
            diff_lbl_plot = "Difference of differences"
        else:
            p_groups = cell_groups_info
            p_raw = raw_df_cells
            diff_lbl_plot = "Difference" if opts.simple_contrast_labels else diff_r["effects_complex"]

        diff_info = {
            "label": diff_lbl_plot,
            "est": diff_r["effect_size"],
            "ll": diff_r["LL"],
            "ul": diff_r["UL"],
            "se": diff_r["SE"],
            "df": diff_r.get("df") if is_mean else None,
            "ref_est": ref_r["effect_size"],
            "comp_est": comp_r["effect_size"],
        }
        rope_pair: tuple[float, float] | None = None
        null_line: float | None = None
        if opts.evaluate_hypotheses:
            null_line = opts.null_value
            if opts.null_boundary > 0.0:
                scale = entry["smd"]["denominator"] if opts.rope_units == "sd" else 1.0
                rope_pair = (opts.null_value - opts.null_boundary * scale, opts.null_value + opts.null_boundary * scale)

        chart = build_estimation_diff_plot(
            p_groups,
            diff_info,
            raw_points=p_raw,
            y_title=res["var_label"] if pkey != "interaction" else f"Simple Effect ({res['b_name']})",
            x_title=f"{res['a_name']} : {res['b_name']}" if pkey != "interaction" else res["a_name"],
            diff_title="Difference of Differences" if pkey == "interaction" else ("Mean Difference" if is_mean else "Median Difference"),
            ymin=opts.ymin,
            ymax=opts.ymax,
            ybreaks=opts.ybreaks,
            diff_breaks=opts.difference_axis_breaks,
            xlab=opts.xlab,
            ylab=opts.ylab,
            data_layout=opts.data_layout if (p_raw is not None) else "none",
            data_spread=opts.data_spread,
            error_layout=opts.error_layout if is_mean else "none",
            error_scale=opts.error_scale,
            error_nudge=opts.error_nudge,
            rope=rope_pair,
            null_value=null_line,
            width=opts.width,
            height=opts.height,
        )
        report.plot(pkey, ptitle, chart)

    # Optional Interaction Profile Plot
    if opts.show_interaction_plot:
        profile_cells = [
            {
                "A": ov["grouping_variable_A_level"],
                "B": ov["grouping_variable_B_level"],
                "est": ov["mean"] if is_mean else ov["median"],
                "ll": ov["mean_LL"] if is_mean else ov["median_LL"],
                "ul": ov["mean_UL"] if is_mean else ov["median_UL"],
            }
            for ov in res["overview"]
        ]
        ichart = build_interaction_plot(
            profile_cells,
            factor_a_name=res["a_name"],
            factor_b_name=res["b_name"],
            y_title=res["var_label"],
            b_order=res["b_levels"],
            a_order=res["a_levels"],
            show_ci=opts.show_CI,
            ymin=opts.ymin,
            ymax=opts.ymax,
            ybreaks=opts.ybreaks,
            xlab=opts.xlab,
            ylab=opts.ylab,
            width=opts.width,
            height=opts.height,
        )
        report.plot("interaction_plot", "Figure Emphasizing Interaction", ichart)
    return report
