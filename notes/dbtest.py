from app import app, db
import sqlite3

app.app_context().push()

# Check what SQLAlchemy thinks the column is
from models import TimeEntry
print("SQLAlchemy column type:", TimeEntry.__table__.columns['invoice_id'].type)

# Check what's actually in the database
conn = sqlite3.connect('../instance/dev/timetracker.db')
cursor = conn.cursor()
cursor.execute("PRAGMA table_info(TimeEntry)")
for row in cursor.fetchall():
    print(row)
conn.close()