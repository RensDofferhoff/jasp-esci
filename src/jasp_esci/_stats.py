"""Exact `esci` / `statpsych` estimation-statistics computations (NumPy + SciPy)."""

from __future__ import annotations

import math
from typing import Any, Sequence

import numpy as np
from scipy import stats
from scipy.optimize import brentq


# ---------------------------------------------------------------------------
# Helpers: Hedges' J, noncentral-t CI inversion, Bonett-Price median CI
# ---------------------------------------------------------------------------

def hedges_j(df: float) -> float:
    """Exact Hedges' bias-correction factor J(df) = Gamma(df/2) / (sqrt(df/2) * Gamma((df-1)/2))."""
    if df <= 1.0 or not math.isfinite(df):
        return 1.0
    if df > 1e5:
        return 1.0 - 3.0 / (4.0 * df - 1.0)
    return math.exp(
        math.lgamma(0.5 * df)
        - 0.5 * math.log(0.5 * df)
        - math.lgamma(0.5 * (df - 1.0))
    )


def _nct_ncp_ci(t_obs: float, df: float, conf_level: float) -> tuple[float, float]:
    """Invert the noncentral-t CDF for exact (1 - alpha) CI on the noncentrality parameter."""
    alpha = 1.0 - conf_level
    tail = 0.5 * alpha
    if not (math.isfinite(t_obs) and math.isfinite(df) and df > 0.0):
        return float("nan"), float("nan")

    # Initial bracket width based on approximate SE of ncp: sqrt(1 + t^2 / (2*df))
    se_approx = math.sqrt(1.0 + (t_obs * t_obs) / max(2.0 * df, 1.0))
    z = float(stats.norm.ppf(1.0 - tail))
    span = max(8.0, 4.0 * z * se_approx)

    def _solve_lower() -> float:
        # Solve P(T(df, ncp) >= t_obs) = tail  <=> sf(t_obs, df, ncp) - tail = 0
        # As ncp decreases, sf decreases.
        lo = t_obs - span
        hi = t_obs + 2.0
        for _ in range(30):
            val = float(stats.nct.sf(t_obs, df, lo)) - tail
            if math.isfinite(val) and val <= 0.0:
                break
            lo -= span
            span_mul = max(abs(lo), 10.0)
            lo = min(lo, t_obs - 2.0 * span_mul)
        for _ in range(20):
            val = float(stats.nct.sf(t_obs, df, hi)) - tail
            if math.isfinite(val) and val >= 0.0:
                break
            hi += span
        return float(brentq(lambda nc: float(stats.nct.sf(t_obs, df, nc)) - tail, lo, hi, xtol=1e-10))

    def _solve_upper() -> float:
        # Solve P(T(df, ncp) <= t_obs) = tail  <=> cdf(t_obs, df, ncp) - tail = 0
        # As ncp increases, cdf decreases.
        lo = t_obs - 2.0
        hi = t_obs + span
        for _ in range(20):
            val = float(stats.nct.cdf(t_obs, df, lo)) - tail
            if math.isfinite(val) and val >= 0.0:
                break
            lo -= span
        for _ in range(30):
            val = float(stats.nct.cdf(t_obs, df, hi)) - tail
            if math.isfinite(val) and val <= 0.0:
                break
            hi += span
            span_mul = max(abs(hi), 10.0)
            hi = max(hi, t_obs + 2.0 * span_mul)
        return float(brentq(lambda nc: float(stats.nct.cdf(t_obs, df, nc)) - tail, lo, hi, xtol=1e-10))

    try:
        ncp_lo = _solve_lower()
        ncp_hi = _solve_upper()
        if math.isfinite(ncp_lo) and math.isfinite(ncp_hi):
            return ncp_lo, ncp_hi
    except Exception:
        pass
    # Fallback large-t asymptotic normal approximation
    return t_obs - z * se_approx, t_obs + z * se_approx


def ci_median_bonett_price(
    values: np.ndarray,
    conf_level: float = 0.95,
    *,
    order_stat_ci: bool = True,
) -> dict[str, float]:
    """Exact `statpsych::ci.median` (Bonett & Price 2002) median, SE, and CI."""
    arr = np.asarray(values, dtype=np.float64)
    arr = arr[np.isfinite(arr)]
    n = int(arr.size)
    if n == 0:
        return {
            "median": float("nan"),
            "median_SE": float("nan"),
            "median_LL": float("nan"),
            "median_UL": float("nan"),
        }
    y = np.sort(arr)
    med = float(np.median(y))
    if n < 2:
        return {
            "median": med,
            "median_SE": float("nan"),
            "median_LL": med,
            "median_UL": med,
        }
    alpha = 1.0 - conf_level
    z = float(stats.norm.ppf(1.0 - 0.5 * alpha))

    a = max(1, int(round(n / 2.0 - math.sqrt(n))))
    p_a = float(stats.binom.cdf(a - 1, n, 0.5))
    p_a = min(max(p_a, 1e-15), 0.5 - 1e-15)
    z0 = float(stats.norm.ppf(1.0 - p_a))
    se = float((y[n - a] - y[a - 1]) / (2.0 * z0)) if z0 > 0 else float("nan")

    if order_stat_ci:
        c1 = max(1, int(round((n - z * math.sqrt(n)) / 2.0)))
        ll = float(y[c1 - 1])
        ul = float(y[n - c1])
    else:
        ll = med - z * se
        ul = med + z * se

    return {
        "median": med,
        "median_SE": se,
        "median_LL": ll,
        "median_UL": ul,
    }


def describe_vector(
    values: np.ndarray,
    *,
    name: str,
    conf_level: float = 0.95,
    missing: int = 0,
    order_stat_median_ci: bool = True,
) -> dict[str, Any]:
    """Full single-vector descriptive statistics matching `esci::estimate_magnitude`."""
    arr = np.asarray(values, dtype=np.float64)
    arr = arr[np.isfinite(arr)]
    n = int(arr.size)
    if n == 0:
        return {
            "outcome_variable_name": name,
            "mean": float("nan"),
            "mean_LL": float("nan"),
            "mean_UL": float("nan"),
            "moe": float("nan"),
            "mean_SE": float("nan"),
            "median": float("nan"),
            "median_LL": float("nan"),
            "median_UL": float("nan"),
            "median_SE": float("nan"),
            "sd": float("nan"),
            "min": float("nan"),
            "max": float("nan"),
            "q1": float("nan"),
            "q3": float("nan"),
            "n": 0,
            "missing": int(missing),
            "df": 0,
            "t_multiplier": float("nan"),
            "s_component": float("nan"),
            "n_component": float("nan"),
        }

    mean_val = float(np.mean(arr))
    sd_val = float(np.std(arr, ddof=1)) if n > 1 else float("nan")
    df = max(n - 1, 0)
    se = sd_val / math.sqrt(n) if n > 1 else float("nan")
    alpha = 1.0 - conf_level
    t_mult = float(stats.t.ppf(1.0 - 0.5 * alpha, df)) if df >= 1 else float("nan")
    moe = t_mult * se if math.isfinite(t_mult) and math.isfinite(se) else float("nan")

    med_info = ci_median_bonett_price(arr, conf_level=conf_level, order_stat_ci=order_stat_median_ci)
    q1 = float(np.quantile(arr, 0.25, method="linear"))
    q3 = float(np.quantile(arr, 0.75, method="linear"))

    return {
        "outcome_variable_name": name,
        "mean": mean_val,
        "mean_LL": mean_val - moe,
        "mean_UL": mean_val + moe,
        "moe": moe,
        "mean_SE": se,
        "median": med_info["median"],
        "median_LL": med_info["median_LL"],
        "median_UL": med_info["median_UL"],
        "median_SE": med_info["median_SE"],
        "sd": sd_val,
        "min": float(np.min(arr)),
        "max": float(np.max(arr)),
        "q1": q1,
        "q3": q3,
        "n": n,
        "missing": int(missing),
        "df": df,
        "t_multiplier": t_mult,
        "s_component": sd_val,
        "n_component": 1.0 / math.sqrt(n),
    }


def describe_summary_one(
    mean: float,
    sd: float,
    n: int,
    *,
    name: str,
    conf_level: float = 0.95,
) -> dict[str, Any]:
    """Single-group summary descriptive statistics."""
    df = max(int(n) - 1, 1)
    se = sd / math.sqrt(n)
    alpha = 1.0 - conf_level
    t_mult = float(stats.t.ppf(1.0 - 0.5 * alpha, df))
    moe = t_mult * se
    return {
        "outcome_variable_name": name,
        "mean": float(mean),
        "mean_LL": float(mean - moe),
        "mean_UL": float(mean + moe),
        "moe": float(moe),
        "mean_SE": float(se),
        "median": None,
        "median_LL": None,
        "median_UL": None,
        "median_SE": None,
        "sd": float(sd),
        "min": None,
        "max": None,
        "q1": None,
        "q3": None,
        "n": int(n),
        "missing": 0,
        "df": int(df),
        "t_multiplier": t_mult,
        "s_component": float(sd),
        "n_component": 1.0 / math.sqrt(n),
    }


# ---------------------------------------------------------------------------
# Standardized Mean Differences (One-group, Independent Contrast, Paired)
# ---------------------------------------------------------------------------

def smd_one_group(
    mean: float,
    sd: float,
    n: int,
    *,
    reference_mean: float = 0.0,
    conf_level: float = 0.95,
    effect_label: str = "",
) -> dict[str, Any]:
    """One-group Cohen's d_1 (unbiased via exact Hedges' J) with noncentral-t CI."""
    df = int(n) - 1
    num = float(mean - reference_mean)
    den = float(sd)
    if den <= 0.0 or df < 1:
        return {
            "effect": effect_label,
            "mean": float(mean),
            "reference_value": float(reference_mean),
            "numerator": num,
            "denominator": den,
            "effect_size": float("nan"),
            "LL": float("nan"),
            "UL": float("nan"),
            "SE": float("nan"),
            "df": df,
            "d_biased": float("nan"),
        }
    d_biased = num / den
    j_val = hedges_j(df)
    d_unbiased = d_biased * j_val
    scale = 1.0 / math.sqrt(n)
    t_u = d_unbiased / scale
    ncp_lo, ncp_hi = _nct_ncp_ci(t_u, df, conf_level)
    ll = ncp_lo * scale
    ul = ncp_hi * scale
    z = float(stats.norm.ppf(1.0 - 0.5 * (1.0 - conf_level)))
    se = (ul - ll) / (2.0 * z) if (math.isfinite(ll) and math.isfinite(ul)) else math.sqrt(d_unbiased**2 / (2.0 * df) + 1.0 / n)
    return {
        "effect": effect_label,
        "mean": float(mean),
        "reference_value": float(reference_mean),
        "numerator": num,
        "denominator": den,
        "effect_size": d_unbiased,
        "LL": ll,
        "UL": ul,
        "SE": se,
        "df": df,
        "d_biased": d_biased,
    }


def _safe_exp(x: float) -> float:
    """Overflow/underflow-safe scalar exponential matching IEEE / R `exp()` semantics."""
    if math.isnan(x):
        return float("nan")
    if x > 709.782712893384:
        return float("inf")
    if x < -745.1332191019412:
        return 0.0
    return math.exp(x)


def _welch_df_scaled(se_terms: np.ndarray, dfs: np.ndarray) -> float:
    """Scale-invariant Welch-Satterthwaite df from per-group SEs (`|c_j| * s_j / sqrt(n_j)`)."""
    s_abs = np.abs(np.asarray(se_terms, dtype=np.float64))
    m = float(np.max(s_abs)) if s_abs.size > 0 else 0.0
    if m <= 0.0 or not math.isfinite(m):
        return float("nan")
    r2 = (s_abs / m) ** 2
    denom = float(np.sum((r2**2) / np.maximum(dfs, 1.0)))
    return float((float(np.sum(r2)) ** 2) / denom) if denom > 0.0 else float("nan")


def contrast_means(
    means: Sequence[float],
    sds: Sequence[float],
    ns: Sequence[int],
    weights: Sequence[float],
    *,
    conf_level: float = 0.95,
    assume_equal_variance: bool = True,
) -> dict[str, float]:
    """Linear contrast of independent group means (equal-variance pooled or Welch)."""
    m = np.asarray(means, dtype=np.float64)
    s = np.asarray(sds, dtype=np.float64)
    n = np.asarray(ns, dtype=np.float64)
    c = np.asarray(weights, dtype=np.float64)
    est = float(np.sum(c * m))
    alpha = 1.0 - conf_level

    if assume_equal_variance:
        df = float(np.sum(n - 1.0))
        if df > 0:
            s_max = float(np.max(np.abs(s))) if s.size > 0 else 0.0
            sp = s_max * math.sqrt(float(np.sum((n - 1.0) * ((s / s_max) ** 2)) / df)) if s_max > 0.0 else 0.0
        else:
            sp = float("nan")
        n_comp = math.sqrt(float(np.sum((c**2) / n)))
        se = sp * n_comp
        t_mult = float(stats.t.ppf(1.0 - 0.5 * alpha, df)) if df > 0 else float("nan")
        moe = t_mult * se
        return {
            "effect_size": est,
            "LL": est - moe,
            "UL": est + moe,
            "moe": moe,
            "SE": se,
            "df": df,
            "t_multiplier": t_mult,
            "s_component": sp,
            "n_component": n_comp,
            "s_pooled": sp,
        }

    # Welch-Satterthwaite unequal variances (scale-invariant against overflow/underflow)
    sj = np.abs(c) * np.abs(s) / np.sqrt(n)
    s_max = float(np.max(sj)) if sj.size > 0 else 0.0
    se = s_max * math.sqrt(float(np.sum((sj / s_max) ** 2))) if s_max > 0.0 else 0.0
    df = _welch_df_scaled(sj, n - 1.0)
    t_mult = float(stats.t.ppf(1.0 - 0.5 * alpha, df)) if (math.isfinite(df) and df > 0) else float("nan")
    moe = t_mult * se
    return {
        "effect_size": est,
        "LL": est - moe,
        "UL": est + moe,
        "moe": moe,
        "SE": se,
        "df": df,
        "t_multiplier": t_mult,
        "s_component": None,
        "n_component": None,
        "s_pooled": None,
    }


def smd_independent_contrast(
    means: Sequence[float],
    sds: Sequence[float],
    ns: Sequence[int],
    weights: Sequence[float],
    *,
    conf_level: float = 0.95,
    assume_equal_variance: bool = True,
    effect_label: str = "",
    outcome_name: str = "",
) -> dict[str, Any]:
    """Standardized linear contrast of independent group means (Bonett 2008 / exact nct)."""
    m = np.asarray(means, dtype=np.float64)
    s = np.asarray(sds, dtype=np.float64)
    n = np.asarray(ns, dtype=np.float64)
    c = np.asarray(weights, dtype=np.float64)
    num = float(np.sum(c * m))
    z = float(stats.norm.ppf(1.0 - 0.5 * (1.0 - conf_level)))

    if assume_equal_variance:
        df = float(np.sum(n - 1.0))
        if df > 0:
            s_max = float(np.max(np.abs(s))) if s.size > 0 else 0.0
            sp = s_max * math.sqrt(float(np.sum((n - 1.0) * ((s / s_max) ** 2)) / df)) if s_max > 0.0 else 0.0
        else:
            sp = float("nan")
        se_scale = math.sqrt(float(np.sum((c**2) / n)))
        if not (math.isfinite(sp) and sp > 0.0 and df > 0):
            return {
                "outcome_variable_name": outcome_name,
                "effect": effect_label,
                "numerator": num,
                "denominator": sp,
                "effect_size": float("nan"),
                "LL": float("nan"),
                "UL": float("nan"),
                "SE": float("nan"),
                "df": int(round(df)) if math.isfinite(df) else None,
                "d_biased": float("nan"),
                "denominator_name": "s_p",
                "effect_size_name": "d_s",
            }
        d_biased = num / sp
        j_val = hedges_j(df)
        d_unbiased = d_biased * j_val
        t_u = d_unbiased / se_scale
        ncp_lo, ncp_hi = _nct_ncp_ci(t_u, df, conf_level)
        ll = ncp_lo * se_scale
        ul = ncp_hi * se_scale
        se = (ul - ll) / (2.0 * z) if (math.isfinite(ll) and math.isfinite(ul)) else math.sqrt(d_unbiased**2 / (2.0 * df) + se_scale**2)
        return {
            "outcome_variable_name": outcome_name,
            "effect": effect_label,
            "numerator": num,
            "denominator": sp,
            "effect_size": d_unbiased,
            "LL": ll,
            "UL": ul,
            "SE": se,
            "df": int(round(df)),
            "d_biased": d_biased,
            "denominator_name": "s_p",
            "effect_size_name": "d_s",
        }

    # Unequal variances: Bonett (2008) s_avg over active groups (c_j != 0)
    active = np.abs(c) > 0
    s_act = s[active] if np.any(active) else s
    n_act = n[active] if np.any(active) else n
    k_act = int(s_act.size)
    s_act_max = float(np.max(np.abs(s_act))) if s_act.size > 0 else 0.0
    s_avg = s_act_max * math.sqrt(float(np.mean((s_act / s_act_max) ** 2))) if s_act_max > 0.0 else 0.0
    if not (math.isfinite(s_avg) and s_avg > 0.0):
        return {
            "outcome_variable_name": outcome_name,
            "effect": effect_label,
            "numerator": num,
            "denominator": s_avg,
            "effect_size": float("nan"),
            "LL": float("nan"),
            "UL": float("nan"),
            "SE": float("nan"),
            "df": None,
            "d_biased": float("nan"),
            "denominator_name": "s_avg",
            "effect_size_name": "d_avg",
        }
    d_biased = num / s_avg
    # Welch df for the unstandardized contrast (scale-invariant)
    sj = np.abs(c) * np.abs(s) / np.sqrt(n)
    df_w = _welch_df_scaled(sj, n - 1.0)
    if not math.isfinite(df_w):
        df_w = float(np.sum(n_act - 1.0))
    # Bonett (2008) exact bias correction & variance for d_avg (scale-invariant)
    j_val = hedges_j(df_w) if df_w > 1.0 else 1.0
    d_unbiased = d_biased * j_val
    s_act_rel = s_act / s_avg
    s_rel = s / s_avg
    v_den = float(np.sum((s_act_rel**4) / np.maximum(n_act - 1.0, 1.0))) / (2.0 * (k_act**2))
    var_sum_rel = float(np.sum((c**2) * (s_rel**2) / n))
    se = math.sqrt(max(0.0, (d_biased**2) * v_den + var_sum_rel))
    ll = d_unbiased - z * se
    ul = d_unbiased + z * se
    return {
        "outcome_variable_name": outcome_name,
        "effect": effect_label,
        "numerator": num,
        "denominator": s_avg,
        "effect_size": d_unbiased,
        "LL": ll,
        "UL": ul,
        "SE": se,
        "df": float(df_w),
        "d_biased": d_biased,
        "denominator_name": "s_avg",
        "effect_size_name": "d_avg",
    }


def smd_paired(
    m_ref: float,
    sd_ref: float,
    m_comp: float,
    sd_comp: float,
    n: int,
    r: float,
    *,
    conf_level: float = 0.95,
    effect_label: str = "",
) -> dict[str, Any]:
    """Paired-samples Cohen's d_avg with Bonett (2008) / `statpsych::ci.stdmean.ps` CI."""
    df = int(n) - 1
    num = float(m_comp - m_ref)
    s_avg = math.hypot(sd_ref, sd_comp) / math.sqrt(2.0)
    if s_avg <= 0.0 or not math.isfinite(s_avg) or df < 2:
        return {
            "effect": effect_label,
            "numerator": num,
            "denominator": s_avg,
            "effect_size": float("nan"),
            "LL": float("nan"),
            "UL": float("nan"),
            "SE": float("nan"),
            "df": df,
            "d_biased": float("nan"),
            "denominator_name": "s_avg",
            "effect_size_name": "d_avg",
        }
    d_raw = num / s_avg
    adj = math.sqrt((n - 2.0) / (n - 1.0))
    d_unbiased = d_raw * adj
    a = sd_ref / s_avg
    b = sd_comp / s_avg
    a2 = a * a
    b2 = b * b
    vd_rel = max(0.0, a2 + b2 - 2.0 * r * a * b)
    se = math.sqrt(
        max(
            0.0,
            (d_raw**2) * (a2**2 + b2**2 + 2.0 * (r**2) * a2 * b2) / (8.0 * df)
            + vd_rel / df,
        )
    )
    z = float(stats.norm.ppf(1.0 - 0.5 * (1.0 - conf_level)))
    ll = d_raw - z * se
    ul = d_raw + z * se
    return {
        "effect": effect_label,
        "numerator": num,
        "denominator": s_avg,
        "effect_size": d_unbiased,
        "LL": ll,
        "UL": ul,
        "SE": se,
        "df": df,
        "d_biased": d_raw,
        "denominator_name": "s_avg",
        "effect_size_name": "d_avg",
    }


def contrast_medians_independent(
    groups: Sequence[np.ndarray],
    weights: Sequence[float],
    *,
    conf_level: float = 0.95,
) -> dict[str, float]:
    """Linear contrast of independent group medians (Bonett & Price 2002)."""
    meds = []
    ses = []
    for g in groups:
        info = ci_median_bonett_price(g, conf_level=conf_level, order_stat_ci=False)
        meds.append(info["median"])
        ses.append(info["median_SE"])
    c = np.asarray(weights, dtype=np.float64)
    m = np.asarray(meds, dtype=np.float64)
    s = np.asarray(ses, dtype=np.float64)
    est = float(np.sum(c * m))
    se = math.sqrt(float(np.sum((c**2) * (s**2))))
    z = float(stats.norm.ppf(1.0 - 0.5 * (1.0 - conf_level)))
    return {
        "effect_size": est,
        "LL": est - z * se,
        "UL": est + z * se,
        "SE": se,
    }


def median_diff_paired(
    y_ref: np.ndarray,
    y_comp: np.ndarray,
    *,
    conf_level: float = 0.95,
) -> dict[str, Any]:
    """Paired median difference (Bonett & Price 2020 / `statpsych::ci.median.ps`)."""
    a = np.asarray(y_ref, dtype=np.float64)
    b = np.asarray(y_comp, dtype=np.float64)
    mask = np.isfinite(a) & np.isfinite(b)
    a, b = a[mask], b[mask]
    info_ref = ci_median_bonett_price(a, conf_level=conf_level, order_stat_ci=True)
    info_comp = ci_median_bonett_price(b, conf_level=conf_level, order_stat_ci=True)
    m_ref, se_ref = info_ref["median"], info_ref["median_SE"]
    m_comp, se_comp = info_comp["median"], info_comp["median_SE"]
    n = int(a.size)
    # Covariance between paired medians via concordant indicators (Bonett & Price 2020)
    if n >= 2:
        p11 = float(np.mean((a > m_ref) & (b > m_comp)))
        cov_term = max(-1.0, min(1.0, 4.0 * p11 - 1.0))
        se_diff = math.sqrt(max(0.0, se_ref**2 + se_comp**2 - 2.0 * cov_term * se_ref * se_comp))
    else:
        se_diff = float("nan")
    diff = m_comp - m_ref
    z = float(stats.norm.ppf(1.0 - 0.5 * (1.0 - conf_level)))
    return {
        "ref": info_ref,
        "comp": info_comp,
        "diff": {
            "effect_size": diff,
            "LL": diff - z * se_diff,
            "UL": diff + z * se_diff,
            "SE": se_diff,
        },
    }


# ---------------------------------------------------------------------------
# Ratios of Means & Medians (Bonett & Price 2020)
# ---------------------------------------------------------------------------

def ratio_means_independent(
    m_comp: float,
    sd_comp: float,
    n_comp: int,
    m_ref: float,
    sd_ref: float,
    n_ref: int,
    *,
    conf_level: float = 0.95,
) -> dict[str, float]:
    """Bonett & Price (2020) CI for ratio of two independent means."""
    if m_comp <= 0.0 or m_ref <= 0.0 or n_comp < 2 or n_ref < 2:
        return {
            "comparison_mean": float(m_comp),
            "reference_mean": float(m_ref),
            "effect_size": float("nan"),
            "LL": float("nan"),
            "UL": float("nan"),
        }
    ratio = m_comp / m_ref
    s1_rel = (sd_comp / m_comp) / math.sqrt(n_comp)
    s2_rel = (sd_ref / m_ref) / math.sqrt(n_ref)
    se_log = math.hypot(s1_rel, s2_rel)
    df = _welch_df_scaled(np.array([s1_rel, s2_rel]), np.array([n_comp - 1.0, n_ref - 1.0]))
    if not math.isfinite(df):
        df = float(n_comp + n_ref - 2)
    t_mult = float(stats.t.ppf(1.0 - 0.5 * (1.0 - conf_level), df))
    log_r = math.log(ratio)
    return {
        "comparison_mean": float(m_comp),
        "reference_mean": float(m_ref),
        "effect_size": ratio,
        "LL": _safe_exp(log_r - t_mult * se_log),
        "UL": _safe_exp(log_r + t_mult * se_log),
    }


def ratio_means_paired(
    y_comp: np.ndarray,
    y_ref: np.ndarray,
    *,
    conf_level: float = 0.95,
) -> dict[str, float]:
    """Bonett & Price (2020) CI for ratio of two paired means."""
    a = np.asarray(y_comp, dtype=np.float64)
    b = np.asarray(y_ref, dtype=np.float64)
    mask = np.isfinite(a) & np.isfinite(b)
    a, b = a[mask], b[mask]
    n = int(a.size)
    if n < 2:
        return {
            "comparison_mean": float("nan"),
            "reference_mean": float("nan"),
            "effect_size": float("nan"),
            "LL": float("nan"),
            "UL": float("nan"),
        }
    m1 = float(np.mean(a))
    m2 = float(np.mean(b))
    if m1 <= 0.0 or m2 <= 0.0:
        return {
            "comparison_mean": m1,
            "reference_mean": m2,
            "effect_size": float("nan"),
            "LL": float("nan"),
            "UL": float("nan"),
        }
    s1 = float(np.std(a, ddof=1))
    s2 = float(np.std(b, ddof=1))
    a_rel = (a - m1) / m1
    b_rel = (b - m2) / m2
    cov_rel = float(np.sum(a_rel * b_rel) / (n - 1))
    v1 = (s1 / m1) ** 2 / n
    v2 = (s2 / m2) ** 2 / n
    v12 = cov_rel / n
    se_log = math.sqrt(max(0.0, v1 + v2 - 2.0 * v12))
    t_mult = float(stats.t.ppf(1.0 - 0.5 * (1.0 - conf_level), n - 1))
    ratio = m1 / m2
    log_r = math.log(ratio)
    return {
        "comparison_mean": m1,
        "reference_mean": m2,
        "effect_size": ratio,
        "LL": _safe_exp(log_r - t_mult * se_log),
        "UL": _safe_exp(log_r + t_mult * se_log),
    }


def ratio_medians_independent(
    y_comp: np.ndarray,
    y_ref: np.ndarray,
    *,
    conf_level: float = 0.95,
) -> dict[str, float]:
    """Bonett & Price (2020) CI for ratio of two independent medians."""
    c_info = ci_median_bonett_price(y_comp, conf_level=conf_level, order_stat_ci=False)
    r_info = ci_median_bonett_price(y_ref, conf_level=conf_level, order_stat_ci=False)
    m1, se1 = c_info["median"], c_info["median_SE"]
    m2, se2 = r_info["median"], r_info["median_SE"]
    if m1 <= 0.0 or m2 <= 0.0:
        return {
            "comparison_median": m1,
            "reference_median": m2,
            "effect_size": float("nan"),
            "LL": float("nan"),
            "UL": float("nan"),
        }
    se_log = math.sqrt((se1 / m1) ** 2 + (se2 / m2) ** 2)
    z = float(stats.norm.ppf(1.0 - 0.5 * (1.0 - conf_level)))
    ratio = m1 / m2
    log_r = math.log(ratio)
    return {
        "comparison_median": m1,
        "reference_median": m2,
        "effect_size": ratio,
        "LL": _safe_exp(log_r - z * se_log),
        "UL": _safe_exp(log_r + z * se_log),
    }


def ratio_medians_paired(
    y_comp: np.ndarray,
    y_ref: np.ndarray,
    *,
    conf_level: float = 0.95,
) -> dict[str, float]:
    """Bonett & Price (2020) CI for ratio of two paired medians."""
    a = np.asarray(y_comp, dtype=np.float64)
    b = np.asarray(y_ref, dtype=np.float64)
    mask = np.isfinite(a) & np.isfinite(b)
    a, b = a[mask], b[mask]
    c_info = ci_median_bonett_price(a, conf_level=conf_level, order_stat_ci=False)
    r_info = ci_median_bonett_price(b, conf_level=conf_level, order_stat_ci=False)
    m1, se1 = c_info["median"], c_info["median_SE"]
    m2, se2 = r_info["median"], r_info["median_SE"]
    if m1 <= 0.0 or m2 <= 0.0 or a.size < 2:
        return {
            "comparison_median": m1,
            "reference_median": m2,
            "effect_size": float("nan"),
            "LL": float("nan"),
            "UL": float("nan"),
        }
    p11 = float(np.mean((a > m1) & (b > m2)))
    cov_corr = max(-1.0, min(1.0, 4.0 * p11 - 1.0))
    se_log = math.sqrt(max(0.0, (se1 / m1) ** 2 + (se2 / m2) ** 2 - 2.0 * cov_corr * (se1 / m1) * (se2 / m2)))
    z = float(stats.norm.ppf(1.0 - 0.5 * (1.0 - conf_level)))
    ratio = m1 / m2
    log_r = math.log(ratio)
    return {
        "comparison_median": m1,
        "reference_median": m2,
        "effect_size": ratio,
        "LL": _safe_exp(log_r - z * se_log),
        "UL": _safe_exp(log_r + z * se_log),
    }


# ---------------------------------------------------------------------------
# Correlations & Simple Linear Regression (`statpsych::ci.cor`, Zou 2007)
# ---------------------------------------------------------------------------

def ci_cor(
    r: float,
    n: int,
    *,
    conf_level: float = 0.95,
    null_r: float = 0.0,
) -> dict[str, float]:
    """Exact `statpsych::ci.cor` Fisher-z CI with `-r / (2*(n-1))` bias adjustment."""
    n_int = int(n)
    df = n_int - 2
    if n_int <= 3 or not (-1.0 < r < 1.0):
        return {
            "effect_size": float(r),
            "LL": float("nan"),
            "UL": float("nan"),
            "SE": float("nan"),
            "n": n_int,
            "df": df,
            "p": float("nan"),
        }
    z = float(stats.norm.ppf(1.0 - 0.5 * (1.0 - conf_level)))
    zr = math.atanh(r)
    adj = r / (2.0 * (n_int - 1.0))
    se_z = 1.0 / math.sqrt(n_int - 3.0)
    ll = math.tanh(zr - adj - z * se_z)
    ul = math.tanh(zr - adj + z * se_z)
    se_r = (1.0 - r * r) / math.sqrt(n_int - 1.0)
    z_null = math.atanh(null_r) if (-1.0 < null_r < 1.0) else 0.0
    p_val = float(2.0 * stats.norm.sf(abs(zr - z_null) / se_z))
    return {
        "effect_size": float(r),
        "LL": ll,
        "UL": ul,
        "SE": se_r,
        "n": n_int,
        "df": df,
        "p": p_val,
    }


def ci_cor2(
    r_comp: float,
    n_comp: int,
    r_ref: float,
    n_ref: int,
    *,
    conf_level: float = 0.95,
) -> dict[str, Any]:
    """Zou (2007) MOVER CI and Fisher-z test for difference of two independent correlations."""
    c_res = ci_cor(r_comp, n_comp, conf_level=conf_level)
    r_res = ci_cor(r_ref, n_ref, conf_level=conf_level)
    diff = float(r_comp - r_ref)
    if not (math.isfinite(c_res["LL"]) and math.isfinite(r_res["LL"])):
        return {
            "comp": c_res,
            "ref": r_res,
            "diff": {"effect_size": diff, "LL": float("nan"), "UL": float("nan"), "p": float("nan")},
        }
    ll = diff - math.sqrt((r_comp - c_res["LL"]) ** 2 + (r_res["UL"] - r_ref) ** 2)
    ul = diff + math.sqrt((c_res["UL"] - r_comp) ** 2 + (r_ref - r_res["LL"]) ** 2)
    se_z_diff = math.sqrt(1.0 / (n_comp - 3.0) + 1.0 / (n_ref - 3.0))
    z_stat = (math.atanh(r_comp) - math.atanh(r_ref)) / se_z_diff
    p_val = float(2.0 * stats.norm.sf(abs(z_stat)))
    return {
        "comp": c_res,
        "ref": r_res,
        "diff": {
            "effect_size": diff,
            "LL": max(-2.0, ll),
            "UL": min(2.0, ul),
            "z": z_stat,
            "p": p_val,
        },
    }


def ols_simple_regression(
    x: np.ndarray,
    y: np.ndarray,
    *,
    conf_level: float = 0.95,
) -> dict[str, Any]:
    """Simple OLS regression Y = a + b*X with CIs, residual SD s_{Y.X}, and prediction helpers."""
    xa = np.asarray(x, dtype=np.float64)
    ya = np.asarray(y, dtype=np.float64)
    mask = np.isfinite(xa) & np.isfinite(ya)
    xa, ya = xa[mask], ya[mask]
    n = int(xa.size)
    if n < 3:
        return {"valid": False, "n": n}
    x_bar = float(np.mean(xa))
    y_bar = float(np.mean(ya))
    sxx = float(np.sum((xa - x_bar) ** 2))
    sxy = float(np.sum((xa - x_bar) * (ya - y_bar)))
    if sxx <= 0.0:
        return {"valid": False, "n": n}
    b = sxy / sxx
    a = y_bar - b * x_bar
    y_hat = a + b * xa
    resid = ya - y_hat
    df = n - 2
    sse = float(np.sum(resid**2))
    syx = math.sqrt(sse / df)
    t_crit = float(stats.t.ppf(1.0 - 0.5 * (1.0 - conf_level), df))
    se_b = syx / math.sqrt(sxx)
    se_a = syx * math.sqrt(1.0 / n + (x_bar**2) / sxx)
    return {
        "valid": True,
        "n": n,
        "df": df,
        "x_mean": x_bar,
        "y_mean": y_bar,
        "sxx": sxx,
        "intercept": a,
        "intercept_SE": se_a,
        "intercept_LL": a - t_crit * se_a,
        "intercept_UL": a + t_crit * se_a,
        "slope": b,
        "slope_SE": se_b,
        "slope_LL": b - t_crit * se_b,
        "slope_UL": b + t_crit * se_b,
        "syx": syx,
        "t_crit": t_crit,
        "y_hat": y_hat,
        "residuals": resid,
    }


def ols_predict_at(reg: dict[str, Any], x_new: float | np.ndarray) -> dict[str, Any]:
    """Compute fitted value, mean-response CI, and single-observation PI at x_new."""
    x_arr = np.asarray(x_new, dtype=np.float64)
    y_hat = reg["intercept"] + reg["slope"] * x_arr
    leverage = 1.0 / reg["n"] + ((x_arr - reg["x_mean"]) ** 2) / reg["sxx"]
    se_ci = reg["syx"] * np.sqrt(leverage)
    se_pi = reg["syx"] * np.sqrt(1.0 + leverage)
    t_crit = reg["t_crit"]
    return {
        "y_hat": y_hat,
        "ci_ll": y_hat - t_crit * se_ci,
        "ci_ul": y_hat + t_crit * se_ci,
        "pi_ll": y_hat - t_crit * se_pi,
        "pi_ul": y_hat + t_crit * se_pi,
    }


# ---------------------------------------------------------------------------
# Proportions (`statpsych::ci.prop`, `ci.prop2`, `ci.prop.ps`, OR, phi, chi2)
# ---------------------------------------------------------------------------

def ci_prop(cases: int | float, n: int | float, *, conf_level: float = 0.95) -> dict[str, float]:
    """Exact `statpsych::ci.prop` (Agresti-Coull / Price-Bonett `+2 / +4` CI)."""
    c = float(cases)
    n_f = float(n)
    if n_f <= 0.0:
        return {"P": float("nan"), "P_LL": float("nan"), "P_UL": float("nan"), "P_SE": float("nan"), "P_adjusted": float("nan")}
    p = c / n_f
    p_adj = (c + 2.0) / (n_f + 4.0)
    se = math.sqrt(p_adj * (1.0 - p_adj) / (n_f + 4.0))
    z = float(stats.norm.ppf(1.0 - 0.5 * (1.0 - conf_level)))
    return {
        "P": p,
        "P_LL": max(0.0, p_adj - z * se),
        "P_UL": min(1.0, p_adj + z * se),
        "P_SE": se,
        "P_adjusted": p_adj,
    }


def ci_prop2(
    cases_comp: int | float,
    n_comp: int | float,
    cases_ref: int | float,
    n_ref: int | float,
    *,
    conf_level: float = 0.95,
) -> dict[str, float]:
    """Exact `statpsych::ci.prop2` (Bonett & Price 2012 `+1 / +2` per group)."""
    c1, n1 = float(cases_comp), float(n_comp)
    c2, n2 = float(cases_ref), float(n_ref)
    if n1 <= 0.0 or n2 <= 0.0:
        return {"effect_size": float("nan"), "LL": float("nan"), "UL": float("nan"), "SE": float("nan"), "effect_size_adjusted": float("nan")}
    p1 = c1 / n1
    p2 = c2 / n2
    p1_adj = (c1 + 1.0) / (n1 + 2.0)
    p2_adj = (c2 + 1.0) / (n2 + 2.0)
    diff = p1 - p2
    diff_adj = p1_adj - p2_adj
    se = math.sqrt(p1_adj * (1.0 - p1_adj) / (n1 + 2.0) + p2_adj * (1.0 - p2_adj) / (n2 + 2.0))
    z = float(stats.norm.ppf(1.0 - 0.5 * (1.0 - conf_level)))
    return {
        "effect_size": diff,
        "LL": max(-1.0, diff_adj - z * se),
        "UL": min(1.0, diff_adj + z * se),
        "SE": se,
        "effect_size_adjusted": diff_adj,
    }


def ci_prop_paired(
    cases_consistent: int,
    cases_inconsistent: int,
    not_cases_inconsistent: int,
    not_cases_consistent: int,
    *,
    conf_level: float = 0.95,
) -> dict[str, Any]:
    """Exact `statpsych::ci.prop.ps` (Bonett & Price 2012) for paired proportions.

    Cell convention matching `jaspEsci` QML:
    - `cases_consistent` (f11): Case in Reference AND Case in Comparison
    - `cases_inconsistent` (f10): Case in Reference AND Not-Case in Comparison
    - `not_cases_inconsistent` (f01): Not-Case in Reference AND Case in Comparison
    - `not_cases_consistent` (f00): Not-Case in Reference AND Not-Case in Comparison
    """
    f11 = int(cases_consistent)
    f10 = int(cases_inconsistent)
    f01 = int(not_cases_inconsistent)
    f00 = int(not_cases_consistent)
    n = f11 + f10 + f01 + f00
    c_ref = f11 + f10
    c_comp = f11 + f01
    ref_ci = ci_prop(c_ref, n, conf_level=conf_level)
    comp_ci = ci_prop(c_comp, n, conf_level=conf_level)
    if n <= 0:
        return {
            "n": 0,
            "ref_cases": 0,
            "comp_cases": 0,
            "ref": ref_ci,
            "comp": comp_ci,
            "diff": {"effect_size": float("nan"), "LL": float("nan"), "UL": float("nan"), "SE": float("nan"), "effect_size_adjusted": float("nan")},
        }
    p01 = (f01 + 1.0) / (n + 2.0)
    p10 = (f10 + 1.0) / (n + 2.0)
    diff = (c_comp - c_ref) / float(n)
    diff_adj = p01 - p10
    se = math.sqrt(max(0.0, (p01 + p10 - (p01 - p10) ** 2) / (n + 2.0)))
    z = float(stats.norm.ppf(1.0 - 0.5 * (1.0 - conf_level)))
    return {
        "n": n,
        "ref_cases": c_ref,
        "comp_cases": c_comp,
        "ref": ref_ci,
        "comp": comp_ci,
        "diff": {
            "effect_size": diff,
            "LL": max(-1.0, diff_adj - z * se),
            "UL": min(1.0, diff_adj + z * se),
            "SE": se,
            "effect_size_adjusted": diff_adj,
        },
    }


def ci_odds_ratio(
    c_comp: int | float,
    nc_comp: int | float,
    c_ref: int | float,
    nc_ref: int | float,
    *,
    conf_level: float = 0.95,
) -> dict[str, float]:
    """Haldane-Anscombe (+0.5) Odds Ratio & log-normal CI (`statpsych::ci.oddsratio`)."""
    a = float(c_comp) + 0.5
    b = float(nc_comp) + 0.5
    c = float(c_ref) + 0.5
    d = float(nc_ref) + 0.5
    or_val = (a * d) / (b * c)
    se_log = math.sqrt(1.0 / a + 1.0 / b + 1.0 / c + 1.0 / d)
    z = float(stats.norm.ppf(1.0 - 0.5 * (1.0 - conf_level)))
    log_or = math.log(or_val)
    return {
        "effect_size": or_val,
        "LL": _safe_exp(log_or - z * se_log),
        "UL": _safe_exp(log_or + z * se_log),
    }


def ci_phi_2x2(
    f00: int | float,
    f01: int | float,
    f10: int | float,
    f11: int | float,
    *,
    conf_level: float = 0.95,
) -> dict[str, float]:
    """2x2 Phi correlation coefficient with Bishop-Fienberg-Holland SE and Fisher-z CI."""
    n = float(f00 + f01 + f10 + f11)
    if n <= 0.0:
        return {"effect_size": float("nan"), "LL": float("nan"), "UL": float("nan"), "SE": float("nan")}
    p00, p01, p10, p11 = f00 / n, f01 / n, f10 / n, f11 / n
    p0x, p1x = p00 + p01, p10 + p11
    px0, px1 = p00 + p10, p01 + p11
    denom = math.sqrt(p0x * p1x * px0 * px1)
    if denom <= 0.0:
        return {"effect_size": float("nan"), "LL": float("nan"), "UL": float("nan"), "SE": float("nan")}
    phi = (p00 * p11 - p01 * p10) / denom
    phi = max(-0.999999, min(0.999999, phi))
    v1 = 1.0 - phi * phi
    v2 = phi + 0.5 * (phi**3)
    v3 = (p0x - p1x) * (px0 - px1) / denom
    v4 = 0.75 * (phi**2) * (((p0x - p1x) ** 2) / (p0x * p1x) + ((px0 - px1) ** 2) / (px0 * px1))
    var_phi = max(1e-12, (v1 + v2 * v3 + v4) / n)
    se_phi = math.sqrt(var_phi)
    zr = math.atanh(phi)
    se_z = se_phi / (1.0 - phi * phi)
    z = float(stats.norm.ppf(1.0 - 0.5 * (1.0 - conf_level)))
    return {
        "effect_size": phi,
        "LL": math.tanh(zr - z * se_z),
        "UL": math.tanh(zr + z * se_z),
        "SE": se_phi,
    }


def chi_square_contingency(observed: np.ndarray) -> dict[str, Any]:
    """Pearson chi-square test of independence without continuity correction."""
    obs = np.asarray(observed, dtype=np.float64)
    chi2, p_val, dof, expected = stats.chi2_contingency(obs, correction=False)
    return {
        "statistic": float(chi2),
        "df": int(dof),
        "p": float(p_val),
        "observed": obs,
        "expected": expected,
    }


# ---------------------------------------------------------------------------
# Hypothesis Evaluation (Point Null & Interval Null / ROPE)
# ---------------------------------------------------------------------------

def _fmt_num(x: float) -> str:
    if not math.isfinite(x):
        return str(x)
    return f"{x:.6g}"


def evaluate_hypothesis(
    *,
    effect_label: str,
    estimate: float,
    ci_ll: float,
    ci_ul: float,
    conf_level: float,
    null_value: float = 0.0,
    null_boundary: float = 0.0,
    rope_units: str = "raw",
    standardizer: float | None = None,
    param_symbol: str = "μ_diff",
    se: float | None = None,
    df: float | None = None,
    test_stat: float | None = None,
    p_value: float | None = None,
    is_t: bool = True,
    outcome_variable_name: str | None = None,
    effect_type: str | None = None,
    effects_complex: str | None = None,
    effect_plus: str | None = None,
) -> dict[str, Any]:
    """ESCI hypothesis evaluation for point null (`null_boundary == 0`) or interval null / ROPE."""
    alpha = 1.0 - conf_level
    pct = int(round(100.0 * conf_level))
    is_interval = null_boundary > 0.0

    # Compute ROPE half-width in raw units
    scale = float(standardizer) if (rope_units == "sd" and standardizer is not None and math.isfinite(standardizer) and standardizer > 0) else 1.0
    rope_lo = float(null_value) - float(null_boundary) * scale
    rope_hi = float(null_value) + float(null_boundary) * scale

    ci_str = f"{pct}% CI [{_fmt_num(ci_ll)}, {_fmt_num(ci_ul)}]"

    if not is_interval:
        # Point null
        if test_stat is None and se is not None and math.isfinite(se) and se > 0:
            test_stat = (estimate - null_value) / se
        if p_value is None and test_stat is not None and math.isfinite(test_stat):
            if is_t and df is not None and math.isfinite(df) and df > 0:
                p_value = float(2.0 * stats.t.sf(abs(test_stat), df))
            else:
                p_value = float(2.0 * stats.norm.sf(abs(test_stat)))

        contains = (ci_ll <= null_value <= ci_ul) if (math.isfinite(ci_ll) and math.isfinite(ci_ul)) else False
        ci_compare = f"The {pct}% CI contains H₀" if contains else f"The {pct}% CI does not contain H₀"
        decision = "Fail to reject H₀" if contains else "Reject H₀"
        if contains:
            conclusion = f"At α = {alpha:.2f}, {null_value:.2f} remains a plausible value of {param_symbol}"
        else:
            conclusion = f"At α = {alpha:.2f}, {null_value:.2f} is not a plausible value of {param_symbol}"

        row: dict[str, Any] = {
            "effect": effect_label,
            "null_words": f"{null_value:.2f}",
            "CI": ci_str,
            "CI_compare": ci_compare,
            "t": test_stat,
            "df": df,
            "p": p_value,
            "p_result": p_value,
            "null_decision": decision,
            "conclusion": conclusion,
        }
    else:
        # Interval null / ROPE (two-one-sided equivalence / substantive difference)
        # Recompute (1 - 2*alpha) CI for TOST if SE available, otherwise use provided CI
        if se is not None and math.isfinite(se) and se > 0 and alpha < 0.5:
            if is_t and df is not None and math.isfinite(df) and df > 0:
                mult_tost = float(stats.t.ppf(1.0 - alpha, df))
            else:
                mult_tost = float(stats.norm.ppf(1.0 - alpha))
            tost_ll = estimate - mult_tost * se
            tost_ul = estimate + mult_tost * se
        else:
            tost_ll, tost_ul = ci_ll, ci_ul

        if math.isfinite(ci_ll) and math.isfinite(ci_ul):
            if ci_ul < rope_lo or ci_ll > rope_hi:
                rope_compare = f"The {pct}% CI falls completely outside H₀"
                conclusion = f"Substantive effect: {param_symbol} is outside [{rope_lo:.2f}, {rope_hi:.2f}]"
                p_res = f"< {alpha:.2f}"
            elif tost_ll >= rope_lo and tost_ul <= rope_hi:
                rope_compare = f"The {int(round(100*(1-2*alpha)))}% CI falls completely inside H₀"
                conclusion = f"Negligible effect: {param_symbol} is practically equivalent to H₀"
                p_res = f"< {alpha:.2f}"
            else:
                rope_compare = f"The {pct}% CI overlaps H₀"
                conclusion = f"Inconclusive: cannot rule out values inside or outside [{rope_lo:.2f}, {rope_hi:.2f}]"
                p_res = f"> {alpha:.2f}"
        else:
            rope_compare = "Not available"
            conclusion = "Not available"
            p_res = ""

        row = {
            "effect": effect_label,
            "rope": f"[{rope_lo:.2f}, {rope_hi:.2f}]",
            "CI": ci_str,
            "rope_compare": rope_compare,
            "p_result": p_res,
            "conclusion": conclusion,
        }

    if outcome_variable_name is not None:
        row["outcome_variable_name"] = outcome_variable_name
    if effect_type is not None:
        row["effect_type"] = effect_type
    if effects_complex is not None:
        row["effects_complex"] = effects_complex
    if effect_plus is not None:
        row["effect_plus"] = effect_plus
    return row
