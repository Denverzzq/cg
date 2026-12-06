from __future__ import annotations

from pathlib import Path
from typing import Any

from flask import Flask

from cgapi.config import AppConfig
from cgapi.jobs import JobManager
from cgapi.providers import create_provider
from cgapi.routes import bp
from cgapi.storage import Storage


def create_app(config_overrides: dict[str, Any] | None = None) -> Flask:
    root_dir = Path(__file__).resolve().parent.parent
    config = AppConfig.from_env(base_dir=root_dir, overrides=config_overrides)

    app = Flask(
        __name__,
        template_folder=str(root_dir / "templates"),
        static_folder=str(root_dir / "static"),
    )
    app.config["SECRET_KEY"] = config.secret_key
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["JSON_AS_ASCII"] = False

    storage = Storage(config.db_path, retention_days=config.diagnostics_retention_days)
    storage.abort_stale_jobs_on_startup()
    provider = create_provider(config, storage)
    job_manager = JobManager(config, storage, provider)

    app.extensions["cgapi_config"] = config
    app.extensions["cgapi_storage"] = storage
    app.extensions["cgapi_provider"] = provider
    app.extensions["cgapi_jobs"] = job_manager

    app.register_blueprint(bp)
    return app
