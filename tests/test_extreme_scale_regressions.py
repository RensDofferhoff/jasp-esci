"""Regression tests for extreme-scale numeric inputs in `jasp_esci`."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import polars as pl

import jasp.testing as jt
import jasp_esci as je
from jasp_esci._stats import contrast_means, ratio_medians_independent, smd_independent_contrast, smd_paired


def test_smd_and_welch_scale_invariance_extreme_magnitudes() -> None:
    """`smd_paired`, `smd_independent_contrast`, and `contrast_means` must not overflow or underflow."""
    base_smd = smd_paired(1.0, 2.0, 1.5, 2.5, 40, 0.5)
    for mult in (1e99, 1e-100):
        scaled = smd_paired(1.0 * mult, 2.0 * mult, 1.5 * mult, 2.5 * mult, 40, 0.5)
        assert math.isclose(scaled["effect_size"], base_smd["effect_size"], rel_tol=1e-12)
        assert math.isclose(scaled["SE"], base_smd["SE"], rel_tol=1e-12)

    base_ind = smd_independent_contrast([1.0, 2.0], [1.2, 1.8], [30, 35], [-1.0, 1.0], assume_equal_variance=False)
    base_con = contrast_means([1.0, 2.0], [1.2, 1.8], [30, 35], [-1.0, 1.0], assume_equal_variance=False)
    for mult in (1e99, 1e-100):
        s_ind = smd_independent_contrast(
            [1.0 * mult, 2.0 * mult], [1.2 * mult, 1.8 * mult], [30, 35], [-1.0, 1.0], assume_equal_variance=False
        )
        s_con = contrast_means(
            [1.0 * mult, 2.0 * mult], [1.2 * mult, 1.8 * mult], [30, 35], [-1.0, 1.0], assume_equal_variance=False
        )
        assert math.isclose(s_ind["effect_size"], base_ind["effect_size"], rel_tol=1e-12)
        assert math.isclose(s_ind["SE"], base_ind["SE"], rel_tol=1e-12)
        assert math.isclose(s_con["df"], base_con["df"], rel_tol=1e-12)


def test_esci_analyses_on_wide_and_exponential_columns(tmp_path: Path) -> None:
    """`jasp_estimate_mdiff_paired` on ~1e99 and `jasp_estimate_mdiff_two` on 1e57 must not raise OverflowError."""
    rng = np.random.default_rng(11)
    n = 60
    df = pl.DataFrame(
        {
            "wide": rng.normal(0.0, 5e99, size=n),
            "normal": rng.normal(0.0, 1.0, size=n),
            "expon": np.geomspace(1e-40, 3.44e57, n),
            "grp": ["m" if i % 2 == 0 else "f" for i in range(n)],
        }
    )
    ds = jt.make_dataset(df, tmp_path / "esci_ext.arrow", column_types={"grp": "nominal"})

    out_paired = jt.run_analysis(
        je.MODULE.analyses["jasp_estimate_mdiff_paired"],
        ds,
        {"reference_measure": "wide", "comparison_measure": "normal"},
    )
    jt.assert_valid_document(out_paired.document)

    out_two = jt.run_analysis(
        je.MODULE.analyses["jasp_estimate_mdiff_two"],
        ds,
        {"outcome_variable": ["expon"], "grouping_variable": "grp", "show_ratio": True},
    )
    jt.assert_valid_document(out_two.document)

    # Direct check on huge exponent inside ratio_medians_independent
    r = ratio_medians_independent(np.geomspace(1e-20, 1e57, 30), np.geomspace(1e-20, 1e50, 30))
    assert r["UL"] == float("inf") or math.isfinite(r["UL"])
