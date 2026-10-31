from splent_framework.blueprints.base_blueprint import create_blueprint

redis_bp = create_blueprint(__name__)


def init_feature(app):
    from splent_io.splent_feature_redis.config import derive_urls

    # Here, not in inject_config: the framework resolves REDIS_* right after
    # inject_config, and the URLs are built from what it resolved. Every
    # feature that reads them requires this one, so it loads after.
    derive_urls(app)


def inject_context_vars(app):
    return {}
