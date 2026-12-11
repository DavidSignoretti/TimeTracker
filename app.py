import os
import logging

from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy import inspect, text
from werkzeug.middleware.proxy_fix import ProxyFix

# Set up logging for easier debugging
logging.basicConfig(level=logging.DEBUG)


class Base(DeclarativeBase):
    pass


# Determine environment
env = os.environ.get('FLASK_ENV', 'development')

# Set database path based on environment
base_dir = os.path.abspath(os.path.dirname(__file__))
if env == 'production':
    db_path = os.path.join(base_dir, 'instance', 'prod', 'timetracker.db')
else:
    db_path = os.path.join(base_dir, 'instance', 'dev', 'timetracker.db')

# Ensure directory exists
os.makedirs(os.path.dirname(db_path), exist_ok=True)

# create the app
app = Flask(__name__)
# ... rest of configuration ...
app.secret_key = os.environ.get("SESSION_SECRET", "default_secret_key_for_development")
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)  # needed for url_for to generate with https

# Configure SQLAlchemy
app.config['SQLALCHEMY_DATABASE_URI'] = f'sqlite:///{db_path}'
app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
    "pool_pre_ping": True,
}
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(model_class=Base)
# initialize the app with the extension, flask-sqlalchemy >= 3.0.x
db.init_app(app)

with app.app_context():
    # Make sure to import the models here or their tables won't be created
    import models  # noqa: F401

    db.create_all()

    # Apply additive schema changes because ``create_all`` does not alter
    # existing tables. The added columns use standard ALTER TABLE syntax.
    additive_columns = {
        'time_entry': {
            'project_id': 'VARCHAR(36)',
            'timer_status': "VARCHAR(10) NOT NULL DEFAULT 'stopped'",
            'timer_elapsed_seconds': 'INTEGER NOT NULL DEFAULT 0',
            'timer_started_at': 'DATETIME',
        },
        'task': {'project_id': 'VARCHAR(36)'},
        'quote': {'project_id': 'VARCHAR(36)'},
        'calendar_event': {'project_id': 'VARCHAR(36)'},
        'additional_cost': {
            'project_id': 'VARCHAR(36)',
            'invoice_id': 'VARCHAR(36)',
            'quote_id': 'VARCHAR(36)',
            'apply_hst': 'BOOLEAN NOT NULL DEFAULT 0',
        },
    }
    inspector = inspect(db.engine)
    with db.engine.begin() as connection:
        existing_tables = set(inspector.get_table_names())
        for table_name, columns in additive_columns.items():
            if table_name not in existing_tables:
                continue
            existing_columns = {column['name'] for column in inspector.get_columns(table_name)}
            for column_name, column_type in columns.items():
                if column_name not in existing_columns:
                    connection.execute(text(
                        f'ALTER TABLE {table_name} ADD COLUMN {column_name} {column_type}'
                    ))

    # Add ownership to databases created before company profiles existed.
    if 'client' in inspect(db.engine).get_table_names():
        client_columns = {column['name'] for column in inspect(db.engine).get_columns('client')}
        if 'company_id' not in client_columns:
            with db.engine.begin() as connection:
                connection.execute(text('ALTER TABLE client ADD COLUMN company_id VARCHAR(36)'))
        first_company = models.CompanySettings.query.order_by(models.CompanySettings.created_at).first()
        if first_company:
            db.session.execute(
                text('UPDATE client SET company_id = :company_id WHERE company_id IS NULL'),
                {'company_id': first_company.id}
            )
            db.session.commit()


# Context processor to make theme and current company available globally
@app.context_processor
def inject_theme():
    from flask import session
    from models import CompanySettings
    # Expire all cached objects to ensure fresh data from database
    db.session.expire_all()
    company_id = session.get('company_id')
    company = None
    if company_id:
        company = CompanySettings.query.get(company_id)
    if not company:
        company = CompanySettings.query.first()
    theme = company.theme if company and company.theme else 'outlook'
    return {
        'current_company': company,
        'current_theme': theme
    }
