from app import app, db
import models
from models import Client, HourlyRate
import sqlite3
import os
import inspect
import sys
from datetime import datetime, timedelta


def get_expected_tables():
    """Get the expected tables from the SQLAlchemy models"""
    expected_tables = {}

    # Get all model classes from models.py
    model_classes = []
    for name, obj in inspect.getmembers(models):
        if inspect.isclass(obj) and hasattr(obj, '__tablename__'):
            model_classes.append(obj)

    # Extract table info from each model
    for model_class in model_classes:
        table_name = model_class.__tablename__
        expected_tables[table_name] = {
            'columns':{}
            }

        # Get column info
        for column_name, column in model_class.__table__.columns.items():
            column_type = str(column.type)
            nullable = not column.nullable
            primary_key = column.primary_key
            foreign_key = None

            # Check for foreign keys
            if column.foreign_keys:
                for fk in column.foreign_keys:
                    foreign_key = str(fk.target_fullname)

            expected_tables[table_name]['columns'][column_name] = {
                'type':column_type,
                'nullable':nullable,
                'primary_key':primary_key,
                'foreign_key':foreign_key
                }

    return expected_tables


def get_actual_tables(db_path):
    """Get the actual tables from the SQLite database"""
    if not os.path.exists(db_path):
        print(f"Database file {db_path} does not exist!")
        return {}

    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    # Get all tables
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")
    tables = cursor.fetchall()

    actual_tables = {}

    for table in tables:
        table_name = table[0]
        actual_tables[table_name] = {
            'columns':{}
            }

        # Get column info for this table
        cursor.execute(f"PRAGMA table_info({table_name})")
        columns = cursor.fetchall()

        for column in columns:
            cid, name, type_, notnull, dflt_value, pk = column

            # Get foreign key info
            cursor.execute(f"PRAGMA foreign_key_list({table_name})")
            foreign_keys = cursor.fetchall()

            foreign_key = None
            for fk in foreign_keys:
                if fk[3] == name:  # If this column is a foreign key
                    foreign_key = f"{fk[2]}.{fk[4]}"

            actual_tables[table_name]['columns'][name] = {
                'type':type_,
                'nullable':notnull == 1,
                'primary_key':pk == 1,
                'foreign_key':foreign_key
                }

    conn.close()
    return actual_tables


def validate_schema(db_path):
    """Validate the database schema against the expected schema"""
    with app.app_context():
        expected_tables = get_expected_tables()
        actual_tables = get_actual_tables(db_path)

        issues_found = False

        # Check for missing tables
        missing_tables = set(expected_tables.keys()) - set(actual_tables.keys())
        if missing_tables:
            issues_found = True
            print(f"Missing tables: {', '.join(missing_tables)}")

        # Check for extra tables
        extra_tables = set(actual_tables.keys()) - set(expected_tables.keys())
        if extra_tables:
            print(f"Extra tables (not in models): {', '.join(extra_tables)}")

        # Check table schemas
        for table_name in set(expected_tables.keys()) & set(actual_tables.keys()):
            expected_columns = expected_tables[table_name]['columns']
            actual_columns = actual_tables[table_name]['columns']

            # Check for missing columns
            missing_columns = set(expected_columns.keys()) - set(actual_columns.keys())
            if missing_columns:
                issues_found = True
                print(f"Table '{table_name}' is missing columns: {', '.join(missing_columns)}")

            # Check for extra columns
            extra_columns = set(actual_columns.keys()) - set(expected_columns.keys())
            if extra_columns:
                print(f"Table '{table_name}' has extra columns: {', '.join(extra_columns)}")

        if not issues_found:
            print(f"Database schema for {db_path} is valid!")
            return True
        else:
            print(f"Database schema for {db_path} has issues!")
            return False


def fix_schema(db_path):
    """Fix the database schema by creating missing tables and columns"""
    with app.app_context():
        print(f"Fixing schema for {db_path}...")

        # Create all tables that should exist
        db.create_all()

        # Connect to the database to add any missing columns
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        expected_tables = get_expected_tables()
        actual_tables = get_actual_tables(db_path)

        # For each table that exists in both expected and actual
        for table_name in set(expected_tables.keys()) & set(actual_tables.keys()):
            expected_columns = expected_tables[table_name]['columns']
            actual_columns = actual_tables[table_name]['columns']

            # Check for missing columns
            missing_columns = set(expected_columns.keys()) - set(actual_columns.keys())
            for column_name in missing_columns:
                column_info = expected_columns[column_name]
                column_type = column_info['type']
                nullable = "NOT NULL" if column_info['nullable'] else ""
                default_clause = ""
                if column_type == 'BOOLEAN':
                    default_clause = "DEFAULT 0"
                elif column_type in ('INTEGER', 'FLOAT'):
                    default_clause = "DEFAULT 0"
                elif column_info['nullable']:
                    default_clause = "DEFAULT ''"

                constraint = f"{nullable} {default_clause}".strip()
                print(f"Adding missing column '{column_name}' to table '{table_name}'")
                try:
                    cursor.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_type} {constraint}".strip())
                except sqlite3.OperationalError as e:
                    print(f"Error adding column: {e}")

        conn.commit()
        conn.close()

        # Validate again to confirm fixes
        return validate_schema(db_path)


def migrate_hourly_rates():
    """Migrate existing client hourly rates to the hourly_rate table"""
    with app.app_context():
        # Migrate existing client hourly rates to the new table
        clients = Client.query.all()
        for client in clients:
            # Check if client already has a default hourly rate
            existing_default = HourlyRate.query.filter_by(
                client_id=client.id,
                is_default=True
                ).first()

            if not existing_default and client.hourly_rate > 0:
                # Create a default hourly rate entry for this client
                default_rate = HourlyRate(
                    client_id=client.id,
                    name="Default Rate",
                    rate=client.hourly_rate,
                    is_default=True
                    )
                db.session.add(default_rate)
                print(f"Created default hourly rate for client {client.name}")

        # Commit the changes
        db.session.commit()
        print("Hourly rate migration completed successfully!")


def migrate_company_links():
    """Assign legacy clients to the first company so records remain owned."""
    with app.app_context():
        first_company = models.CompanySettings.query.order_by(models.CompanySettings.created_at).first()
        if not first_company:
            return
        legacy_clients = Client.query.filter(Client.company_id.is_(None)).all()
        for client in legacy_clients:
            client.company_id = first_company.id
        if legacy_clients:
            db.session.commit()
            print(f"Linked {len(legacy_clients)} legacy clients to {first_company.company_name}.")


def migrate_utc_timestamps_to_local():
    """Convert legacy naive UTC timestamps to the server's local time once.

    New records use local ``datetime.now`` defaults.  This explicit migration
    keeps existing data consistent without shifting it on every application
    startup.  Set ``TIMETRACKER_UTC_OFFSET_HOURS`` when the legacy database
    was written in a timezone different from the current machine.
    """
    with app.app_context():
        offset_hours = float(os.environ.get('TIMETRACKER_UTC_OFFSET_HOURS', '0'))
        if not offset_hours:
            offset_hours = (datetime.now() - datetime.utcnow()).total_seconds() / 3600
        delta = timedelta(hours=offset_hours)
        timestamp_columns = {
            models.CompanySettings:('created_at', 'updated_at'),
            Client:('created_at', 'updated_at'),
            HourlyRate:('created_at', 'updated_at'),
            models.TimeEntry:('created_at', 'updated_at'),
            models.Invoice:('created_at', 'updated_at'),
            models.Task:('created_at', 'updated_at'),
            models.Quote:('created_at', 'updated_at'),
            models.CalendarEvent:('created_at', 'updated_at'),
            models.Project:('created_at', 'updated_at'),
            models.AdditionalCost:('created_at', 'updated_at'),
            }
        changed = 0
        for model, columns in timestamp_columns.items():
            for row in model.query.all():
                for column in columns:
                    value = getattr(row, column, None)
                    if value:
                        setattr(row, column, value + delta)
                        changed += 1
        if changed:
            db.session.commit()
        print(f"Converted {changed} legacy timestamps to local time.")


def migrate_database():
    with app.app_context():
        # Get the database paths that exist or configured
        candidate_paths = [
            os.path.join('instance', 'dev', 'timetracker.db'),
            os.path.join('instance', 'prod', 'timetracker.db'),
            os.path.join('instance', 'timetracker.db'),
            os.path.join('instance', 'database.sqlite'),
        ]
        configured_db = app.config['SQLALCHEMY_DATABASE_URI'].replace('sqlite:///', '')
        if configured_db not in candidate_paths:
            candidate_paths.insert(0, configured_db)

        seen = set()
        db_paths = []
        for p in candidate_paths:
            norm_p = os.path.normpath(os.path.abspath(p))
            if norm_p not in seen and os.path.exists(p):
                seen.add(norm_p)
                db_paths.append(p)

        if not db_paths:
            db_paths = [configured_db]

        for db_path in db_paths:
            # Validate the schema
            print(f"Validating schema for {db_path}...")
            schema_valid = validate_schema(db_path)

            if not schema_valid:
                print(f"Schema issues found for {db_path}. Fixing...")
                fix_schema(db_path)

        # Migrate hourly rates if needed
        migrate_hourly_rates()

        # Link existing business records through their clients.
        migrate_company_links()

        print("Database migration and validation completed successfully!")


if __name__ == "__main__":
    migrate_database()
