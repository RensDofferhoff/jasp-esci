"""Exact `esci` / `metafor` meta-analysis engine (Fixed-Effect IV, DerSimonian-Laird & REML, Moderator, Heterogeneity Q-profile & Diamond Ratio)."""

from __future__ import annotations

import math
from typing import Any, Sequence

import numpy as np
from scipy import stats
from scipy.optimize import brentq, minimize_scalar

from ._stats import ci_cor, ci_prop, ci_prop2, hedges_j


# ---------------------------------------------------------------------------
# Core pooling & heterogeneity routines
# ---------------------------------------------------------------------------

def _dl_tau2(yi: np.ndarray, vi: np.ndarray) -> tuple[float, float, float]:
    """DerSimonian-Laird tau^2, Cochran's Q, and scaling constant C."""
    w = 1.0 / vi
    sw = float(np.sum(w))
    mu_fe = float(np.sum(w * yi) / sw)
    q_stat = float(np.sum(w * ((yi - mu_fe) ** 2)))
    k = int(yi.size)
    c_val = sw - float(np.sum(w * w)) / sw
    tau2 = max(0.0, (q_stat - (k - 1.0)) / c_val) if (k > 1 and c_val > 0.0) else 0.0
    return tau2, q_stat, c_val


def _reml_tau2(yi: np.ndarray, vi: np.ndarray) -> float:
    """Restricted Maximum Likelihood (REML) tau^2 estimator."""
    k = int(yi.size)
    if k <= 1:
        return 0.0
    upper = max(10.0, float(np.var(yi, ddof=1)) * 20.0 + float(np.max(vi)) * 5.0)

    def neg_reml(t2: float) -> float:
        w = 1.0 / (vi + t2)
        sw = float(np.sum(w))
        mu = float(np.sum(w * yi) / sw)
        return 0.5 * (float(np.sum(np.log(vi + t2))) + math.log(sw) + float(np.sum(w * ((yi - mu) ** 2))))

    res = minimize_scalar(neg_reml, bounds=(0.0, upper), method="bounded", options={"xatol": 1e-12})
    t2 = float(res.x)
    # Check boundary at 0
    if neg_reml(0.0) <= neg_reml(t2):
        return 0.0
    return max(0.0, t2)


def _q_profile_tau2_ci(
    yi: np.ndarray,
    vi: np.ndarray,
    conf_level: float = 0.95,
) -> tuple[float, float]:
    """Viechtbauer (2007) Q-profile confidence interval for tau^2 (matching `metafor::confint.rma.uni`)."""
    k = int(yi.size)
    if k <= 1:
        return 0.0, 0.0
    alpha = 1.0 - conf_level
    q_hi = float(stats.chi2.ppf(1.0 - 0.5 * alpha, k - 1))
    q_lo = float(stats.chi2.ppf(0.5 * alpha, k - 1))

    def q_of_t2(t2: float) -> float:
        w = 1.0 / (vi + t2)
        mu = float(np.sum(w * yi) / np.sum(w))
        return float(np.sum(w * ((yi - mu) ** 2)))

    q0 = q_of_t2(0.0)

    def _find_upper_bracket(target: float) -> float:
        hi = max(1.0, float(np.var(yi)) * 10.0 + float(np.max(vi)))
        for _ in range(40):
            if q_of_t2(hi) <= target:
                return hi
            hi *= 4.0
        return hi

    if q0 <= q_hi:
        t2_lo = 0.0
    else:
        hi = _find_upper_bracket(q_hi)
        try:
            t2_lo = float(brentq(lambda t2: q_of_t2(t2) - q_hi, 0.0, hi, xtol=1e-10))
        except Exception:
            t2_lo = 0.0

    if q0 <= q_lo:
        t2_hi = 0.0
    else:
        hi = _find_upper_bracket(q_lo)
        try:
            t2_hi = float(brentq(lambda t2: q_of_t2(t2) - q_lo, 0.0, hi, xtol=1e-10))
        except Exception:
            t2_hi = 0.0

    return max(0.0, t2_lo), max(0.0, t2_hi)


def _pool_single(
    yi: np.ndarray,
    vi: np.ndarray,
    *,
    conf_level: float = 0.95,
    random_effects: bool = True,
    method: str = "DL",
    forced_tau2: float | None = None,
) -> dict[str, Any]:
    """Pool k studies under FE and RE models and compute heterogeneity statistics."""
    k = int(yi.size)
    z = float(stats.norm.ppf(1.0 - 0.5 * (1.0 - conf_level)))

    w_fe = 1.0 / vi
    sw_fe = float(np.sum(w_fe))
    fe_est = float(np.sum(w_fe * yi) / sw_fe)
    fe_se = math.sqrt(1.0 / sw_fe)
    fe_ll = fe_est - z * fe_se
    fe_ul = fe_est + z * fe_se
    fe_width = fe_ul - fe_ll

    tau2_dl, q_stat, c_val = _dl_tau2(yi, vi)
    tau2_own = tau2_dl if method == "DL" else _reml_tau2(yi, vi)
    tau2_used = tau2_own if forced_tau2 is None else max(0.0, float(forced_tau2))

    w_re = 1.0 / (vi + tau2_used)
    sw_re = float(np.sum(w_re))
    re_est = float(np.sum(w_re * yi) / sw_re)
    re_se = math.sqrt(1.0 / sw_re)
    re_ll = re_est - z * re_se
    re_ul = re_est + z * re_se
    re_width = re_ul - re_ll

    # Prediction interval (metafor::predict.rma: est ± z * sqrt(SE^2 + tau2))
    pi_se = math.sqrt(re_se * re_se + tau2_used)
    pi_ll = re_est - z * pi_se
    pi_ul = re_est + z * pi_se

    est = re_est if random_effects else fe_est
    se = re_se if random_effects else fe_se
    ll = re_ll if random_effects else fe_ll
    ul = re_ul if random_effects else fe_ul
    p_val = float(2.0 * stats.norm.sf(abs(est / se))) if se > 0 else float("nan")

    # Heterogeneity statistics (computed on subgroup's own studies)
    v_tilde = (k - 1.0) / c_val if (k > 1 and c_val > 0.0) else float("nan")
    if k > 1 and math.isfinite(v_tilde) and v_tilde > 0.0:
        h2 = (tau2_own + v_tilde) / v_tilde
        i2 = 100.0 * tau2_own / (tau2_own + v_tilde)
        t2_lo, t2_hi = _q_profile_tau2_ci(yi, vi, conf_level=conf_level)
        h2_lo = (t2_lo + v_tilde) / v_tilde
        h2_hi = (t2_hi + v_tilde) / v_tilde
        i2_lo = 100.0 * t2_lo / (t2_lo + v_tilde)
        i2_hi = 100.0 * t2_hi / (t2_hi + v_tilde)
        dr = (re_width / fe_width) if fe_width > 0 else 1.0
        re_se_lo = math.sqrt(1.0 / float(np.sum(1.0 / (vi + t2_lo))))
        re_se_hi = math.sqrt(1.0 / float(np.sum(1.0 / (vi + t2_hi))))
        dr_lo = max(1.0, re_se_lo / fe_se) if fe_se > 0 else 1.0
        dr_hi = max(1.0, re_se_hi / fe_se) if fe_se > 0 else 1.0
    else:
        h2, h2_lo, h2_hi = 1.0, 1.0, 1.0
        i2, i2_lo, i2_hi = 0.0, 0.0, 0.0
        t2_lo, t2_hi = 0.0, 0.0
        dr, dr_lo, dr_hi = 1.0, 1.0, 1.0

    weights_pct = 100.0 * (w_re / sw_re if random_effects else w_fe / sw_fe)

    return {
        "k": k,
        "effect_size": est,
        "LL": ll,
        "UL": ul,
        "SE": se,
        "p": p_val,
        "PI_LL": pi_ll if random_effects else None,
        "PI_UL": pi_ul if random_effects else None,
        "FE_effect_size": fe_est,
        "RE_effect_size": re_est,
        "FE_LL": fe_ll,
        "FE_UL": fe_ul,
        "RE_LL": re_ll,
        "RE_UL": re_ul,
        "FE_CI_width": fe_width,
        "RE_CI_width": re_width,
        "tau2": tau2_own,
        "tau2_LL": t2_lo,
        "tau2_UL": t2_hi,
        "tau": math.sqrt(tau2_own),
        "tau_LL": math.sqrt(t2_lo),
        "tau_UL": math.sqrt(t2_hi),
        "I2": i2,
        "I2_LL": i2_lo,
        "I2_UL": i2_hi,
        "H2": h2,
        "H2_LL": h2_lo,
        "H2_UL": h2_hi,
        "Q": q_stat,
        "DR": dr,
        "DR_LL": dr_lo,
        "DR_UL": dr_hi,
        "weights_pct": weights_pct,
    }


def _residual_dl_tau2(yi: np.ndarray, vi: np.ndarray, mod_values: Sequence[str], mod_levels: Sequence[str]) -> float:
    """Residual DerSimonian-Laird tau^2 from `metafor::rma(yi, vi, mods = ~ moderator - 1, method = 'DL')`."""
    k = int(yi.size)
    p = len(mod_levels)
    if k <= p:
        return 0.0
    mod_arr = np.asarray(mod_values, dtype=object)
    x_mat = np.column_stack([(mod_arr == lvl).astype(np.float64) for lvl in mod_levels])
    w = 1.0 / vi
    w_mat = np.diag(w)
    xtwx = x_mat.T @ w_mat @ x_mat
    if np.linalg.cond(xtwx) > 1e12:
        return 0.0
    p_mat = w_mat - w_mat @ x_mat @ np.linalg.inv(xtwx) @ x_mat.T @ w_mat
    qe = float(yi.T @ p_mat @ yi)
    tr_p = float(np.trace(p_mat))
    return max(0.0, (qe - (k - p)) / tr_p) if tr_p > 0 else 0.0


def run_meta_core(
    yi: np.ndarray,
    vi: np.ndarray,
    study_rows: list[dict[str, Any]],
    *,
    effect_label: str = "My effect",
    conf_level: float = 0.95,
    random_effects_mode: str = "random_effects",
    moderator_name: str | None = None,
    moderator_values: Sequence[str] | None = None,
    moderator_levels: Sequence[str] | None = None,
    is_fisher_z: bool = False,
) -> dict[str, Any]:
    """Run complete meta-analysis (Overall + optional Moderator subgroups + Heterogeneity + Contrast)."""
    use_re = random_effects_mode in ("random_effects", "compare")
    z_crit = float(stats.norm.ppf(1.0 - 0.5 * (1.0 - conf_level)))

    overall = _pool_single(yi, vi, conf_level=conf_level, random_effects=use_re)

    has_mod = moderator_values is not None and moderator_levels is not None and len(moderator_levels) >= 2
    mod_tau2: float | None = None
    if has_mod and moderator_values is not None and moderator_levels is not None:
        mod_tau2 = _residual_dl_tau2(yi, vi, moderator_values, moderator_levels) if use_re else 0.0
        # Study weights in metafor when moderator is present use residual tau2
        w_study = 1.0 / (vi + mod_tau2) if use_re else 1.0 / vi
        study_weights = 100.0 * w_study / float(np.sum(w_study))
    else:
        study_weights = overall["weights_pct"]

    for idx, row in enumerate(study_rows):
        row["weight"] = float(study_weights[idx])

    def _transform_meta_row(res: dict[str, Any], level_name: str) -> dict[str, Any]:
        if is_fisher_z:
            r_est = math.tanh(res["effect_size"])
            r_ll = math.tanh(res["LL"])
            r_ul = math.tanh(res["UL"])
            r_fe = math.tanh(res["FE_effect_size"])
            r_re = math.tanh(res["RE_effect_size"])
            r_pi_ll = math.tanh(res["PI_LL"]) if res["PI_LL"] is not None else None
            r_pi_ul = math.tanh(res["PI_UL"]) if res["PI_UL"] is not None else None
            # esci reports FE/RE CI width on z scale (or r scale); check snapshot:
            # Overall z=0.43092, SE=0.06479 -> 2*1.959964*0.06479 = 0.253973 == snap RE_CI_width!
            # So FE_CI_width & RE_CI_width are on the Fisher-z scale, matching Diamond Ratio!
            return {
                "effect_label": effect_label,
                "moderator_variable_name": moderator_name or "",
                "moderator_variable_level": level_name,
                "effect_size": r_est,
                "LL": r_ll,
                "UL": r_ul,
                "SE": res["SE"],
                "k": res["k"],
                "PI_LL": r_pi_ll,
                "PI_UL": r_pi_ul,
                "p": res["p"],
                "FE_CI_width": res["FE_CI_width"],
                "RE_CI_width": res["RE_CI_width"],
                "FE_effect_size": r_fe,
                "RE_effect_size": r_re,
                "z": res["effect_size"],
            }
        return {
            "effect_label": effect_label,
            "moderator_variable_name": moderator_name or "",
            "moderator_variable_level": level_name,
            "effect_size": res["effect_size"],
            "LL": res["LL"],
            "UL": res["UL"],
            "SE": res["SE"],
            "k": res["k"],
            "PI_LL": res["PI_LL"],
            "PI_UL": res["PI_UL"],
            "p": res["p"],
            "FE_CI_width": res["FE_CI_width"],
            "RE_CI_width": res["RE_CI_width"],
            "FE_effect_size": res["FE_effect_size"],
            "RE_effect_size": res["RE_effect_size"],
        }

    es_meta_rows: list[dict[str, Any]] = [_transform_meta_row(overall, "Overall")]
    subgroup_results: dict[str, dict[str, Any]] = {}
    subgroup_own: dict[str, dict[str, Any]] = {}

    if has_mod and moderator_values is not None and moderator_levels is not None:
        mod_arr = np.asarray(moderator_values, dtype=object)
        for lvl in moderator_levels:
            mask = mod_arr == lvl
            y_sub = yi[mask]
            v_sub = vi[mask]
            if y_sub.size == 0:
                continue
            sub_pooled = _pool_single(
                y_sub,
                v_sub,
                conf_level=conf_level,
                random_effects=use_re,
                forced_tau2=mod_tau2,
            )
            sub_own = _pool_single(
                y_sub,
                v_sub,
                conf_level=conf_level,
                random_effects=use_re,
                forced_tau2=None,
            )
            subgroup_results[lvl] = sub_pooled
            subgroup_own[lvl] = sub_own
            es_meta_rows.append(_transform_meta_row(sub_pooled, lvl))

    # Heterogeneity table (Diamond Ratio, H^2, I^2(%), tau, tau^2)
    het_specs = [
        ("Diamond Ratio", "DR", "DR_LL", "DR_UL", True),
        ("H²", "H2", "H2_LL", "H2_UL", False),
        ("I² (%)", "I2", "I2_LL", "I2_UL", False),
        ("τ", "tau", "tau_LL", "tau_UL", False),
        ("τ²", "tau2", "tau2_LL", "tau2_UL", False),
    ]
    es_het_rows: list[dict[str, Any]] = []
    for m_label, k_est, k_ll, k_ul, hide_sub_ci in het_specs:
        es_het_rows.append(
            {
                "measure_html": m_label,
                "moderator_level": "Overall",
                "estimate": overall[k_est],
                "LL": overall[k_ll],
                "UL": overall[k_ul],
            }
        )
        if has_mod and moderator_levels is not None:
            for lvl in moderator_levels:
                if lvl not in subgroup_own:
                    continue
                # Diamond Ratio uses pooled RE width / FE width from subgroup's own model
                s_own = subgroup_own[lvl]
                s_mod = subgroup_results[lvl]
                est_val = s_mod["DR"] if k_est == "DR" else s_own[k_est]
                es_het_rows.append(
                    {
                        "measure_html": m_label,
                        "moderator_level": lvl,
                        "estimate": est_val,
                        "LL": None if hide_sub_ci else s_own[k_ll],
                        "UL": None if hide_sub_ci else s_own[k_ul],
                    }
                )

    # Moderator comparison table (comp = 2nd level, ref = 1st level -> comp - ref)
    es_meta_diff_rows: list[dict[str, Any]] = []
    if has_mod and moderator_levels is not None and len(moderator_levels) >= 2:
        ref_lvl = moderator_levels[0]
        comp_lvl = moderator_levels[1]
        if ref_lvl in subgroup_results and comp_lvl in subgroup_results:
            r_ref = subgroup_results[ref_lvl]
            r_comp = subgroup_results[comp_lvl]
            diff_z = r_comp["effect_size"] - r_ref["effect_size"]
            se_diff = math.sqrt(r_comp["SE"] ** 2 + r_ref["SE"] ** 2)
            p_diff = float(2.0 * stats.norm.sf(abs(diff_z / se_diff))) if se_diff > 0 else float("nan")
            if is_fisher_z:
                rc = math.tanh(r_comp["effect_size"])
                rc_ll, rc_ul = math.tanh(r_comp["LL"]), math.tanh(r_comp["UL"])
                rr = math.tanh(r_ref["effect_size"])
                rr_ll, rr_ul = math.tanh(r_ref["LL"]), math.tanh(r_ref["UL"])
                diff_r = rc - rr
                diff_ll = diff_r - math.sqrt((rc - rc_ll) ** 2 + (rr_ul - rr) ** 2)
                diff_ul = diff_r + math.sqrt((rc_ul - rc) ** 2 + (rr - rr_ll) ** 2)
                es_meta_diff_rows = [
                    {
                        "effect_label": effect_label,
                        "moderator_variable_name": moderator_name or "",
                        "moderator_level": comp_lvl,
                        "effect_size": rc,
                        "LL": rc_ll,
                        "UL": rc_ul,
                        "SE": r_comp["SE"],
                        "p": r_comp["p"],
                        "z": r_comp["effect_size"],
                    },
                    {
                        "effect_label": effect_label,
                        "moderator_variable_name": moderator_name or "",
                        "moderator_level": ref_lvl,
                        "effect_size": rr,
                        "LL": rr_ll,
                        "UL": rr_ul,
                        "SE": r_ref["SE"],
                        "p": r_ref["p"],
                        "z": r_ref["effect_size"],
                    },
                    {
                        "effect_label": effect_label,
                        "moderator_variable_name": moderator_name or "",
                        "moderator_level": f"{comp_lvl} ‒ {ref_lvl}",
                        "effect_size": diff_r,
                        "LL": diff_ll,
                        "UL": diff_ul,
                        "SE": se_diff,
                        "p": p_diff,
                        "z": diff_z,
                    },
                ]
            else:
                diff_ll = diff_z - z_crit * se_diff
                diff_ul = diff_z + z_crit * se_diff
                es_meta_diff_rows = [
                    {
                        "effect_label": effect_label,
                        "moderator_variable_name": moderator_name or "",
                        "moderator_level": comp_lvl,
                        "effect_size": r_comp["effect_size"],
                        "LL": r_comp["LL"],
                        "UL": r_comp["UL"],
                        "SE": r_comp["SE"],
                        "p": r_comp["p"],
                    },
                    {
                        "effect_label": effect_label,
                        "moderator_variable_name": moderator_name or "",
                        "moderator_level": ref_lvl,
                        "effect_size": r_ref["effect_size"],
                        "LL": r_ref["LL"],
                        "UL": r_ref["UL"],
                        "SE": r_ref["SE"],
                        "p": r_ref["p"],
                    },
                    {
                        "effect_label": effect_label,
                        "moderator_variable_name": moderator_name or "",
                        "moderator_level": f"{comp_lvl} ‒ {ref_lvl}",
                        "effect_size": diff_z,
                        "LL": diff_ll,
                        "UL": diff_ul,
                        "SE": se_diff,
                        "p": p_diff,
                    },
                ]

    return {
        "raw_data": study_rows,
        "es_meta": es_meta_rows,
        "es_heterogeneity": es_het_rows,
        "es_meta_difference": es_meta_diff_rows,
        "overall": overall,
    }


# ---------------------------------------------------------------------------
# Study-level effect size calculators for all 5 meta-analysis types
# ---------------------------------------------------------------------------

def compute_meta_mean_studies(
    means: np.ndarray,
    sds: np.ndarray | None,
    ns: np.ndarray,
    labels: Sequence[str],
    moderators: Sequence[str] | None,
    *,
    from_raw: bool = True,
    reported_effect_size: str = "mean_difference",
    reference_mean: float | None = None,
    conf_level: float = 0.95,
) -> tuple[np.ndarray, np.ndarray, list[dict[str, Any]], str]:
    """Build study-level yi, vi, and table rows for `jasp_meta_mean` (original units or Cohen's d_1)."""
    k = int(means.size)
    z_crit = float(stats.norm.ppf(1.0 - 0.5 * (1.0 - conf_level)))
    yi = np.empty(k, dtype=np.float64)
    vi = np.empty(k, dtype=np.float64)
    rows: list[dict[str, Any]] = []

    if from_raw and reported_effect_size == "mean_difference":
        ref = 0.0 if reference_mean is None else float(reference_mean)
        assert sds is not None
        for i in range(k):
            n_i = float(ns[i])
            s_i = float(sds[i])
            m_i = float(means[i])
            eff = m_i - ref
            v_i = (s_i * s_i) / n_i
            se_i = math.sqrt(v_i)
            t_c = float(stats.t.ppf(1.0 - 0.5 * (1.0 - conf_level), max(n_i - 1.0, 1.0)))
            yi[i] = eff
            vi[i] = v_i
            row: dict[str, Any] = {
                "label": labels[i],
                "effect_size": eff,
                "LL": eff - t_c * se_i,
                "UL": eff + t_c * se_i,
                "SE": se_i,
                "sample_variance": v_i,
                "mean": m_i,
                "sd": s_i,
                "n": int(round(n_i)),
                "p": float(2.0 * stats.t.sf(abs(eff / se_i), max(n_i - 1.0, 1.0))) if se_i > 0 else float("nan"),
            }
            if moderators is not None:
                row["moderator"] = moderators[i]
            rows.append(row)
        es_title = "M - M_Ref" if reference_mean is not None else "M"
        return yi, vi, rows, es_title

    # Standardized mean (d_1 unbiased), either from raw (M, s, n) or from precomputed d
    ref = 0.0 if reference_mean is None else float(reference_mean)
    for i in range(k):
        n_i = float(ns[i])
        df_i = max(n_i - 1.0, 1.0)
        if from_raw:
            assert sds is not None
            m_i = float(means[i])
            s_i = float(sds[i])
            d_raw = (m_i - ref) / s_i
            d_u = d_raw * hedges_j(df_i)
            p_i = float(2.0 * stats.t.sf(abs(d_raw) * math.sqrt(n_i), df_i))
        else:
            d_u = float(means[i])
            m_i = None
            s_i = None
            p_i = float(2.0 * stats.t.sf(abs(d_u) * math.sqrt(n_i), df_i))
        v_i = 1.0 / n_i + (d_u * d_u) / (2.0 * n_i)
        se_i = math.sqrt(v_i)
        yi[i] = d_u
        vi[i] = v_i
        row = {
            "label": labels[i],
            "effect_size": d_u,
            "LL": d_u - z_crit * se_i,
            "UL": d_u + z_crit * se_i,
            "SE": se_i,
            "sample_variance": v_i,
            "mean": m_i,
            "sd": s_i,
            "n": int(round(n_i)),
            "p": p_i,
        }
        if moderators is not None:
            row["moderator"] = moderators[i]
        rows.append(row)
    return yi, vi, rows, "d₁"


def compute_meta_mdiff_two_studies(
    ref_means: np.ndarray,
    ref_sds: np.ndarray | None,
    ref_ns: np.ndarray,
    comp_means: np.ndarray | None,
    comp_sds: np.ndarray | None,
    comp_ns: np.ndarray,
    rs: np.ndarray | None,
    labels: Sequence[str],
    moderators: Sequence[str] | None,
    *,
    from_raw: bool = True,
    reported_effect_size: str = "mean_difference",
    assume_equal_variance: bool = True,
    conf_level: float = 0.95,
) -> tuple[np.ndarray, np.ndarray, list[dict[str, Any]], str]:
    """Build study-level yi, vi, and table rows for `jasp_meta_mdiff_two` (MD or Hedges' g / d_s / d_avg)."""
    k = int(ref_means.size)
    z_crit = float(stats.norm.ppf(1.0 - 0.5 * (1.0 - conf_level)))
    yi = np.empty(k, dtype=np.float64)
    vi = np.empty(k, dtype=np.float64)
    rows: list[dict[str, Any]] = []

    for i in range(k):
        n1 = float(ref_ns[i])
        n2 = float(comp_ns[i])
        r_i = float(rs[i]) if rs is not None else None
        is_paired = r_i is not None and math.isfinite(r_i)

        if from_raw:
            assert ref_sds is not None and comp_means is not None and comp_sds is not None
            m1, s1 = float(ref_means[i]), float(ref_sds[i])
            m2, s2 = float(comp_means[i]), float(comp_sds[i])
            diff = m2 - m1

            if reported_effect_size == "mean_difference":
                if is_paired:
                    assert r_i is not None
                    s_diff = math.sqrt(max(1e-12, s1 * s1 + s2 * s2 - 2.0 * r_i * s1 * s2))
                    df_i = max(n1 - 1.0, 1.0)
                    v_i = (s_diff * s_diff) / n1
                elif assume_equal_variance:
                    df_i = n1 + n2 - 2.0
                    sp2 = ((n1 - 1.0) * s1 * s1 + (n2 - 1.0) * s2 * s2) / df_i
                    v_i = sp2 * (1.0 / n1 + 1.0 / n2)
                else:
                    v1 = s1 * s1 / n1
                    v2 = s2 * s2 / n2
                    v_i = v1 + v2
                    df_i = (v_i * v_i) / ((v1 * v1) / (n1 - 1.0) + (v2 * v2) / (n2 - 1.0))
                se_i = math.sqrt(v_i)
                t_c = float(stats.t.ppf(1.0 - 0.5 * (1.0 - conf_level), df_i))
                eff = diff
                ll_i = eff - t_c * se_i
                ul_i = eff + t_c * se_i
                p_i = float(2.0 * stats.t.sf(abs(eff / se_i), df_i)) if se_i > 0 else float("nan")
            else:
                # Standardized mean difference (Hedges' g / unbiased d)
                if is_paired:
                    assert r_i is not None
                    df_i = max(n1 - 1.0, 1.0)
                    s_avg = math.sqrt(0.5 * (s1 * s1 + s2 * s2))
                    d_raw = diff / s_avg
                    eff = d_raw * math.sqrt((n1 - 2.0) / (n1 - 1.0)) if n1 > 2 else d_raw
                    v_i = (2.0 * (1.0 - r_i)) / n1 + (eff * eff) / (2.0 * n1)
                elif assume_equal_variance:
                    df_i = n1 + n2 - 2.0
                    sp = math.sqrt(((n1 - 1.0) * s1 * s1 + (n2 - 1.0) * s2 * s2) / df_i)
                    d_raw = diff / sp
                    eff = d_raw * hedges_j(df_i)
                    v_i = (1.0 / n1 + 1.0 / n2) + (eff * eff) / (2.0 * (n1 + n2))
                else:
                    s_avg = math.sqrt(0.5 * (s1 * s1 + s2 * s2))
                    v1, v2 = s1 * s1 / n1, s2 * s2 / n2
                    df_i = ((v1 + v2) ** 2) / ((v1 * v1) / (n1 - 1.0) + (v2 * v2) / (n2 - 1.0))
                    d_raw = diff / s_avg
                    eff = d_raw * hedges_j(df_i)
                    v_i = (v1 + v2) / (s_avg * s_avg) + (eff * eff) / (2.0 * df_i)
                se_i = math.sqrt(v_i)
                ll_i = eff - z_crit * se_i
                ul_i = eff + z_crit * se_i
                p_i = float(2.0 * stats.norm.sf(abs(eff / se_i))) if se_i > 0 else float("nan")

            row: dict[str, Any] = {
                "label": labels[i],
                "effect_size": eff,
                "LL": ll_i,
                "UL": ul_i,
                "SE": se_i,
                "sample_variance": v_i,
                "reference_mean": m1,
                "reference_sd": s1,
                "reference_n": int(round(n1)),
                "comparison_mean": m2,
                "comparison_sd": s2,
                "comparison_n": int(round(n2)),
                "df": int(round(df_i)) if assume_equal_variance else float(df_i),
                "p": p_i,
            }
        else:
            # from_d: ref_means column holds bias-corrected Cohen's d
            eff = float(ref_means[i])
            if is_paired:
                assert r_i is not None
                df_i = max(n1 - 1.0, 1.0)
                v_i = (2.0 * (1.0 - r_i)) / n1 + (eff * eff) / (2.0 * n1)
            else:
                df_i = n1 + n2 - 2.0
                v_i = (1.0 / n1 + 1.0 / n2) + (eff * eff) / (2.0 * (n1 + n2))
            se_i = math.sqrt(v_i)
            ll_i = eff - z_crit * se_i
            ul_i = eff + z_crit * se_i
            p_i = float(2.0 * stats.norm.sf(abs(eff / se_i))) if se_i > 0 else float("nan")
            row = {
                "label": labels[i],
                "effect_size": eff,
                "LL": ll_i,
                "UL": ul_i,
                "SE": se_i,
                "sample_variance": v_i,
                "reference_n": int(round(n1)),
                "comparison_n": int(round(n2)),
                "df": int(round(df_i)) if assume_equal_variance else float(df_i),
                "p": p_i,
            }

        if r_i is not None:
            row["r"] = r_i
        if moderators is not None:
            row["moderator"] = moderators[i]
        yi[i] = eff
        vi[i] = v_i
        rows.append(row)

    es_title = "M_diff" if (from_raw and reported_effect_size == "mean_difference") else ("d_s" if assume_equal_variance else "d_avg")
    return yi, vi, rows, es_title


def compute_meta_r_studies(
    rs: np.ndarray,
    ns: np.ndarray,
    labels: Sequence[str],
    moderators: Sequence[str] | None,
    *,
    conf_level: float = 0.95,
) -> tuple[np.ndarray, np.ndarray, list[dict[str, Any]], str]:
    """Build study-level Fisher-z yi, vi, and table rows for `jasp_meta_r`."""
    k = int(rs.size)
    yi = np.empty(k, dtype=np.float64)
    vi = np.empty(k, dtype=np.float64)
    rows: list[dict[str, Any]] = []

    for i in range(k):
        r_i = float(rs[i])
        n_i = int(round(float(ns[i])))
        z_i = math.atanh(max(-0.999999, min(0.999999, r_i)))
        v_i = 1.0 / max(n_i - 3.0, 1.0)
        se_z = math.sqrt(v_i)
        c_info = ci_cor(r_i, n_i, conf_level=conf_level)
        df_i = max(n_i - 2, 1)
        t_i = r_i * math.sqrt(df_i / max(1.0 - r_i * r_i, 1e-12))
        p_i = float(2.0 * stats.t.sf(abs(t_i), df_i))
        yi[i] = z_i
        vi[i] = v_i
        row: dict[str, Any] = {
            "label": labels[i],
            "effect_size": r_i,
            "LL": c_info["LL"],
            "UL": c_info["UL"],
            "N": n_i,
            "z": z_i,
            "SE": se_z,
            "sample_variance": v_i,
            "t": t_i,
            "p": p_i,
        }
        if moderators is not None:
            row["moderator"] = moderators[i]
        rows.append(row)

    return yi, vi, rows, "r"


def compute_meta_proportion_studies(
    cases: np.ndarray,
    ns: np.ndarray,
    labels: Sequence[str],
    moderators: Sequence[str] | None,
    *,
    conf_level: float = 0.95,
) -> tuple[np.ndarray, np.ndarray, list[dict[str, Any]], str]:
    """Build study-level yi, vi, and table rows for `jasp_meta_proportion`."""
    k = int(cases.size)
    yi = np.empty(k, dtype=np.float64)
    vi = np.empty(k, dtype=np.float64)
    rows: list[dict[str, Any]] = []

    for i in range(k):
        c_i = float(cases[i])
        n_i = float(ns[i])
        p_info = ci_prop(c_i, n_i, conf_level=conf_level)
        yi[i] = p_info["P"]
        vi[i] = p_info["P_SE"] ** 2
        row: dict[str, Any] = {
            "label": labels[i],
            "effect_size": p_info["P"],
            "LL": p_info["P_LL"],
            "UL": p_info["P_UL"],
            "SE": p_info["P_SE"],
            "sample_variance": vi[i],
            "cases": int(round(c_i)),
            "N": int(round(n_i)),
            "P_adjusted": p_info["P_adjusted"],
        }
        if moderators is not None:
            row["moderator"] = moderators[i]
        rows.append(row)

    return yi, vi, rows, "P"


def compute_meta_pdiff_two_studies(
    ref_cases: np.ndarray,
    ref_ns: np.ndarray,
    comp_cases: np.ndarray,
    comp_ns: np.ndarray,
    labels: Sequence[str],
    moderators: Sequence[str] | None,
    *,
    reported_effect_size: str = "RD",
    conf_level: float = 0.95,
) -> tuple[np.ndarray, np.ndarray, list[dict[str, Any]], str]:
    """Build study-level yi, vi, and table rows for `jasp_meta_pdiff_two` (RD, RR, OR, AS, PETO)."""
    k = int(ref_cases.size)
    z_crit = float(stats.norm.ppf(1.0 - 0.5 * (1.0 - conf_level)))
    yi = np.empty(k, dtype=np.float64)
    vi = np.empty(k, dtype=np.float64)
    rows: list[dict[str, Any]] = []

    title_map = {
        "RD": "P_diff",
        "RR": "ln(RR)",
        "OR": "ln(OR)",
        "AS": "Arcsine RD",
        "PETO": "ln(OR)_Peto",
    }

    for i in range(k):
        c1 = float(comp_cases[i])
        n1 = float(comp_ns[i])
        nc1 = max(0.0, n1 - c1)
        c2 = float(ref_cases[i])
        n2 = float(ref_ns[i])
        nc2 = max(0.0, n2 - c2)
        p1 = c1 / n1
        p2 = c2 / n2

        if reported_effect_size == "RD":
            eff = p1 - p2
            # Standard metafor::escalc(measure="RD") binomial variance + Bonett-Price CI
            v_i = (p1 * (1.0 - p1)) / n1 + (p2 * (1.0 - p2)) / n2
            if v_i <= 0.0:
                p1a, p2a = (c1 + 0.5) / (n1 + 1.0), (c2 + 0.5) / (n2 + 1.0)
                v_i = p1a * (1.0 - p1a) / n1 + p2a * (1.0 - p2a) / n2
            se_i = math.sqrt(v_i)
            bp = ci_prop2(c1, n1, c2, n2, conf_level=conf_level)
            ll_i, ul_i = bp["LL"], bp["UL"]
        elif reported_effect_size == "RR":
            add = 0.5 if (c1 == 0 or c2 == 0) else 0.0
            a, n1a, c, n2a = c1 + add, n1 + 2.0 * add, c2 + add, n2 + 2.0 * add
            eff = math.log((a / n1a) / (c / n2a))
            v_i = (1.0 / a - 1.0 / n1a) + (1.0 / c - 1.0 / n2a)
            se_i = math.sqrt(max(v_i, 1e-12))
            ll_i, ul_i = eff - z_crit * se_i, eff + z_crit * se_i
        elif reported_effect_size == "OR":
            add = 0.5 if (c1 == 0 or nc1 == 0 or c2 == 0 or nc2 == 0) else 0.0
            a, b, c, d = c1 + add, nc1 + add, c2 + add, nc2 + add
            eff = math.log((a * d) / (b * c))
            v_i = 1.0 / a + 1.0 / b + 1.0 / c + 1.0 / d
            se_i = math.sqrt(v_i)
            ll_i, ul_i = eff - z_crit * se_i, eff + z_crit * se_i
        elif reported_effect_size == "AS":
            eff = math.asin(math.sqrt(p1)) - math.asin(math.sqrt(p2))
            v_i = 1.0 / (4.0 * n1) + 1.0 / (4.0 * n2)
            se_i = math.sqrt(v_i)
            ll_i, ul_i = eff - z_crit * se_i, eff + z_crit * se_i
        elif reported_effect_size == "PETO":
            n_tot = n1 + n2
            m_cases = c1 + c2
            m_not = nc1 + nc2
            e_val = (n1 * m_cases) / n_tot
            var_h = (n1 * n2 * m_cases * m_not) / (n_tot * n_tot * max(n_tot - 1.0, 1.0))
            eff = (c1 - e_val) / var_h if var_h > 0 else 0.0
            v_i = 1.0 / var_h if var_h > 0 else float("nan")
            se_i = math.sqrt(v_i) if math.isfinite(v_i) else float("nan")
            ll_i, ul_i = eff - z_crit * se_i, eff + z_crit * se_i
        else:
            eff = p1 - p2
            v_i = (p1 * (1.0 - p1)) / n1 + (p2 * (1.0 - p2)) / n2
            se_i = math.sqrt(max(v_i, 1e-12))
            ll_i, ul_i = eff - z_crit * se_i, eff + z_crit * se_i

        yi[i] = eff
        vi[i] = v_i
        row: dict[str, Any] = {
            "label": labels[i],
            "effect_size": eff,
            "LL": ll_i,
            "UL": ul_i,
            "SE": se_i,
            "sample_variance": v_i,
            "reference_P": p2,
            "reference_cases": int(round(c2)),
            "reference_N": int(round(n2)),
            "comparison_P": p1,
            "comparison_cases": int(round(c1)),
            "comparison_N": int(round(n1)),
        }
        if moderators is not None:
            row["moderator"] = moderators[i]
        rows.append(row)

    return yi, vi, rows, title_map.get(reported_effect_size, reported_effect_size)
