"""Comprehensive test suite for `jasp_esci` (all 16 NEO Python NG ESCI analyses)."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import pytest

import jasp
from jasp.testing import (
    assert_no_leaked_tokens,
    assert_valid_module,
    make_encoded_dataset,
    run,
)
from jasp_esci import MODULE


CLASSIC_TESTS_DIR = Path("/home/sp42/jasp-desktop/tmp/classic_refs/jaspEsci/tests/testthat")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _run(name: str, ds: Any, opts: dict[str, Any], **kwargs: Any) -> Any:
    return run(MODULE.get_analysis(name), ds, opts, **kwargs)


def make_dataset(df: pl.DataFrame, path: Path) -> jasp.Dataset:
    return jasp.Dataset.from_polars(df, path)


def _get_node(doc: jasp.ResultDocument, node_id: str) -> Any:
    for node in doc.nodes:
        if node.id == node_id:
            return node
    raise KeyError(f"Node '{node_id}' not found in {[n.id for n in doc.nodes]}")


def _table_rows(doc: jasp.ResultDocument, node_id: str) -> list[dict[str, Any]]:
    node = _get_node(doc, node_id)
    assert node.type == "table"
    assert node.rows is not None
    return node.rows


def _plots(doc: jasp.ResultDocument) -> list[Any]:
    return [n for n in doc.nodes if n.type == "plot"]


def _load_classic_csv(filename: str, tmp_path: Path, enum_orders: dict[str, list[str]] | None = None) -> jasp.Dataset | None:
    csv_path = CLASSIC_TESTS_DIR / filename
    if not csv_path.exists():
        return None
    df = pl.read_csv(csv_path, null_values=["", "NA", "NaN"])
    if enum_orders:
        exprs = []
        for col, lvls in enum_orders.items():
            if col in df.columns:
                exprs.append(pl.col(col).cast(pl.String).cast(pl.Enum(lvls)))
        if exprs:
            df = df.with_columns(exprs)
    return make_dataset(df, tmp_path / f"{filename}.arrow")


def _synth_means_df() -> pl.DataFrame:
    rng = np.random.default_rng(42)
    n1, n2 = 24, 20
    g1 = rng.normal(40.0, 12.0, size=n1)
    g2 = rng.normal(52.0, 14.0, size=n2)
    y1 = np.concatenate([g1, g2])
    y2 = y1 + rng.normal(8.0, 5.0, size=n1 + n2)
    cond = ["More Practice"] * n1 + ["Self-Explain"] * n2
    arm = (["Control", "Treatment"] * 22)[: n1 + n2]
    return pl.DataFrame(
        {
            "Pretest": y1,
            "Posttest": y2,
            "Condition": pl.Series(cond, dtype=pl.Enum(["More Practice", "Self-Explain"])),
            "Arm": pl.Series(arm, dtype=pl.Enum(["Control", "Treatment"])),
        }
    )


def _synth_3group_df() -> pl.DataFrame:
    rng = np.random.default_rng(101)
    vals = np.concatenate(
        [
            rng.normal(10.0, 2.5, size=15),
            rng.normal(13.5, 2.8, size=15),
            rng.normal(16.0, 3.0, size=15),
        ]
    )
    grp = ["Control"] * 15 + ["LowDose"] * 15 + ["HighDose"] * 15
    return pl.DataFrame(
        {
            "Score": vals,
            "Dose": pl.Series(grp, dtype=pl.Enum(["Control", "LowDose", "HighDose"])),
        }
    )


def _synth_prop_df() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "Outcome": pl.Series(
                ["Yes"] * 18 + ["No"] * 22 + ["Yes"] * 28 + ["No"] * 12,
                dtype=pl.Enum(["Yes", "No"]),
            ),
            "FollowUp": pl.Series(
                ["Yes"] * 14 + ["No"] * 4 + ["Yes"] * 6 + ["No"] * 16 + ["Yes"] * 24 + ["No"] * 4 + ["Yes"] * 5 + ["No"] * 7,
                dtype=pl.Enum(["Yes", "No"]),
            ),
            "Group": pl.Series(
                ["Control"] * 40 + ["Intervention"] * 40,
                dtype=pl.Enum(["Control", "Intervention"]),
            ),
        }
    )


def _synth_meta_mean_df() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "study": [f"Study {i + 1}" for i in range(6)],
            "mod": pl.Series(["Lab", "Lab", "Lab", "Online", "Online", "Online"], dtype=pl.Enum(["Lab", "Online"])),
            "m": [0.22, 0.31, 0.28, 0.45, 0.51, 0.39],
            "s": [0.40, 0.42, 0.38, 0.45, 0.41, 0.44],
            "n": [50, 65, 45, 80, 70, 60],
            "d": [0.54, 0.72, 0.72, 0.99, 1.23, 0.87],
        }
    )


def _synth_meta_mdiff_df() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "study": [f"Site {i + 1}" for i in range(6)],
            "region": pl.Series(["USA", "USA", "USA", "Intl", "Intl", "Intl"], dtype=pl.Enum(["USA", "Intl"])),
            "m_ref": [10.2, 9.8, 10.5, 11.0, 10.1, 9.9],
            "sd_ref": [2.4, 2.6, 2.2, 2.5, 2.3, 2.7],
            "n_ref": [40, 50, 35, 45, 55, 38],
            "m_comp": [11.4, 10.9, 12.1, 11.8, 11.2, 10.5],
            "sd_comp": [2.5, 2.3, 2.4, 2.6, 2.5, 2.4],
            "n_comp": [42, 48, 36, 44, 52, 40],
            "d_obs": [0.48, 0.44, 0.69, 0.31, 0.45, 0.23],
            "r_pair": [0.55, 0.60, 0.50, 0.62, 0.58, 0.52],
        }
    )


def _synth_meta_r_df() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "study": [f"Paper {i + 1}" for i in range(6)],
            "instr": pl.Series(["Strings", "Strings", "Strings", "Keys", "Keys", "Keys"], dtype=pl.Enum(["Strings", "Keys"])),
            "r": [0.62, 0.48, 0.55, 0.31, 0.25, 0.38],
            "n": [85, 60, 110, 95, 70, 80],
        }
    )


def _synth_meta_prop_df() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "study": ["S1", "S2", "S3", "S4"],
            "setting": pl.Series(["Online", "Online", "In-Person", "In-Person"], dtype=pl.Enum(["Online", "In-Person"])),
            "ref_c": [33, 25, 18, 22],
            "ref_n": [101, 95, 80, 90],
            "comp_c": [48, 40, 24, 30],
            "comp_n": [105, 98, 82, 92],
        }
    )


# ===========================================================================
# Layer 0: Module & QML Validation (0 warnings across all 16 analyses)
# ===========================================================================

def test_module_and_qml_options_valid() -> None:
    issues = assert_valid_module(MODULE, check_qml_options=True)
    assert issues == [], f"Unexpected validation issues: {issues}"
    assert len(MODULE.analyses) == 16


# ===========================================================================
# Layer 1: All 16 Analyses — Analytical & Classic Golden Parity
# ===========================================================================

def test_01_describe(tmp_path: Path) -> None:
    ds = make_dataset(_synth_means_df(), tmp_path / "m.arrow")
    res = _run(
        "jasp_describe", ds,
        {
            "outcome_variable": "Posttest",
            "conf_level": 0.95,
            "show_details": True,
            "mark_mean": True,
            "mark_median": True,
            "mark_sd": True,
            "mark_quartiles": True,
            "mark_z_lines": True,
            "mark_percentile": 75,
        },
    )
    rows = _table_rows(res.document, "overviewTable")
    assert len(rows) == 1
    assert rows[0]["n"] == 44
    assert rows[0]["mean_LL"] < rows[0]["mean"] < rows[0]["mean_UL"]
    assert len(_plots(res.document)) == 2  # histogram + dotplot

    # Confidence level 90% vs 99% narrows/widens CI (improvement over Classic)
    r90 = _run("jasp_describe", ds, {"outcome_variable": "Posttest", "conf_level": 0.90, "show_details": True})
    r99 = _run("jasp_describe", ds, {"outcome_variable": "Posttest", "conf_level": 0.99, "show_details": True})
    w90 = _table_rows(r90.document, "overviewTable")[0]["moe"]
    w99 = _table_rows(r99.document, "overviewTable")[0]["moe"]
    assert w90 < w99

    # Golden parity against Classic data_self_explain.csv if available
    ds_c = _load_classic_csv("data_self_explain.csv", tmp_path)
    if ds_c is not None:
        rc = _run("jasp_describe", ds_c, {"outcome_variable": "Posttest", "conf_level": 0.95, "show_details": True})
        r0 = _table_rows(rc.document, "overviewTable")[0]
        assert math.isclose(r0["mean"], 48.758039215686274, rel_tol=1e-6)
        assert math.isclose(r0["mean_LL"], 42.62479257370504, rel_tol=1e-6)
        assert math.isclose(r0["mean_UL"], 54.89128585766751, rel_tol=1e-6)
        assert math.isclose(r0["sd"], 21.806747764818837, rel_tol=1e-6)
        assert r0["median"] == pytest.approx(46.67, abs=1e-4)
        assert r0["median_LL"] == pytest.approx(40.0, abs=1e-4)
        assert r0["median_UL"] == pytest.approx(60.0, abs=1e-4)


def test_02_estimate_mdiff_one_raw_and_summary(tmp_path: Path) -> None:
    ds = make_dataset(_synth_means_df(), tmp_path / "m.arrow")
    # Raw multi-var mean + HE + calculations
    r_raw = _run(
        "jasp_estimate_mdiff_one", ds,
        {
            "switch": "from_raw",
            "outcome_variable": ["Pretest", "Posttest"],
            "effect_size": "mean",
            "show_details": True,
            "show_calculations": True,
            "evaluate_hypotheses": True,
            "null_value": 40.0,
            "null_boundary": 0.0,
        },
    )
    assert len(_table_rows(r_raw.document, "overviewTable")) == 2
    assert len(_table_rows(r_raw.document, "smdTable")) == 2
    assert len(_table_rows(r_raw.document, "heTable")) == 2
    assert len(_plots(r_raw.document)) == 1

    # Raw median + ROPE interval null
    r_med = _run(
        "jasp_estimate_mdiff_one", ds,
        {
            "switch": "from_raw",
            "outcome_variable": ["Posttest"],
            "effect_size": "median",
            "evaluate_hypotheses": True,
            "null_value": 45.0,
            "null_boundary": 2.0,
        },
    )
    assert "rope" in _table_rows(r_med.document, "heTable")[0]

    # Summary mode
    r_sum = _run(
        "jasp_estimate_mdiff_one", ds,
        {
            "switch": "from_summary",
            "mean": 10.1,
            "sd": 3.0,
            "n": 20,
            "outcome_variable_name": "Reaction Time",
            "evaluate_hypotheses": True,
            "null_value": 8.0,
            "show_details": True,
        },
    )
    ov = _table_rows(r_sum.document, "overviewTable")[0]
    assert ov["outcome_variable_name"] == "Reaction Time"
    assert ov["mean"] == pytest.approx(10.1)
    assert ov["mean_SE"] == pytest.approx(3.0 / math.sqrt(20), rel=1e-6)
    assert _get_node(r_sum.document, "summary_replace").type == "callout"

    # Golden parity on Classic data_self_explain.csv
    ds_c = _load_classic_csv("data_self_explain.csv", tmp_path)
    if ds_c is not None:
        rc = _run("jasp_estimate_mdiff_one", ds_c,
            {
                "switch": "from_raw",
                "outcome_variable": ["Pretest", "Posttest"],
                "evaluate_hypotheses": True,
                "null_value": 0.0,
                "show_details": True,
            },
        )
        he0 = _table_rows(rc.document, "heTable")[0]
        assert math.isclose(he0["t"], 13.931571939485098, rel_tol=1e-6)
        assert he0["df"] == 50


def test_03_estimate_mdiff_two_raw_and_summary(tmp_path: Path) -> None:
    ds = make_dataset(_synth_means_df(), tmp_path / "m.arrow")
    r_eq = _run(
        "jasp_estimate_mdiff_two", ds,
        {
            "switch": "from_raw",
            "outcome_variable": ["Pretest", "Posttest"],
            "grouping_variable": "Condition",
            "assume_equal_variance": True,
            "show_details": True,
            "show_calculations": True,
            "show_ratio": True,
            "evaluate_hypotheses": True,
        },
    )
    assert len(_table_rows(r_eq.document, "overviewTable")) == 4
    assert len(_table_rows(r_eq.document, "es_m_differenceTable")) == 6
    assert len(_table_rows(r_eq.document, "smdTable")) == 2
    assert len(_table_rows(r_eq.document, "es_m_ratioTable")) == 2
    assert len(_plots(r_eq.document)) == 2

    # Welch unequal variance + switched order
    r_w = _run(
        "jasp_estimate_mdiff_two", ds,
        {
            "switch": "from_raw",
            "outcome_variable": ["Posttest"],
            "grouping_variable": "Condition",
            "assume_equal_variance": False,
            "switch_comparison_order": True,
            "show_details": True,
        },
    )
    d_eq = _table_rows(r_eq.document, "es_m_differenceTable")[5]["effect_size"]
    d_w = _table_rows(r_w.document, "es_m_differenceTable")[2]["effect_size"]
    assert math.isclose(d_w, -d_eq, rel_tol=1e-9)

    # Median difference + ratio
    r_med = _run(
        "jasp_estimate_mdiff_two", ds,
        {
            "switch": "from_raw",
            "outcome_variable": ["Posttest"],
            "grouping_variable": "Condition",
            "effect_size": "median_difference",
            "show_ratio": True,
        },
    )
    assert len(_table_rows(r_med.document, "es_m_differenceTable")) == 3
    assert len(_table_rows(r_med.document, "es_m_ratioTable")) == 1

    # Summary mode
    r_sum = _run(
        "jasp_estimate_mdiff_two", ds,
        {
            "switch": "from_summary",
            "reference_mean": 10.0,
            "comparison_mean": 12.5,
            "reference_sd": 3.0,
            "comparison_sd": 3.0,
            "reference_n": 25,
            "comparison_n": 25,
            "reference_level_name": "Placebo",
            "comparison_level_name": "Drug",
            "summary_dirty": True,
            "evaluate_hypotheses": True,
            "null_boundary": 0.5,
            "rope_units": "sd",
        },
    )
    diff_row = _table_rows(r_sum.document, "es_m_differenceTable")[2]
    assert diff_row["effect_size"] == pytest.approx(2.5)
    assert "summary_replace" not in [n.id for n in r_sum.document.nodes]

    # > 2 levels warning
    ds3 = make_dataset(_synth_3group_df(), tmp_path / "g3.arrow")
    r3 = _run("jasp_estimate_mdiff_two", ds3, {"outcome_variable": ["Score"], "grouping_variable": "Dose"})
    assert _get_node(r3.document, "level_errors").level == "warning"

    # Golden parity on Classic data_self_explain.csv
    ds_c = _load_classic_csv("data_self_explain.csv", tmp_path, {"Condition": ["More Practice", "Self-Explain"]})
    if ds_c is not None:
        rc = _run("jasp_estimate_mdiff_two", ds_c,
            {
                "switch": "from_raw",
                "outcome_variable": ["Pretest", "Posttest"],
                "grouping_variable": "Condition",
                "assume_equal_variance": True,
                "show_details": True,
                "show_calculations": True,
                "show_ratio": True,
            },
        )
        diffs = _table_rows(rc.document, "es_m_differenceTable")
        assert math.isclose(diffs[2]["effect_size"], -5.978806451612904, rel_tol=1e-6)
        assert math.isclose(diffs[2]["LL"], -17.280031572398485, rel_tol=1e-6)
        assert math.isclose(diffs[2]["UL"], 5.322418669172677, rel_tol=1e-6)
        assert math.isclose(diffs[2]["s_component"], 19.607941943039467, rel_tol=1e-6)
        ratios = _table_rows(rc.document, "es_m_ratioTable")
        assert math.isclose(ratios[0]["effect_size"], 0.852904715798162, rel_tol=1e-6)
        assert math.isclose(ratios[0]["LL"], 0.6303625999553657, rel_tol=1e-6)
        assert math.isclose(ratios[0]["UL"], 1.154012713130906, rel_tol=1e-6)


def test_04_estimate_mdiff_paired_raw_and_summary(tmp_path: Path) -> None:
    ds = make_dataset(_synth_means_df(), tmp_path / "m.arrow")
    r_raw = _run(
        "jasp_estimate_mdiff_paired", ds,
        {
            "switch": "from_raw",
            "reference_measure": "Pretest",
            "comparison_measure": "Posttest",
            "show_details": True,
            "show_calculations": True,
            "show_ratio": True,
            "evaluate_hypotheses": True,
        },
    )
    assert len(_table_rows(r_raw.document, "overviewTable")) == 2
    assert len(_table_rows(r_raw.document, "es_r")) == 1
    assert len(_table_rows(r_raw.document, "es_m_differenceTable")) == 3
    assert len(_table_rows(r_raw.document, "smdTable")) == 1
    assert len(_table_rows(r_raw.document, "es_m_ratioTable")) == 1
    assert len(_plots(r_raw.document)) == 1

    # Median paired
    r_med = _run(
        "jasp_estimate_mdiff_paired", ds,
        {
            "switch": "from_raw",
            "reference_measure": "Pretest",
            "comparison_measure": "Posttest",
            "effect_size": "median_difference",
            "show_ratio": True,
        },
    )
    assert len(_table_rows(r_med.document, "es_m_differenceTable")) == 3

    # Summary enter_r and enter_sdiff consistency
    r_s1 = _run(
        "jasp_estimate_mdiff_paired", ds,
        {
            "switch": "from_summary",
            "reference_mean": 10.0,
            "comparison_mean": 12.0,
            "reference_sd": 2.1,
            "comparison_sd": 2.2,
            "n": 20,
            "enter_r_or_sdiff": "enter_r",
            "correlation": 0.7,
            "summary_dirty": True,
        },
    )
    sdiff_exact = math.sqrt(2.1**2 + 2.2**2 - 2 * 0.7 * 2.1 * 2.2)
    r_s2 = _run(
        "jasp_estimate_mdiff_paired", ds,
        {
            "switch": "from_summary",
            "reference_mean": 10.0,
            "comparison_mean": 12.0,
            "reference_sd": 2.1,
            "comparison_sd": 2.2,
            "n": 20,
            "enter_r_or_sdiff": "enter_sdiff",
            "sdiff": sdiff_exact,
            "summary_dirty": True,
        },
    )
    assert math.isclose(
        _table_rows(r_s1.document, "es_m_differenceTable")[2]["LL"],
        _table_rows(r_s2.document, "es_m_differenceTable")[2]["LL"],
        rel_tol=1e-5,
    )

    # Golden parity on Classic data_self_explain.csv
    ds_c = _load_classic_csv("data_self_explain.csv", tmp_path)
    if ds_c is not None:
        rc = _run("jasp_estimate_mdiff_paired", ds_c,
            {
                "switch": "from_raw",
                "reference_measure": "Pretest",
                "comparison_measure": "Posttest",
                "show_details": True,
                "show_calculations": True,
            },
        )
        drow = _table_rows(rc.document, "es_m_differenceTable")[2]
        assert math.isclose(drow["effect_size"], 10.456862745098036, rel_tol=1e-6)
        assert math.isclose(drow["LL"], 5.952733327083059, rel_tol=1e-6)
        assert math.isclose(drow["UL"], 14.960992163113012, rel_tol=1e-6)
        assert math.isclose(drow["s_component"], 16.014424309377603, rel_tol=1e-6)


def test_05_estimate_mdiff_ind_contrast_raw_and_summary(tmp_path: Path) -> None:
    ds3 = make_dataset(_synth_3group_df(), tmp_path / "g3.arrow")
    r_raw = _run(
        "jasp_estimate_mdiff_ind_contrast", ds3,
        {
            "switch": "from_raw",
            "outcome_variable": ["Score"],
            "grouping_variable": "Dose",
            "reference_labels": "Control",
            "comparison_labels": "LowDose, HighDose",
            "assume_equal_variance": True,
            "show_details": True,
            "evaluate_hypotheses": True,
        },
    )
    assert len(_table_rows(r_raw.document, "overviewTable")) == 3
    assert len(_table_rows(r_raw.document, "es_m_differenceTable")) == 3
    assert len(_table_rows(r_raw.document, "smdTable")) == 1
    assert len(_table_rows(r_raw.document, "heTable")) == 1
    assert len(_plots(r_raw.document)) == 1

    # Overlap & missing contrast callouts (overview + groups plot still rendered!)
    r_ov = _run(
        "jasp_estimate_mdiff_ind_contrast", ds3,
        {
            "switch": "from_raw",
            "outcome_variable": ["Score"],
            "grouping_variable": "Dose",
            "reference_labels": "Control, LowDose",
            "comparison_labels": "LowDose",
        },
    )
    assert _get_node(r_ov.document, "overlap_error").level == "warning"
    assert len(_table_rows(r_ov.document, "overviewTable")) == 3
    assert len(_plots(r_ov.document)) == 1

    # Summary from dataset columns
    sum_df = pl.DataFrame(
        {
            "grp": ["A", "B", "C"],
            "m": [10.0, 14.0, 16.0],
            "s": [2.5, 2.8, 3.0],
            "n": [20, 20, 20],
        }
    )
    ds_sum = make_dataset(sum_df, tmp_path / "ic_sum.arrow")
    r_sum = _run(
        "jasp_estimate_mdiff_ind_contrast", ds_sum,
        {
            "switch": "from_summary",
            "grouping_variable_levels": "grp",
            "means": "m",
            "sds": "s",
            "ns": "n",
            "reference_labels": "A",
            "comparison_labels": "B, C",
            "assume_equal_variance": False,
        },
    )
    drow = _table_rows(r_sum.document, "es_m_differenceTable")[2]
    assert drow["effect_size"] == pytest.approx(5.0)  # (14+16)/2 - 10


def test_06_estimate_mdiff_2x2_between_and_mixed(tmp_path: Path) -> None:
    ds = make_dataset(_synth_means_df(), tmp_path / "m2x2.arrow")
    # Fully between raw + interaction profile plot
    r_bs = _run(
        "jasp_estimate_mdiff_2x2", ds,
        {
            "design": "fully_between",
            "switch": "from_raw",
            "outcome_variable": "Posttest",
            "grouping_variable_A": "Condition",
            "grouping_variable_B": "Arm",
            "show_details": True,
            "evaluate_hypotheses": True,
            "show_interaction_plot": True,
            "show_CI": True,
        },
    )
    assert len(_table_rows(r_bs.document, "overviewTable")) == 4
    assert len(_table_rows(r_bs.document, "es_m_differenceTable")) == 15
    assert len(_table_rows(r_bs.document, "smdTable")) == 5
    assert len(_table_rows(r_bs.document, "heTable")) == 5
    assert len(_plots(r_bs.document)) == 4  # Main A, Main B, Interaction, Interaction Profile

    # Fully between median
    r_med = _run(
        "jasp_estimate_mdiff_2x2", ds,
        {
            "design": "fully_between",
            "switch": "from_raw",
            "outcome_variable": "Posttest",
            "grouping_variable_A": "Condition",
            "grouping_variable_B": "Arm",
            "effect_size": "median_difference",
        },
    )
    assert len(_table_rows(r_med.document, "es_m_differenceTable")) == 15

    # Fully between summary
    r_sum = _run(
        "jasp_estimate_mdiff_2x2", ds,
        {
            "design": "fully_between",
            "switch": "from_summary",
            "A1B1_mean": 10.0, "A1B2_mean": 15.0,
            "A2B1_mean": 10.0, "A2B2_mean": 10.0,
            "A1B1_sd": 2.1, "A1B2_sd": 2.3, "A2B1_sd": 2.2, "A2B2_sd": 2.4,
            "A1B1_n": 20, "A1B2_n": 20, "A2B1_n": 20, "A2B2_n": 20,
            "summary_dirty": True,
        },
    )
    md_sum = _table_rows(r_sum.document, "es_m_differenceTable")
    assert md_sum[2]["effect_size"] == pytest.approx(-2.5)  # Main A: (10+10)/2 - (10+15)/2
    assert md_sum[5]["effect_size"] == pytest.approx(2.5)   # Main B: (15+10)/2 - (10+10)/2
    assert md_sum[14]["effect_size"] == pytest.approx(-5.0) # Interaction: (10-10) - (15-10)

    # Mixed (RCT) raw + golden parity against data_self_explain.csv
    ds_c = _load_classic_csv("data_self_explain.csv", tmp_path, {"Condition": ["More Practice", "Self-Explain"]})
    ds_mix = ds_c if ds_c is not None else ds
    r_mix = _run(
        "jasp_estimate_mdiff_2x2", ds_mix,
        {
            "design": "mixed",
            "outcome_variable_level1": "Pretest",
            "outcome_variable_level2": "Posttest",
            "grouping_variable": "Condition",
            "outcome_variable_name": "Test score",
            "repeated_measures_name": "Time",
            "show_details": True,
            "evaluate_hypotheses": True,
            "show_interaction_plot": True,
        },
    )
    md_mix = _table_rows(r_mix.document, "es_m_differenceTable")
    assert len(md_mix) == 15
    assert "smdTable" not in [n.id for n in r_mix.document.nodes]
    if ds_c is not None:
        assert math.isclose(md_mix[2]["effect_size"], 0.4995403, rel_tol=1e-5)
        assert math.isclose(md_mix[5]["effect_size"], 11.85415, rel_tol=1e-5)
        assert math.isclose(md_mix[5]["LL"], 7.078153, rel_tol=1e-4)
        assert math.isclose(md_mix[8]["effect_size"], 18.3325, rel_tol=1e-5)
        assert math.isclose(md_mix[11]["effect_size"], 5.375806, rel_tol=1e-5)
        assert math.isclose(md_mix[14]["effect_size"], 12.95669, rel_tol=1e-5)
        assert math.isclose(md_mix[14]["LL"], 3.404693, rel_tol=1e-4)
        assert math.isclose(md_mix[14]["UL"], 22.50869, rel_tol=1e-4)


def test_07_estimate_r_raw_and_summary(tmp_path: Path) -> None:
    ds = make_dataset(_synth_means_df(), tmp_path / "r.arrow")
    r_raw = _run(
        "jasp_estimate_r", ds,
        {
            "switch": "from_raw",
            "x": "Pretest",
            "y": "Posttest",
            "show_details": True,
            "do_regression": True,
            "show_line": True,
            "show_line_CI": True,
            "show_PI": True,
            "show_residuals": True,
            "show_mean_lines": True,
            "show_r": True,
            "predict_from_x": 45.0,
            "evaluate_hypotheses": True,
        },
    )
    assert len(_table_rows(r_raw.document, "overviewTable")) == 2
    assert len(_table_rows(r_raw.document, "es_r")) == 1
    assert len(_table_rows(r_raw.document, "regression")) == 2
    assert len(_table_rows(r_raw.document, "heTable")) == 1
    assert len(_plots(r_raw.document)) == 2  # estimation plot + scatterplot

    # Summary mode
    r_sum = _run(
        "jasp_estimate_r", ds,
        {
            "switch": "from_summary",
            "r": 0.45,
            "n": 60,
            "x_variable_name": "Hours",
            "y_variable_name": "Grade",
            "summary_dirty": True,
            "evaluate_hypotheses": True,
            "null_value": 0.0,
        },
    )
    er = _table_rows(r_sum.document, "es_r")[0]
    assert er["effect_size"] == pytest.approx(0.45)
    assert er["LL"] < 0.45 < er["UL"]

    # Golden parity on Classic data_campus_involvement.csv
    ds_c = _load_classic_csv("data_campus_involvement.csv", tmp_path)
    if ds_c is not None:
        rc = _run(
            "jasp_estimate_r", ds_c,
            {
                "switch": "from_raw",
                "x": "GPA", "y": "SWB",
                "show_details": True, "do_regression": True,
                "predict_from_x": 3.351, "show_line": True, "show_line_CI": True,
                "show_PI": True, "show_residuals": True, "show_r": True,
                "evaluate_hypotheses": True,
            },
        )
        r_row = _table_rows(rc.document, "es_r")[0]
        assert math.isclose(r_row["effect_size"], 0.1413, abs_tol=1e-4)
        assert math.isclose(r_row["LL"], -0.0487, abs_tol=1e-4)
        assert math.isclose(r_row["UL"], 0.3203, abs_tol=1e-4)
        assert math.isclose(r_row["syx"], 0.726221262813139, rel_tol=1e-6)
        reg_rows = _table_rows(rc.document, "regression")
        assert math.isclose(reg_rows[0]["values"], 2.906398445852381, rel_tol=1e-6)
        assert math.isclose(reg_rows[1]["values"], 0.2120245535233802, rel_tol=1e-6)


def test_08_estimate_rdiff_two_raw_and_summary(tmp_path: Path) -> None:
    ds = make_dataset(_synth_means_df(), tmp_path / "r2.arrow")
    r_raw = _run(
        "jasp_estimate_rdiff_two", ds,
        {
            "switch": "from_raw",
            "x": "Pretest",
            "y": "Posttest",
            "grouping_variable": "Condition",
            "show_details": True,
            "do_regression": True,
            "show_line": True,
            "show_line_CI": True,
            "evaluate_hypotheses": True,
        },
    )
    assert len(_table_rows(r_raw.document, "overviewTable")) == 4
    assert len(_table_rows(r_raw.document, "es_r_difference")) == 3
    assert len(_plots(r_raw.document)) == 2

    # Summary mode Zou 2007 check
    r_sum = _run(
        "jasp_estimate_rdiff_two", ds,
        {
            "switch": "from_summary",
            "reference_r": 0.25,
            "reference_n": 50,
            "comparison_r": 0.60,
            "comparison_n": 50,
            "summary_dirty": True,
            "evaluate_hypotheses": True,
        },
    )
    rd = _table_rows(r_sum.document, "es_r_difference")
    assert rd[2]["effect_size"] == pytest.approx(0.35)
    assert rd[2]["LL"] < 0.35 < rd[2]["UL"]

    # Golden parity on Classic data_campus_involvement.csv
    ds_c = _load_classic_csv("data_campus_involvement.csv", tmp_path, {"Gender": ["Female", "Male"]})
    if ds_c is not None:
        rc = _run(
            "jasp_estimate_rdiff_two", ds_c,
            {
                "switch": "from_raw",
                "x": "GPA", "y": "SWB", "grouping_variable": "Gender",
                "show_details": True, "show_line": True, "show_line_CI": True,
                "evaluate_hypotheses": True,
            },
        )
        rdc = _table_rows(rc.document, "es_r_difference")
        assert math.isclose(rdc[0]["effect_size"], 0.3811, abs_tol=1e-4)
        assert math.isclose(rdc[1]["effect_size"], -0.0248, abs_tol=1e-4)
        assert math.isclose(rdc[2]["effect_size"], 0.4060, abs_tol=1e-4)
        assert math.isclose(rdc[2]["LL"], 0.0023, abs_tol=2e-4)
        assert math.isclose(rdc[2]["UL"], 0.7431, abs_tol=2e-4)


def test_09_estimate_pdiff_one_raw_and_summary(tmp_path: Path) -> None:
    ds = make_dataset(_synth_prop_df(), tmp_path / "p1.arrow")
    r_raw = _run(
        "jasp_estimate_pdiff_one", ds,
        {
            "switch": "from_raw",
            "outcome_variable": ["Outcome"],
            "show_details": True,
            "plot_possible": True,
            "evaluate_hypotheses": True,
            "null_value": 0.5,
        },
    )
    ov = _table_rows(r_raw.document, "overviewTable")
    assert len(ov) == 2
    assert ov[0]["cases"] == 46 and ov[0]["n"] == 80
    assert ov[0]["P"] == pytest.approx(46 / 80)
    assert len(_plots(r_raw.document)) == 1

    # Summary mode
    r_sum = _run(
        "jasp_estimate_pdiff_one", ds,
        {
            "switch": "from_summary",
            "cases": 20,
            "not_cases": 80,
            "show_details": True,
            "summary_dirty": True,
            "evaluate_hypotheses": True,
            "null_value": 0.5,
        },
    )
    ov_s = _table_rows(r_sum.document, "overviewTable")
    assert ov_s[0]["P"] == pytest.approx(0.2)
    assert ov_s[0]["P_adjusted"] == pytest.approx(22 / 104)

    # Golden parity on Classic data_campus_involvement.csv
    ds_c = _load_classic_csv(
        "data_campus_involvement.csv", tmp_path,
        {"Gender": ["Female", "Male"], "CommuterStatus": ["Commuter", "Resident"]},
    )
    if ds_c is not None:
        rc = _run(
            "jasp_estimate_pdiff_one", ds_c,
            {
                "switch": "from_raw",
                "outcome_variable": ["Gender", "CommuterStatus"],
                "show_details": True,
                "evaluate_hypotheses": True,
            },
        )
        ovc = _table_rows(rc.document, "overviewTable")
        assert math.isclose(ovc[0]["P"], 0.672566371681416, rel_tol=1e-6)
        assert math.isclose(ovc[0]["P_LL"], 0.5812487640759931, rel_tol=1e-6)
        assert math.isclose(ovc[0]["P_UL"], 0.7520845692573401, rel_tol=1e-6)
        assert math.isclose(ovc[2]["P"], 0.4778761061946903, rel_tol=1e-6)


def test_10_estimate_pdiff_two_raw_and_summary(tmp_path: Path) -> None:
    ds = make_dataset(_synth_prop_df(), tmp_path / "p2.arrow")
    r_raw = _run(
        "jasp_estimate_pdiff_two", ds,
        {
            "switch": "from_raw",
            "outcome_variable": ["Outcome"],
            "grouping_variable": "Group",
            "show_details": True,
            "show_ratio": True,
            "show_phi": True,
            "show_chi_square": True,
            "chi_table_option": "both",
            "evaluate_hypotheses": True,
        },
    )
    assert len(_table_rows(r_raw.document, "overviewTable")) == 4
    pd_rows = _table_rows(r_raw.document, "es_proportion_difference")
    assert pd_rows[2]["effect_size"] == pytest.approx(28 / 40 - 18 / 40)
    assert len(_table_rows(r_raw.document, "es_odds_ratio")) == 1
    assert len(_table_rows(r_raw.document, "es_phi")) == 1
    assert len(_table_rows(r_raw.document, "chi_square")) >= 2
    assert len(_plots(r_raw.document)) == 1

    # Summary mode: verify exact Haldane-Anscombe OR ((40.5*80.5)/(60.5*20.5))
    r_sum = _run(
        "jasp_estimate_pdiff_two", ds,
        {
            "switch": "from_summary",
            "reference_cases": 20, "reference_not_cases": 80,
            "comparison_cases": 40, "comparison_not_cases": 60,
            "show_ratio": True, "show_phi": True, "show_chi_square": True,
            "summary_dirty": True,
        },
    )
    or_row = _table_rows(r_sum.document, "es_odds_ratio")[0]
    expected_or = (40.5 * 80.5) / (60.5 * 20.5)
    assert math.isclose(or_row["effect_size"], expected_or, rel_tol=1e-9)

    # Golden parity on Classic data_campus_involvement.csv
    ds_c = _load_classic_csv(
        "data_campus_involvement.csv", tmp_path,
        {"Gender": ["Female", "Male"], "CommuterStatus": ["Commuter", "Resident"]},
    )
    if ds_c is not None:
        rc = _run(
            "jasp_estimate_pdiff_two", ds_c,
            {
                "switch": "from_raw",
                "outcome_variable": ["Gender"], "grouping_variable": "CommuterStatus",
                "show_details": True, "show_ratio": True, "show_phi": True, "show_chi_square": True,
                "evaluate_hypotheses": True,
            },
        )
        pdc = _table_rows(rc.document, "es_proportion_difference")
        assert math.isclose(pdc[2]["effect_size"], -0.05963590709353428, rel_tol=1e-6)
        assert math.isclose(pdc[2]["LL"], -0.22744717596143466, rel_tol=1e-6)
        assert math.isclose(pdc[2]["UL"], 0.11327855769445588, rel_tol=1e-6)
        phic = _table_rows(rc.document, "es_phi")[0]
        assert math.isclose(phic["effect_size"], -0.063, abs_tol=1e-3)
        assert math.isclose(phic["SE"], 0.0936, abs_tol=1e-3)


def test_11_estimate_pdiff_paired_raw_and_summary(tmp_path: Path) -> None:
    ds = make_dataset(_synth_prop_df(), tmp_path / "pp.arrow")
    r_raw = _run(
        "jasp_estimate_pdiff_paired", ds,
        {
            "switch": "from_raw",
            "reference_measure": "Outcome",
            "comparison_measure": "FollowUp",
            "show_details": True,
            "evaluate_hypotheses": True,
        },
    )
    assert len(_table_rows(r_raw.document, "overviewTable")) == 4
    assert len(_table_rows(r_raw.document, "es_proportion_difference")) == 3
    assert len(_plots(r_raw.document)) == 1

    # Summary mode
    r_sum = _run(
        "jasp_estimate_pdiff_paired", ds,
        {
            "switch": "from_summary",
            "cases_consistent": 18,
            "cases_inconsistent": 4,
            "not_cases_inconsistent": 12,
            "not_cases_consistent": 5,
            "summary_dirty": True,
            "evaluate_hypotheses": True,
        },
    )
    pd_s = _table_rows(r_sum.document, "es_proportion_difference")
    assert pd_s[2]["effect_size"] == pytest.approx((30 - 22) / 39, rel=1e-6)

    # Golden parity on Classic data_proportion_paired_raw_data.csv
    ds_c = _load_classic_csv(
        "data_proportion_paired_raw_data.csv", tmp_path,
        {"Before": ["ADHD", "No"], "After": ["ADHD", "No"]},
    )
    if ds_c is not None:
        rc = _run(
            "jasp_estimate_pdiff_paired", ds_c,
            {
                "switch": "from_raw",
                "reference_measure": "Before", "comparison_measure": "After",
                "show_details": True, "evaluate_hypotheses": True,
            },
        )
        pdc = _table_rows(rc.document, "es_proportion_difference")
        assert math.isclose(pdc[2]["effect_size"], -0.14285714285714285, rel_tol=1e-6)
        assert math.isclose(pdc[2]["LL"], -0.22325835421805124, rel_tol=1e-6)
        assert math.isclose(pdc[2]["UL"], -0.0552226584401766, rel_tol=1e-6)
        assert math.isclose(pdc[2]["SE"], 0.04286703661478446, rel_tol=1e-6)


def test_12_meta_mean_all_modes(tmp_path: Path) -> None:
    ds = make_dataset(_synth_meta_mean_df(), tmp_path / "mm.arrow")
    # Raw original units + moderator + PIs
    r_re = _run(
        "jasp_meta_mean", ds,
        {
            "switch": "from_raw",
            "means": "m", "sds": "s", "ns": "n",
            "labels": "study", "moderator": "mod",
            "random_effects": "random_effects",
            "show_details": True, "include_PIs": True,
            "mark_zero": True, "report_CIs": True,
        },
    )
    assert len(_table_rows(r_re.document, "meta_raw_dataTable")) == 6
    assert len(_table_rows(r_re.document, "es_metaTable")) == 3
    assert len(_table_rows(r_re.document, "es_heterogeneityTable")) == 15
    assert len(_table_rows(r_re.document, "es_meta_differenceTable")) == 3
    assert len(_plots(r_re.document)) == 1

    # Raw SMD + reference_mean + compare FE/RE
    r_smd = _run(
        "jasp_meta_mean", ds,
        {
            "switch": "from_raw",
            "means": "m", "sds": "s", "ns": "n",
            "reference_mean": "0.1",
            "reported_effect_size": "smd_unbiased",
            "random_effects": "compare",
            "show_details": True,
        },
    )
    em = _table_rows(r_smd.document, "es_metaTable")[0]
    assert "FE_effect_size" in em and "RE_effect_size" in em

    # from_d mode + Fixed Effects
    r_d = _run(
        "jasp_meta_mean", ds,
        {
            "switch": "from_d",
            "means": "d", "ns": "n",
            "random_effects": "fixed_effects",
        },
    )
    assert len(_table_rows(r_d.document, "es_metaTable")) == 1

    # Golden parity on Classic data_gender_math_iat_ma.csv
    ds_c = _load_classic_csv("data_gender_math_iat_ma.csv", tmp_path, {"USAorNot": ["Not_USA", "USA"]})
    if ds_c is not None:
        rc = _run("jasp_meta_mean", ds_c,
            {
                "switch": "from_raw",
                "means": "M Female", "sds": "s Female", "ns": "n Female",
                "labels": "Location", "moderator": "USAorNot",
                "effect_label": "IAT Score",
                "reference_mean": 0.2,
                "show_details": True,
            },
        )
        ov = _table_rows(rc.document, "es_metaTable")[0]
        assert math.isclose(ov["effect_size"], 0.29447516179485395, rel_tol=1e-5)
        assert math.isclose(ov["SE"], 0.01943393995425367, rel_tol=1e-5)
        assert math.isclose(ov["LL"], 0.25638533940680275, rel_tol=1e-5)
        assert math.isclose(ov["UL"], 0.33256498418290514, rel_tol=1e-5)


def test_13_meta_mdiff_two_all_modes(tmp_path: Path) -> None:
    ds = make_dataset(_synth_meta_mdiff_df(), tmp_path / "md2.arrow")
    # Raw MD + moderator + compare
    r_md = _run(
        "jasp_meta_mdiff_two", ds,
        {
            "switch": "from_raw",
            "reference_means": "m_ref", "reference_sds": "sd_ref", "reference_ns": "n_ref",
            "comparison_means": "m_comp", "comparison_sds": "sd_comp", "comparison_ns": "n_comp",
            "labels": "study", "moderator": "region",
            "reported_effect_size": "mean_difference",
            "random_effects": "compare",
            "show_details": True,
        },
    )
    assert len(_table_rows(r_md.document, "es_metaTable")) == 3
    assert len(_table_rows(r_md.document, "es_meta_differenceTable")) == 3
    assert len(_plots(r_md.document)) == 1

    # Raw SMD unequal variance + paired r
    r_paired = _run(
        "jasp_meta_mdiff_two", ds,
        {
            "switch": "from_raw",
            "reference_means": "m_ref", "reference_sds": "sd_ref", "reference_ns": "n_ref",
            "comparison_means": "m_comp", "comparison_sds": "sd_comp", "comparison_ns": "n_comp",
            "r": "r_pair",
            "reported_effect_size": "smd_unbiased",
            "assume_equal_variance": False,
            "include_PIs": True,
            "show_details": True,
        },
    )
    assert "PI_LL" in _table_rows(r_paired.document, "es_metaTable")[0]

    # from_d mode
    r_d = _run(
        "jasp_meta_mdiff_two", ds,
        {
            "switch": "from_d",
            "reference_means": "d_obs",
            "reference_ns": "n_ref",
            "comparison_ns": "n_comp",
            "show_details": True,
        },
    )
    assert len(_table_rows(r_d.document, "es_metaTable")) == 1

    # Golden parity on Classic data_gender_math_iat_ma.csv
    ds_c = _load_classic_csv("data_gender_math_iat_ma.csv", tmp_path, {"USAorNot": ["Not_USA", "USA"]})
    if ds_c is not None:
        rc = _run("jasp_meta_mdiff_two", ds_c,
            {
                "switch": "from_raw",
                "reference_means": "M Male", "reference_sds": "s Male", "reference_ns": "n Male",
                "comparison_means": "M Female", "comparison_sds": "s Female", "comparison_ns": "n Female",
                "labels": "Location", "moderator": "USAorNot",
                "effect_label": "IAT Score",
                "reported_effect_size": "mean_difference",
                "show_details": True,
            },
        )
        ov = _table_rows(rc.document, "es_metaTable")[0]
        assert math.isclose(ov["effect_size"], 0.26952283786564946, rel_tol=1e-5)
        assert math.isclose(ov["SE"], 0.01798003713783048, rel_tol=1e-5)


def test_14_meta_r(tmp_path: Path) -> None:
    ds = make_dataset(_synth_meta_r_df(), tmp_path / "mr.arrow")
    r_re = _run(
        "jasp_meta_r", ds,
        {
            "rs": "r", "ns": "n", "labels": "study", "moderator": "instr",
            "random_effects": "random_effects",
            "show_details": True, "include_PIs": True,
        },
    )
    assert len(_table_rows(r_re.document, "es_metaTable")) == 3
    assert len(_table_rows(r_re.document, "es_meta_differenceTable")) == 3
    assert len(_plots(r_re.document)) == 1

    # Golden parity on Classic data_mcnamara_r_ma.csv
    ds_c = _load_classic_csv("data_mcnamara_r_ma.csv", tmp_path)
    if ds_c is not None:
        rc = _run("jasp_meta_r", ds_c,
            {
                "rs": "r", "ns": "N", "labels": "Study", "moderator": "Instrument_Type",
                "effect_label": "Skill-Practice Correlation",
                "show_details": True,
            },
        )
        ov = _table_rows(rc.document, "es_metaTable")[0]
        assert math.isclose(ov["effect_size"], 0.40609018013113585, rel_tol=1e-5)
        assert math.isclose(ov["LL"], 0.29490847093072536, rel_tol=1e-5)
        assert math.isclose(ov["UL"], 0.5064227771030012, rel_tol=1e-5)
        assert math.isclose(ov["z"], 0.4309203601875554, rel_tol=1e-5)


def test_15_meta_proportion(tmp_path: Path) -> None:
    ds = make_dataset(_synth_meta_prop_df(), tmp_path / "mp.arrow")
    r_re = _run(
        "jasp_meta_proportion", ds,
        {
            "cases": "comp_c", "ns": "comp_n",
            "labels": "study", "moderator": "setting",
            "show_details": True, "include_PIs": True,
        },
    )
    assert len(_table_rows(r_re.document, "es_metaTable")) == 3
    assert len(_plots(r_re.document)) == 1

    # Golden parity on Classic data_power_perspective.csv
    ds_c = _load_classic_csv("data_power_perspective.csv", tmp_path)
    if ds_c is not None:
        rc = _run("jasp_meta_proportion", ds_c,
            {
                "cases": "power_egocentric", "ns": "power_sample_size",
                "labels": "studies", "moderator": "setting",
                "effect_label": "Proportion ego-centric",
                "show_details": True,
            },
        )
        ov = _table_rows(rc.document, "es_metaTable")[0]
        assert math.isclose(ov["effect_size"], 0.3305914023228518, rel_tol=1e-5)
        assert math.isclose(ov["SE"], 0.0744059167446284, rel_tol=1e-5)


def test_16_meta_pdiff_two_all_measures(tmp_path: Path) -> None:
    ds = make_dataset(_synth_meta_prop_df(), tmp_path / "mp2.arrow")
    for meas in ("RD", "RR", "OR", "AS", "PETO"):
        res = _run("jasp_meta_pdiff_two", ds,
            {
                "reference_cases": "ref_c", "reference_ns": "ref_n",
                "comparison_cases": "comp_c", "comparison_ns": "comp_n",
                "labels": "study", "moderator": "setting",
                "reported_effect_size": meas,
                "show_details": True, "include_PIs": True,
                "mark_zero": True,
            },
        )
        assert len(_table_rows(res.document, "es_metaTable")) == 3
        assert len(_plots(res.document)) == 1

    # Golden parity on Classic data_power_perspective.csv
    ds_c = _load_classic_csv("data_power_perspective.csv", tmp_path)
    if ds_c is not None:
        rc = _run("jasp_meta_pdiff_two", ds_c,
            {
                "reference_cases": "control_egocentric", "reference_ns": "control_sample_size",
                "comparison_cases": "power_egocentric", "comparison_ns": "power_sample_size",
                "labels": "studies", "moderator": "setting",
                "reported_effect_size": "RD",
                "effect_label": "Proportion ego-centric",
                "show_details": True,
            },
        )
        ov = _table_rows(rc.document, "es_metaTable")[0]
        assert math.isclose(ov["effect_size"], 0.10876840639972175, rel_tol=1e-5)
        assert math.isclose(ov["LL"], 0.023190846782289498, rel_tol=1e-5)
        assert math.isclose(ov["UL"], 0.194345966017154, rel_tol=1e-5)


# ===========================================================================
# Layer 2: Content-Addressed Step Caching (CAS)
# ===========================================================================

def test_cas_step_caching_across_families(tmp_path: Path) -> None:
    cas = jasp.LocalDiskCas(tmp_path / "cas")
    ds = make_dataset(_synth_means_df(), tmp_path / "m_cas.arrow")

    # 1. mdiff_two: toggling show_details, evaluate_hypotheses, error_layout must HIT cache;
    # adding a second outcome variable must HIT the first variable's cached step!
    r1 = _run(
        "jasp_estimate_mdiff_two", ds,
        {"outcome_variable": ["Pretest"], "grouping_variable": "Condition", "show_details": False},
        cache=cas, cas_threshold_ms=0.0,
    )
    assert r1.stats.misses_persisted >= 1

    r2 = _run(
        "jasp_estimate_mdiff_two", ds,
        {
            "outcome_variable": ["Pretest"],
            "grouping_variable": "Condition",
            "show_details": True,
            "evaluate_hypotheses": True,
            "null_value": 1.0,
            "error_layout": "eye",
        },
        cache=cas, cas_threshold_ms=0.0,
    )
    assert r2.stats.hits >= 1 and r2.stats.misses_persisted == 0

    r3 = _run(
        "jasp_estimate_mdiff_two", ds,
        {"outcome_variable": ["Pretest", "Posttest"], "grouping_variable": "Condition"},
        cache=cas, cas_threshold_ms=0.0,
    )
    assert r3.stats.hits == 1 and r3.stats.misses_persisted == 1

    # 2. meta_mean: toggling show_details / include_PIs / mark_zero / report_CIs must HIT cache
    ds_m = make_dataset(_synth_meta_mean_df(), tmp_path / "mm_cas.arrow")
    m1 = _run(
        "jasp_meta_mean", ds_m,
        {"means": "m", "sds": "s", "ns": "n", "labels": "study", "show_details": False},
        cache=cas, cas_threshold_ms=0.0,
    )
    assert m1.stats.misses_persisted >= 1
    m2 = _run(
        "jasp_meta_mean", ds_m,
        {"means": "m", "sds": "s", "ns": "n", "labels": "study", "show_details": True, "include_PIs": True, "mark_zero": True, "report_CIs": True},
        cache=cas, cas_threshold_ms=0.0,
    )
    assert m2.stats.hits >= 1 and m2.stats.misses_persisted == 0


# ===========================================================================
# Layer 3: D11 `_end` Token Safety & Non-Alphabetical Factor Level Ordering
# ===========================================================================

def test_d11_tokens_and_factor_order_across_analyses(tmp_path: Path) -> None:
    rng = np.random.default_rng(7)
    n = 40
    # Non-alphabetical Enum order: "Zebra" (Ref) before "Alpha" (Comp)
    # Zebra mean ~ 10, Alpha mean ~ 20 -> Comp - Ref = Alpha - Zebra ≈ +10 (NOT -10!)
    z_vals = rng.normal(10.0, 2.0, size=20)
    a_vals = rng.normal(20.0, 2.0, size=20)
    df = pl.DataFrame(
        {
            "Score (A+B)": np.concatenate([z_vals, a_vals]),
            "국어 점수": np.concatenate([z_vals, a_vals]) + rng.normal(3.0, 1.0, size=n),
            "Group / Arm": pl.Series(["Zebra"] * 20 + ["Alpha"] * 20, dtype=pl.Enum(["Zebra", "Alpha"])),
            "Time [B]": pl.Series((["Later", "Earlier"] * 20), dtype=pl.Enum(["Later", "Earlier"])),
            "Pass? (Y/N)": pl.Series(["Yes"] * 12 + ["No"] * 8 + ["Yes"] * 16 + ["No"] * 4, dtype=pl.Enum(["Yes", "No"])),
            "Pass2 (Y/N)": pl.Series(["Yes"] * 14 + ["No"] * 6 + ["Yes"] * 15 + ["No"] * 5, dtype=pl.Enum(["Yes", "No"])),
        }
    )
    ds, toks = make_encoded_dataset(df, tmp_path / "d11_dir")

    # Describe
    r_desc = _run("jasp_describe", ds, {"outcome_variable": toks["Score (A+B)"], "show_details": True})
    assert_no_leaked_tokens(r_desc.document, check_ids=True)
    assert _table_rows(r_desc.document, "overviewTable")[0]["outcome_variable_name"] == "Score (A+B)"

    # mdiff_one
    r_m1 = _run("jasp_estimate_mdiff_one", ds, {"outcome_variable": [toks["Score (A+B)"], toks["국어 점수"]], "evaluate_hypotheses": True})
    assert_no_leaked_tokens(r_m1.document, check_ids=True)

    # mdiff_two: verify non-alphabetical factor order (Zebra=Ref, Alpha=Comp -> Alpha - Zebra > 0)
    r_m2 = _run(
        "jasp_estimate_mdiff_two", ds,
        {
            "outcome_variable": [toks["Score (A+B)"]],
            "grouping_variable": toks["Group / Arm"],
            "show_ratio": True,
            "evaluate_hypotheses": True,
        },
    )
    assert_no_leaked_tokens(r_m2.document, check_ids=True)
    diff_m2 = _table_rows(r_m2.document, "es_m_differenceTable")[2]
    assert diff_m2["effect"] == "Alpha ‒ Zebra"
    assert diff_m2["effect_size"] > 5.0  # Alpha (~20) - Zebra (~10) ≈ +10

    # mdiff_paired
    r_mp = _run(
        "jasp_estimate_mdiff_paired", ds,
        {"reference_measure": toks["Score (A+B)"], "comparison_measure": toks["국어 점수"], "evaluate_hypotheses": True},
    )
    assert_no_leaked_tokens(r_mp.document, check_ids=True)

    # mdiff_ind_contrast
    r_ic = _run(
        "jasp_estimate_mdiff_ind_contrast", ds,
        {
            "outcome_variable": [toks["Score (A+B)"]],
            "grouping_variable": toks["Group / Arm"],
            "reference_labels": "Zebra",
            "comparison_labels": "Alpha",
        },
    )
    assert_no_leaked_tokens(r_ic.document, check_ids=True)

    # mdiff_2x2 (between + mixed)
    r_2b = _run(
        "jasp_estimate_mdiff_2x2", ds,
        {
            "design": "fully_between",
            "outcome_variable": toks["Score (A+B)"],
            "grouping_variable_A": toks["Group / Arm"],
            "grouping_variable_B": toks["Time [B]"],
            "show_interaction_plot": True,
        },
    )
    assert_no_leaked_tokens(r_2b.document, check_ids=True)
    r_2m = _run(
        "jasp_estimate_mdiff_2x2", ds,
        {
            "design": "mixed",
            "outcome_variable_level1": toks["Score (A+B)"],
            "outcome_variable_level2": toks["국어 점수"],
            "grouping_variable": toks["Group / Arm"],
        },
    )
    assert_no_leaked_tokens(r_2m.document, check_ids=True)

    # Correlations (r & rdiff_two)
    r_r1 = _run("jasp_estimate_r", ds, {"x": toks["Score (A+B)"], "y": toks["국어 점수"], "show_line": True})
    assert_no_leaked_tokens(r_r1.document, check_ids=True)
    r_r2 = _run("jasp_estimate_rdiff_two", ds, {"x": toks["Score (A+B)"], "y": toks["국어 점수"], "grouping_variable": toks["Group / Arm"]})
    assert_no_leaked_tokens(r_r2.document, check_ids=True)

    # Proportions (one, two, paired)
    r_p1 = _run("jasp_estimate_pdiff_one", ds, {"outcome_variable": [toks["Pass? (Y/N)"]]})
    assert_no_leaked_tokens(r_p1.document, check_ids=True)
    r_p2 = _run(
        "jasp_estimate_pdiff_two", ds,
        {"outcome_variable": [toks["Pass? (Y/N)"]], "grouping_variable": toks["Group / Arm"], "show_ratio": True, "show_phi": True, "show_chi_square": True},
    )
    assert_no_leaked_tokens(r_p2.document, check_ids=True)
    r_pp = _run(
        "jasp_estimate_pdiff_paired", ds,
        {"reference_measure": toks["Pass? (Y/N)"], "comparison_measure": toks["Pass2 (Y/N)"]},
    )
    assert_no_leaked_tokens(r_pp.document, check_ids=True)

    # Meta-analysis with encoded columns & non-alphabetical moderator order
    df_m = pl.DataFrame(
        {
            "Mean [M]": [0.22, 0.31, 0.28, 0.45, 0.51, 0.39],
            "SD (s)": [0.40, 0.42, 0.38, 0.45, 0.41, 0.44],
            "Sample Size (N)": [50, 65, 45, 80, 70, 60],
            "Site / Label": ["S1", "S2", "S3", "S4", "S5", "S6"],
            "Setting (Mod)": pl.Series(["Online", "Online", "Online", "Lab", "Lab", "Lab"], dtype=pl.Enum(["Online", "Lab"])),
        }
    )
    ds_m, mtoks = make_encoded_dataset(df_m, tmp_path / "d11_meta_dir")
    r_mm = _run(
        "jasp_meta_mean", ds_m,
        {
            "means": mtoks["Mean [M]"],
            "sds": mtoks["SD (s)"],
            "ns": mtoks["Sample Size (N)"],
            "labels": mtoks["Site / Label"],
            "moderator": mtoks["Setting (Mod)"],
            "show_details": True,
        },
    )
    assert_no_leaked_tokens(r_mm.document, check_ids=True)
    # Moderator diff must preserve Enum order: Lab (comp) - Online (ref)
    mdiff = _table_rows(r_mm.document, "es_meta_differenceTable")
    assert mdiff[2]["moderator_level"] == "Lab ‒ Online"


# ===========================================================================
# Layer 4: Edge Cases, Empty Options, QML Envelopes & Integer Factors
# ===========================================================================

@pytest.mark.parametrize("analysis_name", list(MODULE.analyses.keys()))
def test_empty_options_never_crash(analysis_name: str, tmp_path: Path) -> None:
    ds = make_dataset(pl.DataFrame({"x": [1.0, 2.0, 3.0, 4.0]}), tmp_path / f"empty_{analysis_name}.arrow")
    res = _run(analysis_name, ds, {})
    assert res.document is not None


def test_qml_envelopes_and_conf_level_percent(tmp_path: Path) -> None:
    ds = make_dataset(_synth_means_df(), tmp_path / "qml.arrow")
    res = _run(
        "jasp_estimate_mdiff_two", ds,
        {
            "switch": "from_raw",
            "outcome_variable": {"value": ["Posttest"], "types": ["scale"]},
            "grouping_variable": {"value": "Condition", "types": ["nominal"]},
            "conf_level": 95,
            "evaluate_hypotheses": True,
            "null_value": {"$jaspFloat": "0"},
        },
    )
    assert len(_table_rows(res.document, "es_m_differenceTable")) == 3


def test_negative_values_ratio_warning_and_invalid_inputs(tmp_path: Path) -> None:
    df = pl.DataFrame(
        {
            "y": [-5.0, -1.0, 2.0, 4.0, 5.0, 6.0, 7.0, 8.0],
            "g": pl.Series(["0", "0", "0", "0", "1", "1", "1", "1"]),
        }
    )
    ds = make_dataset(df, tmp_path / "neg.arrow")
    res = _run(
        "jasp_estimate_mdiff_two", ds,
        {"outcome_variable": ["y"], "grouping_variable": "g", "show_ratio": True},
    )
    assert _get_node(res.document, "neg_errors").level == "warning"
    assert "es_m_ratioTable" not in [n.id for n in res.document.nodes]

    # Insufficient observations (< 3)
    df_small = pl.DataFrame({"y": [1.0, 2.0]})
    ds_small = make_dataset(df_small, tmp_path / "small.arrow")
    r_small = _run("jasp_estimate_mdiff_one", ds_small, {"outcome_variable": ["y"]})
    assert any(n.type == "callout" and n.level == "error" for n in r_small.document.nodes)

    # Invalid summary inputs
    r_bad = _run("jasp_estimate_mdiff_one", ds_small, {"switch": "from_summary", "mean": 5.0, "sd": 0.0, "n": 1})
    assert any(n.type == "callout" and n.level == "warning" for n in r_bad.document.nodes)


def test_integer_0_1_nominal_factors(tmp_path: Path) -> None:
    """Integer-typed 0/1 columns used as nominal grouping/outcome factors must never crash."""
    df_int = pl.DataFrame(
        {
            "y": [10.0, 11.2, 9.8, 10.5, 11.0, 15.1, 16.3, 14.9, 15.8, 16.0],
            "grp_int": pl.Series([0, 0, 0, 0, 0, 1, 1, 1, 1, 1], dtype=pl.Int64),
            "bin_int": pl.Series([0, 1, 0, 0, 1, 1, 1, 0, 1, 1], dtype=pl.Int64),
        }
    )
    ds_int = make_dataset(df_int, tmp_path / "int_fac.arrow")
    r_m = _run("jasp_estimate_mdiff_two", ds_int, {"outcome_variable": ["y"], "grouping_variable": "grp_int"})
    assert _table_rows(r_m.document, "es_m_differenceTable")[2]["effect_size"] > 4.0
    r_p = _run("jasp_estimate_pdiff_two", ds_int, {"outcome_variable": ["bin_int"], "grouping_variable": "grp_int"})
    assert len(_table_rows(r_p.document, "es_proportion_difference")) == 3
