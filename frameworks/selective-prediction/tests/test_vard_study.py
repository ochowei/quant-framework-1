"""VARD shared-stream, matched-control, and independent-run acceptance."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from pytest_bdd import given, scenario, then, when
from selective_prediction.vard import VardSettings

try:
    from selective_prediction.vard_study import (
        matched_defense_effect,
        run_vard_study,
        selections_from_stream,
        validate_month_batches,
    )
except ImportError:
    matched_defense_effect = run_vard_study = selections_from_stream = validate_month_batches = None


@scenario('../features/vard-study.feature', 'A single monthly forecast stream preserves VARD selection and causality')
def test_vard_shared_stream_bdd():
    pass


@scenario('../features/vard-study.feature', 'Matched controls compare the selected months within each time block')
def test_vard_matched_control_bdd():
    pass


@scenario('../features/vard-study.feature', 'Independent executions retain separate evidence and canonical results')
def test_vard_independent_execution_bdd():
    pass


@given('a monthly VARD forecast stream with downside and non-candidate forecasts', target_fixture='stream')
def given_stream():
    return pd.DataFrame([
        {'instrument': 'X', 'target_month': '2020-01', 'prediction': -0.1, 'aleatoric_rank': 0.6, 'epistemic_rank': 0.6},
        {'instrument': 'X', 'target_month': '2020-02', 'prediction': -0.2, 'aleatoric_rank': 0.8, 'epistemic_rank': 0.1},
        {'instrument': 'X', 'target_month': '2020-03', 'prediction': 0.0, 'aleatoric_rank': 0.1, 'epistemic_rank': 0.1},
    ])


@when('the four VARD ablations select from the stream', target_fixture='decisions')
def select_stream(stream):
    assert selections_from_stream is not None, 'VARD study selection capability is not implemented'
    return selections_from_stream(stream, threshold=0.6)


@then('all variants retain the same monthly forecasts and D is a subset of B and C')
def same_predictions(stream, decisions):
    assert len(decisions) == 4 * len(stream)
    for _, group in decisions.groupby('target_month'):
        assert group['prediction'].nunique() == 1
    accepted = {v: set(g.loc[g.status == 'accepted', 'target_month']) for v, g in decisions.groupby('variant')}
    assert accepted['D'] <= accepted['B'] <= accepted['A']
    assert accepted['D'] <= accepted['C'] <= accepted['A']
    assert '2020-01' in accepted['D']


@then('non-candidates remain distinct from rejected defense candidates')
def non_candidates(decisions):
    assert set(decisions.loc[decisions.target_month == '2020-03', 'status']) == {'not_a_candidate'}
    assert decisions.loc[(decisions.target_month == '2020-02') & (decisions.variant == 'B'), 'status'].item() == 'rejected'


@given('downside candidates and realized monthly outcomes in two time blocks', target_fixture='records')
def given_records():
    return pd.DataFrame([
        {'target_month': '2020-01', 'actual': -0.1, 'accepted_A': True, 'accepted_B': True},
        {'target_month': '2020-02', 'actual': 0.0, 'accepted_A': True, 'accepted_B': False},
        {'target_month': '2020-03', 'actual': 0.1, 'accepted_A': True, 'accepted_B': False},
        {'target_month': '2021-01', 'actual': 0.1, 'accepted_A': True, 'accepted_B': True},
        {'target_month': '2021-02', 'actual': -0.1, 'accepted_A': True, 'accepted_B': False},
    ])


@when('matched VARD effects are evaluated', target_fixture='control')
def compute_control(records):
    assert matched_defense_effect is not None, 'VARD matched control is not implemented'
    return matched_defense_effect(records, pool_column='accepted_A', selected_column='accepted_B')


@then('the analytical control matches the accepted count within each block')
def check_control(control):
    assert control['candidate_count'] == 5
    assert control['accepted_count'] == 2
    assert control['expected_error'] == pytest.approx(7 / 12)
    assert control['selected_error'] == pytest.approx(0.5)
    assert control['effect'] == pytest.approx(1 / 12)


@then('zero accepted observations have no defined error rate')
def empty_control(records):
    records['accepted_B'] = False
    result = matched_defense_effect(records, pool_column='accepted_A', selected_column='accepted_B')
    assert result['accepted_count'] == 0
    assert result['expected_error'] is None and result['effect'] is None


@given('two isolated VARD study executions with identical frozen inputs', target_fixture='case')
def study_case(tmp_path):
    dates = pd.bdate_range('2018-01-01', '2020-06-05')
    close = 100 * np.exp(np.random.default_rng(10).normal(0, .01, len(dates)).cumsum())
    path = tmp_path / 'prices.csv'
    pd.DataFrame({'Date': dates.strftime('%Y-%m-%d'), 'Close': close}).to_csv(path, index=False)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest = tmp_path / 'snapshot.yaml'
    manifest.write_text(f'id: synthetic\nsource_id: synthetic\nsha256: {digest}\n')
    return path, manifest, tmp_path


@when('each execution trains its own monthly models', target_fixture='runs')
def train_independently(case):
    assert run_vard_study is not None, 'VARD study runner is not implemented'
    prices, manifest, tmp_path = case
    settings = VardSettings(iterations=12, ensembles=2, rank_window=2, min_train_rows=252)
    return [run_vard_study(prices, manifest, tmp_path / x, instrument='X', start='2020-01', end='2020-03', execution_id=x, settings=settings) for x in ('first', 'second')]


@then('their canonical results match and their execution identifiers differ')
def compare_runs(runs):
    assert runs[0]['execution_id'] != runs[1]['execution_id']
    assert runs[0]['canonical_hashes'] == runs[1]['canonical_hashes']
    assert runs[0]['trained_months'] > 0 and runs[1]['trained_months'] > 0
    assert runs[0]['checkpoint_cache_hits'] == runs[1]['checkpoint_cache_hits'] == 0


@then('duplicate or missing monthly batches are rejected')
def reject_bad_batches():
    assert validate_month_batches is not None
    one = pd.DataFrame({'target_month': ['2020-01']})
    with pytest.raises(ValueError, match='duplicate'):
        validate_month_batches([one, one], ['2020-01'])
    with pytest.raises(ValueError, match='missing'):
        validate_month_batches([one], ['2020-01', '2020-02'])
