"""NEO Python NG ESCI (Estimation Statistics & Meta-Analysis) JASP module."""

from __future__ import annotations

from importlib.resources import files
from pathlib import Path

import jasp

from .correlations import (
    EstimateRDiffTwoOptions,
    EstimateROptions,
    run_jasp_estimate_r,
    run_jasp_estimate_rdiff_two,
)
from .describe import DescribeOptions, run_jasp_describe
from .means import (
    EstimateMDiff2x2Options,
    EstimateMDiffIndContrastOptions,
    EstimateMDiffOneOptions,
    EstimateMDiffPairedOptions,
    EstimateMDiffTwoOptions,
    run_jasp_estimate_mdiff_2x2,
    run_jasp_estimate_mdiff_ind_contrast,
    run_jasp_estimate_mdiff_one,
    run_jasp_estimate_mdiff_paired,
    run_jasp_estimate_mdiff_two,
)
from .meta import (
    MetaMDiffTwoOptions,
    MetaMeanOptions,
    MetaPDiffTwoOptions,
    MetaProportionOptions,
    MetaROptions,
    run_jasp_meta_mdiff_two,
    run_jasp_meta_mean,
    run_jasp_meta_pdiff_two,
    run_jasp_meta_proportion,
    run_jasp_meta_r,
)
from .proportions import (
    EstimatePDiffOneOptions,
    EstimatePDiffPairedOptions,
    EstimatePDiffTwoOptions,
    run_jasp_estimate_pdiff_one,
    run_jasp_estimate_pdiff_paired,
    run_jasp_estimate_pdiff_two,
)

__all__ = [
    "MODULE",
    "DescribeOptions",
    "EstimateMDiffOneOptions",
    "EstimateMDiffTwoOptions",
    "EstimateMDiffPairedOptions",
    "EstimateMDiffIndContrastOptions",
    "EstimateMDiff2x2Options",
    "EstimateROptions",
    "EstimateRDiffTwoOptions",
    "EstimatePDiffOneOptions",
    "EstimatePDiffTwoOptions",
    "EstimatePDiffPairedOptions",
    "MetaMeanOptions",
    "MetaMDiffTwoOptions",
    "MetaROptions",
    "MetaProportionOptions",
    "MetaPDiffTwoOptions",
    "run_jasp_describe",
    "run_jasp_estimate_mdiff_one",
    "run_jasp_estimate_mdiff_two",
    "run_jasp_estimate_mdiff_paired",
    "run_jasp_estimate_mdiff_ind_contrast",
    "run_jasp_estimate_mdiff_2x2",
    "run_jasp_estimate_r",
    "run_jasp_estimate_rdiff_two",
    "run_jasp_estimate_pdiff_one",
    "run_jasp_estimate_pdiff_two",
    "run_jasp_estimate_pdiff_paired",
    "run_jasp_meta_mean",
    "run_jasp_meta_mdiff_two",
    "run_jasp_meta_r",
    "run_jasp_meta_proportion",
    "run_jasp_meta_pdiff_two",
]

_UI_DIR = Path(str(files("jasp_esci") / "jaspEsciNeo"))

MODULE = jasp.JaspModule(
    name="jaspEsciNeo",
    version="0.1.0",
    analyses={
        "jasp_describe": run_jasp_describe,
        "jasp_estimate_mdiff_one": run_jasp_estimate_mdiff_one,
        "jasp_estimate_mdiff_two": run_jasp_estimate_mdiff_two,
        "jasp_estimate_mdiff_paired": run_jasp_estimate_mdiff_paired,
        "jasp_estimate_mdiff_ind_contrast": run_jasp_estimate_mdiff_ind_contrast,
        "jasp_estimate_mdiff_2x2": run_jasp_estimate_mdiff_2x2,
        "jasp_estimate_r": run_jasp_estimate_r,
        "jasp_estimate_rdiff_two": run_jasp_estimate_rdiff_two,
        "jasp_estimate_pdiff_one": run_jasp_estimate_pdiff_one,
        "jasp_estimate_pdiff_two": run_jasp_estimate_pdiff_two,
        "jasp_estimate_pdiff_paired": run_jasp_estimate_pdiff_paired,
        "jasp_meta_mean": run_jasp_meta_mean,
        "jasp_meta_mdiff_two": run_jasp_meta_mdiff_two,
        "jasp_meta_r": run_jasp_meta_r,
        "jasp_meta_proportion": run_jasp_meta_proportion,
        "jasp_meta_pdiff_two": run_jasp_meta_pdiff_two,
    },
    isolation="shared",
    ui_dir=_UI_DIR if _UI_DIR.is_dir() else None,
)
