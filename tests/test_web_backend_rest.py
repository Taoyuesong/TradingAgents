"""Tests for web/backend REST endpoints (app.py)."""

import json
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def mock_default_config():
    with patch('tradingagents.default_config._TRADINGAGENTS_HOME', tempfile.mkdtemp()):
        yield


@pytest.fixture
def mock_model_catalog():
    frozen = {
        'openai': {
            'quick': [('gpt-5.5-nano', 'gpt-5.5-nano')],
            'deep': [('gpt-5.5', 'gpt-5.5')],
        },
        'anthropic': {
            'quick': [('claude-sonnet', 'claude-sonnet')],
            'deep': [('claude-opus', 'claude-opus')],
        },
    }
    with patch('tradingagents.llm_clients.model_catalog.MODEL_OPTIONS', frozen):
        yield frozen


@pytest.fixture
def client(mock_default_config, mock_model_catalog):
    from web.backend.app import app
    from web.backend import runner
    runner._RUNS.clear()
    return TestClient(app)


class TestHealth:
    def test_health_ok(self, client):
        r = client.get('/api/health')
        assert r.status_code == 200
        data = r.json()
        assert data['status'] == 'ok'
        assert 'active_runs' in data


class TestProviders:
    def test_list_providers(self, client, mock_model_catalog):
        r = client.get('/api/config/providers')
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, list)
        keys = {p['key'] for p in data}
        assert 'openai' in keys


class TestModels:
    def test_list_models_ok(self, client, mock_model_catalog):
        r = client.get('/api/config/models?provider=openai&mode=quick')
        assert r.status_code == 200
        data = r.json()
        assert len(data) >= 1
        assert data[0]['value'] == 'gpt-5.5-nano'

    def test_unknown_provider_404(self, client, mock_model_catalog):
        r = client.get('/api/config/models?provider=nonexistent&mode=deep')
        assert r.status_code == 404

    def test_missing_params_422(self, client):
        r = client.get('/api/config/models')
        assert r.status_code == 422


class TestDefaults:
    def test_get_defaults(self, client):
        r = client.get('/api/config/defaults')
        assert r.status_code == 200
        data = r.json()
        for key in ('llm_provider', 'deep_think_llm', 'quick_think_llm', 'output_language'):
            assert key in data


class TestSingleRun:
    def test_start_minimal(self, client):
        r = client.post('/api/runs/single', json={
            'ticker': 'NVDA', 'trade_date': '2026-06-15',
        })
        assert r.status_code == 200
        data = r.json()
        assert data['kind'] == 'single'
        assert data['run_id'].startswith('single-')

    def test_missing_ticker_422(self, client):
        r = client.post('/api/runs/single', json={'trade_date': '2026-01-01'})
        assert r.status_code == 422

    def test_missing_date_422(self, client):
        r = client.post('/api/runs/single', json={'ticker': 'AAPL'})
        assert r.status_code == 422

    def test_concurrency_429(self, client):
        from web.backend.config import MAX_CONCURRENT_RUNS
        for i in range(MAX_CONCURRENT_RUNS):
            r = client.post('/api/runs/single', json={
                'ticker': f'T{i}', 'trade_date': '2026-01-01',
            })
            assert r.status_code == 200, f'Run {i} should start'
        r = client.post('/api/runs/single', json={
            'ticker': 'OVERFLOW', 'trade_date': '2026-01-01',
        })
        assert r.status_code == 429
        assert 'Too many' in r.json()['detail']


class TestSectorRun:
    def test_start_minimal(self, client):
        r = client.post('/api/runs/sector', json={
            'board': 'technology', 'trade_date': '2026-06-15',
        })
        assert r.status_code == 200
        assert r.json()['kind'] == 'sector'

    def test_missing_board_422(self, client):
        r = client.post('/api/runs/sector', json={'trade_date': '2026-01-01'})
        assert r.status_code == 422


class TestHistory:
    def test_list_runs_empty(self, client, mock_default_config):
        r = client.get('/api/runs')
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_get_run_state_traversal_rejected(self, client):
        r = client.get('/api/runs/state?state_path=../../etc/passwd')
        assert r.status_code == 400


class TestReportServing:
    def test_traversal_rejected(self, client):
        r = client.get('/api/runs/report?report_dir=../etc&name=passwd')
        assert r.status_code == 400


class TestWebSocketMeta:
    def test_unknown_run_id_error(self, client):
        with client.websocket_connect('/api/runs/unknown-123/stream') as ws:
            data = ws.receive_json()
            assert data['type'] == 'error'
            assert data['recoverable'] is False
