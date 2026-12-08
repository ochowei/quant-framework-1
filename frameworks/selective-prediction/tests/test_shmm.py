"""Specification and behavior tests for the coupled sHMM methods."""

import importlib
import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from pytest_bdd import given, scenario, then, when

FRAMEWORK = Path(__file__).resolve().parents[1]


def _module(name):
    spec = importlib.util.find_spec(f"selective_prediction.{name}")
    assert spec is not None, f"selective_prediction.{name} behavior is not implemented"
    return importlib.import_module(f"selective_prediction.{name}")


@scenario(
    "../features/shmm-selection.feature",
    "Naive rejection stays within the configured training bound",
)
def test_naive_rejection_scenario():
    pass


@given("training state visit rates and risks", target_fixture="state_statistics")
def training_state_statistics():
    return {
        "visits": np.array([0.20, 0.35, 0.45]),
        "risks": np.array([0.80, 0.60, 0.10]),
        "bound": 0.50,
    }


@when(
    "Naive-sHMM selects states under a rejection bound",
    target_fixture="naive_policy",
)
def naive_policy(state_statistics):
    module = _module("shmm")
    return module.select_rejection_policy(
        state_statistics["visits"],
        state_statistics["risks"],
        state_statistics["bound"],
    )


@then("it rejects the highest-risk prefix within that bound")
def naive_policy_within_bound(naive_policy):
    assert naive_policy.rejected_states == (0,)
    assert naive_policy.expected_rejection_rate == pytest.approx(0.20)
    assert naive_policy.expected_rejection_rate <= 0.50


@scenario(
    "../features/shmm-selection.feature",
    "RLI separates its expected bound from realized decisions",
)
def test_rli_rejection_scenario():
    pass


@given(
    "a fixed training state distribution and random seed", target_fixture="rli_fixture"
)
def rli_fixture():
    return {
        "visits": np.array([0.20, 0.35, 0.45]),
        "risks": np.array([0.80, 0.60, 0.10]),
        "bound": 0.50,
        "states": np.array([0, 1, 1, 2, 1, 0, 1, 1, 2, 1]),
        "seed": 7,
    }


@when(
    "RLI-sHMM rejects the next highest-risk state",
    target_fixture="rli_decisions",
)
def rli_decisions(rli_fixture):
    module = _module("shmm")
    policy = module.select_rejection_policy(
        rli_fixture["visits"],
        rli_fixture["risks"],
        rli_fixture["bound"],
        randomized=True,
    )
    decisions = module.apply_rejection_policy(
        rli_fixture["states"], policy, seed=rli_fixture["seed"]
    )
    repeated = module.apply_rejection_policy(
        rli_fixture["states"], policy, seed=rli_fixture["seed"]
    )
    return policy, decisions, repeated


@then("its expected rejection equals the bound and its realized decisions repeat")
def rli_rejection_repeats(rli_decisions):
    policy, decisions, repeated = rli_decisions
    assert policy.rejected_states == (0,)
    assert policy.partial_state == 1
    assert policy.partial_probability == pytest.approx(6 / 7)
    assert policy.expected_rejection_rate == pytest.approx(0.50)
    np.testing.assert_array_equal(decisions.accepted, repeated.accepted)
    assert decisions.expected_rejection_rate.mean() == pytest.approx(0.2 + 0.6 * 6 / 7)
    assert decisions.actual_rejection_rate != pytest.approx(0.50)


@scenario(
    "../features/shmm-selection.feature",
    "Ambiguity rejection uses a training-derived threshold",
)
def test_ambiguity_threshold_scenario():
    pass


@given("positive and negative training sequences", target_fixture="ambiguity_fixture")
def ambiguity_fixture():
    sequences = np.array(
        [
            [0, 0, 0, 0, 0],
            [0, 0, 0, 1, 0],
            [0, 1, 0, 0, 0],
            [1, 1, 1, 1, 1],
            [1, 1, 1, 0, 1],
            [1, 0, 1, 1, 1],
        ],
        dtype=np.int64,
    )
    labels = np.array([0, 0, 0, 1, 1, 1], dtype=np.int64)
    return sequences, labels, sequences[:2].copy()


@when(
    "the ambiguity baseline scores later sequences",
    target_fixture="ambiguity_result",
)
def ambiguity_result(ambiguity_fixture):
    module = _module("shmm")
    train_sequences, labels, test_sequences = ambiguity_fixture
    return module.ambiguity_predictions(
        train_sequences,
        labels,
        test_sequences,
        rejection_bound=0.50,
        hidden_states=2,
        restarts=1,
        max_iter=4,
        seed=19,
    )


@then("it applies the threshold fitted from training confidence only")
def ambiguity_uses_training_threshold(ambiguity_result):
    expected = np.sort(ambiguity_result.training_confidence)[
        int(0.50 * len(ambiguity_result.training_confidence))
    ]
    assert ambiguity_result.threshold == pytest.approx(expected)
    np.testing.assert_allclose(
        ambiguity_result.confidence,
        np.abs(ambiguity_result.log_likelihood_difference),
    )
    np.testing.assert_array_equal(
        ambiguity_result.accepted,
        ambiguity_result.confidence >= ambiguity_result.threshold,
    )


@scenario(
    "../features/shmm-selection.feature",
    "Ambiguity abstains when a training class is unavailable",
)
def test_ambiguity_abstention_scenario():
    pass


@given(
    "a rising price sample with no negative training label",
    target_fixture="single_class_prices",
)
def single_class_prices():
    dates = pd.bdate_range("2022-01-03", periods=45)
    close = pd.Series(np.exp(np.arange(len(dates)) * 0.001), index=dates)
    return dates, close


@when(
    "the ambiguity baseline evaluates later sessions",
    target_fixture="single_class_predictions",
)
def single_class_predictions(single_class_prices):
    module = _module("shmm")
    dates, close = single_class_prices
    settings = module.ShmmSettings(
        training_window=30,
        test_window=5,
        hidden_states=1,
        observation_length=2,
        ambiguity_hidden_states=2,
        ambiguity_sequence_length=3,
        restarts=1,
        max_iter=2,
        methods=("ambiguity",),
    )
    return module.shmm(
        close,
        "SYNTH",
        dates[1].date().isoformat(),
        dates[-1].date().isoformat(),
        settings,
    )


@then("every prediction abstains with a training-only reason")
def ambiguity_abstains_for_unavailable_class(single_class_predictions):
    assert single_class_predictions["prediction"].isna().all()
    assert not single_class_predictions["accepted"].any()
    assert (
        single_class_predictions["abstention_reason"]
        .str.contains("no class 0 sequences")
        .all()
    )


@scenario(
    "../features/shmm-recursive-refinement.feature",
    "Original refinement preserves constrained transition mass",
)
def test_original_refinement_scenario():
    pass


@given("a trained HMM with one heavy state", target_fixture="refinement_models")
def refinement_models():
    module = _module("hidden_markov")
    parent = module.CategoricalHMM(
        initial=np.array([0.60, 0.40]),
        transition=np.array([[0.70, 0.30], [0.20, 0.80]]),
        emission=np.array([[0.90, 0.10], [0.30, 0.70]]),
    )
    child = module.CategoricalHMM(
        initial=np.array([0.40, 0.60]),
        transition=np.array([[0.80, 0.20], [0.10, 0.90]]),
        emission=np.array([[0.60, 0.40], [0.20, 0.80]]),
    )
    return parent, child


@when("that state is refined by TrainRefiningHMM", target_fixture="refined_model")
def refined_model(refinement_models):
    module = _module("hidden_markov")
    return module.expand_heavy_state(refinement_models[0], 0, refinement_models[1])


@then("external and internal transition masses follow the paper constraints")
def constrained_transition_mass(refinement_models, refined_model):
    parent, (expanded, child_states) = refinement_models[0], refined_model
    external_state = next(i for i in range(expanded.n_states) if i not in child_states)
    np.testing.assert_allclose(
        expanded.transition[external_state, list(child_states)].sum(),
        parent.transition[1, 0],
    )
    np.testing.assert_allclose(
        expanded.transition[list(child_states), external_state],
        parent.transition[0, 1],
    )
    np.testing.assert_allclose(
        expanded.transition[np.ix_(child_states, child_states)].sum(axis=1),
        parent.transition[0, 0],
    )
    np.testing.assert_allclose(expanded.transition.sum(axis=1), 1.0)


@scenario(
    "../features/shmm-recursive-refinement.feature",
    "The retained hierarchy approximation remains separately named",
)
def test_rr_approximation_identity_scenario():
    pass


@given(
    "the configured recursive refinement implementations", target_fixture="method_ids"
)
def recursive_method_ids():
    module = _module("shmm")
    return module.METHOD_IDS


@when("method identities are reported", target_fixture="method_labels")
def method_labels(method_ids):
    module = _module("shmm")
    return {method: module.method_label(method) for method in method_ids}


@then("the approximation is never identified as RR Original")
def rr_approximation_is_distinct(method_labels):
    assert method_labels["rr-original"] == "RR Original"
    assert method_labels["rr-approximation"] == "RR Approximation"
    assert method_labels["rr-approximation"] != method_labels["rr-original"]


@scenario(
    "../features/shmm-temporal-output.feature",
    "Each prediction records its information boundary",
)
def test_shmm_timing_scenario():
    pass


@given("daily prices with a training and test window", target_fixture="scenario_prices")
def scenario_prices():
    rng = np.random.default_rng(2026)
    dates = pd.bdate_range("2020-01-01", periods=140)
    close = 100 * np.exp(rng.normal(0, 0.01, len(dates)).cumsum())
    return pd.Series(close, index=dates)


@pytest.fixture
def timing_prices():
    rng = np.random.default_rng(2026)
    dates = pd.bdate_range("2020-01-01", periods=140)
    close = 100 * np.exp(rng.normal(0, 0.01, len(dates)).cumsum())
    return pd.Series(close, index=dates)


@when("the sHMM emits out-of-sample predictions", target_fixture="timing_predictions")
def timing_predictions(scenario_prices):
    module = _module("shmm")
    settings = module.ShmmSettings(
        training_window=80,
        test_window=20,
        hidden_states=2,
        observation_length=2,
        ambiguity_hidden_states=2,
        ambiguity_sequence_length=3,
        restarts=1,
        max_iter=4,
        rr_visit_bound=1.0,
    )
    return module.shmm(
        scenario_prices,
        "SYNTH",
        scenario_prices.index[1].date().isoformat(),
        scenario_prices.index[-1].date().isoformat(),
        settings,
    )


@then("every row records information, feature, target and training cutoffs")
def timing_columns_present(timing_predictions):
    required = {
        "information_cutoff",
        "feature_end_date",
        "target_end_date",
        "training_cutoff",
    }
    assert required.issubset(timing_predictions.columns)
    assert (
        pd.to_datetime(timing_predictions["information_cutoff"])
        >= pd.to_datetime(timing_predictions["feature_end_date"])
    ).all()
    assert (
        pd.to_datetime(timing_predictions["feature_end_date"])
        < pd.to_datetime(timing_predictions["target_end_date"])
    ).all()
    assert (
        pd.to_datetime(timing_predictions["training_cutoff"])
        <= pd.to_datetime(timing_predictions["information_cutoff"])
    ).all()


@scenario(
    "../features/shmm-temporal-output.feature",
    "Later prices do not alter earlier deployable decisions",
)
def test_shmm_future_perturbation_scenario():
    pass


@given(
    "daily prices and a completed prediction prefix",
    target_fixture="prefix_predictions",
)
def prefix_predictions(timing_prices):
    module = _module("shmm")
    settings = module.ShmmSettings(
        training_window=80,
        test_window=20,
        hidden_states=2,
        observation_length=2,
        ambiguity_hidden_states=2,
        ambiguity_sequence_length=3,
        restarts=1,
        max_iter=4,
        rr_visit_bound=1.0,
    )
    baseline = module.shmm(
        timing_prices,
        "SYNTH",
        timing_prices.index[1].date().isoformat(),
        timing_prices.index[-1].date().isoformat(),
        settings,
    )
    cutoff = pd.Timestamp(baseline["feature_end_date"].iloc[19])
    changed = timing_prices.copy()
    changed.loc[changed.index > cutoff] *= 4.0
    perturbed = module.shmm(
        changed,
        "SYNTH",
        changed.index[1].date().isoformat(),
        changed.index[-1].date().isoformat(),
        settings,
    )
    causal_columns = [
        "method",
        "decision_date",
        "information_cutoff",
        "feature_end_date",
        "target_end_date",
        "training_cutoff",
        "prediction",
        "accepted",
        "state_path",
        "posterior_confidence",
        "expected_rejection_probability",
        "training_expected_rejection_rate",
        "randomized_reject_probability",
        "confidence",
        "threshold",
        "log_likelihood_difference",
    ]
    baseline_prefix = baseline.groupby("method", sort=False).head(20)
    perturbed_prefix = perturbed.groupby("method", sort=False).head(20)
    return (
        baseline_prefix[causal_columns].sort_values(["method", "decision_date"]),
        perturbed_prefix[causal_columns].sort_values(["method", "decision_date"]),
    )


@when("prices after that prefix are perturbed", target_fixture="causal_prefixes")
def causal_prefixes(prefix_predictions):
    return prefix_predictions


@then("earlier predictions and state decisions remain unchanged")
def earlier_predictions_unchanged(causal_prefixes):
    pd.testing.assert_frame_equal(*causal_prefixes)


@scenario(
    "../features/shmm-temporal-output.feature",
    "Evaluation reconciles abstentions with realized metrics",
)
def test_shmm_evaluation_scenario():
    pass


@given(
    "sHMM predictions with accepted and rejected rows", target_fixture="evaluation_rows"
)
def evaluation_rows():
    return pd.DataFrame(
        {
            "method": ["naive", "naive"],
            "prediction": [1, 0],
            "accepted": [True, False],
            "actual_direction": [1, 1],
            "expected_rejection_probability": [0.0, 1.0],
        }
    )


@when("realized outcomes are evaluated", target_fixture="shmm_evaluation")
def shmm_evaluation(evaluation_rows):
    module = _module("shmm")
    return module.evaluate_shmm(evaluation_rows)["naive"]


@then("coverage, hit rate and selective risk match the accepted rows")
def evaluation_matches_rows(shmm_evaluation):
    assert shmm_evaluation["evaluated"] == 2
    assert shmm_evaluation["accepted"] == 1
    assert shmm_evaluation["rejected"] == 1
    assert shmm_evaluation["coverage"] == pytest.approx(0.5)
    assert shmm_evaluation["hit_rate"] == pytest.approx(1.0)
    assert shmm_evaluation["selective_risk"] == pytest.approx(0.0)
    assert shmm_evaluation["expected_rejection_rate"] == pytest.approx(0.5)
    assert shmm_evaluation["actual_rejection_rate"] == pytest.approx(0.5)


@pytest.mark.requirement("SP-011")
def test_state_statistics_match_hand_calculated_posterior_weighted_values():
    hmm = _module("hidden_markov")
    module = _module("shmm")
    posterior = np.array(
        [
            [0.8, 0.1, 0.1],
            [0.6, 0.3, 0.1],
            [0.2, 0.7, 0.1],
            [0.4, 0.4, 0.2],
        ]
    )
    labels = np.array([1, 0, 0, 1])

    stats = module.state_statistics(posterior, labels)

    np.testing.assert_allclose(stats.visit_rates, [0.50, 0.375, 0.125])
    np.testing.assert_array_equal(stats.labels, [1, 0, 1])
    np.testing.assert_allclose(stats.risks, [0.40, 1 / 3, 0.40])
    assert hmm.CategoricalHMM is not None


@pytest.mark.requirement("SP-013")
def test_rli_skips_zero_visit_states_when_choosing_partial_rejection():
    module = _module("shmm")

    policy = module.select_rejection_policy(
        np.array([0.40, 0.0, 0.60]),
        np.array([0.50, 0.99, 0.10]),
        0.30,
        randomized=True,
    )

    assert policy.rejected_states == (1,)
    assert policy.partial_state == 0
    assert policy.partial_probability == pytest.approx(0.75)
    assert policy.expected_rejection_rate == pytest.approx(0.30)


@pytest.mark.requirement("SP-012")
def test_naive_policy_rejects_the_high_risk_prefix_within_its_bound():
    module = _module("shmm")

    policy = module.select_rejection_policy(
        np.array([0.20, 0.35, 0.45]),
        np.array([0.80, 0.60, 0.10]),
        0.50,
    )

    assert policy.rejected_states == (0,)
    assert policy.expected_rejection_rate == pytest.approx(0.20)
    assert policy.expected_rejection_rate <= 0.50


@pytest.mark.requirement("SP-013")
def test_rli_seeded_decisions_distinguish_expected_and_realized_rejection():
    module = _module("shmm")
    visits = np.array([0.20, 0.35, 0.45])
    risks = np.array([0.80, 0.60, 0.10])
    states = np.array([0, 1, 1, 2, 1, 0, 1, 1, 2, 1])
    policy = module.select_rejection_policy(visits, risks, 0.50, randomized=True)

    first = module.apply_rejection_policy(states, policy, seed=7)
    repeated = module.apply_rejection_policy(states, policy, seed=7)

    assert policy.partial_probability == pytest.approx(6 / 7)
    assert policy.expected_rejection_rate == pytest.approx(0.50)
    np.testing.assert_array_equal(first.accepted, repeated.accepted)
    assert first.actual_rejection_rate != pytest.approx(0.50)


@pytest.mark.requirement("SP-016")
def test_ambiguity_confidence_and_threshold_use_class_hmms_and_training_only():
    module = _module("shmm")
    sequences = np.array(
        [
            [0, 0, 0, 0, 0],
            [0, 0, 0, 1, 0],
            [0, 1, 0, 0, 0],
            [1, 1, 1, 1, 1],
            [1, 1, 1, 0, 1],
            [1, 0, 1, 1, 1],
        ],
        dtype=np.int64,
    )
    labels = np.array([0, 0, 0, 1, 1, 1], dtype=np.int64)

    result = module.ambiguity_predictions(
        sequences,
        labels,
        sequences[:2],
        rejection_bound=0.50,
        hidden_states=2,
        restarts=1,
        max_iter=4,
        seed=19,
    )

    expected_threshold = np.sort(result.training_confidence)[3]
    np.testing.assert_allclose(
        result.confidence, np.abs(result.log_likelihood_difference)
    )
    assert result.threshold == pytest.approx(expected_threshold)
    np.testing.assert_array_equal(
        result.accepted, result.confidence >= expected_threshold
    )


@pytest.mark.requirement("SP-010")
def test_baum_welch_fits_normalized_parameters_and_filters_without_future_symbols():
    hmm = _module("hidden_markov")
    observations = np.array([0, 0, 1, 1, 0, 1, 1, 0], dtype=np.int64)
    first = hmm.fit_categorical_hmm(
        [observations], n_states=2, n_symbols=2, restarts=2, seed=13, max_iter=8
    )
    repeated = hmm.fit_categorical_hmm(
        [observations], n_states=2, n_symbols=2, restarts=2, seed=13, max_iter=8
    )

    np.testing.assert_allclose(first.model.initial.sum(), 1.0)
    np.testing.assert_allclose(first.model.transition.sum(axis=1), 1.0)
    np.testing.assert_allclose(first.model.emission.sum(axis=1), 1.0)
    np.testing.assert_allclose(first.model.emission, repeated.model.emission)
    prefix = hmm.forward_filter(first.model, observations[:5])
    complete = hmm.forward_filter(first.model, observations)
    np.testing.assert_allclose(prefix, complete[:5])


def test_forward_filter_and_smoother_match_enumerated_two_state_probabilities():
    hmm = _module("hidden_markov")
    model = hmm.CategoricalHMM(
        initial=np.array([0.60, 0.40]),
        transition=np.array([[0.70, 0.30], [0.20, 0.80]]),
        emission=np.array([[0.90, 0.10], [0.30, 0.70]]),
    )
    observations = np.array([0, 1])

    filtered = hmm.forward_filter(model, observations)
    smoothed, pairs, log_likelihood = hmm.forward_backward(model, observations)

    np.testing.assert_allclose(filtered[0], [9 / 11, 2 / 11])
    np.testing.assert_allclose(
        filtered[1],
        np.array([0.0609090909091, 0.2736363636364]) / 0.3345454545455,
    )
    expected_pairs = np.array([[0.0378, 0.1134], [0.0024, 0.0672]]) / 0.2208
    np.testing.assert_allclose(pairs[0], expected_pairs)
    np.testing.assert_allclose(
        smoothed, [[0.684782608696, 0.315217391304], [0.182065217391, 0.817934782609]]
    )
    assert log_likelihood == pytest.approx(np.log(0.2208))


@pytest.mark.requirement("SP-014")
def test_rr_refines_heavy_state_and_returns_leaf_visit_and_risk_statistics():
    hmm = _module("hidden_markov")
    module = _module("shmm")
    root = hmm.CategoricalHMM(
        initial=np.array([1.0]),
        transition=np.array([[1.0]]),
        emission=np.array([[0.5, 0.5]]),
    )
    observations = np.tile([0, 1], 20)
    labels = observations.copy()

    result = module.fit_rr_original(
        root,
        observations,
        labels,
        visit_bound=0.999999,
        restarts=1,
        refinement_states=2,
        seed=31,
        max_iter=8,
        max_refinements=2,
    )

    assert len(result.refinements) == 1
    assert result.leaf_paths == ((0, 0), (0, 1))
    assert result.visit_rates.sum() == pytest.approx(1.0)
    assert (result.visit_rates <= 0.999999).all()
    assert result.risks.shape == result.visit_rates.shape
    assert set(result.labels) == {0}


@pytest.mark.requirement("SP-014")
def test_rr_aggregate_state_uses_top_down_summed_leaf_posterior():
    module = _module("shmm")
    leaf_posterior = np.array([[0.30, 0.20, 0.15, 0.35], [0.10, 0.40, 0.20, 0.30]])
    paths = ((0, 0), (0, 1), (1, 0), (1, 1))

    aggregate = module.most_likely_aggregate_states(leaf_posterior, paths)

    # The first row's largest leaf is (1, 1), but tied root mass resolves to state 0,
    # then to child 0. The second row follows the highest child under root state 0.
    np.testing.assert_array_equal(aggregate, [0, 1])


@pytest.mark.requirement("SP-015")
def test_rr_approximation_runs_nested_posterior_refinement_separately():
    hmm = _module("hidden_markov")
    module = _module("shmm")
    root = hmm.CategoricalHMM(
        initial=np.array([1.0]),
        transition=np.array([[1.0]]),
        emission=np.array([[0.5, 0.5]]),
    )
    training = np.tile([0, 1], 10)
    labels = training.copy()
    test = np.array([1, 0, 1])

    result = module.fit_rr_approximation(
        root,
        training,
        labels,
        test,
        visit_bound=0.2,
        child_restarts=1,
        seed=23,
        max_iter=4,
        max_depth=1,
    )

    assert result.leaf_paths == ((0, 0),)
    np.testing.assert_allclose(result.train_leaf_posterior, 1.0)
    np.testing.assert_allclose(result.test_leaf_posterior, 1.0)
    assert module.method_label("rr-approximation") == "RR Approximation"


def test_shmm_abstains_when_rr_cannot_refine_below_visit_bound():
    module = _module("shmm")
    dates = pd.bdate_range("2022-01-03", periods=45)
    close = pd.Series(np.exp(np.arange(len(dates)) * 0.001), index=dates)
    settings = module.ShmmSettings(
        training_window=30,
        test_window=5,
        hidden_states=1,
        observation_length=2,
        ambiguity_hidden_states=2,
        ambiguity_sequence_length=3,
        restarts=1,
        max_iter=2,
        rr_visit_bound=0.1,
        rr_max_refinements=1,
        methods=("rr-original",),
    )

    rows = module.shmm(
        close,
        "SYNTH",
        dates[1].date().isoformat(),
        dates[-1].date().isoformat(),
        settings,
    )

    assert rows["prediction"].isna().all()
    assert not rows["accepted"].any()
    assert rows["abstention_reason"].str.contains("heavy leaves").all()


@pytest.mark.requirement("SP-014")
def test_refining_parameter_update_matches_equation_3_2():
    hmm = _module("hidden_markov")
    parent = hmm.CategoricalHMM(
        initial=np.array([0.60, 0.40]),
        transition=np.array([[0.70, 0.30], [0.20, 0.80]]),
        emission=np.array([[0.90, 0.10], [0.30, 0.70]]),
    )
    child = hmm.CategoricalHMM(
        initial=np.array([0.50, 0.50]),
        transition=np.full((2, 2), 0.50),
        emission=np.full((2, 2), 0.50),
    )
    expanded, child_states = hmm.expand_heavy_state(parent, 0, child)
    gamma = np.array([[0.20, 0.30, 0.50], [0.40, 0.40, 0.20], [0.30, 0.20, 0.50]])
    xi = np.zeros((2, 3, 3))
    xi[0, 0, 1:] = [0.06, 0.04]
    xi[1, 0, 1:] = [0.08, 0.02]
    xi[:, 1:, 1:] = np.array(
        [[[0.12, 0.08], [0.04, 0.06]], [[0.18, 0.02], [0.12, 0.08]]]
    )
    observations = np.array([0, 1, 0])

    updated = hmm.reestimate_refining_hmm(
        parent, 0, expanded, gamma, xi, observations, child_states
    )

    np.testing.assert_allclose(
        updated.initial[list(child_states)], 0.60 * np.array([0.44, 0.56])
    )
    np.testing.assert_allclose(
        updated.transition[np.ix_(child_states, child_states)]
        / parent.transition[0, 0],
        [[0.75, 0.25], [8 / 15, 7 / 15]],
    )
    np.testing.assert_allclose(updated.emission[child_states[0]], [5 / 9, 4 / 9])
    np.testing.assert_allclose(updated.emission[child_states[1]], [5 / 6, 1 / 6])


@pytest.mark.requirement("SP-010", "SP-015")
def test_reference_settings_and_all_five_methods_are_explicit():
    module = _module("shmm")
    settings = module.ShmmSettings()
    assert settings.hidden_states == 5
    assert settings.observation_length == 3
    assert settings.training_window == 2000
    assert settings.test_window == 50
    assert settings.restarts == 10
    assert set(settings.methods) == set(module.METHOD_IDS)
    assert module.method_label("rr-approximation") != module.method_label("rr-original")


@pytest.mark.requirement("SP-017")
def test_later_prices_do_not_change_prior_deployable_predictions():
    module = _module("shmm")
    rng = np.random.default_rng(603)
    dates = pd.bdate_range("2021-01-04", periods=100)
    close = pd.Series(
        100 * np.exp(rng.normal(0, 0.01, len(dates)).cumsum()), index=dates
    )
    settings = module.ShmmSettings(
        training_window=50,
        test_window=10,
        hidden_states=2,
        observation_length=2,
        ambiguity_hidden_states=2,
        ambiguity_sequence_length=3,
        restarts=1,
        max_iter=4,
        methods=("naive",),
    )
    baseline = module.shmm(
        close,
        "SYNTH",
        dates[1].date().isoformat(),
        dates[-1].date().isoformat(),
        settings,
    )
    cutoff = pd.Timestamp(baseline["feature_end_date"].iloc[9])
    changed = close.copy()
    changed.loc[changed.index > cutoff] *= 4.0
    perturbed = module.shmm(
        changed,
        "SYNTH",
        dates[1].date().isoformat(),
        dates[-1].date().isoformat(),
        settings,
    )
    causal_columns = [
        "decision_date",
        "information_cutoff",
        "feature_end_date",
        "target_end_date",
        "training_cutoff",
        "prediction",
        "accepted",
        "state_path",
        "posterior_confidence",
        "expected_rejection_probability",
    ]

    pd.testing.assert_frame_equal(
        baseline.loc[:9, causal_columns], perturbed.loc[:9, causal_columns]
    )


@pytest.mark.requirement("SP-018")
def test_evaluation_reconciles_abstentions_and_realized_metrics():
    module = _module("shmm")
    rows = pd.DataFrame(
        {
            "method": ["naive", "naive"],
            "prediction": [1, 0],
            "accepted": [True, False],
            "actual_direction": [1, 1],
            "expected_rejection_probability": [0.0, 1.0],
        }
    )

    result = module.evaluate_shmm(rows)["naive"]

    assert result["evaluated"] == 2
    assert result["accepted"] == 1
    assert result["rejected"] == 1
    assert result["coverage"] == pytest.approx(0.5)
    assert result["hit_rate"] == pytest.approx(1.0)
    assert result["selective_risk"] == pytest.approx(0.0)
    assert result["expected_rejection_rate"] == pytest.approx(0.5)
    assert result["actual_rejection_rate"] == pytest.approx(0.5)
