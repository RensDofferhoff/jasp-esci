"""Theme-free Altair / Vega-Lite v6 estimation and meta-analysis plots for `jasp_esci`."""

from __future__ import annotations

import json
import math
from typing import Any, Sequence

import altair as alt
import numpy as np
import polars as pl
from scipy import stats

from ._common import numeric_fix, text_fix
from ._stats import ols_predict_at


# ---------------------------------------------------------------------------
# Color & domain helpers (keep theme-free defaults when standard colors used)
# ---------------------------------------------------------------------------

def _safe_domain(
    vals: Sequence[float],
    *,
    lo_override: float | None = None,
    hi_override: float | None = None,
    pad_frac: float = 0.08,
    min_span: float = 1e-6,
) -> list[float]:
    arr = np.asarray([v for v in vals if v is not None and math.isfinite(float(v))], dtype=np.float64)
    if arr.size == 0:
        lo, hi = 0.0, 1.0
    else:
        lo, hi = float(np.min(arr)), float(np.max(arr))
    span = hi - lo
    if span < min_span:
        pad = max(min_span, abs(lo) * 0.1 + 0.5)
        lo -= pad
        hi += pad
    else:
        lo -= span * pad_frac
        hi += span * pad_frac
    if lo_override is not None and math.isfinite(lo_override):
        lo = float(lo_override)
    if hi_override is not None and math.isfinite(hi_override):
        hi = float(hi_override)
    if hi <= lo:
        hi = lo + 1.0
    return [lo, hi]


def _deterministic_jitter(values: np.ndarray, spread: float, layout: str = "random") -> np.ndarray:
    """Deterministic horizontal offsets for raw data points ('random' or 'swarm')."""
    n = int(values.size)
    if n == 0 or spread <= 0.0:
        return np.zeros(n, dtype=np.float64)
    if layout == "swarm" and n > 1:
        # Lightweight deterministic beeswarm binning along y
        vmin, vmax = float(np.min(values)), float(np.max(values))
        if vmax <= vmin:
            idx = np.arange(n, dtype=np.float64) - 0.5 * (n - 1)
            return idx * (spread / max(n, 1))
        n_bins = max(10, min(40, int(round(math.sqrt(n) * 3))))
        edges = np.linspace(vmin, vmax + 1e-12, n_bins + 1)
        bins = np.digitize(values, edges) - 1
        offsets = np.zeros(n, dtype=np.float64)
        for b in np.unique(bins):
            idxs = np.where(bins == b)[0]
            m = idxs.size
            if m == 1:
                offsets[idxs[0]] = 0.0
            else:
                # Symmetric alternating spread inside [-spread/2, +spread/2]
                pos = np.linspace(-0.5 * spread, 0.5 * spread, m)
                offsets[idxs] = pos
        return offsets

    # Deterministic pseudo-random jitter seeded from length & values checksum
    seed = int((n * 1000003 + int(abs(float(np.sum(values))) * 1000)) % (2**31 - 1))
    rng = np.random.default_rng(seed)
    return rng.uniform(-0.5 * spread, 0.5 * spread, size=n)


def _plausibility_curve_df(
    x_center: float,
    est: float,
    se: float,
    df: float | None,
    *,
    error_layout: str = "halfeye",
    error_scale: float = 0.25,
    n_points: int = 81,
    y_min: float | None = None,
    y_max: float | None = None,
) -> pl.DataFrame | None:
    """Build pre-sorted plausibility density ribbon DataFrame (halfeye or cat's eye)."""
    if error_layout == "none" or not (math.isfinite(est) and math.isfinite(se) and se > 0.0):
        return None
    half_span = 3.5 * se
    lo = est - half_span
    hi = est + half_span
    if y_min is not None:
        lo = max(lo, y_min)
    if y_max is not None:
        hi = min(hi, y_max)
    if hi <= lo:
        return None
    ys = np.linspace(lo, hi, n_points)
    if df is not None and math.isfinite(df) and df > 0.0:
        dens = stats.t.pdf((ys - est) / se, df)
    else:
        dens = stats.norm.pdf((ys - est) / se)
    dmax = float(np.max(dens))
    if dmax <= 0.0:
        return None
    norm_d = (dens / dmax) * max(0.05, float(error_scale))
    if error_layout == "eye":
        x_lo = x_center - 0.5 * norm_d
        x_hi = x_center + 0.5 * norm_d
    else:
        x_lo = np.full_like(norm_d, x_center)
        x_hi = x_center + norm_d
    return pl.DataFrame(
        {
            "y": ys.tolist(),
            "x_lo": x_lo.tolist(),
            "x_hi": x_hi.tolist(),
        }
    )


def _axis_obj(title: str, tick_count: int | None = None, orient: str | None = None) -> alt.Axis:
    kwargs: dict[str, Any] = {"title": title}
    if tick_count is not None and tick_count >= 2:
        kwargs["tickCount"] = int(tick_count)
    if orient is not None:
        kwargs["orient"] = orient
    return alt.Axis(**kwargs)


# ---------------------------------------------------------------------------
# 1. Describe: Histogram & Dotplot
# ---------------------------------------------------------------------------

def build_describe_histogram(
    values: np.ndarray,
    *,
    var_label: str,
    bins: int = 12,
    mark_mean: bool = False,
    mark_median: bool = False,
    mark_sd: bool = False,
    mark_quartiles: bool = False,
    mark_z_lines: bool = False,
    mark_percentile: float = 0.0,
    xlab: str = "auto",
    ylab: str = "auto",
    xmin: Any = "auto",
    xmax: Any = "auto",
    ymin: Any = "auto",
    ymax: Any = "auto",
    xbreaks: Any = "auto",
    ybreaks: Any = "auto",
    width: int = 500,
    height: int = 340,
) -> tuple[alt.LayerChart, list[float]]:
    """Build theme-free pre-binned histogram with optional ESCI exploration overlays."""
    arr = np.asarray(values, dtype=np.float64)
    arr = arr[np.isfinite(arr)]
    n_bins = max(2, min(80, int(bins)))
    counts, edges = np.histogram(arr, bins=n_bins)

    mean_v = float(np.mean(arr))
    sd_v = float(np.std(arr, ddof=1)) if arr.size > 1 else 0.0
    med_v = float(np.median(arr))
    q1_v = float(np.quantile(arr, 0.25, method="linear"))
    q3_v = float(np.quantile(arr, 0.75, method="linear"))

    pct = float(mark_percentile)
    if pct > 1.0:
        pct = pct / 100.0
    pct_cut = float(np.quantile(arr, min(max(pct, 0.0), 1.0), method="linear")) if pct > 0.0 else None

    mids = 0.5 * (edges[:-1] + edges[1:])
    hl_labels = [
        "Highlighted" if (pct_cut is not None and m <= pct_cut) else "Regular"
        for m in mids
    ]
    hist_df = pl.DataFrame(
        {
            "bin_start": edges[:-1].tolist(),
            "bin_end": edges[1:].tolist(),
            "count": counts.astype(int).tolist(),
            "region": hl_labels,
        }
    )

    x_title = text_fix(xlab, var_label)
    y_title = text_fix(ylab, "Frequency")
    x_dom = _safe_domain(
        [float(edges[0]), float(edges[-1])],
        lo_override=numeric_fix(xmin, None),
        hi_override=numeric_fix(xmax, None),
        pad_frac=0.04,
    )
    y_max_auto = max(1.0, float(np.max(counts)) * 1.15)
    y_dom = _safe_domain(
        [0.0, y_max_auto],
        lo_override=numeric_fix(ymin, 0.0),
        hi_override=numeric_fix(ymax, None),
        pad_frac=0.0,
    )

    xb_cnt = numeric_fix(xbreaks, None)
    yb_cnt = numeric_fix(ybreaks, None)
    x_enc = alt.X(
        "bin_start:Q",
        bin=alt.Bin(binned=True),
        scale=alt.Scale(domain=x_dom),
        axis=_axis_obj(x_title, int(xb_cnt) if xb_cnt else None),
    )
    y_enc = alt.Y(
        "count:Q",
        scale=alt.Scale(domain=y_dom),
        axis=_axis_obj(y_title, int(yb_cnt) if yb_cnt else None),
    )

    if pct_cut is not None:
        bars = (
            alt.Chart(hist_df)
            .mark_bar(clip=True, opacity=0.82)
            .encode(
                x=x_enc,
                x2="bin_end:Q",
                y=y_enc,
                color=alt.Color(
                    "region:N",
                    title="Percentile",
                    scale=alt.Scale(domain=["Highlighted", "Regular"], range=["#E20134", "#008DF9"]),
                ),
                tooltip=[
                    alt.Tooltip("bin_start:Q", title="Bin start", format=".3f"),
                    alt.Tooltip("bin_end:Q", title="Bin end", format=".3f"),
                    alt.Tooltip("count:Q", title="Frequency"),
                ],
            )
        )
    else:
        bars = (
            alt.Chart(hist_df)
            .mark_bar(clip=True, opacity=0.82)
            .encode(
                x=x_enc,
                x2="bin_end:Q",
                y=y_enc,
                tooltip=[
                    alt.Tooltip("bin_start:Q", title="Bin start", format=".3f"),
                    alt.Tooltip("bin_end:Q", title="Bin end", format=".3f"),
                    alt.Tooltip("count:Q", title="Frequency"),
                ],
            )
        )

    layers: list[alt.Chart] = [bars]

    # Reference vertical markers
    marker_rows: list[dict[str, Any]] = []
    if mark_mean:
        marker_rows.append({"x_val": mean_v, "lbl": f"M = {mean_v:.2f}", "dash": "solid"})
    if mark_median:
        marker_rows.append({"x_val": med_v, "lbl": f"Mdn = {med_v:.2f}", "dash": "dashed"})
    if mark_sd and sd_v > 0.0:
        for k_sd in (-1, 1):
            marker_rows.append({"x_val": mean_v + k_sd * sd_v, "lbl": f"{k_sd:+d} SD", "dash": "dotted"})
    if mark_quartiles:
        marker_rows.append({"x_val": q1_v, "lbl": "Q1", "dash": "dotted"})
        marker_rows.append({"x_val": q3_v, "lbl": "Q3", "dash": "dotted"})
    if mark_z_lines and sd_v > 0.0:
        for kz in (-3, -2, -1, 0, 1, 2, 3):
            zv = mean_v + kz * sd_v
            if x_dom[0] <= zv <= x_dom[1]:
                marker_rows.append({"x_val": zv, "lbl": f"z={kz}", "dash": "dashed"})

    if marker_rows:
        mdf = pl.DataFrame(marker_rows)
        y_top = y_dom[1] * 0.94
        mdf_lbl = mdf.with_columns(pl.lit(y_top).alias("y_lbl"))
        layers.append(
            alt.Chart(mdf)
            .mark_rule(strokeDash=[4, 3], strokeWidth=1.5, clip=True)
            .encode(
                x=alt.X("x_val:Q", title=x_title, scale=alt.Scale(domain=x_dom)),
                tooltip=[alt.Tooltip("lbl:N", title="Marker"), alt.Tooltip("x_val:Q", title="Value", format=".3f")],
            )
        )
        layers.append(
            alt.Chart(mdf_lbl)
            .mark_text(dy=-4, fontSize=10, clip=True)
            .encode(
                x=alt.X("x_val:Q", title=x_title, scale=alt.Scale(domain=x_dom)),
                y=alt.Y("y_lbl:Q", title=y_title, scale=alt.Scale(domain=y_dom)),
                text="lbl:N",
            )
        )

    chart = alt.layer(*layers).properties(width=max(240, min(900, int(width))), height=max(180, min(700, int(height))))
    return chart, x_dom


def build_describe_dotplot(
    values: np.ndarray,
    *,
    row_ids: Sequence[int] | None,
    var_label: str,
    x_dom: list[float],
    mark_mean: bool = False,
    mark_median: bool = False,
    mark_percentile: float = 0.0,
    xlab: str = "auto",
    xbreaks: Any = "auto",
    width: int = 500,
    height: int = 230,
) -> alt.LayerChart:
    """Build interactive stacked dotplot aligned to histogram x-domain with `_row_id` brushing."""
    arr = np.asarray(values, dtype=np.float64)
    mask = np.isfinite(arr)
    vals = arr[mask]
    rids = [int(row_ids[i]) for i, ok in enumerate(mask) if ok] if row_ids is not None else None

    # Stack dots in 30 horizontal bins for crisp Wilkonson-style dotplot
    n_bins = 30
    edges = np.linspace(x_dom[0], x_dom[1] + 1e-12, n_bins + 1)
    bin_idx = np.clip(np.digitize(vals, edges) - 1, 0, n_bins - 1)
    stack_y = np.zeros(vals.size, dtype=np.float64)
    counts_seen: dict[int, int] = {}
    for i, b in enumerate(bin_idx):
        c = counts_seen.get(int(b), 0) + 1
        counts_seen[int(b)] = c
        stack_y[i] = float(c)

    pct = float(mark_percentile)
    if pct > 1.0:
        pct = pct / 100.0
    pct_cut = float(np.quantile(vals, min(max(pct, 0.0), 1.0), method="linear")) if (pct > 0.0 and vals.size > 0) else None

    data_dict: dict[str, Any] = {
        "x": vals.tolist(),
        "stack": stack_y.tolist(),
    }
    if pct_cut is not None:
        data_dict["region"] = ["Highlighted" if v <= pct_cut else "Regular" for v in vals]
    if rids is not None:
        data_dict["_row_id"] = rids
    df = pl.DataFrame(data_dict)

    x_title = text_fix(xlab, var_label)
    y_title = "Count"
    xb_cnt = numeric_fix(xbreaks, None)
    y_max = max(3.0, float(np.max(stack_y)) + 1.5) if stack_y.size > 0 else 3.0

    x_enc = alt.X(
        "x:Q",
        scale=alt.Scale(domain=x_dom),
        axis=_axis_obj(x_title, int(xb_cnt) if xb_cnt else None),
    )
    y_enc = alt.Y("stack:Q", scale=alt.Scale(domain=[0.0, y_max]), axis=_axis_obj(y_title))

    enc_kwargs: dict[str, Any] = {
        "x": x_enc,
        "y": y_enc,
        "tooltip": [alt.Tooltip("x:Q", title=var_label, format=".3f")],
    }
    if pct_cut is not None:
        enc_kwargs["color"] = alt.Color(
            "region:N",
            title="Percentile",
            scale=alt.Scale(domain=["Highlighted", "Regular"], range=["#E20134", "#008DF9"]),
        )

    if rids is not None:
        sel = alt.selection_point(name="jasp_select", fields=["_row_id"], toggle=True)
        enc_kwargs["opacity"] = alt.condition(sel, alt.value(0.9), alt.value(0.25))
        pts = alt.Chart(df).mark_circle(size=45, clip=True).encode(**enc_kwargs).add_params(sel)
    else:
        pts = alt.Chart(df).mark_circle(size=45, opacity=0.85, clip=True).encode(**enc_kwargs)

    layers: list[alt.Chart] = [pts]
    refs: list[dict[str, Any]] = []
    if mark_mean and vals.size > 0:
        refs.append({"x_val": float(np.mean(vals)), "lbl": "M"})
    if mark_median and vals.size > 0:
        refs.append({"x_val": float(np.median(vals)), "lbl": "Mdn"})
    if refs:
        rdf = pl.DataFrame(refs)
        layers.append(
            alt.Chart(rdf)
            .mark_rule(strokeDash=[4, 3], strokeWidth=1.5, clip=True)
            .encode(x=alt.X("x_val:Q", title=x_title, scale=alt.Scale(domain=x_dom)))
        )

    return alt.layer(*layers).properties(width=max(240, min(900, int(width))), height=max(140, min(500, int(height))))


# ---------------------------------------------------------------------------
# 2. Single-Group Magnitude / Correlation / Proportion Estimation Plot
# ---------------------------------------------------------------------------

def build_single_estimation_plot(
    summaries: list[dict[str, Any]],
    *,
    raw_points: pl.DataFrame | None = None,
    y_title: str = "Outcome",
    x_title: str = "",
    y_domain: list[float] | None = None,
    ymin: Any = "auto",
    ymax: Any = "auto",
    ybreaks: Any = "auto",
    xlab: str = "auto",
    ylab: str = "auto",
    data_layout: str = "random",
    data_spread: float = 0.25,
    error_layout: str = "halfeye",
    error_scale: float = 0.25,
    error_nudge: float = 0.25,
    rope: tuple[float, float] | None = None,
    null_value: float | None = None,
    plot_possible_n: int | None = None,
    width: int = 380,
    height: int = 340,
) -> alt.LayerChart:
    """Build 1-group estimation plot (means/medians, single correlation, or single proportion)."""
    n_items = len(summaries)
    labels = [str(s["label"]) for s in summaries]

    all_y: list[float] = []
    for s in summaries:
        for k in ("est", "ll", "ul"):
            v = s.get(k)
            if v is not None and math.isfinite(float(v)):
                all_y.append(float(v))
    if raw_points is not None and raw_points.height > 0:
        all_y.extend([float(v) for v in raw_points["y"].to_list() if v is not None and math.isfinite(float(v))])
    if null_value is not None and math.isfinite(null_value):
        all_y.append(float(null_value))
    if rope is not None:
        all_y.extend([float(rope[0]), float(rope[1])])

    if y_domain is not None:
        y_dom = [
            numeric_fix(ymin, y_domain[0]) if numeric_fix(ymin, None) is not None else y_domain[0],
            numeric_fix(ymax, y_domain[1]) if numeric_fix(ymax, None) is not None else y_domain[1],
        ]
    else:
        y_dom = _safe_domain(all_y, lo_override=numeric_fix(ymin, None), hi_override=numeric_fix(ymax, None))

    eff_x_title = text_fix(xlab, x_title)
    eff_y_title = text_fix(ylab, y_title)
    yb_cnt = numeric_fix(ybreaks, None)

    x_dom = [-0.6, max(0.6, float(n_items - 1) + 0.7)]
    tick_vals = list(range(n_items))
    # Map integer x positions to string labels via Vega labelExpr (valid VL6)
    label_cases = " : ".join(
        f"datum.value == {i} ? {json.dumps(lbl)}" for i, lbl in enumerate(labels)
    )
    x_axis = alt.Axis(
        title=eff_x_title,
        values=tick_vals,
        labelExpr=f"{label_cases} : ''" if labels else "''",
    )
    y_axis = _axis_obj(eff_y_title, int(yb_cnt) if yb_cnt else None)
    x_scale = alt.Scale(domain=x_dom)
    y_scale = alt.Scale(domain=y_dom)

    layers: list[alt.Chart] = []

    # Optional proportion-possible guide lines (for jasp_estimate_pdiff_one plot_possible)
    if plot_possible_n is not None and 1 <= plot_possible_n <= 100:
        poss_vals = [i / float(plot_possible_n) for i in range(plot_possible_n + 1)]
        poss_df = pl.DataFrame({"y_p": poss_vals})
        layers.append(
            alt.Chart(poss_df)
            .mark_rule(opacity=0.18, strokeWidth=0.7, clip=True)
            .encode(y=alt.Y("y_p:Q", scale=y_scale, axis=y_axis))
        )

    # Optional ROPE shaded band and null reference line
    if rope is not None and rope[1] > rope[0]:
        rope_df = pl.DataFrame({"x1": [x_dom[0]], "x2": [x_dom[1]], "y1": [rope[0]], "y2": [rope[1]]})
        layers.append(
            alt.Chart(rope_df)
            .mark_rect(opacity=0.15, color="#A40122", clip=True)
            .encode(
                x=alt.X("x1:Q", scale=x_scale, axis=x_axis),
                x2="x2:Q",
                y=alt.Y("y1:Q", scale=y_scale, axis=y_axis),
                y2="y2:Q",
            )
        )
    if null_value is not None and math.isfinite(null_value):
        null_df = pl.DataFrame({"y0": [float(null_value)]})
        layers.append(
            alt.Chart(null_df)
            .mark_rule(strokeDash=[5, 4], strokeWidth=1.5, color="#A40122", clip=True)
            .encode(y=alt.Y("y0:Q", scale=y_scale, axis=y_axis))
        )

    # Raw data points (offset to the left of the summary marker)
    nudge = float(error_nudge) if (raw_points is not None and raw_points.height > 0 and data_layout != "none") else 0.0
    if raw_points is not None and raw_points.height > 0 and data_layout != "none":
        raw_x_list: list[float] = []
        raw_y_list: list[float] = []
        raw_lbl_list: list[str] = []
        raw_rid_list: list[int] = []
        has_rid = "_row_id" in raw_points.columns
        for idx, lbl in enumerate(labels):
            sub_df = raw_points.filter(pl.col("group") == lbl)
            if sub_df.height == 0:
                continue
            ys_g = sub_df["y"].to_numpy()
            offs = _deterministic_jitter(ys_g, min(0.35, float(data_spread)), layout=data_layout)
            raw_x_list.extend((float(idx) - 0.5 * nudge + offs).tolist())
            raw_y_list.extend(ys_g.tolist())
            raw_lbl_list.extend([lbl] * int(ys_g.size))
            if has_rid:
                raw_rid_list.extend(sub_df["_row_id"].to_list())
        if raw_x_list:
            rd: dict[str, Any] = {"x": raw_x_list, "y": raw_y_list, "label": raw_lbl_list}
            if has_rid:
                rd["_row_id"] = raw_rid_list
            rdf = pl.DataFrame(rd)
            if has_rid:
                sel = alt.selection_point(name="jasp_select", fields=["_row_id"], toggle=True)
                layers.append(
                    alt.Chart(rdf)
                    .mark_circle(size=32, clip=True)
                    .encode(
                        x=alt.X("x:Q", scale=x_scale, axis=x_axis),
                        y=alt.Y("y:Q", scale=y_scale, axis=y_axis),
                        opacity=alt.condition(sel, alt.value(0.65), alt.value(0.15)),
                        tooltip=[
                            alt.Tooltip("label:N", title="Variable"),
                            alt.Tooltip("y:Q", title=eff_y_title, format=".3f"),
                        ],
                    )
                    .add_params(sel)
                )
            else:
                layers.append(
                    alt.Chart(rdf)
                    .mark_circle(size=32, opacity=0.55, clip=True)
                    .encode(
                        x=alt.X("x:Q", scale=x_scale, axis=x_axis),
                        y=alt.Y("y:Q", scale=y_scale, axis=y_axis),
                        tooltip=[
                            alt.Tooltip("label:N", title="Variable"),
                            alt.Tooltip("y:Q", title=eff_y_title, format=".3f"),
                        ],
                    )
                )

    # Plausibility curves + summary points + CI whiskers
    sum_rows: list[dict[str, Any]] = []
    for idx, s in enumerate(summaries):
        xc = float(idx) + 0.5 * nudge
        est = float(s["est"])
        ll = float(s["ll"])
        ul = float(s["ul"])
        se = s.get("se")
        df_v = s.get("df")
        sum_rows.append({"x": xc, "est": est, "ll": ll, "ul": ul, "label": str(s["label"])})
        if se is not None and error_layout != "none":
            curve_df = _plausibility_curve_df(
                xc, est, float(se), df_v,
                error_layout=error_layout, error_scale=error_scale,
                y_min=y_dom[0], y_max=y_dom[1],
            )
            if curve_df is not None:
                layers.append(
                    alt.Chart(curve_df)
                    .mark_area(orient="horizontal", opacity=0.25, clip=True)
                    .encode(
                        x=alt.X("x_lo:Q", scale=x_scale, axis=x_axis),
                        x2="x_hi:Q",
                        y=alt.Y("y:Q", scale=y_scale, axis=y_axis),
                    )
                )

    sdf = pl.DataFrame(sum_rows)
    layers.append(
        alt.Chart(sdf)
        .mark_rule(strokeWidth=2.5, clip=True)
        .encode(
            x=alt.X("x:Q", scale=x_scale, axis=x_axis),
            y=alt.Y("ll:Q", scale=y_scale, axis=y_axis),
            y2="ul:Q",
        )
    )
    layers.append(
        alt.Chart(sdf)
        .mark_point(filled=True, size=90, clip=True)
        .encode(
            x=alt.X("x:Q", scale=x_scale, axis=x_axis),
            y=alt.Y("est:Q", scale=y_scale, axis=y_axis),
            tooltip=[
                alt.Tooltip("label:N", title="Effect"),
                alt.Tooltip("est:Q", title="Estimate", format=".4f"),
                alt.Tooltip("ll:Q", title="CI LL", format=".4f"),
                alt.Tooltip("ul:Q", title="CI UL", format=".4f"),
            ],
        )
    )

    return alt.layer(*layers).properties(
        width=max(240, min(900, int(width))),
        height=max(220, min(700, int(height))),
    )


# ---------------------------------------------------------------------------
# 3. Gardner-Altman / Cumming Two-Panel Estimation Plot (Groups + Floating Difference Axis)
# ---------------------------------------------------------------------------

def build_estimation_diff_plot(
    groups_info: list[dict[str, Any]],
    diff_info: dict[str, Any] | None,
    *,
    raw_points: pl.DataFrame | None = None,
    paired_lines: pl.DataFrame | None = None,
    y_title: str = "Outcome",
    x_title: str = "Group",
    diff_title: str = "Difference",
    y_domain: list[float] | None = None,
    ymin: Any = "auto",
    ymax: Any = "auto",
    ybreaks: Any = "auto",
    diff_breaks: Any = "auto",
    xlab: str = "auto",
    ylab: str = "auto",
    data_layout: str = "random",
    data_spread: float = 0.25,
    error_layout: str = "halfeye",
    error_scale: float = 0.25,
    error_nudge: float = 0.25,
    rope: tuple[float, float] | None = None,
    null_value: float | None = None,
    width: int = 560,
    height: int = 360,
) -> alt.Chart | alt.LayerChart | alt.HConcatChart:
    """Build Cumming / Gardner-Altman estimation plot (groups on left, floating difference axis on right)."""
    n_grp = len(groups_info)
    labels = [str(g["label"]) for g in groups_info]

    # Reference baseline y0 so floating difference axis aligns 0 with reference estimate
    ref_baseline = float(diff_info["ref_est"]) if (diff_info is not None and "ref_est" in diff_info and math.isfinite(float(diff_info["ref_est"]))) else float(groups_info[0]["est"])

    all_y: list[float] = []
    for g in groups_info:
        for k in ("est", "ll", "ul"):
            v = g.get(k)
            if v is not None and math.isfinite(float(v)):
                all_y.append(float(v))
    if raw_points is not None and raw_points.height > 0:
        all_y.extend([float(v) for v in raw_points["y"].to_list() if v is not None and math.isfinite(float(v))])
    if diff_info is not None:
        for k in ("est", "ll", "ul"):
            v = diff_info.get(k)
            if v is not None and math.isfinite(float(v)):
                all_y.append(ref_baseline + float(v))
        if null_value is not None and math.isfinite(null_value):
            all_y.append(ref_baseline + float(null_value))
        if rope is not None:
            all_y.extend([ref_baseline + float(rope[0]), ref_baseline + float(rope[1])])

    if y_domain is not None:
        y_dom = [
            numeric_fix(ymin, y_domain[0]) if numeric_fix(ymin, None) is not None else y_domain[0],
            numeric_fix(ymax, y_domain[1]) if numeric_fix(ymax, None) is not None else y_domain[1],
        ]
    else:
        y_dom = _safe_domain(all_y, lo_override=numeric_fix(ymin, None), hi_override=numeric_fix(ymax, None))

    eff_x_title = text_fix(xlab, x_title)
    eff_y_title = text_fix(ylab, y_title)
    yb_cnt = numeric_fix(ybreaks, None)
    db_cnt = numeric_fix(diff_breaks, 5)

    x_dom = [-0.55, float(n_grp - 1) + 0.65]
    tick_vals = list(range(n_grp))
    label_cases = " : ".join(f"datum.value == {i} ? {json.dumps(lbl)}" for i, lbl in enumerate(labels))
    x_axis = alt.Axis(title=eff_x_title, values=tick_vals, labelExpr=f"{label_cases} : ''")
    y_axis = _axis_obj(eff_y_title, int(yb_cnt) if yb_cnt else None)
    x_scale = alt.Scale(domain=x_dom)
    y_scale = alt.Scale(domain=y_dom)

    left_layers: list[alt.Chart] = []

    # Optional horizontal guidelines at reference and comparison means
    if diff_info is not None and "ref_est" in diff_info and "comp_est" in diff_info:
        guide_df = pl.DataFrame({"yg": [float(diff_info["ref_est"]), float(diff_info["comp_est"])]})
        left_layers.append(
            alt.Chart(guide_df)
            .mark_rule(strokeDash=[3, 3], strokeWidth=1.0, opacity=0.45, clip=True)
            .encode(y=alt.Y("yg:Q", scale=y_scale, axis=y_axis))
        )

    nudge = float(error_nudge) if (raw_points is not None and raw_points.height > 0 and data_layout != "none") else 0.0

    # Optional paired connecting slope lines
    if paired_lines is not None and paired_lines.height > 0 and data_layout != "none":
        # Draw paired lines between x = 0 - 0.5*nudge and x = 1 - 0.5*nudge
        x0_p = 0.0 - 0.5 * nudge
        x1_p = 1.0 - 0.5 * nudge
        pl_df = pl.DataFrame(
            {
                "x": [x0_p] * paired_lines.height,
                "x2": [x1_p] * paired_lines.height,
                "y": paired_lines["y_ref"].to_list(),
                "y2": paired_lines["y_comp"].to_list(),
            }
        )
        left_layers.append(
            alt.Chart(pl_df)
            .mark_rule(opacity=0.25, strokeWidth=1.0, clip=True)
            .encode(
                x=alt.X("x:Q", scale=x_scale, axis=x_axis),
                x2="x2:Q",
                y=alt.Y("y:Q", scale=y_scale, axis=y_axis),
                y2="y2:Q",
            )
        )

    # Raw data points
    if raw_points is not None and raw_points.height > 0 and data_layout != "none":
        raw_x: list[float] = []
        raw_y: list[float] = []
        raw_grp: list[str] = []
        raw_rid: list[int] = []
        has_rid = "_row_id" in raw_points.columns
        for idx, lbl in enumerate(labels):
            sub_df = raw_points.filter(pl.col("group") == lbl)
            if sub_df.height == 0:
                continue
            ys_g = sub_df["y"].to_numpy()
            if paired_lines is not None:
                offs = np.zeros(ys_g.size, dtype=np.float64)
            else:
                offs = _deterministic_jitter(ys_g, min(0.32, float(data_spread)), layout=data_layout)
            raw_x.extend((float(idx) - 0.5 * nudge + offs).tolist())
            raw_y.extend(ys_g.tolist())
            raw_grp.extend([lbl] * int(ys_g.size))
            if has_rid:
                raw_rid.extend(sub_df["_row_id"].to_list())
        if raw_x:
            rd: dict[str, Any] = {"x": raw_x, "y": raw_y, "group": raw_grp}
            if has_rid:
                rd["_row_id"] = raw_rid
            rdf = pl.DataFrame(rd)
            if has_rid:
                sel = alt.selection_point(name="jasp_select", fields=["_row_id"], toggle=True)
                left_layers.append(
                    alt.Chart(rdf)
                    .mark_circle(size=30, clip=True)
                    .encode(
                        x=alt.X("x:Q", scale=x_scale, axis=x_axis),
                        y=alt.Y("y:Q", scale=y_scale, axis=y_axis),
                        color=alt.Color("group:N", legend=None),
                        opacity=alt.condition(sel, alt.value(0.65), alt.value(0.15)),
                        tooltip=[
                            alt.Tooltip("group:N", title="Group"),
                            alt.Tooltip("y:Q", title=eff_y_title, format=".3f"),
                        ],
                    )
                    .add_params(sel)
                )
            else:
                left_layers.append(
                    alt.Chart(rdf)
                    .mark_circle(size=30, opacity=0.55, clip=True)
                    .encode(
                        x=alt.X("x:Q", scale=x_scale, axis=x_axis),
                        y=alt.Y("y:Q", scale=y_scale, axis=y_axis),
                        color=alt.Color("group:N", legend=None),
                        tooltip=[
                            alt.Tooltip("group:N", title="Group"),
                            alt.Tooltip("y:Q", title=eff_y_title, format=".3f"),
                        ],
                    )
                )

    # Group summaries + CI + optional plausibility curves
    sum_rows: list[dict[str, Any]] = []
    for idx, g in enumerate(groups_info):
        xc = float(idx) + 0.5 * nudge
        est, ll, ul = float(g["est"]), float(g["ll"]), float(g["ul"])
        sum_rows.append({"x": xc, "est": est, "ll": ll, "ul": ul, "group": str(g["label"])})
        se_g = g.get("se")
        if se_g is not None and error_layout != "none":
            cdf = _plausibility_curve_df(
                xc, est, float(se_g), g.get("df"),
                error_layout=error_layout, error_scale=error_scale,
                y_min=y_dom[0], y_max=y_dom[1],
            )
            if cdf is not None:
                left_layers.append(
                    alt.Chart(cdf)
                    .mark_area(orient="horizontal", opacity=0.22, clip=True)
                    .encode(
                        x=alt.X("x_lo:Q", scale=x_scale, axis=x_axis),
                        x2="x_hi:Q",
                        y=alt.Y("y:Q", scale=y_scale, axis=y_axis),
                    )
                )

    sdf = pl.DataFrame(sum_rows)
    left_layers.append(
        alt.Chart(sdf)
        .mark_rule(strokeWidth=2.4, clip=True)
        .encode(
            x=alt.X("x:Q", scale=x_scale, axis=x_axis),
            y=alt.Y("ll:Q", scale=y_scale, axis=y_axis),
            y2="ul:Q",
            color=alt.Color("group:N", legend=None),
        )
    )
    left_layers.append(
        alt.Chart(sdf)
        .mark_point(filled=True, size=85, clip=True)
        .encode(
            x=alt.X("x:Q", scale=x_scale, axis=x_axis),
            y=alt.Y("est:Q", scale=y_scale, axis=y_axis),
            color=alt.Color("group:N", legend=None),
            tooltip=[
                alt.Tooltip("group:N", title="Group"),
                alt.Tooltip("est:Q", title="Estimate", format=".4f"),
                alt.Tooltip("ll:Q", title="CI LL", format=".4f"),
                alt.Tooltip("ul:Q", title="CI UL", format=".4f"),
            ],
        )
    )

    total_w = max(320, min(950, int(width)))
    total_h = max(220, min(700, int(height)))

    if diff_info is None:
        return alt.layer(*left_layers).properties(width=total_w, height=total_h)

    left_w = int(round(total_w * 0.68))
    right_w = max(130, total_w - left_w - 20)
    left_chart = alt.layer(*left_layers).properties(width=left_w, height=total_h)

    # Right panel: Floating Difference Axis aligned to [y_dom[0] - ref_baseline, y_dom[1] - ref_baseline]
    d_dom = [y_dom[0] - ref_baseline, y_dom[1] - ref_baseline]
    dx_dom = [-0.6, 0.7]
    diff_lbl = str(diff_info.get("label", "Difference"))
    dx_axis = alt.Axis(title="", values=[0], labelExpr=f"datum.value == 0 ? {json.dumps(diff_lbl)} : ''")
    dy_axis = _axis_obj(diff_title, int(db_cnt) if db_cnt else 5, orient="right")
    dx_scale = alt.Scale(domain=dx_dom)
    dy_scale = alt.Scale(domain=d_dom)

    right_layers: list[alt.Chart] = []

    # Zero line on difference axis
    zero_df = pl.DataFrame({"d0": [0.0]})
    right_layers.append(
        alt.Chart(zero_df)
        .mark_rule(strokeDash=[3, 3], strokeWidth=1.0, opacity=0.5, clip=True)
        .encode(y=alt.Y("d0:Q", scale=dy_scale, axis=dy_axis))
    )

    # Optional ROPE shaded band and null line
    if rope is not None and rope[1] > rope[0]:
        rope_df = pl.DataFrame({"x1": [dx_dom[0]], "x2": [dx_dom[1]], "y1": [rope[0]], "y2": [rope[1]]})
        right_layers.append(
            alt.Chart(rope_df)
            .mark_rect(opacity=0.16, color="#A40122", clip=True)
            .encode(
                x=alt.X("x1:Q", scale=dx_scale, axis=dx_axis),
                x2="x2:Q",
                y=alt.Y("y1:Q", scale=dy_scale, axis=dy_axis),
                y2="y2:Q",
            )
        )
    if null_value is not None and math.isfinite(null_value):
        ndf = pl.DataFrame({"yn": [float(null_value)]})
        right_layers.append(
            alt.Chart(ndf)
            .mark_rule(strokeDash=[5, 4], strokeWidth=1.5, color="#A40122", clip=True)
            .encode(y=alt.Y("yn:Q", scale=dy_scale, axis=dy_axis))
        )

    d_est = float(diff_info["est"])
    d_ll = float(diff_info["ll"])
    d_ul = float(diff_info["ul"])
    d_se = diff_info.get("se")
    if d_se is not None and error_layout != "none":
        dcdf = _plausibility_curve_df(
            0.0, d_est, float(d_se), diff_info.get("df"),
            error_layout=error_layout, error_scale=min(0.45, float(error_scale) * 1.4),
            y_min=d_dom[0], y_max=d_dom[1],
        )
        if dcdf is not None:
            right_layers.append(
                alt.Chart(dcdf)
                .mark_area(orient="horizontal", opacity=0.28, clip=True)
                .encode(
                    x=alt.X("x_lo:Q", scale=dx_scale, axis=dx_axis),
                    x2="x_hi:Q",
                    y=alt.Y("y:Q", scale=dy_scale, axis=dy_axis),
                )
            )

    ddf = pl.DataFrame({"x": [0.0], "est": [d_est], "ll": [d_ll], "ul": [d_ul], "label": [diff_lbl]})
    right_layers.append(
        alt.Chart(ddf)
        .mark_rule(strokeWidth=2.6, clip=True)
        .encode(
            x=alt.X("x:Q", scale=dx_scale, axis=dx_axis),
            y=alt.Y("ll:Q", scale=dy_scale, axis=dy_axis),
            y2="ul:Q",
        )
    )
    right_layers.append(
        alt.Chart(ddf)
        .mark_point(shape="triangle-up", filled=True, size=105, clip=True)
        .encode(
            x=alt.X("x:Q", scale=dx_scale, axis=dx_axis),
            y=alt.Y("est:Q", scale=dy_scale, axis=dy_axis),
            tooltip=[
                alt.Tooltip("label:N", title="Contrast"),
                alt.Tooltip("est:Q", title="Difference", format=".4f"),
                alt.Tooltip("ll:Q", title="CI LL", format=".4f"),
                alt.Tooltip("ul:Q", title="CI UL", format=".4f"),
            ],
        )
    )

    right_chart = alt.layer(*right_layers).properties(width=right_w, height=total_h)
    return alt.hconcat(left_chart, right_chart, spacing=12)


# ---------------------------------------------------------------------------
# 4. 2x2 Interaction Profile Plot
# ---------------------------------------------------------------------------

def build_interaction_plot(
    cells: list[dict[str, Any]],
    *,
    factor_a_name: str,
    factor_b_name: str,
    y_title: str,
    b_order: list[str],
    a_order: list[str],
    show_ci: bool = False,
    ymin: Any = "auto",
    ymax: Any = "auto",
    ybreaks: Any = "auto",
    xlab: str = "auto",
    ylab: str = "auto",
    width: int = 500,
    height: int = 340,
) -> alt.LayerChart:
    """Build 2x2 interaction profile plot (B on x-axis, separate lines for A levels)."""
    df = pl.DataFrame(cells)
    all_y: list[float] = []
    for c in cells:
        all_y.append(float(c["est"]))
        if show_ci:
            all_y.extend([float(c["ll"]), float(c["ul"])])
    y_dom = _safe_domain(all_y, lo_override=numeric_fix(ymin, None), hi_override=numeric_fix(ymax, None))
    eff_x = text_fix(xlab, factor_b_name)
    eff_y = text_fix(ylab, y_title)
    yb_cnt = numeric_fix(ybreaks, None)

    x_enc = alt.X("B:N", sort=b_order, title=eff_x)
    y_enc = alt.Y("est:Q", scale=alt.Scale(domain=y_dom), axis=_axis_obj(eff_y, int(yb_cnt) if yb_cnt else None))
    color_enc = alt.Color("A:N", sort=a_order, title=factor_a_name, legend=alt.Legend(title=factor_a_name))

    layers: list[alt.Chart] = [
        alt.Chart(df)
        .mark_line(strokeWidth=2.0, clip=True)
        .encode(x=x_enc, y=y_enc, color=color_enc),
        alt.Chart(df)
        .mark_point(filled=True, size=85, clip=True)
        .encode(
            x=x_enc,
            y=y_enc,
            color=color_enc,
            tooltip=[
                alt.Tooltip("A:N", title=factor_a_name),
                alt.Tooltip("B:N", title=factor_b_name),
                alt.Tooltip("est:Q", title="Estimate", format=".4f"),
                alt.Tooltip("ll:Q", title="CI LL", format=".4f"),
                alt.Tooltip("ul:Q", title="CI UL", format=".4f"),
            ],
        ),
    ]
    if show_ci:
        layers.insert(
            0,
            alt.Chart(df)
            .mark_rule(strokeWidth=1.8, clip=True)
            .encode(
                x=x_enc,
                y=alt.Y("ll:Q", scale=alt.Scale(domain=y_dom), axis=_axis_obj(eff_y, int(yb_cnt) if yb_cnt else None)),
                y2="ul:Q",
                color=color_enc,
            ),
        )

    return (
        alt.layer(*layers)
        .resolve_scale(color="shared")
        .resolve_legend(color="shared")
        .properties(width=max(260, min(900, int(width))), height=max(220, min(700, int(height))))
    )


# ---------------------------------------------------------------------------
# 5. Correlation Scatterplot (1-group & 2-group, Regression, CI, PI, Residuals, Predict-from-X)
# ---------------------------------------------------------------------------

def build_esci_scatterplot(
    x: np.ndarray,
    y: np.ndarray,
    *,
    row_ids: Sequence[int] | None,
    x_label: str,
    y_label: str,
    groups: Sequence[str] | None = None,
    group_order: Sequence[str] | None = None,
    group_title: str = "Group",
    reg_models: dict[str, dict[str, Any]] | None = None,
    show_line: bool = False,
    show_line_ci: bool = False,
    show_pi: bool = False,
    show_residuals: bool = False,
    show_mean_lines: bool = False,
    plot_as_z: bool = False,
    show_r: bool = False,
    r_value: float | None = None,
    predict_from_x: float | None = None,
    xlab: str = "auto",
    ylab: str = "auto",
    xmin: Any = "auto",
    xmax: Any = "auto",
    ymin: Any = "auto",
    ymax: Any = "auto",
    xbreaks: Any = "auto",
    ybreaks: Any = "auto",
    width: int = 500,
    height: int = 400,
) -> alt.LayerChart:
    """Build interactive ESCI scatterplot with OLS regression overlays and `_row_id` brushing."""
    xa = np.asarray(x, dtype=np.float64)
    ya = np.asarray(y, dtype=np.float64)
    mask = np.isfinite(xa) & np.isfinite(ya)
    xv = xa[mask]
    yv = ya[mask]
    rids = [int(row_ids[i]) for i, ok in enumerate(mask) if ok] if row_ids is not None else None
    g_vals = [str(groups[i]) for i, ok in enumerate(mask) if ok] if groups is not None else None

    if plot_as_z and xv.size > 1:
        sx = float(np.std(xv, ddof=1))
        sy = float(np.std(yv, ddof=1))
        if sx > 0:
            xv = (xv - float(np.mean(xv))) / sx
        if sy > 0:
            yv = (yv - float(np.mean(yv))) / sy
        x_default_title = f"Z({x_label})"
        y_default_title = f"Z({y_label})"
    else:
        x_default_title = x_label
        y_default_title = y_label

    eff_x = text_fix(xlab, x_default_title)
    eff_y = text_fix(ylab, y_default_title)

    all_x = xv.tolist()
    all_y = yv.tolist()
    if predict_from_x is not None and math.isfinite(predict_from_x) and not plot_as_z:
        all_x.append(float(predict_from_x))

    x_dom = _safe_domain(all_x, lo_override=numeric_fix(xmin, None), hi_override=numeric_fix(xmax, None))
    y_dom = _safe_domain(all_y, lo_override=numeric_fix(ymin, None), hi_override=numeric_fix(ymax, None))

    xb_cnt = numeric_fix(xbreaks, None)
    yb_cnt = numeric_fix(ybreaks, None)
    x_axis = _axis_obj(eff_x, int(xb_cnt) if xb_cnt else None)
    y_axis = _axis_obj(eff_y, int(yb_cnt) if yb_cnt else None)
    x_scale = alt.Scale(domain=x_dom)
    y_scale = alt.Scale(domain=y_dom)

    layers: list[alt.Chart] = []

    # Mean crosshairs
    if show_mean_lines and xv.size > 0:
        mx, my = float(np.mean(xv)), float(np.mean(yv))
        layers.append(
            alt.Chart(pl.DataFrame({"mx": [mx]}))
            .mark_rule(strokeDash=[4, 4], opacity=0.55, clip=True)
            .encode(x=alt.X("mx:Q", scale=x_scale, axis=x_axis))
        )
        layers.append(
            alt.Chart(pl.DataFrame({"my": [my]}))
            .mark_rule(strokeDash=[4, 4], opacity=0.55, clip=True)
            .encode(y=alt.Y("my:Q", scale=y_scale, axis=y_axis))
        )

    # Regression overlays (only when raw scale matches reg_models; recompute if plot_as_z)
    if (show_line or show_line_ci or show_pi or show_residuals) and reg_models and not plot_as_z:
        is_grouped = g_vals is not None and group_order is not None
        g_color = (
            alt.Color("group:N", sort=list(group_order), title=group_title, legend=alt.Legend(title=group_title))
            if is_grouped and group_order is not None
            else None
        )
        band_rows: list[dict[str, Any]] = []
        for grp_name, reg in reg_models.items():
            if not reg.get("valid"):
                continue
            grid_x = np.linspace(x_dom[0], x_dom[1], 60)
            pred = ols_predict_at(reg, grid_x)
            for xi, yh, cl, cu, pl_v, pu_v in zip(
                grid_x.tolist(),
                pred["y_hat"].tolist(),
                pred["ci_ll"].tolist(),
                pred["ci_ul"].tolist(),
                pred["pi_ll"].tolist(),
                pred["pi_ul"].tolist(),
            ):
                band_rows.append(
                    {"x": xi, "y_hat": yh, "ci_ll": cl, "ci_ul": cu, "pi_ll": pl_v, "pi_ul": pu_v, "group": grp_name}
                )
        if band_rows:
            bdf = pl.DataFrame(band_rows)
            if show_line_ci:
                enc_ci: dict[str, Any] = {
                    "x": alt.X("x:Q", scale=x_scale, axis=x_axis),
                    "y": alt.Y("ci_ll:Q", scale=y_scale, axis=y_axis),
                    "y2": "ci_ul:Q",
                }
                if g_color is not None:
                    enc_ci["color"] = g_color
                layers.append(alt.Chart(bdf).mark_area(opacity=0.18, clip=True).encode(**enc_ci))
            if show_pi:
                for col_name in ("pi_ll", "pi_ul"):
                    enc_pi: dict[str, Any] = {
                        "x": alt.X("x:Q", scale=x_scale, axis=x_axis),
                        "y": alt.Y(f"{col_name}:Q", scale=y_scale, axis=y_axis),
                    }
                    if g_color is not None:
                        enc_pi["color"] = g_color
                    layers.append(alt.Chart(bdf).mark_line(strokeDash=[3, 3], strokeWidth=1.3, clip=True).encode(**enc_pi))
            if show_line:
                enc_ln: dict[str, Any] = {
                    "x": alt.X("x:Q", scale=x_scale, axis=x_axis),
                    "y": alt.Y("y_hat:Q", scale=y_scale, axis=y_axis),
                }
                if g_color is not None:
                    enc_ln["color"] = g_color
                layers.append(alt.Chart(bdf).mark_line(strokeWidth=2.0, clip=True).encode(**enc_ln))

        if show_residuals and not is_grouped and "_all" in reg_models and reg_models["_all"].get("valid"):
            reg0 = reg_models["_all"]
            y_hat_pts = reg0["intercept"] + reg0["slope"] * xv
            res_df = pl.DataFrame({"x": xv.tolist(), "y": yv.tolist(), "y_hat": y_hat_pts.tolist()})
            layers.append(
                alt.Chart(res_df)
                .mark_rule(strokeDash=[2, 2], strokeWidth=1.0, opacity=0.65, clip=True)
                .encode(
                    x=alt.X("x:Q", scale=x_scale, axis=x_axis),
                    y=alt.Y("y:Q", scale=y_scale, axis=y_axis),
                    y2="y_hat:Q",
                )
            )

        # Predict from X crosshair + CI/PI intervals
        if predict_from_x is not None and math.isfinite(predict_from_x) and "_all" in reg_models and reg_models["_all"].get("valid"):
            pr = ols_predict_at(reg_models["_all"], float(predict_from_x))
            px = float(predict_from_x)
            py = float(pr["y_hat"])
            pdf = pl.DataFrame(
                {
                    "x": [px],
                    "y": [py],
                    "ci_ll": [float(pr["ci_ll"])],
                    "ci_ul": [float(pr["ci_ul"])],
                    "pi_ll": [float(pr["pi_ll"])],
                    "pi_ul": [float(pr["pi_ul"])],
                    "lbl": [f"Ŷ = {py:.2f}"],
                }
            )
            layers.append(
                alt.Chart(pdf)
                .mark_rule(strokeDash=[3, 3], opacity=0.6, clip=True)
                .encode(x=alt.X("x:Q", scale=x_scale, axis=x_axis))
            )
            layers.append(
                alt.Chart(pdf)
                .mark_rule(strokeDash=[3, 3], opacity=0.6, clip=True)
                .encode(y=alt.Y("y:Q", scale=y_scale, axis=y_axis))
            )
            layers.append(
                alt.Chart(pdf)
                .mark_rule(strokeWidth=2.2, color="#E20134", clip=True)
                .encode(
                    x=alt.X("x:Q", scale=x_scale, axis=x_axis),
                    y=alt.Y("pi_ll:Q", scale=y_scale, axis=y_axis),
                    y2="pi_ul:Q",
                )
            )
            layers.append(
                alt.Chart(pdf)
                .mark_rule(strokeWidth=4.0, color="#008DF9", clip=True)
                .encode(
                    x=alt.X("x:Q", scale=x_scale, axis=x_axis),
                    y=alt.Y("ci_ll:Q", scale=y_scale, axis=y_axis),
                    y2="ci_ul:Q",
                )
            )
            layers.append(
                alt.Chart(pdf)
                .mark_text(dx=6, dy=-8, align="left", fontSize=11, fontWeight="bold", color="#E20134", clip=True)
                .encode(
                    x=alt.X("x:Q", scale=x_scale, axis=x_axis),
                    y=alt.Y("y:Q", scale=y_scale, axis=y_axis),
                    text="lbl:N",
                )
            )

    # Raw observation scatter points with _row_id brushing
    pt_dict: dict[str, Any] = {"x": xv.tolist(), "y": yv.tolist()}
    if g_vals is not None:
        pt_dict["group"] = g_vals
    if rids is not None:
        pt_dict["_row_id"] = rids
    pt_df = pl.DataFrame(pt_dict)

    pt_enc: dict[str, Any] = {
        "x": alt.X("x:Q", scale=x_scale, axis=x_axis),
        "y": alt.Y("y:Q", scale=y_scale, axis=y_axis),
        "tooltip": [
            alt.Tooltip("x:Q", title=eff_x, format=".3f"),
            alt.Tooltip("y:Q", title=eff_y, format=".3f"),
        ],
    }
    if g_vals is not None and group_order is not None:
        pt_enc["color"] = alt.Color(
            "group:N",
            sort=list(group_order),
            title=group_title,
            legend=alt.Legend(title=group_title),
        )
        pt_enc["tooltip"].insert(0, alt.Tooltip("group:N", title=group_title))

    if rids is not None:
        sel = alt.selection_point(name="jasp_select", fields=["_row_id"], toggle=True)
        pt_enc["opacity"] = alt.condition(sel, alt.value(0.85), alt.value(0.2))
        layers.append(alt.Chart(pt_df).mark_circle(size=48, clip=True).encode(**pt_enc).add_params(sel))
    else:
        layers.append(alt.Chart(pt_df).mark_circle(size=48, opacity=0.75, clip=True).encode(**pt_enc))

    # Optional r = ... text annotation
    if show_r and r_value is not None and math.isfinite(r_value):
        ann_df = pl.DataFrame(
            {
                "xa": [x_dom[0] + 0.04 * (x_dom[1] - x_dom[0])],
                "ya": [y_dom[1] - 0.06 * (y_dom[1] - y_dom[0])],
                "lbl": [f"r = {r_value:.3f}"],
            }
        )
        layers.append(
            alt.Chart(ann_df)
            .mark_text(align="left", baseline="top", fontSize=12, fontWeight="bold", clip=True)
            .encode(
                x=alt.X("xa:Q", scale=x_scale, axis=x_axis),
                y=alt.Y("ya:Q", scale=y_scale, axis=y_axis),
                text="lbl:N",
            )
        )

    chart = alt.layer(*layers)
    if g_vals is not None:
        chart = chart.resolve_scale(color="shared").resolve_legend(color="shared")
    return chart.properties(width=max(260, min(900, int(width))), height=max(240, min(800, int(height))))


# ---------------------------------------------------------------------------
# 6. Meta-Analysis Forest Plot (Study Squares, CI Whiskers, Diamond Polygons, PIs)
# ---------------------------------------------------------------------------

def build_meta_forest_plot(
    study_rows: list[dict[str, Any]],
    meta_rows: list[dict[str, Any]],
    diff_rows: list[dict[str, Any]] | None = None,
    *,
    effect_title: str = "Effect Size",
    xlab: str = "auto",
    xmin: Any = "auto",
    xmax: Any = "auto",
    xbreaks: Any = "auto",
    mark_zero: bool = False,
    include_pis: bool = False,
    report_cis: bool = False,
    diamond_height: float = 0.25,
    compare_fe_re: bool = False,
    width: int = 600,
    height: int = 480,
) -> alt.LayerChart:
    """Build theme-free Vega-Lite v6 ESCI forest plot with true polygon diamond summary markers."""
    has_mod = any("moderator" in r and r["moderator"] for r in study_rows)
    # Build ordered y-axis rows (y_idx = N .. 1 top-to-bottom)
    ordered_entries: list[dict[str, Any]] = []

    if has_mod:
        # Group studies by moderator level matching meta_rows order (skipping 'Overall')
        sub_levels = [r["moderator_variable_level"] for r in meta_rows if r["moderator_variable_level"] != "Overall"]
        for lvl in sub_levels:
            for st in study_rows:
                if st.get("moderator") == lvl:
                    ordered_entries.append({"kind": "study", "group": lvl, **st})
            m_sub = next((m for m in meta_rows if m["moderator_variable_level"] == lvl), None)
            if m_sub is not None:
                ordered_entries.append({"kind": "diamond", "group": lvl, "label": f"Subtotal: {lvl}", **m_sub})
        m_ov = next((m for m in meta_rows if m["moderator_variable_level"] == "Overall"), None)
        if m_ov is not None:
            ordered_entries.append({"kind": "diamond", "group": "Overall", "label": "Overall", **m_ov})
        if diff_rows and len(diff_rows) >= 3:
            d_row = diff_rows[-1]
            ordered_entries.append(
                {
                    "kind": "difference",
                    "group": "Difference",
                    "label": f"Diff: {d_row['moderator_level']}",
                    **d_row,
                }
            )
    else:
        for st in study_rows:
            ordered_entries.append({"kind": "study", "group": "Study", **st})
        for m in meta_rows:
            ordered_entries.append({"kind": "diamond", "group": "Overall", "label": "Overall", **m})

    n_rows = len(ordered_entries)
    y_labels: dict[int, str] = {}
    all_x: list[float] = []
    if mark_zero:
        all_x.append(0.0)

    study_pts: list[dict[str, Any]] = []
    diamond_polys: list[dict[str, Any]] = []
    diamond_tips: list[dict[str, Any]] = []
    pi_bars: list[dict[str, Any]] = []
    ci_texts: list[dict[str, Any]] = []
    diff_pts: list[dict[str, Any]] = []

    dh = max(0.12, min(0.42, float(diamond_height)))

    for idx, entry in enumerate(ordered_entries):
        y_pos = float(n_rows - idx)
        lbl = str(entry.get("label", f"Row {idx + 1}"))
        est = float(entry["effect_size"])
        ll = float(entry["LL"])
        ul = float(entry["UL"])
        y_labels[int(y_pos)] = lbl
        all_x.extend([est, ll, ul])

        if report_cis and math.isfinite(est) and math.isfinite(ll) and math.isfinite(ul):
            ci_texts.append(
                {
                    "y": y_pos,
                    "ci_str": f"{est:.2f} [{ll:.2f}, {ul:.2f}]",
                }
            )

        kind = entry["kind"]
        if kind == "study":
            wt = float(entry.get("weight", 1.0))
            study_pts.append(
                {
                    "y": y_pos,
                    "label": lbl,
                    "group": str(entry.get("group", "Study")),
                    "est": est,
                    "ll": ll,
                    "ul": ul,
                    "weight": wt,
                }
            )
        elif kind == "diamond":
            grp = str(entry.get("group", "Overall"))
            # Construct diamond as two pre-sorted vertical area halves (upper & lower triangles)
            # x sorted: [ll, est, ul]; upper y2: [y_pos, y_pos + dh, y_pos], lower y2: [y_pos, y_pos - dh, y_pos]
            did = f"d_{idx}"
            for xv, y_hi, y_lo in [(ll, y_pos, y_pos), (est, y_pos + dh, y_pos - dh), (ul, y_pos, y_pos)]:
                diamond_polys.append(
                    {"id": did, "group": grp, "x": xv, "y_mid": y_pos, "y_hi": y_hi, "y_lo": y_lo}
                )
            diamond_tips.append(
                {"y": y_pos, "label": lbl, "group": grp, "est": est, "ll": ll, "ul": ul}
            )
            if compare_fe_re and entry.get("FE_effect_size") is not None:
                fe_e = float(entry["FE_effect_size"])
                fe_w = float(entry.get("FE_CI_width", 0.0))
                if math.isfinite(fe_e) and fe_w > 0:
                    fe_ll, fe_ul = fe_e - 0.5 * fe_w, fe_e + 0.5 * fe_w
                    all_x.extend([fe_ll, fe_ul])
                    pi_bars.append({"y": y_pos - dh * 0.7, "lo": fe_ll, "hi": fe_ul, "kind": "FE CI"})
            if include_pis and entry.get("PI_LL") is not None and entry.get("PI_UL") is not None:
                p_lo, p_hi = float(entry["PI_LL"]), float(entry["PI_UL"])
                if math.isfinite(p_lo) and math.isfinite(p_hi):
                    all_x.extend([p_lo, p_hi])
                    pi_bars.append({"y": y_pos, "lo": p_lo, "hi": p_hi, "kind": "PI"})
        else:
            diff_pts.append({"y": y_pos, "label": lbl, "est": est, "ll": ll, "ul": ul})

    x_dom = _safe_domain(all_x, lo_override=numeric_fix(xmin, None), hi_override=numeric_fix(xmax, None), pad_frac=0.10)
    if report_cis:
        # Leave right-hand room for CI annotations
        span = x_dom[1] - x_dom[0]
        x_text = x_dom[1] + 0.03 * span
        x_dom = [x_dom[0], x_dom[1] + 0.38 * span]
    else:
        x_text = x_dom[1]

    eff_x = text_fix(xlab, effect_title)
    xb_cnt = numeric_fix(xbreaks, None)
    x_scale = alt.Scale(domain=x_dom)
    x_axis = _axis_obj(eff_x, int(xb_cnt) if xb_cnt else None)

    y_dom = [0.2, float(n_rows) + 0.8]
    y_ticks = list(range(1, n_rows + 1))
    y_cases = " : ".join(f"datum.value == {k} ? {json.dumps(v)}" for k, v in sorted(y_labels.items()))
    y_axis = alt.Axis(title="", values=y_ticks, labelExpr=f"{y_cases} : ''", grid=False)
    y_scale = alt.Scale(domain=y_dom)

    layers: list[alt.Chart] = []

    # Optional vertical line at 0
    if mark_zero:
        layers.append(
            alt.Chart(pl.DataFrame({"x0": [0.0]}))
            .mark_rule(strokeDash=[4, 4], strokeWidth=1.2, opacity=0.65, clip=True)
            .encode(x=alt.X("x0:Q", scale=x_scale, axis=x_axis))
        )

    # Prediction intervals (dashed horizontal whiskers behind diamonds)
    if pi_bars:
        pidf = pl.DataFrame(pi_bars)
        layers.append(
            alt.Chart(pidf)
            .mark_rule(strokeDash=[4, 3], strokeWidth=1.6, opacity=0.75, clip=True)
            .encode(
                x=alt.X("lo:Q", scale=x_scale, axis=x_axis),
                x2="hi:Q",
                y=alt.Y("y:Q", scale=y_scale, axis=y_axis),
            )
        )

    # Study CI whiskers & weight-scaled square markers
    if study_pts:
        stdf = pl.DataFrame(study_pts)
        layers.append(
            alt.Chart(stdf)
            .mark_rule(strokeWidth=1.4, clip=True)
            .encode(
                x=alt.X("ll:Q", scale=x_scale, axis=x_axis),
                x2="ul:Q",
                y=alt.Y("y:Q", scale=y_scale, axis=y_axis),
            )
        )
        sq_enc: dict[str, Any] = {
            "x": alt.X("est:Q", scale=x_scale, axis=x_axis),
            "y": alt.Y("y:Q", scale=y_scale, axis=y_axis),
            "size": alt.Size("weight:Q", legend=None, scale=alt.Scale(range=[30, 170])),
            "tooltip": [
                alt.Tooltip("label:N", title="Study"),
                alt.Tooltip("est:Q", title=effect_title, format=".4f"),
                alt.Tooltip("ll:Q", title="CI LL", format=".4f"),
                alt.Tooltip("ul:Q", title="CI UL", format=".4f"),
                alt.Tooltip("weight:Q", title="Weight (%)", format=".2f"),
            ],
        }
        if has_mod:
            sq_enc["color"] = alt.Color("group:N", title="Group", legend=alt.Legend(title="Group"))
        layers.append(alt.Chart(stdf).mark_point(shape="square", filled=True, clip=True).encode(**sq_enc))

    # True summary diamond polygons (upper + lower filled triangles)
    if diamond_polys:
        dpdf = pl.DataFrame(diamond_polys)
        for y2_col in ("y_hi", "y_lo"):
            d_enc: dict[str, Any] = {
                "x": alt.X("x:Q", scale=x_scale, axis=x_axis),
                "y": alt.Y("y_mid:Q", scale=y_scale, axis=y_axis),
                "y2": f"{y2_col}:Q",
                "detail": "id:N",
            }
            if has_mod:
                d_enc["color"] = alt.Color("group:N", title="Group", legend=alt.Legend(title="Group"))
            layers.append(alt.Chart(dpdf).mark_area(opacity=0.85, clip=True).encode(**d_enc))
        # Hover tooltip anchor at diamond center
        dtdf = pl.DataFrame(diamond_tips)
        layers.append(
            alt.Chart(dtdf)
            .mark_point(shape="diamond", filled=True, size=45, opacity=0.01, clip=True)
            .encode(
                x=alt.X("est:Q", scale=x_scale, axis=x_axis),
                y=alt.Y("y:Q", scale=y_scale, axis=y_axis),
                tooltip=[
                    alt.Tooltip("label:N", title="Summary"),
                    alt.Tooltip("est:Q", title=effect_title, format=".4f"),
                    alt.Tooltip("ll:Q", title="CI LL", format=".4f"),
                    alt.Tooltip("ul:Q", title="CI UL", format=".4f"),
                ],
            )
        )

    # Moderator difference row (triangle marker + CI whisker)
    if diff_pts:
        dfdf = pl.DataFrame(diff_pts)
        layers.append(
            alt.Chart(dfdf)
            .mark_rule(strokeWidth=2.2, clip=True)
            .encode(
                x=alt.X("ll:Q", scale=x_scale, axis=x_axis),
                x2="ul:Q",
                y=alt.Y("y:Q", scale=y_scale, axis=y_axis),
            )
        )
        layers.append(
            alt.Chart(dfdf)
            .mark_point(shape="triangle-up", filled=True, size=95, clip=True)
            .encode(
                x=alt.X("est:Q", scale=x_scale, axis=x_axis),
                y=alt.Y("y:Q", scale=y_scale, axis=y_axis),
                tooltip=[
                    alt.Tooltip("label:N", title="Contrast"),
                    alt.Tooltip("est:Q", title="Difference", format=".4f"),
                    alt.Tooltip("ll:Q", title="CI LL", format=".4f"),
                    alt.Tooltip("ul:Q", title="CI UL", format=".4f"),
                ],
            )
        )

    # Optional right-aligned CI text labels
    if report_cis and ci_texts:
        tdf = pl.DataFrame(ci_texts).with_columns(pl.lit(x_text).alias("xt"))
        layers.append(
            alt.Chart(tdf)
            .mark_text(align="left", fontSize=10, clip=True)
            .encode(
                x=alt.X("xt:Q", scale=x_scale, axis=x_axis),
                y=alt.Y("y:Q", scale=y_scale, axis=y_axis),
                text="ci_str:N",
            )
        )

    chart = alt.layer(*layers)
    if has_mod:
        chart = chart.resolve_scale(color="shared").resolve_legend(color="shared")

    eff_h = max(240, min(950, max(int(height), n_rows * 24 + 80)))
    return chart.properties(width=max(360, min(950, int(width))), height=eff_h)
