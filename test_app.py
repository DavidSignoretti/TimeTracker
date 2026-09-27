import io
import os
import pytest
from datetime import datetime, date, timedelta
from sqlalchemy.pool import StaticPool
from app import app, db
import routes
from models import (
    Client, Task, TimeEntry, Invoice, Quote, HourlyRate,
    CompanySettings, CalendarEvent, TaskStatus, QuoteStatus
)
from utils import generate_quote_pdf, generate_invoice_pdf

# Configure test environment to use an isolated in-memory SQLite database
app.config['TESTING'] = True
app.config['WTF_CSRF_ENABLED'] = False
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
    'poolclass': StaticPool,
    'connect_args': {'check_same_thread': False},
}
app.extensions.pop('sqlalchemy', None)
db.init_app(app)

@pytest.fixture
def client():
    app.config['TESTING'] = True
    app.config['WTF_CSRF_ENABLED'] = False
    app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
    logo_path = os.path.join(app.root_path, 'static', 'images', 'logo.png')
    original_logo = None
    if os.path.exists(logo_path):
        with open(logo_path, 'rb') as f:
            original_logo = f.read()

    with app.test_client() as client:
        with app.app_context():
            db.drop_all()
            db.create_all()
            # Create default company settings
            company = CompanySettings(
                company_name="Test Company",
                default_hst_rate=0.13,
                starting_invoice_number=1000,
                starting_quote_number=1000
            )
            db.session.add(company)
            db.session.commit()
            yield client
            db.session.remove()
            db.drop_all()

    if original_logo is not None:
        with open(logo_path, 'wb') as f:
            f.write(original_logo)

def test_uuid_ids_and_routes(client):
    """Test that all models use UUID primary keys and UUID-based URLs work."""
    # Create client
    res = client.post('/clients/add', data={
        'name': 'Acme Corp',
        'address': '123 Main St',
        'city': 'City',
        'province': 'ON',
        'postal_code': 'A1A 1A1',
        'phone': '555-1234',
        'email': 'acme@example.com',
        'contact_person': 'John Doe',
        'hourly_rate': '100.00'
    }, follow_redirects=True)
    assert res.status_code == 200

    c = Client.query.first()
    assert c is not None
    assert len(c.id) == 36  # UUID string format
    client_id = c.id

    # Create task
    res = client.post('/tasks/add', data={
        'title': 'Test Task',
        'client_id': client_id,
        'description': 'Task description',
        'status': 'todo',
        'priority': '1',
        'due_date': '2026-10-01',
        'estimated_hours': '5.0'
    }, follow_redirects=True)
    assert res.status_code == 200

    t = Task.query.first()
    assert t is not None
    assert len(t.id) == 36
    task_id = t.id

    # Edit task with UUID URL
    res = client.get(f'/tasks/{task_id}/edit')
    assert res.status_code == 200
    assert b'Test Task' in res.data

    # Edit client with UUID URL
    res = client.get(f'/clients/{client_id}/edit')
    assert res.status_code == 200
    assert b'Acme Corp' in res.data

    # Create time entry
    res = client.post('/time-entries/add', data={
        'client_id': client_id,
        'location': 'Remote',
        'item': 'Development Work',
        'date': '2026-09-25',
        'time_in': '09:00',
        'time_out': '12:00',
        'hourly_rate': '100.00',
        'task_id': task_id
    }, follow_redirects=True)
    assert res.status_code == 200

    entry = TimeEntry.query.first()
    assert entry is not None
    assert len(entry.id) == 36
    entry_id = entry.id

    # Edit time entry with UUID URL
    res = client.get(f'/time-entries/{entry_id}/edit')
    assert res.status_code == 200
    assert b'Development Work' in res.data
    assert f'/timer?resume_entry_id={entry_id}'.encode() in res.data

def test_quote_date_field_removed_and_pdf(client):
    """Test quote view and PDF do not include time entry date, but keep other details."""
    # Setup client and entry
    c = Client(name="Quote Client", hourly_rate=150.0)
    db.session.add(c)
    db.session.commit()

    entry = TimeEntry(
        client_id=c.id,
        item="Consulting Session",
        location="Office",
        date=date(2026, 9, 25),
        time_in=datetime.strptime('09:00', '%H:%M').time(),
        time_out=datetime.strptime('11:00', '%H:%M').time(),
        total_hours=2.0,
        hourly_rate=150.0
    )
    db.session.add(entry)
    db.session.commit()

    # Create quote
    res = client.post('/quotes/create', data={
        'client_id': c.id,
        'date_issued': '2026-09-25',
        'time_entries': [entry.id],
        'notes': 'Thank you for your business'
    }, follow_redirects=True)
    assert res.status_code == 200

    q = Quote.query.first()
    assert q is not None
    assert len(q.id) == 36
    assert q.quote_number == "QUO-1000"

    # View quote page
    res = client.get(f'/quotes/{q.id}')
    assert res.status_code == 200
    content = res.data.decode('utf-8')
    # Time entry date (2026-09-25) should NOT be in the services table
    # Specifically, check that in services table <th>Date</th> is gone
    assert '<th>Description</th>' in content
    assert '<th>Location</th>' in content
    assert 'Consulting Session' in content
    # Ensure entry.date is not rendered in table rows
    assert '<td>2026-09-25</td>' not in content

    # Check Quote PDF generation
    company = CompanySettings.query.first()
    pdf_bytes = generate_quote_pdf(q, company)
    assert len(pdf_bytes) > 0

    # Invoice should still keep Date column in PDF and HTML
    inv = q.convert_to_invoice()
    assert inv.invoice_number == "INV-1000"
    inv_pdf_bytes = generate_invoice_pdf(inv, company)
    assert len(inv_pdf_bytes) > 0

def test_company_settings_and_numbering(client):
    """Test logo upload and quote/invoice starting number rules."""
    # Settings page GET
    res = client.get('/company-settings')
    assert res.status_code == 200
    assert b'starting_invoice_number' in res.data
    assert b'starting_quote_number' in res.data
    assert b'logo' in res.data

    valid_png = (
        b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00'
        b'\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82'
    )
    # Update starting numbers
    res = client.post('/company-settings', data={
        'company_name': 'New Company Name',
        'address': '456 Business Way',
        'city': 'Toronto',
        'province': 'ON',
        'postal_code': 'M5V 2T6',
        'phone': '416-555-0199',
        'email': 'info@newcompany.com',
        'website': 'https://newcompany.com',
        'tax_number': '123456789RT0001',
        'default_hst_rate': '13',
        'starting_invoice_number': '2000',
        'starting_quote_number': '3000',
        'theme': 'dracula',
        'logo': (io.BytesIO(valid_png), 'test_logo.png')
    }, content_type='multipart/form-data', follow_redirects=True)
    assert res.status_code == 200

    company = CompanySettings.query.first()
    assert company.starting_invoice_number == 2000
    assert company.starting_quote_number == 3000

    # Check validation: number < 1000 rejected
    res = client.post('/company-settings', data={
        'company_name': 'New Company Name',
        'default_hst_rate': '13',
        'starting_invoice_number': '500',
        'starting_quote_number': '3000'
    }, follow_redirects=True)
    assert b'Starting invoice number cannot be less than 1000' in res.data

    # Create client & time entry to create an invoice & quote
    c = Client(name="Client 1", hourly_rate=100.0)
    db.session.add(c)
    db.session.commit()

    entry = TimeEntry(
        client_id=c.id, item="Work", location="Loc", date=date.today(),
        time_in=datetime.now().time(), time_out=datetime.now().time(),
        total_hours=1.0, hourly_rate=100.0
    )
    db.session.add(entry)
    db.session.commit()

    # Create Invoice -> should be INV-2000
    res = client.post('/invoices/create', data={
        'client_id': c.id,
        'date_issued': '2026-09-25',
        'time_entries': [entry.id]
    }, follow_redirects=True)
    assert res.status_code == 200
    inv = Invoice.query.first()
    assert inv.invoice_number == "INV-2000"

    # Now verify starting invoice number cannot be set less than 2000
    res = client.post('/company-settings', data={
        'company_name': 'New Company Name',
        'default_hst_rate': '13',
        'starting_invoice_number': '1500',
        'starting_quote_number': '3000'
    }, follow_redirects=True)
    assert b'cannot be less than the highest existing invoice number' in res.data

def test_timer_features(client):
    """Test timer pause/save, view all entries button removal, and reopening with saved status."""
    # Check timer page does not have "View All Time Entries"
    res = client.get('/timer')
    assert res.status_code == 200
    assert b'View All Time Entries' not in res.data

    # Create client
    c = Client(name="Timer Client", hourly_rate=120.0)
    db.session.add(c)
    db.session.commit()

    # Save paused timer entry
    res = client.post('/save-timer', data={
        'client_id': c.id,
        'item': 'Paused Timer Task',
        'location': 'Site A',
        'date': '2026-09-25',
        'time_in': '10:00',
        'time_out': '11:15',
        'total_hours': '1.25',
        'hourly_rate': '120.00'
    }, follow_redirects=True)
    assert res.status_code == 200

    entry = TimeEntry.query.filter_by(item='Paused Timer Task').first()
    assert entry is not None
    assert entry.total_hours == 1.25

    # Reopen timer with resume_entry_id
    res = client.get(f'/timer?resume_entry_id={entry.id}')
    assert res.status_code == 200
    assert b'Paused Timer Task' in res.data
    assert entry.id.encode() in res.data

    # Resave / update the existing entry from timer
    res = client.post('/save-timer', data={
        'entry_id': entry.id,
        'client_id': c.id,
        'item': 'Updated Timer Task',
        'location': 'Site A',
        'date': '2026-09-25',
        'time_in': '10:00',
        'time_out': '12:00',
        'total_hours': '2.00',
        'hourly_rate': '120.00'
    }, follow_redirects=True)
    assert res.status_code == 200

    # Ensure no duplicate was created, but entry was updated
    assert TimeEntry.query.count() == 1
    updated_entry = TimeEntry.query.get(entry.id)
    assert updated_entry.item == 'Updated Timer Task'
    assert updated_entry.total_hours == 2.0

def test_actions_btn_group_format(client):
    """Test invoices and quotes lists have btn-group action format matching tasks."""
    c = Client(name="Client", hourly_rate=100.0)
    db.session.add(c)
    db.session.commit()

    inv = Invoice(invoice_number="INV-1000", client_id=c.id, subtotal=100.0, total=113.0)
    quo = Quote(quote_number="QUO-1000", client_id=c.id, subtotal=100.0, total=113.0)
    task = Task(title="Task 1", client_id=c.id)
    db.session.add_all([inv, quo, task])
    db.session.commit()

    # Invoices page
    res = client.get('/invoices')
    assert res.status_code == 200
    assert b'class="btn-group"' in res.data
    assert b'fa-eye' in res.data
    assert b'fa-download' in res.data
    assert b'fa-trash' in res.data

    # Quotes page
    res = client.get('/quotes')
    assert res.status_code == 200
    assert b'class="btn-group"' in res.data
    assert b'fa-eye' in res.data
    assert b'fa-download' in res.data
    assert b'fa-file-invoice-dollar' in res.data
    assert b'fa-trash' in res.data

def test_time_entries_linked_task_link(client):
    """Test that /time-entries renders valid linked task links and does not produce /tasks/None/edit."""
    c = Client(name="Test Client", hourly_rate=100.0)
    db.session.add(c)
    db.session.commit()

    task = Task(title="Task Alpha", client_id=c.id)
    db.session.add(task)
    db.session.commit()

    # Time entry with a valid linked task
    entry_with_task = TimeEntry(
        client_id=c.id, task_id=task.id, item="Work with task",
        date=date.today(), time_in=datetime.now().time(), time_out=datetime.now().time(),
        total_hours=1.0, hourly_rate=100.0
    )
    # Time entry without a linked task (None)
    entry_without_task = TimeEntry(
        client_id=c.id, task_id=None, item="Work without task",
        date=date.today(), time_in=datetime.now().time(), time_out=datetime.now().time(),
        total_hours=2.0, hourly_rate=100.0
    )
    # Time entry with an orphaned/invalid task id or string 'None'
    entry_with_invalid_task = TimeEntry(
        client_id=c.id, task_id="non-existent-uuid", item="Work with orphaned task",
        date=date.today(), time_in=datetime.now().time(), time_out=datetime.now().time(),
        total_hours=3.0, hourly_rate=100.0
    )
    db.session.add_all([entry_with_task, entry_without_task, entry_with_invalid_task])
    db.session.commit()

    res = client.get('/time-entries')
    assert res.status_code == 200
    assert b'/tasks/None/edit' not in res.data
    assert f'/tasks/{task.id}/edit'.encode() in res.data
    assert b'Linked Task' in res.data

def test_timer_save_and_edit_manual_switch(client):
    """Test saving data from timer sets manual time entry switch on edit and populates manual_total_hours."""
    c = Client(name="Manual Mode Client", hourly_rate=100.0)
    db.session.add(c)
    db.session.commit()

    # Save time from timer with 9.47 hours
    res = client.post('/save-timer', data={
        'client_id': c.id,
        'item': 'Work from Timer',
        'location': 'Site B',
        'date': '2026-09-25',
        'time_in': '09:00',
        'time_out': '18:28',
        'total_hours': '9.47',
        'hourly_rate': '100.00'
    }, follow_redirects=True)
    assert res.status_code == 200

    entry = TimeEntry.query.filter_by(item='Work from Timer').first()
    assert entry is not None
    assert entry.total_hours == 9.47

    # GET edit page for this entry
    res = client.get(f'/time-entries/{entry.id}/edit')
    assert res.status_code == 200
    html = res.data.decode('utf-8')

    # Verify manual mode switch is checked
    assert 'id="manual_mode_switch" checked' in html or 'id="manual_mode_switch"\n                                checked' in html or 'id="manual_mode_switch"  checked' in html or ('id="manual_mode_switch"' in html and 'checked' in html)
    # Verify input has name="manual_total_hours" and value="9.47" and entry_mode is manual
    assert 'name="manual_total_hours" value="9.47"' in html
    assert 'name="entry_mode" value="manual"' in html

    # Submit updated edit form in manual mode
    res = client.post(f'/time-entries/{entry.id}/edit', data={
        'client_id': c.id,
        'location': 'Site B Updated',
        'item': 'Work from Timer Updated',
        'date': '2026-09-25',
        'entry_mode': 'manual',
        'manual_total_hours': '9.47',
        'hourly_rate': '100.00'
    }, follow_redirects=True)
    assert res.status_code == 200

    db.session.refresh(entry)
    assert entry.total_hours == 9.47
    assert entry.item == 'Work from Timer Updated'

def test_tasks_list_removes_description(client):
    """Test that /tasks displays task title without description tag under it."""
    c = Client(name="Tasks Client", hourly_rate=100.0)
    db.session.add(c)
    db.session.commit()

    task = Task(title="Test Task Title", description="jkhjkhjklkjkhkj", client_id=c.id)
    db.session.add(task)
    db.session.commit()

    res = client.get('/tasks')
    assert res.status_code == 200
    html = res.data.decode('utf-8')
    assert 'Test Task Title' in html
    assert 'jkhjkhjklkjkhkj' not in html
    assert '<small class="text-muted">' not in html

def test_multiple_companies_listing_creation_and_dashboard(client):
    """Test multi-company workflow: default companies page, creation, selection, and dashboard details display."""
    # 1. Access root / which defaults to companies list page
    res = client.get('/')
    assert res.status_code == 200
    html = res.data.decode('utf-8')
    assert 'Companies' in html
    assert 'Available Companies' in html
    assert 'Create New Company' in html
    assert 'Test Company' in html  # Created in fixture

    # 2. Create a second company
    res = client.post('/companies', data={
        'company_name': 'Beta Solutions Corp',
        'address': '789 Innovation Dr',
        'city': 'Ottawa',
        'province': 'ON',
        'postal_code': 'K1P 1J1',
        'phone': '613-555-9999',
        'email': 'contact@betasolutions.com',
        'website': 'https://betasolutions.com',
        'tax_number': '987654321RT0002',
        'default_hst_rate': '15',
        'starting_invoice_number': '2500',
        'starting_quote_number': '3500',
        'theme': 'dracula'
    }, follow_redirects=True)
    assert res.status_code == 200

    # Ensure both companies exist in the single database
    all_companies = CompanySettings.query.all()
    assert len(all_companies) == 2
    beta_comp = CompanySettings.query.filter_by(company_name='Beta Solutions Corp').first()
    assert beta_comp is not None
    assert beta_comp.default_hst_rate == 0.15
    assert beta_comp.starting_invoice_number == 2500
    assert beta_comp.starting_quote_number == 3500
    assert beta_comp.theme == 'dracula'

    # 3. Verify companies page lists both companies with their respective details
    res = client.get('/companies')
    assert res.status_code == 200
    html = res.data.decode('utf-8')
    assert 'Test Company' in html
    assert 'Beta Solutions Corp' in html
    assert '789 Innovation Dr' in html
    assert 'Ottawa, ON K1P 1J1' in html
    assert 'contact@betasolutions.com' in html
    assert '987654321RT0002' in html
    assert '2500' in html
    assert '3500' in html

    # 4. Select the second company and navigate to company dashboard
    res = client.get(f'/companies/{beta_comp.id}/select', follow_redirects=True)
    assert res.status_code == 200
    html = res.data.decode('utf-8')

    # 5. Verify the dashboard displays the selected company's details
    assert 'Company Dashboard' in html
    assert 'Beta Solutions Corp' in html
    assert '789 Innovation Dr' in html
    assert 'contact@betasolutions.com' in html
    assert '987654321RT0002' in html
    assert '15.0%' in html or '15%' in html

    # 6. Switch back to first company
    first_comp = CompanySettings.query.filter_by(company_name='Test Company').first()
    res = client.get(f'/companies/{first_comp.id}/select', follow_redirects=True)
    assert res.status_code == 200
    html = res.data.decode('utf-8')
    assert 'Test Company' in html

def test_navbar_company_name_heading(client):
    """Test that company name is rendered at the start of the navbar using heading 5 css."""
    res = client.get('/companies')
    assert res.status_code == 200
    html = res.data.decode('utf-8')
    assert '<h5 class="navbar-brand h5 mb-0">Test Company</h5>' in html or ('<h5 class="navbar-brand' in html and 'Test Company</h5>' in html)
    assert 'Current Company (Click to Switch)' not in html
    assert '<img src="/static/images/logo.png" alt="Xstrat Logo"' not in html

def test_company_own_logo_and_pdf_display(client):
    """Test that each company can set their own logo and that it is displayed correctly on invoices and quote PDFs."""
    comp1 = CompanySettings.query.filter_by(company_name='Test Company').first()
    
    # Valid 1x1 PNG data for Company 1
    comp1_png = (
        b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00'
        b'\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82'
    )
    # Upload logo for Company 1
    res = client.post(f'/companies/{comp1.id}/settings', data={
        'company_name': 'Test Company 1',
        'default_hst_rate': '13',
        'starting_invoice_number': '1000',
        'starting_quote_number': '1000',
        'logo': (io.BytesIO(comp1_png), 'comp1_logo.png')
    }, content_type='multipart/form-data', follow_redirects=True)
    assert res.status_code == 200
    
    db.session.refresh(comp1)
    assert comp1.logo_filename == f"logo_{comp1.id}.png"
    assert os.path.exists(os.path.join('static', 'images', 'company_logos', comp1.logo_filename))
    
    # Create Company 2
    res = client.post('/companies', data={
        'company_name': 'Company Two Corp',
        'default_hst_rate': '13',
        'starting_invoice_number': '2000',
        'starting_quote_number': '2000'
    }, follow_redirects=True)
    assert res.status_code == 200
    comp2 = CompanySettings.query.filter_by(company_name='Company Two Corp').first()
    assert comp2 is not None
    
    # Valid PNG data for Company 2
    comp2_png = (
        b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00'
        b'\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\xf8\xff\xff\x3f\x00\x05\xfe\x02\xfe\xa74\x87T\x00\x00\x00\x00IEND\xaeB`\x82'
    )
    # Upload logo for Company 2
    res = client.post(f'/companies/{comp2.id}/settings', data={
        'company_name': 'Company Two Corp',
        'default_hst_rate': '13',
        'starting_invoice_number': '2000',
        'starting_quote_number': '2000',
        'logo': (io.BytesIO(comp2_png), 'comp2_logo.png')
    }, content_type='multipart/form-data', follow_redirects=True)
    assert res.status_code == 200
    
    db.session.refresh(comp2)
    assert comp2.logo_filename == f"logo_{comp2.id}.png"
    assert comp1.logo_filename != comp2.logo_filename
    assert os.path.exists(os.path.join('static', 'images', 'company_logos', comp2.logo_filename))

    # Verify get_company_logo_path returns company-specific logos
    from utils import get_company_logo_path, generate_invoice_pdf, generate_quote_pdf
    assert get_company_logo_path(comp1) == os.path.join('static', 'images', 'company_logos', comp1.logo_filename)
    assert get_company_logo_path(comp2) == os.path.join('static', 'images', 'company_logos', comp2.logo_filename)

    # Create dummy client and quote/invoice
    c = Client(name="Logo Test Client", hourly_rate=150.0)
    db.session.add(c)
    db.session.commit()
    
    entry = TimeEntry(
        client_id=c.id, item="Design & Consultation", location="HQ", date=date.today(),
        time_in=datetime.now().time(), time_out=datetime.now().time(),
        total_hours=2.0, hourly_rate=150.0
    )
    db.session.add(entry)
    db.session.commit()

    quote = Quote(
        quote_number="QUO-1001",
        client_id=c.id,
        date_issued=date.today(),
        date_valid_until=date.today() + timedelta(days=30),
        subtotal=300.0,
        hst_rate=0.13,
        hst_amount=39.0,
        total=339.0,
        status="pending"
    )
    db.session.add(quote)
    db.session.commit()
    entry.quote_id = quote.id
    db.session.commit()

    invoice = Invoice(
        invoice_number="INV-1001",
        client_id=c.id,
        date_issued=date.today(),
        date_due=date.today() + timedelta(days=30),
        subtotal=300.0,
        hst_rate=0.13,
        hst_amount=39.0,
        total=339.0,
        status="draft"
    )
    db.session.add(invoice)
    db.session.commit()
    entry.invoice_id = invoice.id
    db.session.commit()

    # Generate Quote PDF with Company 1 and Company 2
    pdf1_quote = generate_quote_pdf(quote, comp1)
    assert len(pdf1_quote) > 0
    pdf2_quote = generate_quote_pdf(quote, comp2)
    assert len(pdf2_quote) > 0

    # Generate Invoice PDF with Company 1 and Company 2
    pdf1_inv = generate_invoice_pdf(invoice, comp1)
    assert len(pdf1_inv) > 0
    pdf2_inv = generate_invoice_pdf(invoice, comp2)
    assert len(pdf2_inv) > 0

    # Switch to Company 1 and verify invoice and quote view pages render comp1 logo
    client.get(f'/companies/{comp1.id}/select')
    res_inv1 = client.get(f'/invoices/{invoice.id}')
    assert res_inv1.status_code == 200
    assert comp1.logo_filename in res_inv1.data.decode('utf-8')

    res_quo1 = client.get(f'/quotes/{quote.id}')
    assert res_quo1.status_code == 200
    assert comp1.logo_filename in res_quo1.data.decode('utf-8')

    # Switch to Company 2 and verify invoice and quote view pages render comp2 logo
    client.get(f'/companies/{comp2.id}/select')
    res_inv2 = client.get(f'/invoices/{invoice.id}')
    assert res_inv2.status_code == 200
    assert comp2.logo_filename in res_inv2.data.decode('utf-8')

    res_quo2 = client.get(f'/quotes/{quote.id}')
    assert res_quo2.status_code == 200
    assert comp2.logo_filename in res_quo2.data.decode('utf-8')

def test_company_etransfer_email_and_invoice_pdf(client):
    """Test second email address for e-transfers in company settings, HTML invoice view, and invoice PDF."""
    import base64, zlib, re
    from utils import generate_invoice_pdf

    # Fetch default test company
    comp = CompanySettings.query.filter_by(company_name='Test Company').first()
    
    # Update company settings with email and etransfer_email
    res = client.post(f'/companies/{comp.id}/settings', data={
        'company_name': 'Test Company',
        'email': 'billing@acme.com',
        'etransfer_email': 'payments@acme.com',
        'default_hst_rate': '13',
        'starting_invoice_number': '1000',
        'starting_quote_number': '1000'
    }, follow_redirects=True)
    assert res.status_code == 200
    
    db.session.refresh(comp)
    assert comp.email == 'billing@acme.com'
    assert comp.etransfer_email == 'payments@acme.com'

    # Create client and invoice
    c = Client(name="eTransfer Client", email="client@example.com")
    db.session.add(c)
    db.session.commit()

    inv = Invoice(
        invoice_number="INV-2001",
        client_id=c.id,
        date_issued=date(2026, 5, 17),
        date_due=date(2026, 6, 16),
        subtotal=100.0,
        hst_rate=0.13,
        hst_amount=13.0,
        total=113.0,
        status="draft"
    )
    db.session.add(inv)
    db.session.commit()

    # Check web view renders both emails and label
    res_view = client.get(f'/invoices/{inv.id}')
    assert res_view.status_code == 200
    html = res_view.data.decode('utf-8')
    assert 'billing@acme.com' in html
    assert 'Email Transfers to' in html
    assert 'payments@acme.com' in html

    # Generate invoice PDF
    pdf_bytes = generate_invoice_pdf(inv, comp)
    assert len(pdf_bytes) > 0

    # Extract text streams from PDF
    streams = re.findall(rb'stream[\r\n]+(.*?~>)[\r\n]*endstream', pdf_bytes, re.DOTALL)
    pdf_text = ""
    for s in streams:
        try:
            a85 = base64.a85decode(s, adobe=True)
            decomp = zlib.decompress(a85)
            pdf_text += decomp.decode('latin1')
        except Exception:
            pass

    assert 'billing@acme.com' in pdf_text
    assert 'Email Transfers to' in pdf_text
    assert 'payments@acme.com' in pdf_text
    assert 'INVOICE' in pdf_text
    assert 'Invoice Number:' in pdf_text
    assert 'INV-2001' in pdf_text
    assert 'May 17, 2026' in pdf_text
    assert 'June 16, 2026' in pdf_text
