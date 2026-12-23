"""ESCI Describe analysis (`jasp_describe`)."""

from __future__ import annotations

from typing import Any

import numpy as np
from pydantic import field_validator

import jasp

from ._common import (
    emit_table,
    EsciBaseOptions,
    ScatterplotOptionsMixin,
    ci_label,
    coerce_bool,
    coerce_float,
    coerce_str,
    col_display,
    has_dataset_columns,
)
from ._plots import build_describe_dotplot, build_describe_histogram
from ._stats import describe_vector


class DescribeOptions(EsciBaseOptions, ScatterplotOptionsMixin):
    outcome_variable: str = ""
    mark_mean: bool = False
    mark_median: bool = False
    mark_sd: bool = False
    mark_quartiles: bool = False
    mark_z_lines: bool = False
    mark_percentile: float = 0.0
    color: str = "black"
    fill_regular: str = "#008DF9"
    fill_highlighted: str = "#E20134"

    @field_validator("outcome_variable", "color", "fill_regular", "fill_highlighted", mode="before")
    @classmethod
    def _v_str(cls, v: Any) -> str:
        return coerce_str(v, "")

    @field_validator("mark_mean", "mark_median", "mark_sd", "mark_quartiles", "mark_z_lines", mode="before")
    @classmethod
    def _v_bool(cls, v: Any) -> bool:
        return coerce_bool(v, False)

    @field_validator("mark_percentile", mode="before")
    @classmethod
    def _v_pct(cls, v: Any) -> float:
        return coerce_float(v, 0.0)


@jasp.step(cache="auto")
def _compute_describe_step(
    sub: jasp.DatasetView,
    col: str,
    conf_level: float,
) -> dict[str, Any]:
    df = sub.to_polars(include_row_id=True)
    rids = df["__row_id"].to_list()
    raw_series = df[col].cast(float, strict=False)
    arr = raw_series.to_numpy().astype(np.float64, copy=False)
    n_total = int(arr.size)
    mask = np.isfinite(arr)
    vals = arr[mask]
    valid_rids = [int(rids[i]) for i, ok in enumerate(mask) if ok]
    missing = n_total - int(vals.size)
    disp = col_display(sub, col)
    desc = describe_vector(vals, name=disp, conf_level=conf_level, missing=missing, order_stat_median_ci=True)
    return {
        "desc": desc,
        "values": vals,
        "row_ids": valid_rids,
        "display_name": disp,
    }


@jasp.analysis("jasp_describe")
def run_jasp_describe(data: jasp.Dataset, opts: DescribeOptions) -> jasp.Report:
    report = jasp.Report()
    ci_lbl = ci_label(opts.conf_level)

    cols: list[jasp.TableColumn] = [
        jasp.TableColumn(key="outcome_variable_name", label="Outcome variable", type="string", combineAbove=True),
        jasp.TableColumn(key="mean", label="M", type="number"),
    ]
    if opts.show_details:
        cols.extend(
            [
                jasp.TableColumn(key="mean_LL", label="LL", type="number", overtitle=ci_lbl),
                jasp.TableColumn(key="mean_UL", label="UL", type="number", overtitle=ci_lbl),
                jasp.TableColumn(key="moe", label="MoE", type="number"),
                jasp.TableColumn(key="mean_SE", label="SE_Mean", type="number"),
            ]
        )
    cols.append(jasp.TableColumn(key="median", label="Mdn", type="number"))
    if opts.show_details:
        cols.extend(
            [
                jasp.TableColumn(key="median_LL", label="LL", type="number", overtitle=ci_lbl),
                jasp.TableColumn(key="median_UL", label="UL", type="number", overtitle=ci_lbl),
            ]
        )
    cols.extend(
        [
            jasp.TableColumn(key="sd", label="s", type="number"),
            jasp.TableColumn(key="min", label="Minimum", type="number"),
            jasp.TableColumn(key="max", label="Maximum", type="number"),
            jasp.TableColumn(key="q1", label="25th", type="number", overtitle="Percentile"),
            jasp.TableColumn(key="q3", label="75th", type="number", overtitle="Percentile"),
            jasp.TableColumn(key="n", label="N", type="int"),
            jasp.TableColumn(key="missing", label="Missing", type="int"),
        ]
    )
    if opts.show_details:
        cols.append(jasp.TableColumn(key="df", label="df", type="int"))

    ready = bool(opts.outcome_variable) and has_dataset_columns(data, [opts.outcome_variable])
    if not ready:
        emit_table(report, "overviewTable", "Overview", columns=cols, rows=[])
        return report

    sub = data.select([opts.outcome_variable])
    res = _compute_describe_step(sub, opts.outcome_variable, opts.conf_level)
    desc = res["desc"]
    if desc["n"] < 3:
        report.callout(
            "insufficient_obs",
            f"Variable '{res['display_name']}' requires at least 3 valid observations (found {desc['n']}).",
            level="warning",
            title="Insufficient Observations",
        )
        emit_table(report, "overviewTable", "Overview", columns=cols, rows=[])
        return report

    emit_table(report, "overviewTable", "Overview", columns=cols, rows=[desc])

    w = max(260, min(900, int(opts.sp_plot_width)))
    h = max(200, min(700, int(opts.sp_plot_height)))
    hist_chart, x_dom = build_describe_histogram(
        res["values"],
        var_label=res["display_name"],
        bins=opts.histogram_bins,
        mark_mean=opts.mark_mean,
        mark_median=opts.mark_median,
        mark_sd=opts.mark_sd,
        mark_quartiles=opts.mark_quartiles,
        mark_z_lines=opts.mark_z_lines,
        mark_percentile=opts.mark_percentile,
        xlab=opts.sp_xlab,
        ylab=opts.sp_ylab,
        xmin=opts.sp_xmin,
        xmax=opts.sp_xmax,
        ymin=opts.sp_ymin,
        ymax=opts.sp_ymax,
        xbreaks=opts.sp_xbreaks,
        ybreaks=opts.sp_ybreaks,
        width=w,
        height=h,
    )
    report.plot("histogram", "Histogram", hist_chart, width=w, height=h)

    dot_h = max(160, int(round(h * 0.66)))
    dot_chart = build_describe_dotplot(
        res["values"],
        row_ids=res["row_ids"],
        var_label=res["display_name"],
        x_dom=x_dom,
        mark_mean=opts.mark_mean,
        mark_median=opts.mark_median,
        mark_percentile=opts.mark_percentile,
        xlab=opts.sp_xlab,
        xbreaks=opts.sp_xbreaks,
        width=w,
        height=dot_h,
    )
    report.plot("dotplot", "Dotplot", dot_chart, width=w, height=dot_h)

    return report
