import json

import pandas as pd
import pytest
from pandas.testing import assert_frame_equal
from pytest_bdd import given, scenario, then, when
from selective_prediction.shmm import METHOD_IDS, ShmmSettings, shmm
from selective_prediction.shmm_batching import run_shmm_batched


def _input():
    dates = pd.bdate_range("2022-01-03", periods=52)
    returns = [0.003, -0.002, 0.001, -0.004, 0.002, -0.001] * 8 + [
        0.003,
        -0.002,
        0.001,
    ]
    prices = pd.Series(100.0, index=dates)
    for index, value in enumerate(returns, start=1):
        prices.iloc[index] = prices.iloc[index - 1] * (1 + value)
    return prices, dates[1].date().isoformat(), dates[-1].date().isoformat()


def _settings():
    return ShmmSettings(
        training_window=20,
        test_window=5,
        hidden_states=2,
        observation_length=2,
        ambiguity_hidden_states=2,
        ambiguity_sequence_length=3,
        restarts=1,
        max_iter=3,
        rr_max_refinements=2,
        rr_approximation_depth=1,
        seed=2011,
        methods=METHOD_IDS,
    )


@pytest.mark.requirement("SP-037")
def test_fold_batches_match_one_full_walk_forward_run():
    prices, start, end = _input()
    settings = _settings()
    complete = shmm(prices, "SYNTH", start, end, settings)
    batches = [
        shmm(prices, "SYNTH", start, end, settings, start_fold=fold, fold_limit=2)
        for fold in (0, 2, 4, 6)
    ]
    assert_frame_equal(
        complete, pd.concat(batches, ignore_index=True), check_dtype=False
    )


@scenario(
    "../features/shmm-batching.feature",
    "Interrupted fold batches resume without changing predictions",
)
@pytest.mark.requirement("SP-037")
def test_batched_run_resumes_from_last_committed_fold_batch():
    pass


@given(
    "a fixed complete sHMM sample and method settings",
    target_fixture="shmm_batch_case",
)
def shmm_batch_case(tmp_path):
    prices, start, end = _input()
    return prices, start, end, _settings(), tmp_path / "shmm-run"


@when(
    "contiguous walk-forward folds are run in batches and resumed",
    target_fixture="shmm_batch_comparison",
)
def run_shmm_batches_and_resume(shmm_batch_case):
    prices, start, end, settings, checkpoint_dir = shmm_batch_case
    baseline = shmm(prices, "SYNTH", start, end, settings)
    segmented = pd.concat(
        [
            shmm(
                prices,
                "SYNTH",
                start,
                end,
                settings,
                start_fold=fold,
                fold_limit=2,
            )
            for fold in (0, 2, 4, 6)
        ],
        ignore_index=True,
    )

    def interrupt_after_first_batch(batch_index, next_fold):
        if batch_index == 0:
            raise RuntimeError(f"simulated interruption before fold {next_fold}")

    with pytest.raises(RuntimeError, match="simulated interruption"):
        run_shmm_batched(
            prices,
            "SYNTH",
            start,
            end,
            settings,
            checkpoint_dir,
            batch_folds=2,
            input_sha256="a" * 64,
            on_batch_complete=interrupt_after_first_batch,
        )
    with pytest.raises(ValueError, match="input, settings"):
        run_shmm_batched(
            prices,
            "SYNTH",
            start,
            end,
            settings,
            checkpoint_dir,
            batch_folds=2,
            input_sha256="b" * 64,
            resume=True,
        )
    resumed = run_shmm_batched(
        prices,
        "SYNTH",
        start,
        end,
        settings,
        checkpoint_dir,
        batch_folds=2,
        input_sha256="a" * 64,
        resume=True,
    )
    return baseline, segmented, resumed, checkpoint_dir


@then("the assembled predictions match the monolithic run and checkpoints verify")
def verify_shmm_batches(shmm_batch_comparison, tmp_path):
    baseline, segmented, resumed, checkpoint_dir = shmm_batch_comparison
    expected = tmp_path / "baseline.csv"
    baseline.to_csv(expected, index=False)
    segmented_path = tmp_path / "segmented.csv"
    segmented.to_csv(segmented_path, index=False)
    assert_frame_equal(
        pd.read_csv(expected), pd.read_csv(segmented_path), check_dtype=False
    )
    assert_frame_equal(
        pd.read_csv(expected), resumed, check_dtype=False, check_exact=False
    )
    state = json.loads((checkpoint_dir / "batch-state.json").read_text())
    assert state["status"] == "complete"
    assert state["next_fold"] == state["total_folds"]
    assert len(state["completed_batches"]) == 4


@pytest.mark.requirement("SP-037")
def test_resume_rejects_a_modified_committed_batch(tmp_path):
    prices, start, end = _input()
    checkpoint_dir = tmp_path / "shmm-corrupt"
    settings = _settings()
    run_shmm_batched(
        prices,
        "SYNTH",
        start,
        end,
        settings,
        checkpoint_dir,
        batch_folds=2,
        input_sha256="a" * 64,
        max_batches=1,
    )
    batch = checkpoint_dir / "batch-00000-00001.csv"
    batch.write_bytes(batch.read_bytes() + b"corruption")

    with pytest.raises(ValueError, match="committed batch is missing or changed"):
        run_shmm_batched(
            prices,
            "SYNTH",
            start,
            end,
            settings,
            checkpoint_dir,
            batch_folds=2,
            input_sha256="a" * 64,
            resume=True,
        )
