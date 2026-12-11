"""Coupled selective Hidden Markov Model methods."""

from collections.abc import Sequence
from dataclasses import dataclass
from math import ceil, floor

import numpy as np
import pandas as pd

from .hidden_markov import (
    CategoricalHMM,
    expand_heavy_state,
    fit_categorical_hmm,
    forward_backward,
    forward_filter,
    random_categorical_hmm,
    reestimate_refining_hmm,
    sequence_log_likelihoods,
)

METHOD_IDS = (
    "naive",
    "rli",
    "rr-original",
    "rr-approximation",
    "ambiguity",
)
METHOD_LABELS = {
    "naive": "Naive-sHMM",
    "rli": "RLI-sHMM",
    "rr-original": "RR Original",
    "rr-approximation": "RR Approximation",
    "ambiguity": "Ambiguity-based HMM",
}


@dataclass(frozen=True)
class ShmmSettings:
    training_window: int = 2000
    test_window: int = 50
    hidden_states: int = 5
    observation_length: int = 3
    ambiguity_hidden_states: int = 8
    ambiguity_sequence_length: int = 5
    restarts: int = 10
    max_iter: int = 100
    rejection_bound: float = 0.9
    rr_visit_bound: float = 0.1
    rr_max_refinements: int = 50
    rr_approximation_depth: int = 2
    seed: int = 2011
    methods: tuple[str, ...] = METHOD_IDS

    def __post_init__(self):
        positive = (
            self.training_window,
            self.test_window,
            self.hidden_states,
            self.observation_length,
            self.ambiguity_hidden_states,
            self.ambiguity_sequence_length,
            self.restarts,
            self.max_iter,
            self.rr_max_refinements,
        )
        if any(value < 1 for value in positive):
            raise ValueError(
                "sHMM window, state, restart and iteration settings must be positive"
            )
        if self.training_window <= max(
            self.observation_length, self.ambiguity_sequence_length
        ):
            raise ValueError("Training window must exceed each observation length")
        if not 0 <= self.rejection_bound <= 1:
            raise ValueError("Rejection bound must be between zero and one")
        if not 0 < self.rr_visit_bound <= 1:
            raise ValueError("RR visit bound must be in (0, 1]")
        if self.rr_approximation_depth < 0:
            raise ValueError("RR approximation depth must be nonnegative")
        if self.seed < 0:
            raise ValueError("sHMM seed must be nonnegative")
        if not self.methods or len(set(self.methods)) != len(self.methods):
            raise ValueError("Choose one or more distinct sHMM methods")
        unknown = set(self.methods) - set(METHOD_IDS)
        if unknown:
            raise ValueError(f"Unknown sHMM methods: {', '.join(sorted(unknown))}")


@dataclass(frozen=True)
class StateStatistics:
    visit_rates: np.ndarray
    risks: np.ndarray
    labels: np.ndarray
    posterior_mass: np.ndarray


@dataclass(frozen=True)
class RejectionPolicy:
    rejected_states: tuple[int, ...]
    partial_state: int | None
    partial_probability: float
    expected_rejection_rate: float
    state_count: int


@dataclass(frozen=True)
class RejectionDecisions:
    accepted: np.ndarray
    expected_rejection_rate: np.ndarray
    rejected: np.ndarray

    @property
    def actual_rejection_rate(self):
        return float(self.rejected.mean()) if len(self.rejected) else 0.0


@dataclass(frozen=True)
class AmbiguityPredictions:
    prediction: np.ndarray
    confidence: np.ndarray
    log_likelihood_difference: np.ndarray
    accepted: np.ndarray
    threshold: float
    training_confidence: np.ndarray
    training_rejection_rate: float


@dataclass(frozen=True)
class RRResult:
    model: CategoricalHMM
    leaf_paths: tuple[tuple[int, ...], ...]
    visit_rates: np.ndarray
    risks: np.ndarray
    labels: np.ndarray
    refinements: tuple[dict, ...]


@dataclass(frozen=True)
class RRApproximation:
    train_leaf_posterior: np.ndarray
    test_leaf_posterior: np.ndarray
    leaf_paths: tuple[tuple[int, ...], ...]
    visit_rates: np.ndarray
    risks: np.ndarray
    labels: np.ndarray


class AmbiguityThresholdUnavailable(ValueError):
    """Training data cannot establish both class HMMs and a threshold."""


class RRRefinementError(RuntimeError):
    """RR Original could not refine every heavy state within its safety limit."""


def method_label(method: str):
    try:
        return METHOD_LABELS[method]
    except KeyError as error:
        raise ValueError(f"Unknown sHMM method: {method}") from error


def state_statistics(
    posterior: np.ndarray,
    targets: np.ndarray,
    state_labels: np.ndarray | None = None,
):
    """Compute visit rate, weighted label, and weighted error from state posteriors."""
    posterior = np.asarray(posterior, dtype=float)
    targets = np.asarray(targets, dtype=np.int64)
    if posterior.ndim != 2 or posterior.shape[0] != len(targets) or not len(targets):
        raise ValueError("Posterior rows must match a nonempty target sequence")
    if not np.isfinite(posterior).all() or (posterior < 0).any():
        raise ValueError("State posteriors must be finite and nonnegative")
    if not np.allclose(posterior.sum(axis=1), 1.0, atol=1e-8):
        raise ValueError("Each posterior row must sum to one")
    if not np.isin(targets, [0, 1]).all():
        raise ValueError("sHMM targets must be binary directions")
    mass = posterior.sum(axis=0)
    visits = mass / len(targets)
    if state_labels is None:
        labels = np.zeros(posterior.shape[1], dtype=np.int64)
        for state in range(posterior.shape[1]):
            weighted_labels = np.bincount(
                targets, weights=posterior[:, state], minlength=2
            )
            # Deterministic class-zero tie break, including floating point ties.
            labels[state] = int(
                weighted_labels[1] > weighted_labels[0]
                and not np.isclose(
                    weighted_labels[1], weighted_labels[0], rtol=0.0, atol=1e-12
                )
            )
    else:
        labels = np.asarray(state_labels, dtype=np.int64)
        if labels.shape != (posterior.shape[1],) or not np.isin(labels, [0, 1]).all():
            raise ValueError("State labels must contain one binary direction per state")
    error_weight = (targets[:, None] != labels[None, :]) * posterior
    error_mass = error_weight.sum(axis=0)
    risks = np.full(posterior.shape[1], 0.5, dtype=float)
    occupied = mass > 0
    risks[occupied] = error_mass[occupied] / mass[occupied]
    return StateStatistics(visits, risks, labels, mass)


def select_rejection_policy(
    visit_rates: np.ndarray,
    risks: np.ndarray,
    rejection_bound: float,
    *,
    randomized: bool = False,
):
    """Select the Naive prefix, optionally adding the paper's RLI partial state."""
    visits = np.asarray(visit_rates, dtype=float)
    risks = np.asarray(risks, dtype=float)
    if visits.ndim != 1 or risks.shape != visits.shape or not len(visits):
        raise ValueError("Visit rates and risks must be matching nonempty vectors")
    if not np.isfinite(visits).all() or (visits < 0).any():
        raise ValueError("Visit rates must be finite and nonnegative")
    if not np.isfinite(risks).all() or ((risks < 0) | (risks > 1)).any():
        raise ValueError("State risks must be finite rates between zero and one")
    if not np.isclose(visits.sum(), 1.0, atol=1e-8):
        raise ValueError("State visit rates must sum to one")
    if not 0 <= rejection_bound <= 1:
        raise ValueError("Rejection bound must be between zero and one")

    order = sorted(range(len(visits)), key=lambda state: (-risks[state], state))
    rejected = []
    mass = 0.0
    for state in order:
        if mass + visits[state] <= rejection_bound + 1e-12:
            rejected.append(state)
            mass += float(visits[state])
        else:
            break

    partial_state = None
    probability = 0.0
    if randomized:
        partial_state = next(
            (state for state in order if state not in rejected and visits[state] > 0),
            None,
        )
        if partial_state is not None:
            probability = float(
                np.clip((rejection_bound - mass) / visits[partial_state], 0.0, 1.0)
            )
    expected = mass
    if partial_state is not None:
        expected += probability * visits[partial_state]
    return RejectionPolicy(
        tuple(rejected), partial_state, probability, float(expected), len(visits)
    )


def apply_rejection_policy(states: np.ndarray, policy: RejectionPolicy, *, seed: int):
    """Apply hard state rejection and seeded RLI draws to a sequence of states."""
    states = np.asarray(states, dtype=np.int64)
    if states.ndim != 1 or (states < 0).any():
        raise ValueError("Predicted state indices must be a nonnegative vector")
    if (states >= policy.state_count).any():
        raise ValueError("Predicted state index is outside the selected policy")
    rejected = np.isin(states, policy.rejected_states)
    expected = rejected.astype(float)
    draws = np.zeros(len(states), dtype=bool)
    if policy.partial_state is not None and policy.partial_probability > 0:
        partial = states == policy.partial_state
        expected[partial] = policy.partial_probability
        rng = np.random.default_rng(seed)
        draws[partial] = rng.random(int(partial.sum())) < policy.partial_probability
    rejected |= draws
    return RejectionDecisions(~rejected, expected, rejected)


def _training_threshold(confidence: np.ndarray, rejection_bound: float):
    values = np.asarray(confidence, dtype=float)
    if values.ndim != 1 or not len(values) or not np.isfinite(values).all():
        raise AmbiguityThresholdUnavailable("No finite training confidence threshold")
    if not 0 <= rejection_bound <= 1:
        raise ValueError("Rejection bound must be between zero and one")
    index = min(floor(rejection_bound * len(values)), len(values) - 1)
    return float(np.sort(values, kind="stable")[index])


def ambiguity_predictions(
    training_sequences: np.ndarray,
    training_labels: np.ndarray,
    test_sequences: np.ndarray,
    *,
    rejection_bound: float,
    hidden_states: int = 8,
    restarts: int = 10,
    max_iter: int = 100,
    seed: int = 2011,
):
    """Fit positive/negative HMMs and threshold normalized likelihood margins."""
    train = np.asarray(training_sequences, dtype=np.int64)
    test = np.asarray(test_sequences, dtype=np.int64)
    labels = np.asarray(training_labels, dtype=np.int64)
    if train.ndim != 2 or test.ndim != 2 or train.shape[1] != test.shape[1]:
        raise ValueError("Ambiguity observations must be fixed-length sequences")
    if train.shape[0] != len(labels) or not len(train) or not len(test):
        raise ValueError("Ambiguity sequences and labels must be nonempty and aligned")
    if not np.isin(labels, [0, 1]).all():
        raise ValueError("Ambiguity labels must be binary directions")
    models = {}
    for direction in (0, 1):
        class_sequences = train[labels == direction]
        if not len(class_sequences):
            raise AmbiguityThresholdUnavailable(
                f"Training window has no class {direction} sequences"
            )
        models[direction] = fit_categorical_hmm(
            class_sequences,
            n_states=hidden_states,
            n_symbols=2,
            restarts=restarts,
            seed=seed + direction,
            max_iter=max_iter,
        ).model
    train_positive = sequence_log_likelihoods(models[1], train)
    train_negative = sequence_log_likelihoods(models[0], train)
    test_positive = sequence_log_likelihoods(models[1], test)
    test_negative = sequence_log_likelihoods(models[0], test)
    train_difference = (train_positive - train_negative) / train.shape[1]
    test_difference = (test_positive - test_negative) / test.shape[1]
    training_confidence = np.abs(train_difference)
    confidence = np.abs(test_difference)
    threshold = _training_threshold(training_confidence, rejection_bound)
    accepted = confidence >= threshold
    return AmbiguityPredictions(
        (test_difference >= 0).astype(np.int64),
        confidence,
        test_difference,
        accepted,
        threshold,
        training_confidence,
        float(np.mean(training_confidence < threshold)),
    )


def _fit_refinement_restart(
    parent: CategoricalHMM,
    heavy_state: int,
    observations: np.ndarray,
    *,
    n_child_states: int,
    seed: int,
    max_iter: int,
    tolerance: float = 1e-3,
):
    child = random_categorical_hmm(n_child_states, parent.n_symbols, seed)
    expanded, child_states = expand_heavy_state(parent, heavy_state, child)
    previous_likelihood = -np.inf
    iterations = 0
    for iteration in range(1, max_iter + 1):
        gamma, xi, likelihood = forward_backward(expanded, observations)
        updated = reestimate_refining_hmm(
            parent, heavy_state, expanded, gamma, xi, observations, child_states
        )
        iterations = iteration
        converged = np.isfinite(previous_likelihood) and abs(
            likelihood - previous_likelihood
        ) <= tolerance * (1 + abs(previous_likelihood))
        expanded = updated
        previous_likelihood = likelihood
        if converged:
            break
    _, _, likelihood = forward_backward(expanded, observations)
    return expanded, float(likelihood), iterations


def _fit_refinement(
    parent: CategoricalHMM,
    heavy_state: int,
    observations: np.ndarray,
    *,
    n_child_states: int,
    restarts: int,
    seed: int,
    max_iter: int,
):
    best_model = None
    best_likelihood = -np.inf
    best_iterations = 0
    for restart in range(restarts):
        candidate, likelihood, iterations = _fit_refinement_restart(
            parent,
            heavy_state,
            observations,
            n_child_states=n_child_states,
            seed=seed + restart,
            max_iter=max_iter,
        )
        if likelihood > best_likelihood:
            best_model = candidate
            best_likelihood = likelihood
            best_iterations = iterations
    return best_model, best_likelihood, best_iterations


def _leaf_risk(posterior: np.ndarray, targets: np.ndarray, labels: np.ndarray):
    return state_statistics(posterior, targets, labels)


def fit_rr_original(
    root: CategoricalHMM,
    training_observations: np.ndarray,
    training_labels: np.ndarray,
    *,
    visit_bound: float = 0.1,
    restarts: int = 10,
    refinement_states: int | None = None,
    seed: int = 2011,
    max_iter: int = 100,
    max_refinements: int = 50,
):
    """Recursively refine heavy states with the constrained paper algorithm."""
    observations = np.asarray(training_observations, dtype=np.int64)
    targets = np.asarray(training_labels, dtype=np.int64)
    if observations.ndim != 1 or len(observations) != len(targets) or not len(targets):
        raise ValueError("RR training observations and labels must be aligned vectors")
    if not 0 < visit_bound <= 1:
        raise ValueError("RR visit bound must be in (0, 1]")
    if restarts < 1 or max_iter < 1 or max_refinements < 0:
        raise ValueError("RR restart, iteration and refinement limits are invalid")
    refinement_states = (
        root.n_states if refinement_states is None else refinement_states
    )
    if refinement_states < 1:
        raise ValueError("RR refining HMM state count must be positive")

    root_gamma, _, _ = forward_backward(root, observations)
    root_stats = state_statistics(root_gamma, targets)
    model = root
    leaf_paths = [(state,) for state in range(root.n_states)]
    refinement_records = []

    for refinement in range(max_refinements + 1):
        gamma, _, _ = forward_backward(model, observations)
        visits = gamma.mean(axis=0)
        heavy = [
            state for state, rate in enumerate(visits) if rate > visit_bound + 1e-12
        ]
        if not heavy:
            break
        if refinement == max_refinements:
            raise RRRefinementError(
                f"RR Original still has {len(heavy)} heavy leaves after "
                f"{max_refinements} refinements"
            )
        state = min(heavy, key=lambda item: (-visits[item], item))
        parent = model
        model, likelihood, iterations = _fit_refinement(
            parent,
            state,
            observations,
            n_child_states=refinement_states,
            restarts=restarts,
            seed=seed + refinement * restarts,
            max_iter=max_iter,
        )
        parent_path = leaf_paths[state]
        leaf_paths = [path for index, path in enumerate(leaf_paths) if index != state]
        leaf_paths.extend(parent_path + (child,) for child in range(refinement_states))
        refinement_records.append(
            {
                "parent_path": list(parent_path),
                "parent_visit_rate": float(visits[state]),
                "training_log_likelihood": likelihood,
                "iterations": iterations,
            }
        )
    else:  # pragma: no cover - loop always breaks or raises
        raise RRRefinementError("RR Original refinement did not terminate")

    gamma, _, _ = forward_backward(model, observations)
    labels = np.asarray([root_stats.labels[path[0]] for path in leaf_paths])
    stats = _leaf_risk(gamma, targets, labels)
    if (stats.visit_rates > visit_bound + 1e-10).any():
        raise RRRefinementError("RR Original completed with a heavy leaf state")
    return RRResult(
        model,
        tuple(leaf_paths),
        stats.visit_rates,
        stats.risks,
        labels,
        tuple(refinement_records),
    )


def most_likely_aggregate_states(
    leaf_posteriors: np.ndarray, leaf_paths: Sequence[Sequence[int]]
):
    """Choose each aggregate state top-down from its summed leaf posterior."""
    posterior = np.asarray(leaf_posteriors, dtype=float)
    paths = tuple(tuple(int(part) for part in path) for path in leaf_paths)
    if posterior.ndim != 2 or posterior.shape[1] != len(paths):
        raise ValueError("Leaf posteriors and hierarchy paths must align")
    result = np.empty(len(posterior), dtype=np.int64)
    for row, probabilities in enumerate(posterior):
        prefix = ()
        while True:
            children = sorted(
                {
                    path[len(prefix)]
                    for path in paths
                    if path[: len(prefix)] == prefix and len(path) > len(prefix)
                }
            )
            if not children:
                break
            child_mass = {
                child: sum(
                    probabilities[index]
                    for index, path in enumerate(paths)
                    if path[: len(prefix) + 1] == prefix + (child,)
                )
                for child in children
            }
            prefix += (min(children, key=lambda child: (-child_mass[child], child)),)
        result[row] = paths.index(prefix)
    return result


def rr_original_test_posteriors(
    result: RRResult, training_observations: np.ndarray, test_observations: np.ndarray
):
    all_observations = np.concatenate((training_observations, test_observations))
    posterior = forward_filter(result.model, all_observations)
    return posterior[len(training_observations) :]


def fit_rr_approximation(
    root: CategoricalHMM,
    training_observations: np.ndarray,
    training_labels: np.ndarray,
    test_observations: np.ndarray,
    *,
    visit_bound: float = 0.1,
    child_restarts: int = 10,
    seed: int = 2011,
    max_iter: int = 100,
    max_depth: int = 2,
):
    """Retain the previous nested-posterior RR approximation under its own name."""
    train_obs = np.asarray(training_observations, dtype=np.int64)
    test_obs = np.asarray(test_observations, dtype=np.int64)
    targets = np.asarray(training_labels, dtype=np.int64)
    if train_obs.ndim != 1 or test_obs.ndim != 1 or len(train_obs) != len(targets):
        raise ValueError("RR approximation sequences must be aligned vectors")
    root_train_gamma, _, _ = forward_backward(root, train_obs)
    root_stats = state_statistics(root_train_gamma, targets)
    all_observations = np.concatenate((train_obs, test_obs))
    root_test_gamma = forward_filter(root, all_observations)[len(train_obs) :]

    train_leaf, test_leaf, labels, paths = [], [], [], []

    def refine(train_weight, test_weight, label, path, depth, node_seed):
        if train_weight.mean() > visit_bound and depth < max_depth:
            child = fit_categorical_hmm(
                [train_obs],
                n_states=root.n_states,
                n_symbols=root.n_symbols,
                restarts=child_restarts,
                seed=node_seed,
                max_iter=max_iter,
            ).model
            child_train, _, _ = forward_backward(child, train_obs)
            child_test = forward_filter(child, all_observations)[len(train_obs) :]
            for state in range(child.n_states):
                refine(
                    train_weight * child_train[:, state],
                    test_weight * child_test[:, state],
                    label,
                    path + (state,),
                    depth + 1,
                    node_seed + 101 + 13 * state,
                )
            return
        train_leaf.append(train_weight)
        test_leaf.append(test_weight)
        labels.append(label)
        paths.append(path)

    for state in range(root.n_states):
        refine(
            root_train_gamma[:, state],
            root_test_gamma[:, state],
            int(root_stats.labels[state]),
            (state,),
            0,
            seed + 997 * state,
        )

    train_posterior = np.column_stack(train_leaf)
    test_posterior = np.column_stack(test_leaf)
    stats = _leaf_risk(train_posterior, targets, np.asarray(labels))
    return RRApproximation(
        train_posterior,
        test_posterior,
        tuple(paths),
        stats.visit_rates,
        stats.risks,
        np.asarray(labels, dtype=np.int64),
    )


def _encode_contexts(directions: np.ndarray, target_indices: np.ndarray, length: int):
    encoded = np.empty(len(target_indices), dtype=np.int64)
    for row, target in enumerate(target_indices):
        code = 0
        for direction in directions[target - length : target]:
            code = (code << 1) | int(direction)
        encoded[row] = code
    return encoded


def _append_method_rows(
    records,
    *,
    method,
    instrument,
    target_indices,
    return_dates,
    returns,
    directions,
    training_cutoff,
    predictions,
    accepted,
    expected_rejection_probability,
    training_expected_rejection_rate,
    state_paths=None,
    state_visit_rates=None,
    state_risks=None,
    posterior_confidence=None,
    randomized_reject_probability=None,
    confidence=None,
    threshold=None,
    log_likelihood_difference=None,
    abstention_reason=None,
    rejection_bound=None,
):
    count = len(target_indices)
    state_paths = state_paths if state_paths is not None else [None] * count
    state_visit_rates = (
        state_visit_rates if state_visit_rates is not None else np.full(count, np.nan)
    )
    state_risks = state_risks if state_risks is not None else np.full(count, np.nan)
    posterior_confidence = (
        posterior_confidence
        if posterior_confidence is not None
        else np.full(count, np.nan)
    )
    randomized_reject_probability = (
        randomized_reject_probability
        if randomized_reject_probability is not None
        else np.zeros(count)
    )
    confidence = confidence if confidence is not None else np.full(count, np.nan)
    threshold = threshold if threshold is not None else np.full(count, np.nan)
    log_likelihood_difference = (
        log_likelihood_difference
        if log_likelihood_difference is not None
        else np.full(count, np.nan)
    )

    for index, target in enumerate(target_indices):
        feature_end = return_dates[target - 1].date().isoformat()
        target_end = return_dates[target].date().isoformat()
        records.append(
            {
                "instrument": instrument,
                "method": method,
                "method_label": method_label(method),
                "decision_date": feature_end,
                "target_start": feature_end,
                "target_end": target_end,
                "information_cutoff": feature_end,
                "feature_end_date": feature_end,
                "target_end_date": target_end,
                "training_cutoff": training_cutoff,
                "prediction": (
                    None if pd.isna(predictions[index]) else int(predictions[index])
                ),
                "accepted": bool(accepted[index]),
                "actual": float(returns[target]),
                "actual_direction": int(directions[target]),
                "state_path": state_paths[index],
                "state_visit_rate": float(state_visit_rates[index]),
                "state_risk": float(state_risks[index]),
                "posterior_confidence": float(posterior_confidence[index]),
                "confidence": float(confidence[index]),
                "threshold": float(threshold[index]),
                "log_likelihood_difference": float(log_likelihood_difference[index]),
                "expected_rejection_probability": float(
                    expected_rejection_probability[index]
                ),
                "training_expected_rejection_rate": float(
                    training_expected_rejection_rate
                ),
                "randomized_reject_probability": float(
                    randomized_reject_probability[index]
                ),
                "rejection_bound": float(rejection_bound),
                "abstention_reason": abstention_reason,
            }
        )


def _state_method_rows(
    records,
    *,
    method,
    posterior,
    visit_rates,
    risks,
    labels,
    paths,
    target_indices,
    return_dates,
    returns,
    directions,
    instrument,
    training_cutoff,
    rejection_bound,
    seed,
    randomized=False,
    selected_states=None,
):
    posterior = np.asarray(posterior, dtype=float)
    states = (
        np.argmax(posterior, axis=1)
        if selected_states is None
        else np.asarray(selected_states, dtype=np.int64)
    )
    if states.shape != (len(posterior),):
        raise ValueError("Chosen states must align with test posteriors")
    policy = select_rejection_policy(
        visit_rates, risks, rejection_bound, randomized=randomized
    )
    decisions = apply_rejection_policy(states, policy, seed=seed)
    predictions = labels[states]
    path_values = ["/".join(str(part) for part in paths[state]) for state in states]
    partial_probabilities = (
        np.zeros(len(states))
        if policy.partial_state is None
        else np.where(states == policy.partial_state, policy.partial_probability, 0.0)
    )
    _append_method_rows(
        records,
        method=method,
        instrument=instrument,
        target_indices=target_indices,
        return_dates=return_dates,
        returns=returns,
        directions=directions,
        training_cutoff=training_cutoff,
        predictions=predictions,
        accepted=decisions.accepted,
        expected_rejection_probability=decisions.expected_rejection_rate,
        training_expected_rejection_rate=policy.expected_rejection_rate,
        state_paths=path_values,
        state_visit_rates=visit_rates[states],
        state_risks=risks[states],
        posterior_confidence=posterior[np.arange(len(states)), states],
        randomized_reject_probability=partial_probabilities,
        rejection_bound=rejection_bound,
    )


def _abstain_rows(
    records,
    *,
    method,
    instrument,
    target_indices,
    return_dates,
    returns,
    directions,
    training_cutoff,
    rejection_bound,
    reason,
):
    count = len(target_indices)
    _append_method_rows(
        records,
        method=method,
        instrument=instrument,
        target_indices=target_indices,
        return_dates=return_dates,
        returns=returns,
        directions=directions,
        training_cutoff=training_cutoff,
        predictions=np.full(count, np.nan),
        accepted=np.zeros(count, dtype=bool),
        expected_rejection_probability=np.ones(count),
        training_expected_rejection_rate=1.0,
        abstention_reason=reason,
        rejection_bound=rejection_bound,
    )


def _prepare_shmm_returns(close, start, end, settings):
    close = pd.Series(close, copy=True)
    if not isinstance(close.index, pd.DatetimeIndex):
        close.index = pd.to_datetime(close.index)
    if (
        len(close) < 2
        or close.index.has_duplicates
        or not close.index.is_monotonic_increasing
    ):
        raise ValueError("sHMM prices require at least two unique ascending sessions")
    prices = pd.to_numeric(close, errors="raise").to_numpy(dtype=float)
    if not np.isfinite(prices).all() or (prices <= 0).any():
        raise ValueError("sHMM prices must be finite and strictly positive")
    start_date, end_date = pd.Timestamp(start), pd.Timestamp(end)
    if start_date > end_date:
        raise ValueError("sHMM sample start must not follow its end")
    return_dates = close.index[1:]
    returns = prices[1:] / prices[:-1] - 1
    directions = (returns >= 0).astype(np.int64)
    sample_mask = (return_dates >= start_date) & (return_dates <= end_date)
    return_dates = return_dates[sample_mask]
    returns = returns[sample_mask]
    directions = directions[sample_mask]
    if len(directions) < settings.training_window + 1:
        raise ValueError(
            "sHMM sample has too few returns for training and a test target"
        )
    return return_dates, returns, directions


def shmm_fold_count(
    close: pd.Series,
    start: str,
    end: str,
    settings: ShmmSettings = ShmmSettings(),
) -> int:
    """Return the number of complete walk-forward folds in a fixed sample."""
    _, _, directions = _prepare_shmm_returns(close, start, end, settings)
    return ceil((len(directions) - settings.training_window) / settings.test_window)


def shmm(
    close: pd.Series,
    instrument: str,
    start: str,
    end: str,
    settings: ShmmSettings = ShmmSettings(),
    *,
    start_fold: int = 0,
    fold_limit: int | None = None,
):
    """Run selected methods over chronological, fixed-width walk-forward windows.

    ``start_fold`` and ``fold_limit`` select work from the same complete sample;
    the training windows, fold seeds, and target dates therefore match a full run.
    """
    if start_fold < 0 or (fold_limit is not None and fold_limit < 1):
        raise ValueError(
            "start_fold must be nonnegative and fold_limit must be positive"
        )
    return_dates, returns, directions = _prepare_shmm_returns(
        close, start, end, settings
    )
    total_folds = ceil(
        (len(directions) - settings.training_window) / settings.test_window
    )
    if start_fold >= total_folds:
        raise ValueError("start_fold is outside the sample's walk-forward folds")
    stop_fold = (
        total_folds if fold_limit is None else min(total_folds, start_fold + fold_limit)
    )

    records = []
    target_start = settings.training_window + start_fold * settings.test_window
    fold = start_fold
    state_methods = {"naive", "rli", "rr-original", "rr-approximation"}
    while target_start < len(directions) and fold < stop_fold:
        train_start = target_start - settings.training_window
        train_end = target_start
        test_end = min(target_start + settings.test_window, len(directions))
        test_targets = np.arange(train_end, test_end, dtype=np.int64)
        training_cutoff = return_dates[train_end - 1].date().isoformat()
        fold_seed = settings.seed + fold * 10000

        if set(settings.methods) & state_methods:
            train_targets = np.arange(
                train_start + settings.observation_length, train_end, dtype=np.int64
            )
            train_observations = _encode_contexts(
                directions, train_targets, settings.observation_length
            )
            training_labels = directions[train_targets]
            root_fit = fit_categorical_hmm(
                [train_observations],
                n_states=settings.hidden_states,
                n_symbols=2**settings.observation_length,
                restarts=settings.restarts,
                seed=fold_seed,
                max_iter=settings.max_iter,
            )
            root = root_fit.model
            root_train_posterior, _, _ = forward_backward(root, train_observations)
            root_stats = state_statistics(root_train_posterior, training_labels)
            test_observations = _encode_contexts(
                directions, test_targets, settings.observation_length
            )
            all_observations = np.concatenate((train_observations, test_observations))
            root_test_posterior = forward_filter(root, all_observations)[
                len(train_observations) :
            ]

            if "naive" in settings.methods:
                _state_method_rows(
                    records,
                    method="naive",
                    posterior=root_test_posterior,
                    visit_rates=root_stats.visit_rates,
                    risks=root_stats.risks,
                    labels=root_stats.labels,
                    paths=tuple((state,) for state in range(root.n_states)),
                    target_indices=test_targets,
                    return_dates=return_dates,
                    returns=returns,
                    directions=directions,
                    instrument=instrument,
                    training_cutoff=training_cutoff,
                    rejection_bound=settings.rejection_bound,
                    seed=fold_seed + 101,
                )
            if "rli" in settings.methods:
                _state_method_rows(
                    records,
                    method="rli",
                    posterior=root_test_posterior,
                    visit_rates=root_stats.visit_rates,
                    risks=root_stats.risks,
                    labels=root_stats.labels,
                    paths=tuple((state,) for state in range(root.n_states)),
                    target_indices=test_targets,
                    return_dates=return_dates,
                    returns=returns,
                    directions=directions,
                    instrument=instrument,
                    training_cutoff=training_cutoff,
                    rejection_bound=settings.rejection_bound,
                    seed=fold_seed + 102,
                    randomized=True,
                )
            if "rr-original" in settings.methods:
                try:
                    rr_original = fit_rr_original(
                        root,
                        train_observations,
                        training_labels,
                        visit_bound=settings.rr_visit_bound,
                        restarts=settings.restarts,
                        refinement_states=settings.hidden_states,
                        seed=fold_seed + 2000,
                        max_iter=settings.max_iter,
                        max_refinements=settings.rr_max_refinements,
                    )
                    rr_posterior = rr_original_test_posteriors(
                        rr_original, train_observations, test_observations
                    )
                    rr_states = most_likely_aggregate_states(
                        rr_posterior, rr_original.leaf_paths
                    )
                    _state_method_rows(
                        records,
                        method="rr-original",
                        posterior=rr_posterior,
                        visit_rates=rr_original.visit_rates,
                        risks=rr_original.risks,
                        labels=rr_original.labels,
                        paths=rr_original.leaf_paths,
                        target_indices=test_targets,
                        return_dates=return_dates,
                        returns=returns,
                        directions=directions,
                        instrument=instrument,
                        training_cutoff=training_cutoff,
                        rejection_bound=settings.rejection_bound,
                        seed=fold_seed + 103,
                        selected_states=rr_states,
                    )
                except RRRefinementError as error:
                    _abstain_rows(
                        records,
                        method="rr-original",
                        instrument=instrument,
                        target_indices=test_targets,
                        return_dates=return_dates,
                        returns=returns,
                        directions=directions,
                        training_cutoff=training_cutoff,
                        rejection_bound=settings.rejection_bound,
                        reason=str(error),
                    )
            if "rr-approximation" in settings.methods:
                rr_approximation = fit_rr_approximation(
                    root,
                    train_observations,
                    training_labels,
                    test_observations,
                    visit_bound=settings.rr_visit_bound,
                    child_restarts=settings.restarts,
                    seed=fold_seed + 3000,
                    max_iter=settings.max_iter,
                    max_depth=settings.rr_approximation_depth,
                )
                _state_method_rows(
                    records,
                    method="rr-approximation",
                    posterior=rr_approximation.test_leaf_posterior,
                    visit_rates=rr_approximation.visit_rates,
                    risks=rr_approximation.risks,
                    labels=rr_approximation.labels,
                    paths=rr_approximation.leaf_paths,
                    target_indices=test_targets,
                    return_dates=return_dates,
                    returns=returns,
                    directions=directions,
                    instrument=instrument,
                    training_cutoff=training_cutoff,
                    rejection_bound=settings.rejection_bound,
                    seed=fold_seed + 104,
                )

        if "ambiguity" in settings.methods:
            amb_train_targets = np.arange(
                train_start + settings.ambiguity_sequence_length,
                train_end,
                dtype=np.int64,
            )
            amb_train = np.stack(
                [
                    directions[i - settings.ambiguity_sequence_length : i]
                    for i in amb_train_targets
                ]
            )
            amb_test = np.stack(
                [
                    directions[i - settings.ambiguity_sequence_length : i]
                    for i in test_targets
                ]
            )
            try:
                ambiguity = ambiguity_predictions(
                    amb_train,
                    directions[amb_train_targets],
                    amb_test,
                    rejection_bound=settings.rejection_bound,
                    hidden_states=settings.ambiguity_hidden_states,
                    restarts=settings.restarts,
                    max_iter=settings.max_iter,
                    seed=fold_seed + 5000,
                )
                _append_method_rows(
                    records,
                    method="ambiguity",
                    instrument=instrument,
                    target_indices=test_targets,
                    return_dates=return_dates,
                    returns=returns,
                    directions=directions,
                    training_cutoff=training_cutoff,
                    predictions=ambiguity.prediction,
                    accepted=ambiguity.accepted,
                    expected_rejection_probability=(~ambiguity.accepted).astype(float),
                    training_expected_rejection_rate=ambiguity.training_rejection_rate,
                    confidence=ambiguity.confidence,
                    threshold=np.full(len(test_targets), ambiguity.threshold),
                    log_likelihood_difference=ambiguity.log_likelihood_difference,
                    rejection_bound=settings.rejection_bound,
                )
            except AmbiguityThresholdUnavailable as error:
                _abstain_rows(
                    records,
                    method="ambiguity",
                    instrument=instrument,
                    target_indices=test_targets,
                    return_dates=return_dates,
                    returns=returns,
                    directions=directions,
                    training_cutoff=training_cutoff,
                    rejection_bound=settings.rejection_bound,
                    reason=str(error),
                )

        target_start = test_end
        fold += 1
    if not records:
        raise ValueError("sHMM produced no out-of-sample predictions")
    return pd.DataFrame.from_records(records)


def evaluate_shmm(predictions: pd.DataFrame):
    """Reconcile abstentions and realized method-level selective metrics."""
    required = {
        "method",
        "prediction",
        "accepted",
        "actual_direction",
        "expected_rejection_probability",
    }
    if not required.issubset(predictions.columns):
        raise ValueError("sHMM evaluation input is missing contract columns")
    result = {}
    for method, group in predictions.groupby("method", sort=False):
        count = len(group)
        prediction = pd.to_numeric(group["prediction"], errors="coerce")
        actual = pd.to_numeric(group["actual_direction"], errors="coerce")
        accepted = group["accepted"].fillna(False).astype(bool).to_numpy()
        has_prediction = prediction.notna().to_numpy()
        if (accepted & ~has_prediction).any():
            raise ValueError("An abstaining sHMM prediction cannot be accepted")
        correct = (prediction.to_numpy() == actual.to_numpy()) & has_prediction
        selected = int(accepted.sum())
        hit_rate = float(correct[accepted].mean()) if selected else None
        training_expected = (
            float(group["training_expected_rejection_rate"].mean())
            if "training_expected_rejection_rate" in group
            else None
        )
        expected_test_rejection = float(
            pd.to_numeric(group["expected_rejection_probability"], errors="coerce")
            .fillna(1.0)
            .mean()
        )
        result[method] = {
            "evaluated": count,
            "predicted": int(has_prediction.sum()),
            "accepted": selected,
            "rejected": count - selected,
            "unpredicted": count - int(has_prediction.sum()),
            "coverage": selected / count if count else None,
            "accuracy": float(correct[has_prediction].mean())
            if has_prediction.any()
            else None,
            "hit_rate": hit_rate,
            "selective_risk": 1 - hit_rate if hit_rate is not None else None,
            "training_expected_rejection_rate": training_expected,
            "expected_rejection_rate": expected_test_rejection,
            "actual_rejection_rate": 1 - selected / count if count else None,
        }
    return result
