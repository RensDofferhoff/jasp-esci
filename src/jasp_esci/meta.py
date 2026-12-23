"""ESCI Meta-Analysis modules (`meta_mean`, `meta_mdiff_two`, `meta_r`, `meta_proportion`, `meta_pdiff_two`)."""

from __future__ import annotations

import math
from typing import Any, Sequence

import numpy as np
import polars as pl
from pydantic import field_validator

import jasp

from ._common import (
    emit_table,
    EsciBaseOptions,
    MetaFigureAndAestheticsMixin,
    ci_label,
    coerce_bool,
    coerce_str,
    col_display,
    has_dataset_columns,
    make_footnotes,
    numeric_fix,
    pi_label,
    text_fix,
)
from ._meta_engine import (
    compute_meta_mdiff_two_studies,
    compute_meta_mean_studies,
    compute_meta_pdiff_two_studies,
    compute_meta_proportion_studies,
    compute_meta_r_studies,
    run_meta_core,
)
from ._plots import build_meta_forest_plot


# ---------------------------------------------------------------------------
# Shared Data Extraction & Meta Table / Forest Plot Emitters
# ---------------------------------------------------------------------------

def _extract_meta_rows(
    data: jasp.DatasetView,
    numeric_cols: dict[str, str],
    *,
    labels_col: str = "",
    moderator_col: str = "",
) -> dict[str, Any]:
    """Extract complete study rows with finite numeric columns and optional labels & moderator."""
    df = data.to_polars()
    n_total = int(df.height)
    raw_nums: dict[str, list[Any]] = {
        k: df[col].cast(pl.Float64, strict=False).to_list()
        for k, col in numeric_cols.items()
    }
    lbl_all = df[labels_col].cast(pl.String).to_list() if labels_col else None
    mod_all = df[moderator_col].cast(pl.String).to_list() if moderator_col else None
    mod_levels = (
        jasp.factor_levels(df[moderator_col], observed_only=True)
        if moderator_col
        else None
    )

    keep_idx: list[int] = []
    for i in range(n_total):
        ok = True
        for arr_list in raw_nums.values():
            v = arr_list[i]
            if v is None or not math.isfinite(float(v)):
                ok = False
                break
        if ok and mod_all is not None:
            mv = mod_all[i]
            if mv is None or str(mv).strip() == "":
                ok = False
        if ok:
            keep_idx.append(i)

    arrays = {
        k: np.asarray([float(raw_nums[k][i]) for i in keep_idx], dtype=np.float64)
        for k in numeric_cols
    }
    labels = [
        str(lbl_all[i]).strip() if (lbl_all is not None and lbl_all[i] is not None and str(lbl_all[i]).strip()) else f"Study {pos + 1}"
        for pos, i in enumerate(keep_idx)
    ]
    moderators = [str(mod_all[i]) for i in keep_idx] if mod_all is not None else None
    if moderators is not None and mod_levels is not None:
        observed_set = set(moderators)
        mod_levels = [lvl for lvl in mod_levels if lvl in observed_set]

    return {
        "k": len(keep_idx),
        "arrays": arrays,
        "labels": labels,
        "moderators": moderators,
        "mod_levels": mod_levels,
        "dropped": n_total - len(keep_idx),
    }


def _validate_moderator_counts(
    moderators: Sequence[str] | None,
    mod_levels: Sequence[str] | None,
) -> str | None:
    if moderators is None or mod_levels is None:
        return None
    if len(mod_levels) < 2:
        return f"Moderator variable must have at least 2 observed levels (found {len(mod_levels)})."
    for lvl in mod_levels:
        cnt = sum(1 for m in moderators if m == lvl)
        if cnt < 2:
            return f"Moderator level '{lvl}' must have at least 2 studies (found {cnt})."
    return None


def _emit_meta_report(
    report: jasp.Report,
    result: dict[str, Any],
    opts: Any,
    *,
    effect_kind: str,
    es_title: str,
    has_moderator: bool,
    from_raw: bool = True,
    reported_effect_size: str = "",
    assume_equal_variance: bool | None = None,
    has_r_col: bool = False,
    reference_mean: float | None = None,
) -> None:
    ci_ot = ci_label(opts.conf_level)
    pi_ot = pi_label(opts.conf_level)
    is_fe = opts.random_effects == "fixed_effects"
    is_compare = opts.random_effects == "compare"
    show_pis = bool(opts.include_PIs) and (opts.random_effects == "random_effects")
    eff_label = text_fix(opts.effect_label, "My effect")

    # Build footnotes matching Classic jasp_meta_notes
    ref_note: str | None = None
    if reference_mean is not None:
        ref_note = f"Effect sizes are relative to a reference value of {reference_mean:g}."
    elif effect_kind == "mean" and (not from_raw or reported_effect_size == "smd_unbiased"):
        ref_note = "Effect sizes are relative to a reference value of 0."

    aev_note: str | None = None
    if assume_equal_variance is not None:
        aev_note = (
            "Effect sizes calculated assuming equal variance."
            if assume_equal_variance
            else "Effect sizes calculated without assuming equal variance."
        )

    corr_note: str | None = None
    if effect_kind in ("mean", "mdiff"):
        if from_raw and reported_effect_size == "smd_unbiased":
            corr_note = f"The standardized mean difference ({es_title}) has been corrected for sampling bias."
        elif not from_raw:
            corr_note = f"This analysis expected the inputted Cohen's d values to already be corrected for bias ({es_title})."

    model_note = (
        "Estimate is based on a fixed effect (FE) model."
        if is_fe
        else "Estimate is based on a random effects (RE) model."
    )
    rd_note = (
        "P_diff is calculated as P_comparison − P_reference."
        if (effect_kind == "pdiff" and reported_effect_size == "RD")
        else None
    )

    raw_notes = make_footnotes([ref_note, aev_note, rd_note])
    meta_notes = make_footnotes([ref_note, aev_note, corr_note, model_note])

    # 1. Table of Studies (meta_raw_dataTable)
    raw_cols: list[jasp.TableColumn] = [jasp.TableColumn(key="label", label="Study label", type="string")]
    if has_moderator:
        raw_cols.append(jasp.TableColumn(key="moderator", label="Moderator level", type="string"))
    raw_cols.extend(
        [
            jasp.TableColumn(key="effect_size", label=es_title, type="number"),
            jasp.TableColumn(key="LL", label="LL", type="number", overtitle=ci_ot),
            jasp.TableColumn(key="UL", label="UL", type="number", overtitle=ci_ot),
        ]
    )
    if effect_kind == "r":
        raw_cols.append(jasp.TableColumn(key="N", label="N", type="int"))

    if opts.show_details:
        raw_cols.append(jasp.TableColumn(key="weight", label="FE weight" if is_fe else "RE weight", type="number"))
        if effect_kind == "r":
            raw_cols.extend(
                [
                    jasp.TableColumn(key="z", label="Z_r", type="number"),
                    jasp.TableColumn(key="SE", label="SE_Z", type="number"),
                    jasp.TableColumn(key="sample_variance", label="SE²_Z", type="number"),
                    jasp.TableColumn(key="t", label="t", type="number"),
                    jasp.TableColumn(key="p", label="p, two tailed", type="pvalue"),
                ]
            )
        else:
            se_suf = "_prop" if effect_kind in ("proportion", "pdiff") else ""
            raw_cols.extend(
                [
                    jasp.TableColumn(key="SE", label=f"SE{se_suf}", type="number"),
                    jasp.TableColumn(key="sample_variance", label=f"SE²{se_suf}", type="number"),
                ]
            )
        if effect_kind == "proportion":
            raw_cols.extend(
                [
                    jasp.TableColumn(key="cases", label="Cases", type="int"),
                    jasp.TableColumn(key="N", label="N", type="int"),
                    jasp.TableColumn(key="P_adjusted", label="P_adjusted", type="number"),
                ]
            )
        elif effect_kind == "pdiff":
            raw_cols.extend(
                [
                    jasp.TableColumn(key="reference_P", label="P_reference", type="number"),
                    jasp.TableColumn(key="reference_cases", label="Cases_reference", type="int"),
                    jasp.TableColumn(key="reference_N", label="N_reference", type="int"),
                    jasp.TableColumn(key="comparison_P", label="P_comparison", type="number"),
                    jasp.TableColumn(key="comparison_cases", label="Cases_comparison", type="int"),
                    jasp.TableColumn(key="comparison_N", label="N_comparison", type="int"),
                ]
            )
        elif effect_kind == "mean" and from_raw and reported_effect_size != "mean_difference":
            raw_cols.extend(
                [
                    jasp.TableColumn(key="mean", label="M", type="number"),
                    jasp.TableColumn(key="sd", label="s", type="number"),
                    jasp.TableColumn(key="n", label="N", type="int"),
                    jasp.TableColumn(key="p", label="p, two tailed", type="pvalue"),
                ]
            )
        elif effect_kind == "mdiff":
            if from_raw:
                raw_cols.extend(
                    [
                        jasp.TableColumn(key="reference_mean", label="M_reference", type="number"),
                        jasp.TableColumn(key="reference_sd", label="s_reference", type="number"),
                    ]
                )
            raw_cols.append(jasp.TableColumn(key="reference_n", label="n_reference", type="int"))
            if from_raw:
                raw_cols.extend(
                    [
                        jasp.TableColumn(key="comparison_mean", label="M_comparison", type="number"),
                        jasp.TableColumn(key="comparison_sd", label="s_comparison", type="number"),
                    ]
                )
            raw_cols.append(jasp.TableColumn(key="comparison_n", label="n_comparison", type="int"))
            if has_r_col:
                raw_cols.append(jasp.TableColumn(key="r", label="r", type="number"))
            df_kind = "int" if (assume_equal_variance is None or assume_equal_variance) else "number"
            raw_cols.extend(
                [
                    jasp.TableColumn(key="df", label="df", type=df_kind),
                    jasp.TableColumn(key="p", label="p, two tailed", type="pvalue"),
                ]
            )

    emit_table(report, "meta_raw_dataTable", "Table of Studies", columns=raw_cols, rows=result["raw_data"], footnotes=raw_notes)

    # 2. Meta-Analytic Effect Sizes (es_metaTable)
    meta_cols: list[jasp.TableColumn] = [jasp.TableColumn(key="effect_label", label="Effect", type="string", combineAbove=True)]
    if has_moderator:
        meta_cols.extend(
            [
                jasp.TableColumn(key="moderator_variable_name", label="Moderator", type="string", combineAbove=True),
                jasp.TableColumn(key="moderator_variable_level", label="Level", type="string"),
            ]
        )
    meta_cols.extend(
        [
            jasp.TableColumn(key="effect_size", label=es_title, type="number"),
            jasp.TableColumn(key="LL", label="LL", type="number", overtitle=ci_ot),
            jasp.TableColumn(key="UL", label="UL", type="number", overtitle=ci_ot),
        ]
    )
    if opts.show_details:
        meta_cols.append(jasp.TableColumn(key="SE", label="SE", type="number"))
    meta_cols.append(jasp.TableColumn(key="k", label="k", type="int"))
    if show_pis:
        meta_cols.extend(
            [
                jasp.TableColumn(key="PI_LL", label="LL", type="number", overtitle=pi_ot),
                jasp.TableColumn(key="PI_UL", label="UL", type="number", overtitle=pi_ot),
            ]
        )
    if opts.show_details:
        meta_cols.append(jasp.TableColumn(key="p", label="p, two tailed", type="pvalue"))
    if is_compare or opts.show_details:
        meta_cols.extend(
            [
                jasp.TableColumn(key="FE_CI_width", label="FE CI length", type="number"),
                jasp.TableColumn(key="RE_CI_width", label="RE CI length", type="number"),
            ]
        )
    if is_compare:
        meta_cols.extend(
            [
                jasp.TableColumn(key="FE_effect_size", label="FE effect size", type="number"),
                jasp.TableColumn(key="RE_effect_size", label="RE effect size", type="number"),
            ]
        )
    if opts.show_details and effect_kind == "r":
        meta_cols.append(jasp.TableColumn(key="z", label="Z_r", type="number"))

    emit_table(report, "es_metaTable", "Meta-Analytic Effect Sizes", columns=meta_cols, rows=result["es_meta"], footnotes=meta_notes)

    # 3. Effect Size Heterogeneity (es_heterogeneityTable)
    het_cols: list[jasp.TableColumn] = [jasp.TableColumn(key="measure_html", label="Measure", type="string", combineAbove=True)]
    if has_moderator:
        het_cols.append(jasp.TableColumn(key="moderator_level", label="Level", type="string"))
    het_cols.extend(
        [
            jasp.TableColumn(key="estimate", label="Estimate", type="number"),
            jasp.TableColumn(key="LL", label="LL", type="number", overtitle=ci_ot),
            jasp.TableColumn(key="UL", label="UL", type="number", overtitle=ci_ot),
        ]
    )
    emit_table(report, "es_heterogeneityTable", "Effect Size Heterogeneity", columns=het_cols, rows=result["es_heterogeneity"])

    # 4. Moderator Analysis (es_meta_differenceTable)
    if has_moderator and result["es_meta_difference"]:
        md_cols: list[jasp.TableColumn] = [
            jasp.TableColumn(key="effect_label", label="Effect", type="string", combineAbove=True),
            jasp.TableColumn(key="moderator_variable_name", label="Moderator", type="string", combineAbove=True),
            jasp.TableColumn(key="moderator_level", label="Level", type="string"),
            jasp.TableColumn(key="effect_size", label=es_title, type="number"),
            jasp.TableColumn(key="LL", label="LL", type="number", overtitle=ci_ot),
            jasp.TableColumn(key="UL", label="UL", type="number", overtitle=ci_ot),
        ]
        if opts.show_details:
            md_cols.extend(
                [
                    jasp.TableColumn(key="SE", label="SE", type="number"),
                    jasp.TableColumn(key="p", label="p, two tailed", type="pvalue"),
                ]
            )
            if effect_kind == "r":
                md_cols.append(jasp.TableColumn(key="z", label="Z_r", type="number"))
        emit_table(report, "es_meta_differenceTable", "Moderator Analysis", columns=md_cols, rows=result["es_meta_difference"],
            footnotes=meta_notes,
        )

    # 5. Forest Plot
    chart = build_meta_forest_plot(
        result["raw_data"],
        result["es_meta"],
        result["es_meta_difference"] if has_moderator else None,
        effect_title=f"{es_title}: {eff_label}",
        xlab=opts.xlab,
        xmin=opts.xmin,
        xmax=opts.xmax,
        xbreaks=opts.xbreaks,
        mark_zero=opts.mark_zero,
        include_pis=show_pis,
        report_cis=opts.report_CIs,
        diamond_height=opts.meta_diamond_height,
        compare_fe_re=is_compare,
        width=opts.width,
        height=opts.height,
    )
    report.plot("forest_plot", "Forest Plot", chart)


# ===========================================================================
# 1. jasp_meta_mean
# ===========================================================================

class MetaMeanOptions(EsciBaseOptions, MetaFigureAndAestheticsMixin):
    switch: str = "from_raw"
    means: str = ""
    sds: str = ""
    ns: str = ""
    labels: str = ""
    moderator: str = ""
    effect_label: str = ""
    reference_mean: Any = ""
    reported_effect_size: str = "mean_difference"
    random_effects: str = "random_effects"
    include_PIs: bool = False

    @field_validator(
        "switch", "means", "sds", "ns", "labels", "moderator",
        "effect_label", "reported_effect_size", "random_effects",
        mode="before",
    )
    @classmethod
    def _v_str(cls, v: Any) -> str:
        return coerce_str(v, "")

    @field_validator("include_PIs", mode="before")
    @classmethod
    def _v_bool(cls, v: Any) -> bool:
        return coerce_bool(v, False)


@jasp.step(cache="auto")
def _compute_meta_mean(
    data: jasp.DatasetView,
    means_col: str,
    sds_col: str,
    ns_col: str,
    labels_col: str,
    mod_col: str,
    mod_name: str,
    from_raw: bool,
    reported_effect_size: str,
    reference_mean: float | None,
    effect_label: str,
    conf_level: float,
    random_effects_mode: str,
) -> dict[str, Any]:
    num_cols = {"means": means_col, "ns": ns_col}
    if from_raw:
        num_cols["sds"] = sds_col
    ext = _extract_meta_rows(data, num_cols, labels_col=labels_col, moderator_col=mod_col)
    if ext["k"] < 2:
        return {"error": f"Meta-analysis requires at least 2 valid studies (found {ext['k']})."}
    ns_arr = ext["arrays"]["ns"]
    if np.any(ns_arr < 3.0):
        return {"error": "All study sample sizes (N) must be at least 3."}
    if from_raw and np.any(ext["arrays"]["sds"] <= 0.0):
        return {"error": "All study standard deviations (s) must be strictly positive."}
    mod_err = _validate_moderator_counts(ext["moderators"], ext["mod_levels"])
    if mod_err is not None:
        return {"error": mod_err}

    yi, vi, study_rows, es_title = compute_meta_mean_studies(
        ext["arrays"]["means"],
        ext["arrays"]["sds"] if from_raw else None,
        ns_arr,
        ext["labels"],
        ext["moderators"],
        from_raw=from_raw,
        reported_effect_size=reported_effect_size,
        reference_mean=reference_mean,
        conf_level=conf_level,
    )
    core = run_meta_core(
        yi, vi, study_rows,
        effect_label=effect_label,
        conf_level=conf_level,
        random_effects_mode=random_effects_mode,
        moderator_name=mod_name or None,
        moderator_values=ext["moderators"],
        moderator_levels=ext["mod_levels"],
    )
    core["error"] = None
    core["es_title"] = es_title
    return core


@jasp.analysis("jasp_meta_mean")
def run_jasp_meta_mean(data: jasp.Dataset, opts: MetaMeanOptions) -> jasp.Report:
    report = jasp.Report()
    from_raw = opts.switch == "from_raw"
    req = [opts.means, opts.sds, opts.ns] if from_raw else [opts.means, opts.ns]
    if any(not c for c in req) or not has_dataset_columns(data, req):
        return report
    opt_cols = [c for c in (opts.labels, opts.moderator) if c and has_dataset_columns(data, [c])]
    sel_cols = list(dict.fromkeys([*req, *opt_cols]))
    lbl_col = opts.labels if opts.labels in opt_cols else ""
    mod_col = opts.moderator if opts.moderator in opt_cols else ""
    mod_name = col_display(data, mod_col) if mod_col else ""
    ref_mean = numeric_fix(opts.reference_mean, None) if from_raw else None
    eff_label = text_fix(opts.effect_label, "My effect")

    res = _compute_meta_mean(
        data.select(sel_cols),
        opts.means,
        opts.sds if from_raw else "",
        opts.ns,
        lbl_col,
        mod_col,
        mod_name,
        from_raw,
        opts.reported_effect_size or "mean_difference",
        ref_mean,
        eff_label,
        opts.conf_level,
        opts.random_effects or "random_effects",
    )
    if res["error"] is not None:
        report.callout("meta_err", res["error"], level="error", title="Meta-analysis error")
        return report

    _emit_meta_report(
        report, res, opts,
        effect_kind="mean",
        es_title=res["es_title"],
        has_moderator=bool(mod_col),
        from_raw=from_raw,
        reported_effect_size=opts.reported_effect_size or "mean_difference",
        reference_mean=ref_mean,
    )


    return report

# ===========================================================================
# 2. jasp_meta_mdiff_two
# ===========================================================================

class MetaMDiffTwoOptions(EsciBaseOptions, MetaFigureAndAestheticsMixin):
    switch: str = "from_raw"
    reference_means: str = ""
    reference_sds: str = ""
    reference_ns: str = ""
    comparison_means: str = ""
    comparison_sds: str = ""
    comparison_ns: str = ""
    r: str = ""
    labels: str = ""
    moderator: str = ""
    effect_label: str = ""
    reported_effect_size: str = "mean_difference"
    assume_equal_variance: bool = True
    random_effects: str = "random_effects"
    include_PIs: bool = False

    @field_validator(
        "switch", "reference_means", "reference_sds", "reference_ns",
        "comparison_means", "comparison_sds", "comparison_ns", "r",
        "labels", "moderator", "effect_label", "reported_effect_size", "random_effects",
        mode="before",
    )
    @classmethod
    def _v_str(cls, v: Any) -> str:
        return coerce_str(v, "")

    @field_validator("assume_equal_variance", "include_PIs", mode="before")
    @classmethod
    def _v_bool(cls, v: Any) -> bool:
        return coerce_bool(v, False)


@jasp.step(cache="auto")
def _compute_meta_mdiff_two(
    data: jasp.DatasetView,
    ref_m_col: str,
    ref_sd_col: str,
    ref_n_col: str,
    comp_m_col: str,
    comp_sd_col: str,
    comp_n_col: str,
    r_col: str,
    labels_col: str,
    mod_col: str,
    mod_name: str,
    from_raw: bool,
    reported_effect_size: str,
    assume_equal_variance: bool,
    effect_label: str,
    conf_level: float,
    random_effects_mode: str,
) -> dict[str, Any]:
    num_cols: dict[str, str] = {"ref_means": ref_m_col, "ref_ns": ref_n_col, "comp_ns": comp_n_col}
    if from_raw:
        num_cols["ref_sds"] = ref_sd_col
        num_cols["comp_means"] = comp_m_col
        num_cols["comp_sds"] = comp_sd_col
    if r_col:
        num_cols["r"] = r_col

    ext = _extract_meta_rows(data, num_cols, labels_col=labels_col, moderator_col=mod_col)
    if ext["k"] < 2:
        return {"error": f"Meta-analysis requires at least 2 valid studies (found {ext['k']})."}
    if np.any(ext["arrays"]["ref_ns"] < 3.0) or np.any(ext["arrays"]["comp_ns"] < 3.0):
        return {"error": "All group sample sizes must be at least 3."}
    if from_raw and (np.any(ext["arrays"]["ref_sds"] <= 0.0) or np.any(ext["arrays"]["comp_sds"] <= 0.0)):
        return {"error": "All group standard deviations must be strictly positive."}
    if r_col and (np.any(ext["arrays"]["r"] <= -1.0) or np.any(ext["arrays"]["r"] >= 1.0)):
        return {"error": "Paired correlations r must lie strictly between -1 and 1."}
    mod_err = _validate_moderator_counts(ext["moderators"], ext["mod_levels"])
    if mod_err is not None:
        return {"error": mod_err}

    yi, vi, study_rows, es_title = compute_meta_mdiff_two_studies(
        ext["arrays"]["ref_means"],
        ext["arrays"]["ref_sds"] if from_raw else None,
        ext["arrays"]["ref_ns"],
        ext["arrays"]["comp_means"] if from_raw else None,
        ext["arrays"]["comp_sds"] if from_raw else None,
        ext["arrays"]["comp_ns"],
        ext["arrays"]["r"] if r_col else None,
        ext["labels"],
        ext["moderators"],
        from_raw=from_raw,
        reported_effect_size=reported_effect_size,
        assume_equal_variance=assume_equal_variance,
        conf_level=conf_level,
    )
    core = run_meta_core(
        yi, vi, study_rows,
        effect_label=effect_label,
        conf_level=conf_level,
        random_effects_mode=random_effects_mode,
        moderator_name=mod_name or None,
        moderator_values=ext["moderators"],
        moderator_levels=ext["mod_levels"],
    )
    core["error"] = None
    core["es_title"] = es_title
    return core


@jasp.analysis("jasp_meta_mdiff_two")
def run_jasp_meta_mdiff_two(data: jasp.Dataset, opts: MetaMDiffTwoOptions) -> jasp.Report:
    report = jasp.Report()
    from_raw = opts.switch == "from_raw"
    req = (
        [opts.reference_means, opts.reference_sds, opts.reference_ns, opts.comparison_means, opts.comparison_sds, opts.comparison_ns]
        if from_raw
        else [opts.reference_means, opts.reference_ns, opts.comparison_ns]
    )
    if any(not c for c in req) or not has_dataset_columns(data, req):
        return report
    opt_cols = [c for c in (opts.r, opts.labels, opts.moderator) if c and has_dataset_columns(data, [c])]
    sel_cols = list(dict.fromkeys([*req, *opt_cols]))
    r_col = opts.r if opts.r in opt_cols else ""
    lbl_col = opts.labels if opts.labels in opt_cols else ""
    mod_col = opts.moderator if opts.moderator in opt_cols else ""
    mod_name = col_display(data, mod_col) if mod_col else ""
    eff_label = text_fix(opts.effect_label, "My effect")

    res = _compute_meta_mdiff_two(
        data.select(sel_cols),
        opts.reference_means,
        opts.reference_sds if from_raw else "",
        opts.reference_ns,
        opts.comparison_means if from_raw else "",
        opts.comparison_sds if from_raw else "",
        opts.comparison_ns,
        r_col,
        lbl_col,
        mod_col,
        mod_name,
        from_raw,
        opts.reported_effect_size or "mean_difference",
        opts.assume_equal_variance,
        eff_label,
        opts.conf_level,
        opts.random_effects or "random_effects",
    )
    if res["error"] is not None:
        report.callout("meta_err", res["error"], level="error", title="Meta-analysis error")
        return report

    _emit_meta_report(
        report, res, opts,
        effect_kind="mdiff",
        es_title=res["es_title"],
        has_moderator=bool(mod_col),
        from_raw=from_raw,
        reported_effect_size=opts.reported_effect_size or "mean_difference",
        assume_equal_variance=opts.assume_equal_variance,
        has_r_col=bool(r_col),
    )


    return report

# ===========================================================================
# 3. jasp_meta_r
# ===========================================================================

class MetaROptions(EsciBaseOptions, MetaFigureAndAestheticsMixin):
    rs: str = ""
    ns: str = ""
    labels: str = ""
    moderator: str = ""
    effect_label: str = ""
    random_effects: str = "random_effects"
    include_PIs: bool = False

    @field_validator("rs", "ns", "labels", "moderator", "effect_label", "random_effects", mode="before")
    @classmethod
    def _v_str(cls, v: Any) -> str:
        return coerce_str(v, "")

    @field_validator("include_PIs", mode="before")
    @classmethod
    def _v_bool(cls, v: Any) -> bool:
        return coerce_bool(v, False)


@jasp.step(cache="auto")
def _compute_meta_r(
    data: jasp.DatasetView,
    rs_col: str,
    ns_col: str,
    labels_col: str,
    mod_col: str,
    mod_name: str,
    effect_label: str,
    conf_level: float,
    random_effects_mode: str,
) -> dict[str, Any]:
    ext = _extract_meta_rows(data, {"rs": rs_col, "ns": ns_col}, labels_col=labels_col, moderator_col=mod_col)
    if ext["k"] < 2:
        return {"error": f"Meta-analysis requires at least 2 valid studies (found {ext['k']})."}
    if np.any(ext["arrays"]["ns"] < 4.0):
        return {"error": "All study sample sizes (N) must be at least 4 for Fisher-z correlation meta-analysis."}
    if np.any(ext["arrays"]["rs"] <= -1.0) or np.any(ext["arrays"]["rs"] >= 1.0):
        return {"error": "All study correlations (r) must lie strictly between -1 and 1."}
    mod_err = _validate_moderator_counts(ext["moderators"], ext["mod_levels"])
    if mod_err is not None:
        return {"error": mod_err}

    yi, vi, study_rows, es_title = compute_meta_r_studies(
        ext["arrays"]["rs"],
        ext["arrays"]["ns"],
        ext["labels"],
        ext["moderators"],
        conf_level=conf_level,
    )
    core = run_meta_core(
        yi, vi, study_rows,
        effect_label=effect_label,
        conf_level=conf_level,
        random_effects_mode=random_effects_mode,
        moderator_name=mod_name or None,
        moderator_values=ext["moderators"],
        moderator_levels=ext["mod_levels"],
        is_fisher_z=True,
    )
    core["error"] = None
    core["es_title"] = es_title
    return core


@jasp.analysis("jasp_meta_r")
def run_jasp_meta_r(data: jasp.Dataset, opts: MetaROptions) -> jasp.Report:
    report = jasp.Report()
    req = [opts.rs, opts.ns]
    if any(not c for c in req) or not has_dataset_columns(data, req):
        return report
    opt_cols = [c for c in (opts.labels, opts.moderator) if c and has_dataset_columns(data, [c])]
    sel_cols = list(dict.fromkeys([*req, *opt_cols]))
    lbl_col = opts.labels if opts.labels in opt_cols else ""
    mod_col = opts.moderator if opts.moderator in opt_cols else ""
    mod_name = col_display(data, mod_col) if mod_col else ""
    eff_label = text_fix(opts.effect_label, "My effect")

    res = _compute_meta_r(
        data.select(sel_cols),
        opts.rs,
        opts.ns,
        lbl_col,
        mod_col,
        mod_name,
        eff_label,
        opts.conf_level,
        opts.random_effects or "random_effects",
    )
    if res["error"] is not None:
        report.callout("meta_err", res["error"], level="error", title="Meta-analysis error")
        return report

    _emit_meta_report(
        report, res, opts,
        effect_kind="r",
        es_title=res["es_title"],
        has_moderator=bool(mod_col),
    )


    return report

# ===========================================================================
# 4. jasp_meta_proportion
# ===========================================================================

class MetaProportionOptions(EsciBaseOptions, MetaFigureAndAestheticsMixin):
    cases: str = ""
    ns: str = ""
    labels: str = ""
    moderator: str = ""
    effect_label: str = ""
    random_effects: str = "random_effects"
    include_PIs: bool = False

    @field_validator("cases", "ns", "labels", "moderator", "effect_label", "random_effects", mode="before")
    @classmethod
    def _v_str(cls, v: Any) -> str:
        return coerce_str(v, "")

    @field_validator("include_PIs", mode="before")
    @classmethod
    def _v_bool(cls, v: Any) -> bool:
        return coerce_bool(v, False)


@jasp.step(cache="auto")
def _compute_meta_proportion(
    data: jasp.DatasetView,
    cases_col: str,
    ns_col: str,
    labels_col: str,
    mod_col: str,
    mod_name: str,
    effect_label: str,
    conf_level: float,
    random_effects_mode: str,
) -> dict[str, Any]:
    ext = _extract_meta_rows(data, {"cases": cases_col, "ns": ns_col}, labels_col=labels_col, moderator_col=mod_col)
    if ext["k"] < 2:
        return {"error": f"Meta-analysis requires at least 2 valid studies (found {ext['k']})."}
    cases_arr = ext["arrays"]["cases"]
    ns_arr = ext["arrays"]["ns"]
    if np.any(ns_arr < 3.0) or np.any(cases_arr < 0.0) or np.any(cases_arr > ns_arr):
        return {"error": "Study sample sizes must be ≥ 3 and case counts must satisfy 0 ≤ cases ≤ N."}
    mod_err = _validate_moderator_counts(ext["moderators"], ext["mod_levels"])
    if mod_err is not None:
        return {"error": mod_err}

    yi, vi, study_rows, es_title = compute_meta_proportion_studies(
        cases_arr,
        ns_arr,
        ext["labels"],
        ext["moderators"],
        conf_level=conf_level,
    )
    core = run_meta_core(
        yi, vi, study_rows,
        effect_label=effect_label,
        conf_level=conf_level,
        random_effects_mode=random_effects_mode,
        moderator_name=mod_name or None,
        moderator_values=ext["moderators"],
        moderator_levels=ext["mod_levels"],
    )
    core["error"] = None
    core["es_title"] = es_title
    return core


@jasp.analysis("jasp_meta_proportion")
def run_jasp_meta_proportion(data: jasp.Dataset, opts: MetaProportionOptions) -> jasp.Report:
    report = jasp.Report()
    req = [opts.cases, opts.ns]
    if any(not c for c in req) or not has_dataset_columns(data, req):
        return report
    opt_cols = [c for c in (opts.labels, opts.moderator) if c and has_dataset_columns(data, [c])]
    sel_cols = list(dict.fromkeys([*req, *opt_cols]))
    lbl_col = opts.labels if opts.labels in opt_cols else ""
    mod_col = opts.moderator if opts.moderator in opt_cols else ""
    mod_name = col_display(data, mod_col) if mod_col else ""
    eff_label = text_fix(opts.effect_label, "My effect")

    res = _compute_meta_proportion(
        data.select(sel_cols),
        opts.cases,
        opts.ns,
        lbl_col,
        mod_col,
        mod_name,
        eff_label,
        opts.conf_level,
        opts.random_effects or "random_effects",
    )
    if res["error"] is not None:
        report.callout("meta_err", res["error"], level="error", title="Meta-analysis error")
        return report

    _emit_meta_report(
        report, res, opts,
        effect_kind="proportion",
        es_title=res["es_title"],
        has_moderator=bool(mod_col),
    )


    return report

# ===========================================================================
# 5. jasp_meta_pdiff_two
# ===========================================================================

class MetaPDiffTwoOptions(EsciBaseOptions, MetaFigureAndAestheticsMixin):
    reference_cases: str = ""
    reference_ns: str = ""
    comparison_cases: str = ""
    comparison_ns: str = ""
    labels: str = ""
    moderator: str = ""
    effect_label: str = ""
    reported_effect_size: str = "RD"
    random_effects: str = "random_effects"
    include_PIs: bool = False

    @field_validator(
        "reference_cases", "reference_ns", "comparison_cases", "comparison_ns",
        "labels", "moderator", "effect_label", "reported_effect_size", "random_effects",
        mode="before",
    )
    @classmethod
    def _v_str(cls, v: Any) -> str:
        return coerce_str(v, "")

    @field_validator("include_PIs", mode="before")
    @classmethod
    def _v_bool(cls, v: Any) -> bool:
        return coerce_bool(v, False)


@jasp.step(cache="auto")
def _compute_meta_pdiff_two(
    data: jasp.DatasetView,
    ref_c_col: str,
    ref_n_col: str,
    comp_c_col: str,
    comp_n_col: str,
    labels_col: str,
    mod_col: str,
    mod_name: str,
    reported_effect_size: str,
    effect_label: str,
    conf_level: float,
    random_effects_mode: str,
) -> dict[str, Any]:
    ext = _extract_meta_rows(
        data,
        {"ref_c": ref_c_col, "ref_n": ref_n_col, "comp_c": comp_c_col, "comp_n": comp_n_col},
        labels_col=labels_col,
        moderator_col=mod_col,
    )
    if ext["k"] < 2:
        return {"error": f"Meta-analysis requires at least 2 valid studies (found {ext['k']})."}
    rc, rn = ext["arrays"]["ref_c"], ext["arrays"]["ref_n"]
    cc, cn = ext["arrays"]["comp_c"], ext["arrays"]["comp_n"]
    if np.any(rn < 3.0) or np.any(cn < 3.0) or np.any(rc < 0.0) or np.any(cc < 0.0) or np.any(rc > rn) or np.any(cc > cn):
        return {"error": "All group sample sizes must be ≥ 3 and case counts must satisfy 0 ≤ cases ≤ N."}
    mod_err = _validate_moderator_counts(ext["moderators"], ext["mod_levels"])
    if mod_err is not None:
        return {"error": mod_err}

    yi, vi, study_rows, es_title = compute_meta_pdiff_two_studies(
        rc, rn, cc, cn,
        ext["labels"],
        ext["moderators"],
        reported_effect_size=reported_effect_size,
        conf_level=conf_level,
    )
    core = run_meta_core(
        yi, vi, study_rows,
        effect_label=effect_label,
        conf_level=conf_level,
        random_effects_mode=random_effects_mode,
        moderator_name=mod_name or None,
        moderator_values=ext["moderators"],
        moderator_levels=ext["mod_levels"],
    )
    core["error"] = None
    core["es_title"] = es_title
    return core


@jasp.analysis("jasp_meta_pdiff_two")
def run_jasp_meta_pdiff_two(data: jasp.Dataset, opts: MetaPDiffTwoOptions) -> jasp.Report:
    report = jasp.Report()
    req = [opts.reference_cases, opts.reference_ns, opts.comparison_cases, opts.comparison_ns]
    if any(not c for c in req) or not has_dataset_columns(data, req):
        return report
    opt_cols = [c for c in (opts.labels, opts.moderator) if c and has_dataset_columns(data, [c])]
    sel_cols = list(dict.fromkeys([*req, *opt_cols]))
    lbl_col = opts.labels if opts.labels in opt_cols else ""
    mod_col = opts.moderator if opts.moderator in opt_cols else ""
    mod_name = col_display(data, mod_col) if mod_col else ""
    eff_label = text_fix(opts.effect_label, "My effect")
    rep_es = opts.reported_effect_size or "RD"

    res = _compute_meta_pdiff_two(
        data.select(sel_cols),
        opts.reference_cases,
        opts.reference_ns,
        opts.comparison_cases,
        opts.comparison_ns,
        lbl_col,
        mod_col,
        mod_name,
        rep_es,
        eff_label,
        opts.conf_level,
        opts.random_effects or "random_effects",
    )
    if res["error"] is not None:
        report.callout("meta_err", res["error"], level="error", title="Meta-analysis error")
        return report

    _emit_meta_report(
        report, res, opts,
        effect_kind="pdiff",
        es_title=res["es_title"],
        has_moderator=bool(mod_col),
        reported_effect_size=rep_es,
    )
    return report
