from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


def init_db(app):
    """Bind SQLAlchemy to the app and create the SQLite tables if they do not exist."""
    db.init_app(app)
    with app.app_context():
        from database import schema  # noqa: F401  (registers the models)
        db.create_all()
