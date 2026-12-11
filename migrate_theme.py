"""
Migration script to add theme column to company_settings table
"""
from app import app, db
from models import CompanySettings
from sqlalchemy import text

with app.app_context():
    try:
        result = db.session.execute(text("SELECT theme FROM company_settings LIMIT 1"))
        print('Theme column already exists')
    except Exception as e:
        print('Adding theme column...')
        db.session.execute(text("ALTER TABLE company_settings ADD COLUMN theme VARCHAR(20) DEFAULT 'outlook'"))
        db.session.commit()
        print('Theme column added successfully')
