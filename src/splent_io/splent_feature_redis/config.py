"""
Redis infrastructure configuration.

Puts in app.config how to reach the Redis server, so a feature that uses
Redis never has to know where it runs or what its password is:

    REDIS_URL          the server, with REDIS_PASSWORD in it when one is set
    REDIS_SESSION_URL  the same server, on the sessions database
    REDIS_TASKS_URL    the same server, on the tasks database
    REDIS_CACHE_URL    the same server, on the cache database

Each use has a logical database of its own (REDIS_SESSION_DB, REDIS_TASKS_DB,
REDIS_CACHE_DB). A cache may be flushed whenever it is in the way, queued
tasks may not, and neither may take the sessions with it.
Session management is handled by splent_feature_session_redis, which reads
REDIS_SESSION_URL.
"""

import os
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

DEFAULT_URL = "redis://localhost:6379"

# Sessions on 0, the database a client uses when it names none, so redis-cli
# pointed at the bare server finds them.
DEFAULT_SESSION_DB = 0
DEFAULT_TASKS_DB = 1
DEFAULT_CACHE_DB = 2


def _join(parts) -> str:
    """urlunsplit, keeping the ``//`` of a URL with no host.

    urlunsplit drops it for a scheme it does not know, and redis-py then
    refuses ``unix:/run/redis.sock``.
    """
    query = f"?{parts.query}" if parts.query else ""
    fragment = f"#{parts.fragment}" if parts.fragment else ""
    return f"{parts.scheme}://{parts.netloc}{parts.path}{query}{fragment}"


def with_password(url: str, password: str) -> str:
    """``url`` carrying ``password``, unless it names credentials already.

    Credentials written into REDIS_URL win. They are how a product points at
    a Redis it did not start, a managed one with a user of its own, while
    REDIS_PASSWORD is the password of the server this feature runs.
    """
    if not password:
        return url
    parts = urlsplit(url)
    if parts.username or parts.password:
        return url
    netloc = f":{quote(password, safe='')}@{parts.netloc}"
    return _join(parts._replace(netloc=netloc))


def on_database(url: str, db: int) -> str:
    """``url`` pointing at logical database ``db``.

    Any database the URL named is replaced, a ``?db=`` included, since
    redis-py would let that one win over the path. A unix socket URL has the
    socket in its path, so there the database goes in the query.
    """
    parts = urlsplit(url)
    query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key != "db"
    ]
    if parts.scheme == "unix":
        query.append(("db", str(db)))
        return _join(parts._replace(query=urlencode(query)))
    return _join(parts._replace(path=f"/{db}", query=urlencode(query)))


def _database(name: str, raw: str | None, default: int) -> int:
    """A logical database number from the environment, or ``default``.

    A value that is not a number stops the app. Falling back to the default
    would quietly put two uses back in the same database.
    """
    raw = (raw or "").strip()
    if not raw:
        return default
    if not raw.isdigit():
        raise RuntimeError(
            f"{name} must be a Redis database number such as {default}, not {raw!r}."
        )
    return int(raw)


def _apart(**databases: int) -> None:
    """Stop the app when two uses were given the same database.

    That is the mix the split exists to prevent: flushing the cache would
    take the sessions or the queue with it. A number the server does not
    have (16 databases, 0 to 15, on the feature's own) fails at the first
    connection instead, since only the server knows how many it has.
    """
    seen: dict[int, str] = {}
    for name, db in databases.items():
        if db in seen:
            raise RuntimeError(
                f"{seen[db]} and {name} are both {db}. Sessions, tasks and "
                f"caches each need a Redis database of their own."
            )
        seen[db] = name


def inject_config(app):
    url = with_password(
        os.getenv("REDIS_URL", DEFAULT_URL), os.getenv("REDIS_PASSWORD", "")
    )
    session_db = _database(
        "REDIS_SESSION_DB", os.getenv("REDIS_SESSION_DB"), DEFAULT_SESSION_DB
    )
    tasks_db = _database(
        "REDIS_TASKS_DB", os.getenv("REDIS_TASKS_DB"), DEFAULT_TASKS_DB
    )
    cache_db = _database(
        "REDIS_CACHE_DB", os.getenv("REDIS_CACHE_DB"), DEFAULT_CACHE_DB
    )
    _apart(
        REDIS_SESSION_DB=session_db, REDIS_TASKS_DB=tasks_db, REDIS_CACHE_DB=cache_db
    )

    app.config.update(
        {
            "REDIS_URL": url,
            "REDIS_SESSION_DB": session_db,
            "REDIS_TASKS_DB": tasks_db,
            "REDIS_CACHE_DB": cache_db,
            "REDIS_SESSION_URL": on_database(url, session_db),
            "REDIS_TASKS_URL": on_database(url, tasks_db),
            "REDIS_CACHE_URL": on_database(url, cache_db),
        }
    )
