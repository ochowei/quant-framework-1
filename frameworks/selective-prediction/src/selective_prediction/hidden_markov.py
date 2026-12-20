"""Discrete hidden Markov models used by the sHMM methods."""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class CategoricalHMM:
    """An HMM with categorical observations and row-stochastic parameters."""

    initial: np.ndarray
    transition: np.ndarray
    emission: np.ndarray

    def __post_init__(self):
        initial = np.asarray(self.initial, dtype=float)
        transition = np.asarray(self.transition, dtype=float)
        emission = np.asarray(self.emission, dtype=float)
        if initial.ndim != 1 or not len(initial):
            raise ValueError("HMM initial probabilities must be a nonempty vector")
        if transition.shape != (len(initial), len(initial)):
            raise ValueError("HMM transition matrix must be square by state count")
        if emission.ndim != 2 or emission.shape[0] != len(initial):
            raise ValueError("HMM emissions must have one row per hidden state")
        for name, probabilities in (
            ("initial", initial),
            ("transition", transition),
            ("emission", emission),
        ):
            if not np.isfinite(probabilities).all() or (probabilities < 0).any():
                raise ValueError(
                    f"HMM {name} probabilities must be finite and nonnegative"
                )
            totals = probabilities.sum(axis=-1)
            if not np.allclose(totals, 1.0, atol=1e-10, rtol=1e-10):
                raise ValueError(f"HMM {name} probabilities must sum to one")
        if not emission.shape[1]:
            raise ValueError("HMM must have at least one observation symbol")
        object.__setattr__(self, "initial", initial.copy())
        object.__setattr__(self, "transition", transition.copy())
        object.__setattr__(self, "emission", emission.copy())

    @property
    def n_states(self):
        return len(self.initial)

    @property
    def n_symbols(self):
        return self.emission.shape[1]


@dataclass(frozen=True)
class HMMFit:
    model: CategoricalHMM
    log_likelihood: float
    iterations: int
    restart: int


def _as_sequences(sequences: Sequence[np.ndarray] | np.ndarray, n_symbols: int):
    observations = np.asarray(sequences, dtype=np.int64)
    if observations.ndim == 1:
        observations = observations.reshape(1, -1)
    if (
        observations.ndim != 2
        or observations.shape[0] == 0
        or observations.shape[1] == 0
    ):
        raise ValueError("HMM observations must be one or more nonempty sequences")
    if (observations < 0).any() or (observations >= n_symbols).any():
        raise ValueError("HMM observation symbol is outside the emission alphabet")
    return observations


def _expectations(model: CategoricalHMM, observations: np.ndarray):
    """Return scaled forward/backward posteriors and Baum-Welch sufficient counts."""
    n_sequences, length = observations.shape
    n_states = model.n_states
    trans = model.transition
    likelihood = model.emission[:, observations].transpose(1, 2, 0)

    if n_sequences == 1:
        lik = likelihood[0]
        obs0 = observations[0]
        trans_t = trans.T
        alpha_1 = np.empty((length, n_states), dtype=float)
        scales_1 = np.empty(length, dtype=float)
        v = model.initial * lik[0]
        c = float(v.sum())
        if c <= 0.0:
            raise FloatingPointError(
                "HMM assigned zero likelihood to an observation sequence"
            )
        prev = v * (1.0 / c)
        alpha_1[0] = prev
        scales_1[0] = c
        for time in range(1, length):
            v = (prev @ trans) * lik[time]
            c = float(v.sum())
            if c <= 0.0:
                raise FloatingPointError(
                    "HMM assigned zero likelihood to an observation sequence"
                )
            prev = v * (1.0 / c)
            alpha_1[time] = prev
            scales_1[time] = c

        beta_1 = np.ones((length, n_states), dtype=float)
        bn = beta_1[length - 1]
        for time in range(length - 2, -1, -1):
            bn = ((lik[time + 1] * bn) @ trans_t) * (1.0 / scales_1[time + 1])
            beta_1[time] = bn

        gamma_1 = alpha_1 * beta_1
        gamma_1 /= gamma_1.sum(axis=1, keepdims=True)
        initial_counts = gamma_1[0].copy()
        if length > 1:
            right = (lik[1:] * beta_1[1:]) / scales_1[1:, None]
            pair_totals = np.einsum("ti,ij,tj->t", alpha_1[:-1], trans, right)
            inv_pt = np.where(
                pair_totals > 0.0,
                1.0 / np.where(pair_totals > 0.0, pair_totals, 1.0),
                0.0,
            )
            transition_counts = ((alpha_1[:-1] * inv_pt[:, None]).T @ right) * trans
        else:
            transition_counts = np.zeros((n_states, n_states), dtype=float)
        emission_counts = np.zeros_like(model.emission)
        for symbol in range(model.n_symbols):
            emission_counts[:, symbol] = gamma_1[obs0 == symbol].sum(axis=0)
        return (
            gamma_1[None, :, :],
            initial_counts,
            transition_counts,
            emission_counts,
            float(np.log(scales_1).sum()),
        )

    alpha = np.empty((n_sequences, length, n_states), dtype=float)
    scales = np.empty((n_sequences, length), dtype=float)
    alpha[:, 0] = model.initial * likelihood[:, 0]
    scales[:, 0] = alpha[:, 0].sum(axis=1)
    if (scales[:, 0] <= 0).any():
        raise FloatingPointError(
            "HMM assigned zero likelihood to an observation sequence"
        )
    alpha[:, 0] /= scales[:, 0, None]
    for time in range(1, length):
        alpha[:, time] = (alpha[:, time - 1] @ trans) * likelihood[:, time]
        scales[:, time] = alpha[:, time].sum(axis=1)
        if (scales[:, time] <= 0).any():
            raise FloatingPointError(
                "HMM assigned zero likelihood to an observation sequence"
            )
        alpha[:, time] /= scales[:, time, None]

    beta = np.ones_like(alpha)
    for time in range(length - 2, -1, -1):
        weighted_emission = likelihood[:, time + 1] * beta[:, time + 1]
        beta[:, time] = weighted_emission @ trans.T
        beta[:, time] /= scales[:, time + 1, None]

    gamma = alpha * beta
    gamma /= gamma.sum(axis=2, keepdims=True)
    initial_counts = gamma[:, 0].sum(axis=0)
    transition_counts = np.zeros((n_states, n_states), dtype=float)
    for time in range(length - 1):
        right = likelihood[:, time + 1] * beta[:, time + 1]
        pair = (
            alpha[:, time, :, None]
            * trans[None, :, :]
            * right[:, None, :]
            / scales[:, time + 1, None, None]
        )
        pair_total = pair.sum(axis=(1, 2), keepdims=True)
        pair /= np.where(pair_total > 0, pair_total, 1.0)
        transition_counts += pair.sum(axis=0)

    emission_counts = np.zeros_like(model.emission)
    for symbol in range(model.n_symbols):
        emission_counts[:, symbol] = gamma[observations == symbol].sum(axis=0)
    log_likelihood = float(np.log(scales).sum())
    return gamma, initial_counts, transition_counts, emission_counts, log_likelihood


def forward_backward(model: CategoricalHMM, observations: np.ndarray):
    """Return smoothed posteriors, pair posteriors and sequence log-likelihood."""
    sequence = _as_sequences(observations, model.n_symbols)
    if sequence.shape[0] != 1:
        raise ValueError("forward_backward accepts one observation sequence")
    observation = sequence[0]
    emission, beta, alpha, scales = _forward_messages(model, observation)
    gamma = alpha * beta
    gamma /= gamma.sum(axis=1, keepdims=True)
    if len(observation) < 2:
        xi = np.empty((0, model.n_states, model.n_states), dtype=float)
    else:
        xi = np.empty((len(observation) - 1, model.n_states, model.n_states))
        for time in range(len(observation) - 1):
            pair = (
                alpha[time, :, None]
                * model.transition
                * emission[time + 1, None, :]
                * beta[time + 1, None, :]
                / scales[time + 1]
            )
            total = pair.sum()
            xi[time] = pair / total if total > 0 else pair
    return gamma, xi, float(np.log(scales).sum())


def _forward_messages(model: CategoricalHMM, observations: np.ndarray):
    emission = model.emission[:, observations].T
    length = len(observations)
    alpha = np.empty((length, model.n_states), dtype=float)
    scales = np.empty(length, dtype=float)
    alpha[0] = model.initial * emission[0]
    scales[0] = alpha[0].sum()
    if scales[0] <= 0:
        raise FloatingPointError(
            "HMM assigned zero likelihood to an observation sequence"
        )
    alpha[0] /= scales[0]
    for time in range(1, length):
        alpha[time] = (alpha[time - 1] @ model.transition) * emission[time]
        scales[time] = alpha[time].sum()
        if scales[time] <= 0:
            raise FloatingPointError(
                "HMM assigned zero likelihood to an observation sequence"
            )
        alpha[time] /= scales[time]
    beta = np.ones_like(alpha)
    for time in range(length - 2, -1, -1):
        beta[time] = model.transition @ (emission[time + 1] * beta[time + 1])
        beta[time] /= scales[time + 1]
    return emission, beta, alpha, scales


def forward_filter(model: CategoricalHMM, observations: np.ndarray):
    """Return P(state at t | observations through t) for every input symbol."""
    sequence = _as_sequences(observations, model.n_symbols)
    if sequence.shape[0] != 1:
        raise ValueError("forward_filter accepts one observation sequence")
    emission = model.emission[:, sequence[0]].T
    alpha = np.empty((len(sequence[0]), model.n_states), dtype=float)
    alpha[0] = model.initial * emission[0]
    total = alpha[0].sum()
    if total <= 0:
        raise FloatingPointError(
            "HMM assigned zero likelihood to an observation sequence"
        )
    alpha[0] /= total
    for time in range(1, len(alpha)):
        alpha[time] = (alpha[time - 1] @ model.transition) * emission[time]
        total = alpha[time].sum()
        if total <= 0:
            raise FloatingPointError(
                "HMM assigned zero likelihood to an observation sequence"
            )
        alpha[time] /= total
    return alpha


def sequence_log_likelihoods(model: CategoricalHMM, sequences: np.ndarray):
    observations = _as_sequences(sequences, model.n_symbols)
    likelihood = model.emission[:, observations].transpose(1, 2, 0)
    alpha = model.initial[None, :] * likelihood[:, 0]
    scales = alpha.sum(axis=1)
    if (scales <= 0).any():
        raise FloatingPointError(
            "HMM assigned zero likelihood to an observation sequence"
        )
    alpha /= scales[:, None]
    scores = np.log(scales)
    for time in range(1, observations.shape[1]):
        alpha = (alpha @ model.transition) * likelihood[:, time]
        scales = alpha.sum(axis=1)
        if (scales <= 0).any():
            raise FloatingPointError(
                "HMM assigned zero likelihood to an observation sequence"
            )
        alpha /= scales[:, None]
        scores += np.log(scales)
    return scores


def _normalize(vector, fallback):
    total = vector.sum()
    return vector / total if total > 0 else fallback.copy()


def _maximize(model, gamma, initial_counts, transition_counts, emission_counts):
    initial = _normalize(initial_counts, model.initial)
    transition = model.transition.copy()
    transition_mass = gamma[:, :-1].sum(axis=(0, 1))
    for state, mass in enumerate(transition_mass):
        if mass > 0:
            transition[state] = transition_counts[state] / mass
    emission = model.emission.copy()
    emission_mass = gamma.sum(axis=(0, 1))
    for state, mass in enumerate(emission_mass):
        if mass > 0:
            emission[state] = emission_counts[state] / mass
    return CategoricalHMM(initial, transition, emission)


def _random_model(n_states: int, n_symbols: int, rng: np.random.Generator):
    initial = rng.dirichlet(np.ones(n_states))
    transition = np.stack([rng.dirichlet(np.ones(n_states)) for _ in range(n_states)])
    emission = np.stack([rng.dirichlet(np.ones(n_symbols)) for _ in range(n_states)])
    return CategoricalHMM(initial, transition, emission)


def random_categorical_hmm(n_states: int, n_symbols: int, seed: int):
    """Create a reproducible random HMM for a Baum-Welch restart."""
    if n_states < 1 or n_symbols < 1:
        raise ValueError("HMM states and symbols must be positive")
    return _random_model(
        n_states, n_symbols, np.random.default_rng(np.random.SeedSequence([seed]))
    )


def fit_categorical_hmm(
    sequences: Sequence[np.ndarray] | np.ndarray,
    *,
    n_states: int,
    n_symbols: int,
    restarts: int,
    seed: int,
    max_iter: int,
    tolerance: float = 1e-3,
):
    """Fit by Baum-Welch and retain the restart with highest training likelihood."""
    observations = _as_sequences(sequences, n_symbols)
    if n_states < 1 or restarts < 1 or max_iter < 1 or tolerance < 0:
        raise ValueError("HMM states, restarts and iterations must be positive")
    best = None
    best_likelihood = -np.inf
    for restart in range(restarts):
        rng = np.random.default_rng(np.random.SeedSequence([int(seed), restart]))
        model = _random_model(n_states, n_symbols, rng)
        previous_likelihood = -np.inf
        iterations = 0
        for iteration in range(1, max_iter + 1):
            gamma, initial_counts, transition_counts, emission_counts, likelihood = (
                _expectations(model, observations)
            )
            updated = _maximize(
                model, gamma, initial_counts, transition_counts, emission_counts
            )
            iterations = iteration
            converged = np.isfinite(previous_likelihood) and abs(
                likelihood - previous_likelihood
            ) <= tolerance * (1 + abs(previous_likelihood))
            model = updated
            previous_likelihood = likelihood
            if converged:
                break
        _, _, _, _, likelihood = _expectations(model, observations)
        if np.isfinite(likelihood) and likelihood > best_likelihood:
            best = HMMFit(model, float(likelihood), iterations, restart)
            best_likelihood = float(likelihood)
    if best is None:
        raise RuntimeError("Every Baum-Welch random restart failed")
    return best


def expand_heavy_state(parent: CategoricalHMM, state: int, child: CategoricalHMM):
    """Replace one state with an HMM using the paper's constrained transitions."""
    if not 0 <= state < parent.n_states:
        raise ValueError("Refined state is outside the parent HMM")
    if child.n_symbols != parent.n_symbols:
        raise ValueError("Refining HMM must use the parent's observation alphabet")
    external = [index for index in range(parent.n_states) if index != state]
    child_states = tuple(range(len(external), len(external) + child.n_states))
    initial = np.concatenate(
        (parent.initial[external], parent.initial[state] * child.initial)
    )
    transition = np.zeros((len(initial), len(initial)), dtype=float)
    transition[: len(external), : len(external)] = parent.transition[
        np.ix_(external, external)
    ]
    transition[: len(external), list(child_states)] = (
        parent.transition[external, state][:, None] * child.initial[None, :]
    )
    transition[list(child_states), : len(external)] = parent.transition[
        state, external
    ][None, :]
    transition[np.ix_(list(child_states), list(child_states))] = (
        parent.transition[state, state] * child.transition
    )
    emission = np.vstack((parent.emission[external], child.emission))
    return CategoricalHMM(initial, transition, emission), child_states


def reestimate_refining_hmm(
    parent: CategoricalHMM,
    state: int,
    expanded: CategoricalHMM,
    gamma: np.ndarray,
    xi: np.ndarray,
    observations: np.ndarray,
    child_states: Sequence[int],
):
    """Apply the constrained Baum-Welch updates in Equation (3.2)."""
    gamma = np.asarray(gamma, dtype=float)
    xi = np.asarray(xi, dtype=float)
    observations = _as_sequences(observations, parent.n_symbols)[0]
    child_states = tuple(int(index) for index in child_states)
    if gamma.shape != (len(observations), expanded.n_states):
        raise ValueError("Refinement gamma dimensions do not match observations")
    if xi.shape != (
        max(len(observations) - 1, 0),
        expanded.n_states,
        expanded.n_states,
    ):
        raise ValueError("Refinement xi dimensions do not match observations")
    if not child_states or any(i < 0 or i >= expanded.n_states for i in child_states):
        raise ValueError("Refining HMM state indices are invalid")

    external = [
        index for index in range(expanded.n_states) if index not in child_states
    ]
    child_gamma = gamma[:, list(child_states)]
    incoming = xi[:, external, :][:, :, list(child_states)].sum(axis=(0, 1))
    child_initial_counts = gamma[0, child_states] + incoming
    current_child_initial = expanded.initial[list(child_states)]
    if parent.initial[state] > 0:
        current_child_initial = current_child_initial / parent.initial[state]
    if current_child_initial.sum() <= 0:
        current_child_initial = np.full(len(child_states), 1 / len(child_states))
    child_initial = _normalize(child_initial_counts, current_child_initial)

    internal_xi = xi[:, list(child_states), :][:, :, list(child_states)].sum(axis=0)
    internal_mass = internal_xi.sum(axis=1)
    macro_self = parent.transition[state, state]
    if macro_self > 0:
        current_child_transition = (
            expanded.transition[np.ix_(list(child_states), list(child_states))]
            / macro_self
        )
    else:
        current_child_transition = np.full(
            (len(child_states), len(child_states)), 1 / len(child_states)
        )
    child_transition = current_child_transition.copy()
    for index, mass in enumerate(internal_mass):
        if mass > 0:
            child_transition[index] = internal_xi[index] / mass

    child_emission = expanded.emission[list(child_states)].copy()
    for index, mass in enumerate(child_gamma.sum(axis=0)):
        if mass > 0:
            for symbol in range(parent.n_symbols):
                child_emission[index, symbol] = (
                    child_gamma[observations == symbol, index].sum() / mass
                )

    child = CategoricalHMM(child_initial, child_transition, child_emission)
    updated, updated_states = expand_heavy_state(parent, state, child)
    if updated_states != child_states:
        raise ValueError("Expanded child state order changed during refinement")
    return updated
