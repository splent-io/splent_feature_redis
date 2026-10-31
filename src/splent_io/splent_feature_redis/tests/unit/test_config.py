"""
Unit tests for splent_feature_redis.

The feature only builds URLs, so it runs against a bare Flask app and no
Redis server: inject_config, the framework resolving REDIS_* from the
environment, then init_feature, as the feature loader does. Where a URL is checked as a client would read it, redis-py
parses it with from_url, which opens no connection until a command is sent.
"""

import tomllib
from pathlib import Path

import pytest
import redis
from flask import Flask
from splent_framework.params import runtime
from splent_framework.params.schema import ParamError, read_pyproject

from splent_io.splent_feature_redis import config, init_feature

PYPROJECT = Path(__file__).resolve().parents[5] / "pyproject.toml"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """Isolate every test from the environment the suite runs in, which is a
    product's, with its own REDIS_URL."""
    for key in (
        "REDIS_URL",
        "REDIS_PASSWORD",
        "REDIS_SESSION_DB",
        "REDIS_TASKS_DB",
        "REDIS_CACHE_DB",
    ):
        monkeypatch.delenv(key, raising=False)


def _configured(monkeypatch, **env):
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    if not PYPROJECT.is_file():
        pytest.skip("an installed package ships no pyproject.toml")
    declared = read_pyproject(
        "splent_feature_redis", tomllib.loads(PYPROJECT.read_text())
    )
    app = Flask(__name__)
    registry = runtime.ParamRegistry()
    registry.add(declared)
    app.extensions[runtime.PARAMS_KEY] = registry
    config.inject_config(app)
    runtime.resolve_feature(app, "splent_io.splent_feature_redis")
    init_feature(app)
    return app.config


def _connection(url: str) -> dict:
    return redis.from_url(url).connection_pool.connection_kwargs


# ── The URL and the password ─────────────────────────────────────────────


def test_defaults_to_a_local_server_without_password(monkeypatch):
    cfg = _configured(monkeypatch)
    assert cfg["REDIS_URL"] == "redis://localhost:6379"


def test_without_a_password_the_url_is_left_as_given(monkeypatch):
    cfg = _configured(
        monkeypatch, REDIS_URL="redis://splent_feature_redis:6379", REDIS_PASSWORD=""
    )
    assert cfg["REDIS_URL"] == "redis://splent_feature_redis:6379"
    assert _connection(cfg["REDIS_SESSION_URL"]).get("password") is None


def test_the_password_goes_into_every_url(monkeypatch):
    cfg = _configured(
        monkeypatch,
        REDIS_URL="redis://splent_feature_redis:6379",
        REDIS_PASSWORD="s3cret",
    )

    assert cfg["REDIS_URL"] == "redis://:s3cret@splent_feature_redis:6379"
    for key in ("REDIS_URL", "REDIS_SESSION_URL", "REDIS_TASKS_URL", "REDIS_CACHE_URL"):
        connection = _connection(cfg[key])
        assert connection["password"] == "s3cret"
        assert connection["host"] == "splent_feature_redis"
        assert connection["port"] == 6379


def test_a_password_with_reserved_characters_survives_the_url(monkeypatch):
    """An operator may choose one with @, / or : in it, and an unquoted one
    would be read as part of the host."""
    password = "p@ss/w:rd#1"
    cfg = _configured(
        monkeypatch,
        REDIS_URL="redis://splent_feature_redis:6379",
        REDIS_PASSWORD=password,
    )

    connection = _connection(cfg["REDIS_SESSION_URL"])
    assert connection["password"] == password
    assert connection["host"] == "splent_feature_redis"


def test_credentials_written_in_the_url_win(monkeypatch):
    """How a product points at a managed Redis with a user of its own."""
    cfg = _configured(
        monkeypatch,
        REDIS_URL="rediss://app:theirs@cache.example.org:6380",
        REDIS_PASSWORD="ours",
    )

    assert cfg["REDIS_URL"] == "rediss://app:theirs@cache.example.org:6380"
    connection = _connection(cfg["REDIS_SESSION_URL"])
    assert connection["username"] == "app"
    assert connection["password"] == "theirs"


# ── One logical database per use ─────────────────────────────────────────


def test_sessions_tasks_and_caches_get_databases_of_their_own(monkeypatch):
    cfg = _configured(monkeypatch, REDIS_URL="redis://splent_feature_redis:6379")

    assert cfg["REDIS_SESSION_DB"] == 0
    assert cfg["REDIS_TASKS_DB"] == 1
    assert cfg["REDIS_CACHE_DB"] == 2
    assert cfg["REDIS_SESSION_URL"] == "redis://splent_feature_redis:6379/0"
    assert cfg["REDIS_TASKS_URL"] == "redis://splent_feature_redis:6379/1"
    assert cfg["REDIS_CACHE_URL"] == "redis://splent_feature_redis:6379/2"
    assert _connection(cfg["REDIS_SESSION_URL"])["db"] == 0
    assert _connection(cfg["REDIS_TASKS_URL"])["db"] == 1
    assert _connection(cfg["REDIS_CACHE_URL"])["db"] == 2


def test_the_databases_are_configurable(monkeypatch):
    cfg = _configured(
        monkeypatch,
        REDIS_URL="redis://splent_feature_redis:6379",
        REDIS_SESSION_DB="4",
        REDIS_TASKS_DB=" 7 ",
        REDIS_CACHE_DB="9",
    )

    assert _connection(cfg["REDIS_SESSION_URL"])["db"] == 4
    assert _connection(cfg["REDIS_TASKS_URL"])["db"] == 7
    assert _connection(cfg["REDIS_CACHE_URL"])["db"] == 9


def test_a_database_in_the_url_is_replaced_not_kept(monkeypatch):
    """Otherwise a REDIS_URL ending in /3 would put every use in database 3."""
    cfg = _configured(
        monkeypatch, REDIS_URL="redis://host:6379/3?db=5&health_check_interval=2"
    )

    session = _connection(cfg["REDIS_SESSION_URL"])
    assert session["db"] == 0
    assert session["health_check_interval"] == 2
    assert _connection(cfg["REDIS_TASKS_URL"])["db"] == 1


def test_a_unix_socket_takes_the_database_in_the_query(monkeypatch):
    cfg = _configured(monkeypatch, REDIS_URL="unix:///run/redis/redis.sock")

    connection = _connection(cfg["REDIS_TASKS_URL"])
    assert connection["path"] == "/run/redis/redis.sock"
    assert connection["db"] == 1


@pytest.mark.parametrize("raw", ["one", "-1", "1.5"])
def test_a_database_that_is_not_a_number_stops_the_app(monkeypatch, raw):
    """Falling back would quietly put two uses together again."""
    with pytest.raises(ParamError) as raised:
        _configured(monkeypatch, REDIS_CACHE_DB=raw)
    assert "REDIS_CACHE_DB" in str(raised.value)


@pytest.mark.parametrize(
    "env, names",
    [
        ({"REDIS_CACHE_DB": "0"}, ("REDIS_SESSION_DB", "REDIS_CACHE_DB")),
        ({"REDIS_TASKS_DB": "2"}, ("REDIS_TASKS_DB", "REDIS_CACHE_DB")),
        (
            {"REDIS_SESSION_DB": "5", "REDIS_TASKS_DB": "5"},
            ("REDIS_SESSION_DB", "REDIS_TASKS_DB"),
        ),
    ],
)
def test_two_uses_on_one_database_stop_the_app(monkeypatch, env, names):
    """A cache on the sessions database would take them with every flush."""
    with pytest.raises(RuntimeError) as raised:
        _configured(monkeypatch, **env)
    for name in names:
        assert name in str(raised.value)


def test_an_empty_database_setting_means_the_default(monkeypatch):
    cfg = _configured(monkeypatch, REDIS_SESSION_DB="", REDIS_TASKS_DB="  ")
    assert cfg["REDIS_SESSION_DB"] == 0
    assert cfg["REDIS_TASKS_DB"] == 1
    assert cfg["REDIS_CACHE_DB"] == 2
