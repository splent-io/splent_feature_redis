# splent_feature_redis

Redis infrastructure for SPLENT products (config archetype). It brings a
Redis 7.4 container and puts its URL in the app's configuration, so other
features can use Redis without knowing where it runs. Sessions are a separate
feature, `splent_feature_session_redis`, which requires this one.

## What it provides

- `REDIS_URL` in `app.config`.
- Docker: `docker/docker-compose.yml`, a `redis:7.4` service named
  `splent_feature_redis` on `splent_network`. It publishes port 6379 on the
  host as `REDIS_HOST_PORT`, and Redis runs without a password, so keep that
  port closed to the outside on a production host.

## Configuration

| Env var | Default | Purpose |
| --- | --- | --- |
| `REDIS_URL` | `redis://redis:6379` | Connection URL. The Docker `.env` sets `redis://splent_feature_redis:6379` for container-to-container access. |
| `REDIS_HOST_PORT` | `6380` | Host port the container publishes. Gets the product's port offset. |
| `REDIS_WORKER_TIMEOUT` | `180` | Listed in `docker/.env.example`, but nothing reads it today. |

## Use it in a product

```bash
splent feature:add splent_feature_redis
```
