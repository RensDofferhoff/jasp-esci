"""ESCI Proportion analyses (`jasp_estimate_pdiff_one`, `jasp_estimate_pdiff_two`, `jasp_estimate_pdiff_paired`)."""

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
    ci_label,
    coerce_bool,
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
from ._plots import build_estimation_diff_plot, build_single_estimation_plot
from ._stats import (
    chi_square_contingency,
    ci_odds_ratio,
    ci_phi_2x2,
    ci_prop,
    ci_prop2,
    ci_prop_paired,
    evaluate_hypothesis,
)


# ---------------------------------------------------------------------------
# Option Models
# ---------------------------------------------------------------------------

class EstimatePDiffOneOptions(
    EsciBaseOptions,
    RawOrSummaryMixin,
    FigureOptionsMixin,
    AestheticsSingleMixin,
    HeOptionsMixin,
):
    outcome_variable: list[str] = []
    cases: int = 20
    not_cases: int = 80
    case_label: str = "Affected"
    not_case_label: str = "Not Affected"
    outcome_variable_name: str = ""
    count_NA: bool = False
    plot_possible: bool = False

    @field_validator("outcome_variable", mode="before")
    @classmethod
    def _v_vars(cls, v: Any) -> list[str]:
        return coerce_str_list(v)

    @field_validator("cases", "not_cases", mode="before")
    @classmethod
    def _v_int(cls, v: Any) -> int:
        return coerce_int(v, 0)

    @field_validator("case_label", "not_case_label", "outcome_variable_name", mode="before")
    @classmethod
    def _v_str(cls, v: Any) -> str:
        return coerce_str(v, "")

    @field_validator("count_NA", "plot_possible", mode="before")
    @classmethod
    def _v_bool(cls, v: Any) -> bool:
        return coerce_bool(v, False)


class EstimatePDiffTwoOptions(
    EsciBaseOptions,
    RawOrSummaryMixin,
    FigureOptionsMixin,
    AestheticsGroupMixin,
    HeOptionsMixin,
):
    outcome_variable: list[str] = []
    grouping_variable: str = ""
    grouping_variable_name: str = ""
    outcome_variable_name: str = ""
    grouping_variable_level1: str = ""
    grouping_variable_level2: str = ""
    case_label: str = ""
    not_case_label: str = ""
    reference_cases: int = 20
    reference_not_cases: int = 80
    comparison_cases: int = 40
    comparison_not_cases: int = 60
    count_NA: bool = False
    show_ratio: bool = False
    show_phi: bool = False
    show_chi_square: bool = False
    chi_table_option: str = "both"

    @field_validator("outcome_variable", mode="before")
    @classmethod
    def _v_vars(cls, v: Any) -> list[str]:
        return coerce_str_list(v)

    @field_validator(
        "grouping_variable",
        "grouping_variable_name",
        "outcome_variable_name",
        "grouping_variable_level1",
        "grouping_variable_level2",
        "case_label",
        "not_case_label",
        "chi_table_option",
        mode="before",
    )
    @classmethod
    def _v_str(cls, v: Any) -> str:
        return coerce_str(v, "")

    @field_validator("reference_cases", "reference_not_cases", "comparison_cases", "comparison_not_cases", mode="before")
    @classmethod
    def _v_int(cls, v: Any) -> int:
        return coerce_int(v, 0)

    @field_validator("count_NA", "show_ratio", "show_phi", "show_chi_square", mode="before")
    @classmethod
    def _v_bool(cls, v: Any) -> bool:
        return coerce_bool(v, False)


class EstimatePDiffPairedOptions(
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
    case_label: str = "Sick"
    not_case_label: str = "Well"
    cases_consistent: int = 18
    cases_inconsistent: int = 4
    not_cases_inconsistent: int = 12
    not_cases_consistent: int = 5

    @field_validator(
        "reference_measure",
        "comparison_measure",
        "reference_measure_name",
        "comparison_measure_name",
        "case_label",
        "not_case_label",
        mode="before",
    )
    @classmethod
    def _v_str(cls, v: Any) -> str:
        return coerce_str(v, "")

    @field_validator(
        "cases_consistent",
        "cases_inconsistent",
        "not_cases_inconsistent",
        "not_cases_consistent",
        mode="before",
    )
    @classmethod
    def _v_int(cls, v: Any) -> int:
        return coerce_int(v, 0)


# ---------------------------------------------------------------------------
# Cached per-variable computation steps (loop outside step!)
# ---------------------------------------------------------------------------

@jasp.step(cache="auto")
def _compute_pdiff_one_var_step(
    sub: jasp.DatasetView,
    col: str,
    conf_level: float,
    count_na: bool,
) -> dict[str, Any]:
    df = sub.to_polars()
    var_name = col_display(sub, col)
    series = df[col]
    levels = jasp.factor_levels(series, observed_only=True)
    raw_vals = series.to_list()
    n_missing = sum(1 for v in raw_vals if v is None)
    non_null = [str(v) for v in raw_vals if v is not None]
    n_denom = len(raw_vals) if count_na else len(non_null)

    if len(levels) < 2:
        return {"error": f"Outcome variable '{var_name}' must have at least 2 levels.", "var_name": var_name}

    rows: list[dict[str, Any]] = []
    for lvl in levels:
        c_lvl = sum(1 for v in non_null if v == lvl)
        p_info = ci_prop(c_lvl, n_denom, conf_level=conf_level)
        rows.append(
            {
                "outcome_variable_name": var_name,
                "outcome_variable_level": lvl,
                "cases": int(c_lvl),
                "n": int(n_denom),
                **p_info,
            }
        )
    if count_na and n_missing > 0:
        p_info = ci_prop(n_missing, n_denom, conf_level=conf_level)
        rows.append(
            {
                "outcome_variable_name": var_name,
                "outcome_variable_level": "(Missing)",
                "cases": int(n_missing),
                "n": int(n_denom),
                **p_info,
            }
        )
    return {
        "error": None,
        "var_name": var_name,
        "case_level": levels[0],
        "overview": rows,
        "primary": rows[0],
    }


@jasp.step(cache="auto")
def _compute_pdiff_two_var_step(
    sub: jasp.DatasetView,
    out_col: str,
    grp_col: str,
    conf_level: float,
    count_na: bool,
) -> dict[str, Any]:
    df = sub.to_polars()
    out_name = col_display(sub, out_col)
    grp_name = col_display(sub, grp_col)
    out_levels = jasp.factor_levels(df[out_col], observed_only=True)
    grp_levels = jasp.factor_levels(df[grp_col], observed_only=True)
    if len(grp_levels) < 2:
        return {"error": f"Grouping variable '{grp_name}' must have at least 2 levels."}
    if len(out_levels) < 2:
        return {"error": f"Outcome variable '{out_name}' must have at least 2 levels."}

    ref_g, comp_g = grp_levels[0], grp_levels[1]
    case_lvl = out_levels[0]
    g_raw = df[grp_col].to_list()
    o_raw = df[out_col].to_list()

    overview: list[dict[str, Any]] = []
    counts_by_grp: dict[str, dict[str, int]] = {}
    n_by_grp: dict[str, int] = {}

    for gl in (ref_g, comp_g):
        o_sub = [o_raw[i] for i in range(len(g_raw)) if g_raw[i] is not None and str(g_raw[i]) == gl]
        non_null = [str(v) for v in o_sub if v is not None]
        n_denom = len(o_sub) if count_na else len(non_null)
        n_by_grp[gl] = n_denom
        counts_by_grp[gl] = {}
        for ol in out_levels:
            c_val = sum(1 for v in non_null if v == ol)
            counts_by_grp[gl][ol] = c_val
            p_info = ci_prop(c_val, n_denom, conf_level=conf_level)
            overview.append(
                {
                    "grouping_variable_name": grp_name,
                    "grouping_variable_level": gl,
                    "outcome_variable_name": out_name,
                    "outcome_variable_level": ol,
                    "cases": int(c_val),
                    "n": int(n_denom),
                    **p_info,
                }
            )

    c_ref = counts_by_grp[ref_g][case_lvl]
    n_ref = n_by_grp[ref_g]
    c_comp = counts_by_grp[comp_g][case_lvl]
    n_comp = n_by_grp[comp_g]

    p_comp = ci_prop(c_comp, n_comp, conf_level=conf_level)
    p_ref = ci_prop(c_ref, n_ref, conf_level=conf_level)
    p_diff = ci_prop2(c_comp, n_comp, c_ref, n_ref, conf_level=conf_level)
    or_res = ci_odds_ratio(c_comp, n_comp - c_comp, c_ref, n_ref - c_ref, conf_level=conf_level)

    # Full contingency matrix across observed out_levels x grp_levels
    obs_mat = np.zeros((len(out_levels), len(grp_levels)), dtype=np.float64)
    for oi, ol in enumerate(out_levels):
        for gi, gl in enumerate(grp_levels):
            obs_mat[oi, gi] = sum(
                1
                for i in range(len(g_raw))
                if g_raw[i] is not None and o_raw[i] is not None and str(g_raw[i]) == gl and str(o_raw[i]) == ol
            )
    chi2_res = chi_square_contingency(obs_mat)
    phi_res = (
        ci_phi_2x2(obs_mat[0, 1], obs_mat[1, 1], obs_mat[0, 0], obs_mat[1, 0], conf_level=conf_level)
        if obs_mat.shape == (2, 2)
        else None
    )

    return {
        "error": None,
        "out_name": out_name,
        "grp_name": grp_name,
        "out_levels": out_levels,
        "grp_levels": grp_levels,
        "ref_g": ref_g,
        "comp_g": comp_g,
        "case_lvl": case_lvl,
        "overview": overview,
        "p_comp": p_comp,
        "p_ref": p_ref,
        "p_diff": p_diff,
        "or_res": or_res,
        "phi_res": phi_res,
        "chi2_res": chi2_res,
    }


@jasp.step(cache="auto")
def _compute_pdiff_paired_raw_step(
    sub: jasp.DatasetView,
    ref_col: str,
    comp_col: str,
    conf_level: float,
) -> dict[str, Any]:
    df = sub.to_polars()
    ref_name = col_display(sub, ref_col)
    comp_name = col_display(sub, comp_col)
    r_levels = jasp.factor_levels(df[ref_col], observed_only=True)
    c_levels = jasp.factor_levels(df[comp_col], observed_only=True)
    if r_levels != c_levels:
        return {
            "error": (
                f"Reference measure '{ref_name}' ({', '.join(r_levels)}) and Comparison measure "
                f"'{comp_name}' ({', '.join(c_levels)}) must have identical levels."
            )
        }
    if len(r_levels) < 2:
        return {"error": f"Paired measures must have at least 2 levels (found {len(r_levels)})."}

    case_lvl = r_levels[0]
    not_case_lvl = r_levels[1]
    r_raw = df[ref_col].to_list()
    c_raw = df[comp_col].to_list()
    pairs = [(str(r_raw[i]), str(c_raw[i])) for i in range(len(r_raw)) if r_raw[i] is not None and c_raw[i] is not None]

    f11 = sum(1 for rv, cv in pairs if rv == case_lvl and cv == case_lvl)
    f10 = sum(1 for rv, cv in pairs if rv == case_lvl and cv != case_lvl)
    f01 = sum(1 for rv, cv in pairs if rv != case_lvl and cv == case_lvl)
    f00 = sum(1 for rv, cv in pairs if rv != case_lvl and cv != case_lvl)

    paired = ci_prop_paired(f11, f10, f01, f00, conf_level=conf_level)
    return {
        "error": None,
        "ref_name": ref_name,
        "comp_name": comp_name,
        "case_lvl": case_lvl,
        "not_case_lvl": not_case_lvl,
        "paired": paired,
    }


# ---------------------------------------------------------------------------
# Shared proportion table schemas
# ---------------------------------------------------------------------------

def _p_overview_columns(conf_level: float, show_details: bool, group_title: str | None = None) -> list[jasp.TableColumn]:
    ci_lbl = ci_label(conf_level)
    cols: list[jasp.TableColumn] = []
    if group_title is not None:
        cols.append(jasp.TableColumn(key="grouping_variable_name", label="Grouping variable", type="string", combineAbove=True))
        cols.append(jasp.TableColumn(key="grouping_variable_level", label=group_title, type="string", combineAbove=True))
    cols.extend(
        [
            jasp.TableColumn(key="outcome_variable_name", label="Outcome variable", type="string", combineAbove=True),
            jasp.TableColumn(key="outcome_variable_level", label="Level", type="string"),
            jasp.TableColumn(key="cases", label="Cases", type="int"),
            jasp.TableColumn(key="n", label="n" if group_title else "N", type="int"),
            jasp.TableColumn(key="P", label="P", type="number"),
            jasp.TableColumn(key="P_LL", label="LL", type="number", overtitle=ci_lbl),
            jasp.TableColumn(key="P_UL", label="UL", type="number", overtitle=ci_lbl),
        ]
    )
    if show_details:
        cols.extend(
            [
                jasp.TableColumn(key="P_SE", label="SE_Proportion", type="number"),
                jasp.TableColumn(key="P_adjusted", label="P_adjusted", type="number"),
            ]
        )
    return cols


def _p_he_columns(is_interval: bool, show_outcome: bool = False) -> list[jasp.TableColumn]:
    cols: list[jasp.TableColumn] = []
    if show_outcome:
        cols.append(jasp.TableColumn(key="outcome_variable_name", label="Outcome variable", type="string"))
    cols.append(jasp.TableColumn(key="effect_plus", label="Effect", type="string"))
    if is_interval:
        cols.append(jasp.TableColumn(key="rope", label="H₀", type="string"))
        cols.append(jasp.TableColumn(key="CI", label="CI", type="string"))
        cols.append(jasp.TableColumn(key="rope_compare", label="Compare CI with H₀", type="string"))
        cols.append(jasp.TableColumn(key="p_result", label="p, two tailed", type="string"))
    else:
        cols.append(jasp.TableColumn(key="null_words", label="H₀", type="string"))
        cols.append(jasp.TableColumn(key="CI", label="CI", type="string"))
        cols.append(jasp.TableColumn(key="CI_compare", label="Compare CI with H₀", type="string"))
        cols.append(jasp.TableColumn(key="t", label="z", type="number"))
        cols.append(jasp.TableColumn(key="p", label="p, two tailed", type="pvalue"))
        cols.append(jasp.TableColumn(key="null_decision", label="H₀ decision", type="string"))
    cols.append(jasp.TableColumn(key="conclusion", label="Conclusion", type="string"))
    return cols


# ---------------------------------------------------------------------------
# Analysis 9: jasp_estimate_pdiff_one
# ---------------------------------------------------------------------------

@jasp.analysis("jasp_estimate_pdiff_one")
def run_jasp_estimate_pdiff_one(data: jasp.Dataset, opts: EstimatePDiffOneOptions) -> jasp.Report:
    report = jasp.Report()
    from_raw = opts.switch == "from_raw"
    ov_cols = _p_overview_columns(opts.conf_level, opts.show_details)

    items: list[dict[str, Any]] = []
    if from_raw:
        valid_vars = [v for v in opts.outcome_variable if has_dataset_columns(data, [v])]
        if not valid_vars:
            emit_table(report, "overviewTable", "Overview", columns=ov_cols, rows=[])
            return report
        for var in valid_vars:
            res = _compute_pdiff_one_var_step(data.select([var]), var, opts.conf_level, opts.count_NA)
            if res.get("error"):
                report.callout(safe_node_id("err", var), res["error"], level="warning", title="Invalid Outcome Variable")
            else:
                items.append(res)
    else:
        emit_summary_dirty_callout(report, opts.summary_dirty)
        n_tot = opts.cases + opts.not_cases
        if opts.cases < 0 or opts.not_cases < 0 or n_tot <= 0:
            report.callout("invalid_summary", "Cases and not-cases must be non-negative with total N > 0.", level="warning", title="Invalid Summary Input")
            emit_table(report, "overviewTable", "Overview", columns=ov_cols, rows=[])
            return report
        var_name = text_fix(opts.outcome_variable_name, "Outcome variable")
        case_lbl = text_fix(opts.case_label, "Affected")
        not_case_lbl = text_fix(opts.not_case_label, f"Not {case_lbl}")
        p1 = ci_prop(opts.cases, n_tot, conf_level=opts.conf_level)
        p2 = ci_prop(opts.not_cases, n_tot, conf_level=opts.conf_level)
        row1 = {"outcome_variable_name": var_name, "outcome_variable_level": case_lbl, "cases": opts.cases, "n": n_tot, **p1}
        row2 = {"outcome_variable_name": var_name, "outcome_variable_level": not_case_lbl, "cases": opts.not_cases, "n": n_tot, **p2}
        items.append({"var_name": var_name, "case_level": case_lbl, "overview": [row1, row2], "primary": row1})

    all_overview = [r for it in items for r in it["overview"]]
    emit_table(report, "overviewTable", "Overview", columns=ov_cols, rows=all_overview)

    if opts.evaluate_hypotheses and items:
        he_rows = []
        for it in items:
            pr = it["primary"]
            z_stat = (pr["P_adjusted"] - opts.null_value) / pr["P_SE"] if pr["P_SE"] > 0 else float("nan")
            he_rows.append(
                evaluate_hypothesis(
                    effect_label=f"{it['var_name']} ‒ Reference value",
                    effect_plus=f"P_{it['case_level']}: {it['var_name']} ‒ Reference value",
                    estimate=pr["P_adjusted"],
                    ci_ll=pr["P_LL"],
                    ci_ul=pr["P_UL"],
                    conf_level=opts.conf_level,
                    null_value=opts.null_value,
                    null_boundary=opts.null_boundary,
                    param_symbol="Π",
                    se=pr["P_SE"],
                    test_stat=z_stat,
                    is_t=False,
                )
            )
        emit_table(report, "heTable", "Hypothesis Evaluation", columns=_p_he_columns(opts.null_boundary > 0, show_outcome=False), rows=he_rows)

    rope_tuple = (
        (opts.null_value - opts.null_boundary, opts.null_value + opts.null_boundary)
        if (opts.evaluate_hypotheses and opts.null_boundary > 0)
        else None
    )
    w = max(240, min(900, int(opts.width)))
    h = max(240, min(700, int(opts.height)))
    for it in items:
        pr = it["primary"]
        chart = build_single_estimation_plot(
            [{"label": f"{it['var_name']} ({it['case_level']})", "est": pr["P"], "ll": pr["P_LL"], "ul": pr["P_UL"]}],
            y_title=f"Proportion ({it['case_level']})",
            y_domain=[0.0, 1.0],
            ymin=opts.ymin,
            ymax=opts.ymax,
            ybreaks=opts.ybreaks,
            xlab=opts.xlab,
            ylab=opts.ylab,
            error_layout="none",
            rope=rope_tuple,
            null_value=opts.null_value if opts.evaluate_hypotheses else None,
            plot_possible_n=pr["n"] if opts.plot_possible else None,
            width=w,
            height=h,
        )
        report.plot(safe_node_id("prop_plot", it["var_name"]), f"Estimation Figure - {it['var_name']}", chart, width=w, height=h)

    return report


# ---------------------------------------------------------------------------
# Analysis 10: jasp_estimate_pdiff_two
# ---------------------------------------------------------------------------

@jasp.analysis("jasp_estimate_pdiff_two")
def run_jasp_estimate_pdiff_two(data: jasp.Dataset, opts: EstimatePDiffTwoOptions) -> jasp.Report:
    report = jasp.Report()
    from_raw = opts.switch == "from_raw"
    ci_lbl = ci_label(opts.conf_level)

    grp_title = (
        col_display(data, opts.grouping_variable)
        if (from_raw and opts.grouping_variable)
        else text_fix(opts.grouping_variable_name, "Grouping variable")
    )
    ov_cols = _p_overview_columns(opts.conf_level, opts.show_details, group_title=grp_title)
    pdiff_cols: list[jasp.TableColumn] = [
        jasp.TableColumn(key="outcome_variable_name", label="Outcome variable", type="string", combineAbove=True),
        jasp.TableColumn(key="effect_plus", label=f"{grp_title} Effect", type="string"),
        jasp.TableColumn(key="effect_size", label="P", type="number"),
        jasp.TableColumn(key="LL", label="LL", type="number", overtitle=ci_lbl),
        jasp.TableColumn(key="UL", label="UL", type="number", overtitle=ci_lbl),
    ]
    if opts.show_details:
        pdiff_cols.extend(
            [
                jasp.TableColumn(key="SE", label="SE", type="number"),
                jasp.TableColumn(key="effect_size_adjusted", label="P_adjusted", type="number"),
            ]
        )

    items: list[dict[str, Any]] = []
    if from_raw:
        valid_vars = [v for v in opts.outcome_variable if has_dataset_columns(data, [v, opts.grouping_variable])]
        if not valid_vars or not opts.grouping_variable:
            emit_table(report, "overviewTable", "Overview", columns=ov_cols, rows=[])
            emit_table(report, "es_proportion_difference", "Proportion Difference", columns=pdiff_cols, rows=[])
            return report
        for var in valid_vars:
            res = _compute_pdiff_two_var_step(data.select([var, opts.grouping_variable]), var, opts.grouping_variable, opts.conf_level, opts.count_NA)
            if res.get("error"):
                report.callout(safe_node_id("err", var), res["error"], level="warning", title="Invalid Variables")
            else:
                items.append(res)
    else:
        emit_summary_dirty_callout(report, opts.summary_dirty)
        n_ref = opts.reference_cases + opts.reference_not_cases
        n_comp = opts.comparison_cases + opts.comparison_not_cases
        if n_ref <= 0 or n_comp <= 0:
            report.callout("invalid_summary", "Both groups must have total sample size > 0.", level="warning", title="Invalid Summary Input")
            emit_table(report, "overviewTable", "Overview", columns=ov_cols, rows=[])
            emit_table(report, "es_proportion_difference", "Proportion Difference", columns=pdiff_cols, rows=[])
            return report

        out_name = text_fix(opts.outcome_variable_name, "Outcome variable")
        ref_g = text_fix(opts.grouping_variable_level1, "Control")
        comp_g = text_fix(opts.grouping_variable_level2, "Treated")
        case_lvl = text_fix(opts.case_label, "Sick")
        not_case_lvl = text_fix(opts.not_case_label, "Well")

        p_ref_c = ci_prop(opts.reference_cases, n_ref, conf_level=opts.conf_level)
        p_ref_nc = ci_prop(opts.reference_not_cases, n_ref, conf_level=opts.conf_level)
        p_comp_c = ci_prop(opts.comparison_cases, n_comp, conf_level=opts.conf_level)
        p_comp_nc = ci_prop(opts.comparison_not_cases, n_comp, conf_level=opts.conf_level)
        p_diff = ci_prop2(opts.comparison_cases, n_comp, opts.reference_cases, n_ref, conf_level=opts.conf_level)
        or_res = ci_odds_ratio(opts.comparison_cases, opts.comparison_not_cases, opts.reference_cases, opts.reference_not_cases, conf_level=opts.conf_level)
        obs_mat = np.array([[opts.reference_cases, opts.comparison_cases], [opts.reference_not_cases, opts.comparison_not_cases]], dtype=np.float64)
        chi2_res = chi_square_contingency(obs_mat)
        phi_res = ci_phi_2x2(opts.comparison_cases, opts.comparison_not_cases, opts.reference_cases, opts.reference_not_cases, conf_level=opts.conf_level)

        overview = [
            {"grouping_variable_name": grp_title, "grouping_variable_level": ref_g, "outcome_variable_name": out_name, "outcome_variable_level": case_lvl, "cases": opts.reference_cases, "n": n_ref, **p_ref_c},
            {"grouping_variable_name": grp_title, "grouping_variable_level": ref_g, "outcome_variable_name": out_name, "outcome_variable_level": not_case_lvl, "cases": opts.reference_not_cases, "n": n_ref, **p_ref_nc},
            {"grouping_variable_name": grp_title, "grouping_variable_level": comp_g, "outcome_variable_name": out_name, "outcome_variable_level": case_lvl, "cases": opts.comparison_cases, "n": n_comp, **p_comp_c},
            {"grouping_variable_name": grp_title, "grouping_variable_level": comp_g, "outcome_variable_name": out_name, "outcome_variable_level": not_case_lvl, "cases": opts.comparison_not_cases, "n": n_comp, **p_comp_nc},
        ]
        items.append(
            {
                "out_name": out_name,
                "grp_name": grp_title,
                "out_levels": [case_lvl, not_case_lvl],
                "grp_levels": [ref_g, comp_g],
                "ref_g": ref_g,
                "comp_g": comp_g,
                "case_lvl": case_lvl,
                "overview": overview,
                "p_comp": p_comp_c,
                "p_ref": p_ref_c,
                "p_diff": p_diff,
                "or_res": or_res,
                "phi_res": phi_res,
                "chi2_res": chi2_res,
            }
        )

    if not items:
        return report

    emit_table(report, "overviewTable", "Overview", columns=ov_cols, rows=[r for it in items for r in it["overview"]])

    pdiff_rows = []
    or_rows = []
    phi_rows = []
    he_rows = []
    for it in items:
        out_name = it["out_name"]
        case_lvl = it["case_lvl"]
        comp_g, ref_g = it["comp_g"], it["ref_g"]
        pc, pr, pd = it["p_comp"], it["p_ref"], it["p_diff"]

        pdiff_rows.extend(
            [
                {"outcome_variable_name": out_name, "effect_plus": f"P_{case_lvl}: {comp_g}", "effect_size": pc["P"], "LL": pc["P_LL"], "UL": pc["P_UL"], "SE": pc["P_SE"], "effect_size_adjusted": pc["P_adjusted"]},
                {"outcome_variable_name": out_name, "effect_plus": f"P_{case_lvl}: {ref_g}", "effect_size": pr["P"], "LL": pr["P_LL"], "UL": pr["P_UL"], "SE": pr["P_SE"], "effect_size_adjusted": pr["P_adjusted"]},
                {"outcome_variable_name": out_name, "effect_plus": f"P_{case_lvl}: {comp_g} ‒ {ref_g}", "effect_size": pd["effect_size"], "LL": pd["LL"], "UL": pd["UL"], "SE": pd["SE"], "effect_size_adjusted": pd["effect_size_adjusted"]},
            ]
        )
        or_rows.append(
            {
                "outcome_variable_name": out_name,
                "effect_plus": f"P_{case_lvl}: {comp_g}, {ref_g} Odds Ratio",
                **it["or_res"],
            }
        )
        if it["phi_res"] is not None:
            phi_rows.append({"effect": f"{it['grp_name']} and {out_name}", **it["phi_res"]})
        if opts.evaluate_hypotheses:
            z_stat = (pd["effect_size_adjusted"] - opts.null_value) / pd["SE"] if pd["SE"] > 0 else float("nan")
            he_rows.append(
                evaluate_hypothesis(
                    effect_label=f"{comp_g} ‒ {ref_g}",
                    outcome_variable_name=out_name,
                    effect_plus=f"P_{case_lvl}: {comp_g} ‒ {ref_g}",
                    estimate=pd["effect_size_adjusted"],
                    ci_ll=pd["LL"],
                    ci_ul=pd["UL"],
                    conf_level=opts.conf_level,
                    null_value=opts.null_value,
                    null_boundary=opts.null_boundary,
                    param_symbol="Π_diff",
                    se=pd["SE"],
                    test_stat=z_stat,
                    is_t=False,
                )
            )

    emit_table(report, "es_proportion_difference", "Proportion Difference", columns=pdiff_cols, rows=pdiff_rows)

    if opts.show_ratio:
        or_cols = [
            jasp.TableColumn(key="outcome_variable_name", label="Outcome variable", type="string", combineAbove=True),
            jasp.TableColumn(key="effect_plus", label=f"{grp_title} Effect", type="string"),
            jasp.TableColumn(key="effect_size", label="OR", type="number"),
            jasp.TableColumn(key="LL", label="LL", type="number", overtitle=ci_lbl),
            jasp.TableColumn(key="UL", label="UL", type="number", overtitle=ci_lbl),
        ]
        emit_table(report, "es_odds_ratio", "Odds Ratio", columns=or_cols, rows=or_rows)

    if opts.show_phi:
        if phi_rows:
            phi_cols: list[jasp.TableColumn] = [
                jasp.TableColumn(key="effect", label=f"{grp_title} Effect", type="string"),
                jasp.TableColumn(key="effect_size", label="φ", type="number"),
                jasp.TableColumn(key="LL", label="LL", type="number", overtitle=ci_lbl),
                jasp.TableColumn(key="UL", label="UL", type="number", overtitle=ci_lbl),
            ]
            if opts.show_details:
                phi_cols.append(jasp.TableColumn(key="SE", label="SE", type="number"))
            emit_table(report, "es_phi", "Correlation", columns=phi_cols, rows=phi_rows)
        else:
            report.callout(
                "phi_error",
                "Correlation (φ) requires a 2x2 contingency table and could not be computed.",
                level="warning",
                title="Correlation cannot be computed",
            )

    if opts.show_chi_square:
        it0 = items[0]
        chi2 = it0["chi2_res"]
        obs = chi2["observed"]
        exp = chi2["expected"]
        glvls = it0["grp_levels"]
        olvls = it0["out_levels"]
        mode = opts.chi_table_option
        chi_cols = [jasp.TableColumn(key="outcome_variable_level", label=it0["out_name"], type="string")]
        for gi, gl in enumerate(glvls):
            chi_cols.append(jasp.TableColumn(key=f"g_{gi}", label=gl, type="string", overtitle=it0["grp_name"]))
        chi_cols.append(jasp.TableColumn(key="esci_Totals", label="Total", type="string"))
        chi_rows = []
        for oi, ol in enumerate(olvls):
            row: dict[str, Any] = {"outcome_variable_level": ol}
            for gi in range(len(glvls)):
                ov = int(round(obs[oi, gi]))
                ev = exp[oi, gi]
                if mode == "observed":
                    row[f"g_{gi}"] = f"{ov}"
                elif mode == "expected":
                    row[f"g_{gi}"] = f"({ev:.2f})"
                else:
                    row[f"g_{gi}"] = f"{ov} ({ev:.2f})"
            row["esci_Totals"] = f"{int(round(np.sum(obs[oi, :])))}"
            chi_rows.append(row)
        tot_row: dict[str, Any] = {"outcome_variable_level": "Total"}
        for gi in range(len(glvls)):
            tot_row[f"g_{gi}"] = f"{int(round(np.sum(obs[:, gi])))}"
        tot_row["esci_Totals"] = f"{int(round(np.sum(obs)))}"
        chi_rows.append(tot_row)
        fn_chi = f"χ²({chi2['df']}) = {chi2['statistic']:.2f}, p = {chi2['p']:.4f}. Continuity correction has not been applied."
        emit_table(report, "chi_square", "Chi-Square Analysis", columns=chi_cols, rows=chi_rows, footnotes=make_footnotes([fn_chi]))

    if opts.evaluate_hypotheses:
        emit_table(report, "heTable", "Hypothesis Evaluation", columns=_p_he_columns(opts.null_boundary > 0, show_outcome=True), rows=he_rows)

    rope_tuple = (
        (opts.null_value - opts.null_boundary, opts.null_value + opts.null_boundary)
        if (opts.evaluate_hypotheses and opts.null_boundary > 0)
        else None
    )
    w = max(340, min(950, int(opts.width)))
    h = max(240, min(700, int(opts.height)))
    for it in items:
        pc, pr, pd = it["p_comp"], it["p_ref"], it["p_diff"]
        chart = build_estimation_diff_plot(
            [
                {"label": it["ref_g"], "est": pr["P"], "ll": pr["P_LL"], "ul": pr["P_UL"]},
                {"label": it["comp_g"], "est": pc["P"], "ll": pc["P_LL"], "ul": pc["P_UL"]},
            ],
            {
                "label": f"{it['comp_g']} ‒ {it['ref_g']}",
                "est": pd["effect_size"],
                "ll": pd["LL"],
                "ul": pd["UL"],
                "ref_est": pr["P"],
                "comp_est": pc["P"],
            },
            y_title=f"Proportion ({it['case_lvl']})",
            x_title=it["grp_name"],
            diff_title="P_diff",
            y_domain=[0.0, 1.0],
            ymin=opts.ymin,
            ymax=opts.ymax,
            ybreaks=opts.ybreaks,
            diff_breaks=opts.difference_axis_breaks,
            xlab=opts.xlab,
            ylab=opts.ylab,
            error_layout="none",
            rope=rope_tuple,
            null_value=opts.null_value if opts.evaluate_hypotheses else None,
            width=w,
            height=h,
        )
        report.plot(safe_node_id("pdiff_plot", it["out_name"]), f"Estimation Figure - {it['out_name']}", chart, width=w, height=h)

    return report


# ---------------------------------------------------------------------------
# Analysis 11: jasp_estimate_pdiff_paired
# ---------------------------------------------------------------------------

@jasp.analysis("jasp_estimate_pdiff_paired")
def run_jasp_estimate_pdiff_paired(data: jasp.Dataset, opts: EstimatePDiffPairedOptions) -> jasp.Report:
    report = jasp.Report()
    from_raw = opts.switch == "from_raw"
    ci_lbl = ci_label(opts.conf_level)
    ov_cols = _p_overview_columns(opts.conf_level, opts.show_details)
    pdiff_cols: list[jasp.TableColumn] = [
        jasp.TableColumn(key="effect_plus", label="Effect", type="string"),
        jasp.TableColumn(key="effect_size", label="P", type="number"),
        jasp.TableColumn(key="LL", label="LL", type="number", overtitle=ci_lbl),
        jasp.TableColumn(key="UL", label="UL", type="number", overtitle=ci_lbl),
    ]
    if opts.show_details:
        pdiff_cols.extend(
            [
                jasp.TableColumn(key="SE", label="SE", type="number"),
                jasp.TableColumn(key="effect_size_adjusted", label="P_adjusted", type="number"),
            ]
        )

    if from_raw:
        ready = (
            bool(opts.reference_measure)
            and bool(opts.comparison_measure)
            and has_dataset_columns(data, [opts.reference_measure, opts.comparison_measure])
        )
        if not ready:
            emit_table(report, "overviewTable", "Overview", columns=ov_cols, rows=[])
            emit_table(report, "es_proportion_difference", "Proportion Difference", columns=pdiff_cols, rows=[])
            return report
        sub = data.select([opts.reference_measure, opts.comparison_measure])
        res = _compute_pdiff_paired_raw_step(sub, opts.reference_measure, opts.comparison_measure, opts.conf_level)
        if res.get("error"):
            report.callout("level_errors", res["error"], level="warning", title="Warning")
            return report
        ref_name = res["ref_name"]
        comp_name = res["comp_name"]
        case_lvl = res["case_lvl"]
        not_case_lvl = res["not_case_lvl"]
        paired = res["paired"]
    else:
        emit_summary_dirty_callout(report, opts.summary_dirty)
        n_tot = opts.cases_consistent + opts.cases_inconsistent + opts.not_cases_inconsistent + opts.not_cases_consistent
        if n_tot <= 0:
            report.callout("invalid_summary", "Total paired sample size must be > 0.", level="warning", title="Invalid Summary Input")
            emit_table(report, "overviewTable", "Overview", columns=ov_cols, rows=[])
            emit_table(report, "es_proportion_difference", "Proportion Difference", columns=pdiff_cols, rows=[])
            return report
        ref_name = text_fix(opts.reference_measure_name, "Reference measure")
        comp_name = text_fix(opts.comparison_measure_name, "Comparison measure")
        case_lvl = text_fix(opts.case_label, "Sick")
        not_case_lvl = text_fix(opts.not_case_label, "Well")
        paired = ci_prop_paired(
            opts.cases_consistent,
            opts.cases_inconsistent,
            opts.not_cases_inconsistent,
            opts.not_cases_consistent,
            conf_level=opts.conf_level,
        )

    n = paired["n"]
    ref_c, comp_c = paired["ref_cases"], paired["comp_cases"]
    p_ref = paired["ref"]
    p_comp = paired["comp"]
    p_ref_not = ci_prop(n - ref_c, n, conf_level=opts.conf_level)
    p_comp_not = ci_prop(n - comp_c, n, conf_level=opts.conf_level)
    p_diff = paired["diff"]

    ov_rows = [
        {"outcome_variable_name": ref_name, "outcome_variable_level": case_lvl, "cases": ref_c, "n": n, **p_ref},
        {"outcome_variable_name": ref_name, "outcome_variable_level": not_case_lvl, "cases": n - ref_c, "n": n, **p_ref_not},
        {"outcome_variable_name": comp_name, "outcome_variable_level": case_lvl, "cases": comp_c, "n": n, **p_comp},
        {"outcome_variable_name": comp_name, "outcome_variable_level": not_case_lvl, "cases": n - comp_c, "n": n, **p_comp_not},
    ]
    emit_table(report, "overviewTable", "Overview", columns=ov_cols, rows=ov_rows)

    diff_label = f"{comp_name} ‒ {ref_name}"
    pdiff_rows = [
        {"effect_plus": f"P_{case_lvl}: {comp_name}", "effect_size": p_comp["P"], "LL": p_comp["P_LL"], "UL": p_comp["P_UL"], "SE": p_comp["P_SE"], "effect_size_adjusted": p_comp["P_adjusted"]},
        {"effect_plus": f"P_{case_lvl}: {ref_name}", "effect_size": p_ref["P"], "LL": p_ref["P_LL"], "UL": p_ref["P_UL"], "SE": p_ref["P_SE"], "effect_size_adjusted": p_ref["P_adjusted"]},
        {"effect_plus": f"P_{case_lvl}: {diff_label}", "effect_size": p_diff["effect_size"], "LL": p_diff["LL"], "UL": p_diff["UL"], "SE": p_diff["SE"], "effect_size_adjusted": p_diff["effect_size_adjusted"]},
    ]
    emit_table(report, "es_proportion_difference", "Proportion Difference", columns=pdiff_cols, rows=pdiff_rows)

    if opts.evaluate_hypotheses:
        z_stat = (p_diff["effect_size_adjusted"] - opts.null_value) / p_diff["SE"] if p_diff["SE"] > 0 else float("nan")
        he_row = evaluate_hypothesis(
            effect_label=diff_label,
            effect_plus=f"P_{case_lvl}: {diff_label}",
            estimate=p_diff["effect_size_adjusted"],
            ci_ll=p_diff["LL"],
            ci_ul=p_diff["UL"],
            conf_level=opts.conf_level,
            null_value=opts.null_value,
            null_boundary=opts.null_boundary,
            param_symbol="Π_diff",
            se=p_diff["SE"],
            test_stat=z_stat,
            is_t=False,
        )
        emit_table(report, "heTable", "Hypothesis Evaluation", columns=_p_he_columns(opts.null_boundary > 0, show_outcome=False), rows=[he_row])

    rope_tuple = (
        (opts.null_value - opts.null_boundary, opts.null_value + opts.null_boundary)
        if (opts.evaluate_hypotheses and opts.null_boundary > 0)
        else None
    )
    w = max(340, min(950, int(opts.width)))
    h = max(240, min(700, int(opts.height)))
    chart = build_estimation_diff_plot(
        [
            {"label": ref_name, "est": p_ref["P"], "ll": p_ref["P_LL"], "ul": p_ref["P_UL"]},
            {"label": comp_name, "est": p_comp["P"], "ll": p_comp["P_LL"], "ul": p_comp["P_UL"]},
        ],
        {
            "label": diff_label,
            "est": p_diff["effect_size"],
            "ll": p_diff["LL"],
            "ul": p_diff["UL"],
            "ref_est": p_ref["P"],
            "comp_est": p_comp["P"],
        },
        y_title=f"Proportion ({case_lvl})",
        x_title="Measure",
        diff_title="P_diff",
        y_domain=[0.0, 1.0],
        ymin=opts.ymin,
        ymax=opts.ymax,
        ybreaks=opts.ybreaks,
        diff_breaks=opts.difference_axis_breaks,
        xlab=opts.xlab,
        ylab=opts.ylab,
        error_layout="none",
        rope=rope_tuple,
        null_value=opts.null_value if opts.evaluate_hypotheses else None,
        width=w,
        height=h,
    )
    report.plot("mdiffPlot", "Estimation Figure", chart, width=w, height=h)
    return report
