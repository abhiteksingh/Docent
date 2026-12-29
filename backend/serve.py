import logging

from backend.safe_logging import protect_lifespan


def create_app():
    try:
        from backend.app.main import app
    except (Exception, SystemExit):
        logging.getLogger(__name__).exception("Docent application import failed")
        raise SystemExit(1) from None
    return protect_lifespan(app)
