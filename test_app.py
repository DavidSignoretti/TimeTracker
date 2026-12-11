import io
import os
import pytest
from datetime import datetime, date, timedelta
from flask import render_template
from sqlalchemy.pool import StaticPool
from app import app, db
import routes
from models import (
    Client, Task, TimeEntry, Invoice, Quote, HourlyRate,
    CompanySettings, CalendarEvent, TaskStatus, QuoteStatus, Project,
    AdditionalCost, AdditionalCostType
    )
from utils import generate_quote_pdf, generate_invoice_pdf

# Configure test environment to use an isolated in-memory SQLite database
app.config['TESTING'] = True
app.config['WTF_CSRF_ENABLED'] = False
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///:memory:'
app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
    'poolclass':StaticPool,
    'connect_args':{'check_same_thread':False},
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


def extract_pdf_text(pdf_bytes):
    import base64
    import re
    import zlib

    streams = re.findall(rb'stream[\r\n]+(.*?~>)[\r\n]*endstream', pdf_bytes, re.DOTALL)
    pdf_text = ""
    for stream in streams:
        try:
            encoded = base64.a85decode(stream, adobe=True)
            pdf_text += zlib.decompress(encoded).decode('latin1')
        except Exception:
            pass
    return pdf_text


def test_uuid_ids_and_routes(client):
    """Test that all models use UUID primary keys and UUID-based URLs work."""
    # Create client
    res = client.post('/clients/add', data={
        'name':'Acme Corp',
        'address':'123 Main St',
        'city':'City',
        'province':'ON',
        'postal_code':'A1A 1A1',
        'phone':'555-1234',
        'email':'acme@example.com',
        'contact_person':'John Doe',
        'hourly_rate':'100.00'
        }, follow_redirects=True)
    assert res.status_code == 200

    c = Client.query.first()
    assert c is not None
    assert len(c.id) == 36  # UUID string format
    client_id = c.id

    # Create task
    res = client.post('/tasks/add', data={
        'title':'Test Task',
        'client_id':client_id,
        'description':'Task description',
        'status':'todo',
        'priority':'1',
        'due_date':'2026-10-01',
        'estimated_hours':'5.0'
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
        'client_id':client_id,
        'location':'Remote',
        'item':'Development Work',
        'date':'2026-09-25',
        'time_in':'09:00',
        'time_out':'12:00',
        'hourly_rate':'100.00',
        'task_id':task_id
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
        'client_id':c.id,
        'date_issued':'2026-09-25',
        'time_entries':[entry.id],
        'notes':'Thank you for your business'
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


def test_invoice_and_quote_pdfs_separate_services_and_additional_costs(client):
    company = CompanySettings.query.filter_by(company_name='Test Company').first()
    client_record = Client(company=company, name='PDF Layout Client', hourly_rate=100)
    invoice = Invoice(
        invoice_number='INV-PDF-1000', client=client_record, date_issued=date.today(),
        subtotal=130, hst_rate=0.13, hst_amount=13, total=143, status='draft',
        )
    quote = Quote(
        quote_number='QUO-PDF-1000', client=client_record, date_issued=date.today(),
        date_valid_until=date.today() + timedelta(days=30), subtotal=130,
        hst_rate=0.13, hst_amount=13, total=143, status=QuoteStatus.PENDING.value,
        )
    invoice_entry = TimeEntry(
        client=client_record, invoice=invoice, item='Invoice Service', date=date.today(),
        time_in=datetime.strptime('09:00', '%H:%M').time(),
        time_out=datetime.strptime('10:00', '%H:%M').time(), total_hours=1, hourly_rate=100,
        )
    quote_entry = TimeEntry(
        client=client_record, quote=quote, item='Quote Service', date=date.today(),
        time_in=datetime.strptime('10:00', '%H:%M').time(),
        time_out=datetime.strptime('11:00', '%H:%M').time(), total_hours=1, hourly_rate=100,
        )
    invoice_cost = AdditionalCost(
        client=client_record, invoice=invoice, type=AdditionalCostType.MATERIALS_DIRECT.value,
        item='Invoice Materials', number_of_units=2, cost_per_unit=15,
        )
    quote_cost = AdditionalCost(
        client=client_record, quote=quote, type=AdditionalCostType.MATERIALS_DIRECT.value,
        item='Quote Materials', number_of_units=2, cost_per_unit=15,
        )
    db.session.add_all([
        client_record, invoice, quote, invoice_entry, quote_entry, invoice_cost, quote_cost,
        ])
    db.session.commit()

    invoice_pdf = extract_pdf_text(generate_invoice_pdf(invoice, company))
    quote_pdf = extract_pdf_text(generate_quote_pdf(quote, company))

    assert f'INVOICE # {invoice.invoice_number}' in invoice_pdf
    assert 'Invoice Number:' not in invoice_pdf
    assert f'QUOTE # {quote.quote_number}' in quote_pdf
    assert 'Quote Number:' not in quote_pdf

    for pdf_text, service, cost in (
        (invoice_pdf, 'Invoice Service', 'Invoice Materials'),
        (quote_pdf, 'Quote Service', 'Quote Materials'),
        ):
        services_section, additional_costs_section = pdf_text.split('ADDITIONAL COSTS', 1)
        services_section = services_section.split('SERVICES', 1)[1]
        assert service in services_section
        assert cost not in services_section
        assert cost in additional_costs_section
        assert service not in additional_costs_section
        assert 'Service Subtotal:' in pdf_text
        assert 'Additional Costs Subtotal:' in pdf_text
        assert 'Additional Cost:' not in pdf_text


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
        'company_name':'New Company Name',
        'address':'456 Business Way',
        'city':'Toronto',
        'province':'ON',
        'postal_code':'M5V 2T6',
        'phone':'416-555-0199',
        'email':'info@newcompany.com',
        'website':'https://newcompany.com',
        'tax_number':'123456789RT0001',
        'default_hst_rate':'13',
        'starting_invoice_number':'2000',
        'starting_quote_number':'3000',
        'theme':'dracula',
        'logo':(io.BytesIO(valid_png), 'test_logo.png')
        }, content_type='multipart/form-data', follow_redirects=True)
    assert res.status_code == 200

    company = CompanySettings.query.first()
    assert company.starting_invoice_number == 2000
    assert company.starting_quote_number == 3000

    # Check validation: number < 1000 rejected
    res = client.post('/company-settings', data={
        'company_name':'New Company Name',
        'default_hst_rate':'13',
        'starting_invoice_number':'500',
        'starting_quote_number':'3000'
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
        'client_id':c.id,
        'date_issued':'2026-09-25',
        'time_entries':[entry.id]
        }, follow_redirects=True)
    assert res.status_code == 200
    inv = Invoice.query.first()
    assert inv.invoice_number == "INV-2000"

    # A starting number below an existing invoice advances to the next number
    res = client.post('/company-settings', data={
        'company_name':'New Company Name',
        'default_hst_rate':'13',
        'starting_invoice_number':'1500',
        'starting_quote_number':'3000'
        }, follow_redirects=True)
    assert res.status_code == 200
    db.session.refresh(company)
    assert company.starting_invoice_number == 2001


def test_company_settings_hst_rate_saves_percent_as_decimal(client):
    company = CompanySettings.query.first()

    response = client.post('/company-settings', data={'default_hst_rate': '13'})

    assert response.status_code == 302
    assert company.default_hst_rate == pytest.approx(0.13)
    settings_response = client.get('/company-settings')
    assert b'value="13.0"' in settings_response.data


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
        'client_id':c.id,
        'item':'Paused Timer Task',
        'location':'Site A',
        'date':'2026-09-25',
        'time_in':'10:00',
        'time_out':'11:15',
        'total_hours':'1.25',
        'hourly_rate':'120.00'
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
        'entry_id':entry.id,
        'client_id':c.id,
        'item':'Updated Timer Task',
        'location':'Site A',
        'date':'2026-09-25',
        'time_in':'10:00',
        'time_out':'12:00',
        'total_hours':'2.00',
        'hourly_rate':'120.00'
        }, follow_redirects=True)
    assert res.status_code == 200

    # Ensure no duplicate was created, but entry was updated
    assert TimeEntry.query.count() == 1
    updated_entry = TimeEntry.query.get(entry.id)
    assert updated_entry.item == 'Updated Timer Task'
    assert updated_entry.total_hours == 2.0


def test_background_timer_lifecycle_and_time_entry_status(client):
    c = Client(name="Background Timer Client", hourly_rate=120.0)
    db.session.add(c)
    db.session.commit()

    timer_page = client.get('/timer')
    assert timer_page.status_code == 200
    assert b'Run in Background' in timer_page.data

    response = client.post('/timer/background', data={
        'action':'start',
        'client_id':c.id,
        'item':'Background Work',
        'date':date.today().strftime('%Y-%m-%d'),
        'time_in':'10:00',
        'time_out':'10:00',
        'hourly_rate':'120.00',
        'elapsed_seconds':'0'
        })
    assert response.status_code == 200
    entry_id = response.json['entry_id']
    entry = TimeEntry.query.get(entry_id)
    assert entry.timer_status == 'running'
    assert entry.timer_started_at is not None
    reopened_timer = client.get('/timer')
    assert reopened_timer.status_code == 200
    assert b'Background Work' in reopened_timer.data
    assert b'value="running"' in reopened_timer.data
    assert b'Running' in client.get('/time-entries').data

    entry.timer_started_at = datetime.utcnow() - timedelta(seconds=30)
    db.session.commit()
    response = client.post('/timer/background', data={
        'action':'pause',
        'entry_id':entry.id
        })
    assert response.status_code == 200
    db.session.refresh(entry)
    assert entry.timer_status == 'paused'
    assert entry.timer_elapsed_seconds >= 30
    assert entry.timer_started_at is None
    assert b'Paused' in client.get('/time-entries').data

    response = client.post('/timer/background', data={
        'action':'resume',
        'entry_id':entry.id
        })
    assert response.status_code == 200
    db.session.refresh(entry)
    assert entry.timer_status == 'running'
    assert entry.timer_started_at is not None

    entry.timer_started_at = datetime.utcnow() - timedelta(seconds=30)
    db.session.commit()
    response = client.post('/timer/background', data={
        'action':'stop',
        'entry_id':entry.id
        })
    assert response.status_code == 200
    db.session.refresh(entry)
    assert entry.timer_status == 'stopped'
    assert entry.timer_started_at is None
    assert entry.total_hours > 0

    time_entries_page = client.get('/time-entries')
    assert time_entries_page.status_code == 200
    assert b'Stopped' in time_entries_page.data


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
    """Test saving a timer entry preserves time-based mode when it is edited."""
    c = Client(name="Manual Mode Client", hourly_rate=100.0)
    db.session.add(c)
    db.session.commit()

    # Save time from timer with 9.47 hours
    res = client.post('/save-timer', data={
        'client_id':c.id,
        'item':'Work from Timer',
        'location':'Site B',
        'date':'2026-09-25',
        'time_in':'09:00',
        'time_out':'18:28',
        'total_hours':'9.47',
        'hourly_rate':'100.00'
        }, follow_redirects=True)
    assert res.status_code == 200

    entry = TimeEntry.query.filter_by(item='Work from Timer').first()
    assert entry is not None
    assert entry.total_hours == 9.47
    assert entry.entry_mode == 'time'

    # GET edit page for this entry
    res = client.get(f'/time-entries/{entry.id}/edit')
    assert res.status_code == 200
    html = res.data.decode('utf-8')

    # Verify the time-based mode is reflected in the edit form.
    assert 'id="manual_mode_switch" checked' not in html
    # Verify stored hours and calculated amount are populated in the edit form.
    assert 'name="manual_total_hours" value="9.47"' in html
    assert 'name="total_amount" value="$947.00"' in html
    assert 'name="entry_mode" value="time"' in html

    # Submit updated edit form in time-based mode
    res = client.post(f'/time-entries/{entry.id}/edit', data={
        'client_id':c.id,
        'location':'Site B Updated',
        'item':'Work from Timer Updated',
        'date':'2026-09-25',
        'time_in':'09:00',
        'time_out':'18:30',
        'entry_mode':'time',
        'hourly_rate':'100.00'
        }, follow_redirects=True)
    assert res.status_code == 200

    db.session.refresh(entry)
    assert entry.total_hours == 9.5
    assert entry.entry_mode == 'time'
    assert entry.item == 'Work from Timer Updated'


def test_add_time_entry_manual_mode_preserves_hours(client):
    """Test manual add mode keeps its value instead of deriving it from times."""
    c = Client(name='Manual Add Client', hourly_rate=100.0)
    db.session.add(c)
    db.session.commit()

    entry = TimeEntry(
        client_id=c.id,
        item='Manual Entry',
        date=date.today(),
        time_in=datetime.strptime('00:00', '%H:%M').time(),
        time_out=datetime.strptime('12:00', '%H:%M').time(),
        total_hours=25.0,
        hourly_rate=100.0,
        entry_mode='manual',
        )
    db.session.add(entry)
    db.session.commit()

    with app.test_request_context('/time-entries/add'):
        html = render_template(
            'add_time_entry.html', clients=[c], today=date.today(), projects=[], entry=entry
            )

    assert 'data-manual-mode="true" checked' in html
    assert 'name="entry_mode" value="manual"' in html
    assert 'name="manual_total_hours" value="25.00"' in html
    assert 'manualModeSwitch.checked = manualModeSwitch.dataset.manualMode === \'true\';' in html

    response = client.post('/time-entries/add', data={
        'client_id':c.id,
        'location':'Remote',
        'item':'Manual Entry Saved',
        'date':'2026-09-25',
        'time_in':'00:00',
        'time_out':'12:00',
        'entry_mode':'manual',
        'manual_total_hours':'25.00',
        'hourly_rate':'100.00',
        }, follow_redirects=True)
    assert response.status_code == 200

    saved_entry = TimeEntry.query.filter_by(item='Manual Entry Saved').first()
    assert saved_entry is not None
    assert saved_entry.total_hours == 25.0
    assert saved_entry.entry_mode == 'manual'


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
        'company_name':'Beta Solutions Corp',
        'address':'789 Innovation Dr',
        'city':'Ottawa',
        'province':'ON',
        'postal_code':'K1P 1J1',
        'phone':'613-555-9999',
        'email':'contact@betasolutions.com',
        'website':'https://betasolutions.com',
        'tax_number':'987654321RT0002',
        'default_hst_rate':'15',
        'starting_invoice_number':'2500',
        'starting_quote_number':'3500',
        'theme':'dracula'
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
    assert '<h5 class="navbar-brand h5 mb-0">Test Company</h5>' in html or (
                '<h5 class="navbar-brand' in html and 'Test Company</h5>' in html)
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
        'company_name':'Test Company 1',
        'default_hst_rate':'13',
        'starting_invoice_number':'1000',
        'starting_quote_number':'1000',
        'logo':(io.BytesIO(comp1_png), 'comp1_logo.png')
        }, content_type='multipart/form-data', follow_redirects=True)
    assert res.status_code == 200

    db.session.refresh(comp1)
    assert comp1.logo_filename == f"logo_{comp1.id}.png"
    assert os.path.exists(os.path.join('static', 'images', 'company_logos', comp1.logo_filename))

    # Create Company 2
    res = client.post('/companies', data={
        'company_name':'Company Two Corp',
        'default_hst_rate':'13',
        'starting_invoice_number':'2000',
        'starting_quote_number':'2000'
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
        'company_name':'Company Two Corp',
        'default_hst_rate':'13',
        'starting_invoice_number':'2000',
        'starting_quote_number':'2000',
        'logo':(io.BytesIO(comp2_png), 'comp2_logo.png')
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

    # Company 1 cannot view records owned by Company 2.
    client.get(f'/companies/{comp1.id}/select')
    res_inv1 = client.get(f'/invoices/{invoice.id}')
    assert res_inv1.status_code == 404

    res_quo1 = client.get(f'/quotes/{quote.id}')
    assert res_quo1.status_code == 404

    # Switch to Company 2 and verify its invoice and quote view pages render comp2 logo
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
        'company_name':'Test Company',
        'email':'billing@acme.com',
        'etransfer_email':'payments@acme.com',
        'default_hst_rate':'13',
        'starting_invoice_number':'1000',
        'starting_quote_number':'1000'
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
    assert 'INVOICE # INV-2001' in pdf_text
    assert 'INV-2001' in pdf_text
    assert 'May 17, 2026' in pdf_text
    assert 'June 16, 2026' in pdf_text


def test_company_settings_advance_starting_numbers_past_existing_records(client):
    company = CompanySettings.query.filter_by(company_name='Test Company').first()
    customer = Client(company=company, name='Numbering Client', hourly_rate=100)
    invoice = Invoice(
        invoice_number='INV-1001', client=customer, date_issued=date.today(),
        subtotal=100, hst_rate=0.13, hst_amount=13, total=113, status='draft',
        )
    quote = Quote(
        quote_number='QUO-1001', client=customer, date_issued=date.today(),
        subtotal=100, hst_rate=0.13, hst_amount=13, total=113,
        status=QuoteStatus.PENDING.value,
        )
    db.session.add_all([customer, invoice, quote])
    db.session.commit()

    response = client.post(f'/companies/{company.id}/settings', data={
        'company_name':company.company_name,
        'default_hst_rate':'13',
        'starting_invoice_number':'1000',
        'starting_quote_number':'1000',
        }, follow_redirects=True)

    assert response.status_code == 200
    db.session.refresh(company)
    assert company.starting_invoice_number == 1002
    assert company.starting_quote_number == 1002


def test_selected_company_scopes_business_records(client):
    """Business pages only expose records belonging to the selected company."""
    company_a = CompanySettings.query.filter_by(company_name='Test Company').first()

    client.post('/companies', data={
        'company_name':'Second Company',
        'default_hst_rate':'13',
        'starting_invoice_number':'1000',
        'starting_quote_number':'1000',
        }, follow_redirects=True)
    company_b = CompanySettings.query.filter_by(company_name='Second Company').first()

    client.get('/companies/%s/select' % company_a.id)
    client.post('/clients/add', data={
        'name':'Company A Client', 'address':'', 'city':'', 'province':'',
        'postal_code':'', 'phone':'', 'email':'', 'contact_person':'',
        'hourly_rate':'100',
        })
    client_a = Client.query.filter_by(name='Company A Client').first()
    task_a = Task(title='Company A Task', client_id=client_a.id, status=TaskStatus.TODO.value, priority=1)
    entry_a = TimeEntry(
        client_id=client_a.id, item='Company A Time', date=date.today(),
        time_in=datetime.strptime('09:00', '%H:%M').time(),
        time_out=datetime.strptime('10:00', '%H:%M').time(),
        total_hours=1, hourly_rate=100,
        )
    invoice_a = Invoice(
        invoice_number='INV-1001', client_id=client_a.id, date_issued=date.today(),
        subtotal=100, hst_rate=.13, hst_amount=13, total=113, status='draft',
        )
    quote_a = Quote(
        quote_number='QUO-1001', client_id=client_a.id, date_issued=date.today(),
        subtotal=100, hst_rate=.13, hst_amount=13, total=113,
        status=QuoteStatus.PENDING.value,
        )
    event_a = CalendarEvent(
        title='Company A Event', client_id=client_a.id,
        start_time=datetime(2026, 9, 27, 9), end_time=datetime(2026, 9, 27, 10),
        )
    db.session.add_all([task_a, entry_a, invoice_a, quote_a, event_a])
    db.session.commit()

    client.get('/companies/%s/select' % company_b.id)
    client.post('/clients/add', data={
        'name':'Company B Client', 'address':'', 'city':'', 'province':'',
        'postal_code':'', 'phone':'', 'email':'', 'contact_person':'',
        'hourly_rate':'200',
        })
    client_b = Client.query.filter_by(name='Company B Client').first()
    task_b = Task(title='Company B Task', client_id=client_b.id, status=TaskStatus.TODO.value, priority=1)
    entry_b = TimeEntry(
        client_id=client_b.id, item='Company B Time', date=date.today(),
        time_in=datetime.strptime('11:00', '%H:%M').time(),
        time_out=datetime.strptime('12:00', '%H:%M').time(),
        total_hours=1, hourly_rate=200,
        )
    invoice_b = Invoice(
        invoice_number='INV-2001', client_id=client_b.id, date_issued=date.today(),
        subtotal=200, hst_rate=.13, hst_amount=26, total=226, status='draft',
        )
    quote_b = Quote(
        quote_number='QUO-2001', client_id=client_b.id, date_issued=date.today(),
        subtotal=200, hst_rate=.13, hst_amount=26, total=226,
        status=QuoteStatus.PENDING.value,
        )
    event_b = CalendarEvent(
        title='Company B Event', client_id=client_b.id,
        start_time=datetime(2026, 9, 27, 11), end_time=datetime(2026, 9, 27, 12),
        )
    db.session.add_all([task_b, entry_b, invoice_b, quote_b, event_b])
    db.session.commit()

    client.get('/companies/%s/select' % company_a.id)
    assert client_a.company_id == company_a.id
    assert client_b.company_id == company_b.id
    assert Task.query.filter_by(title='Company A Task').first() is not None
    page_expectations = [
        ('/tasks', 'Company A Task', 'Company B Task'),
        ('/time-entries', 'Company A Time', 'Company B Time'),
        ('/invoices', 'INV-1001', 'INV-2001'),
        ('/quotes', 'QUO-1001', 'QUO-2001'),
        ('/reports', 'Company A Time', 'Company B Time'),
        ('/dashboard', 'INV-1001', 'INV-2001'),
        ('/calendar', 'Company A Client', 'Company B Client'),
        ]
    for path, visible, hidden in page_expectations:
        response = client.get(path)
        assert response.status_code == 200
        assert visible.encode() in response.data
        assert hidden.encode() not in response.data

    events = client.get('/api/calendar-events').get_json()
    assert {event['title'] for event in events} == {'Company A Event', 'Company B Event'}
    company_a_events = client.get(f'/api/calendar-events?company_id={company_a.id}').get_json()
    assert [event['title'] for event in company_a_events] == ['Company A Event']
    assert client.get(f'/invoices/{invoice_b.id}').status_code == 404
    assert client.get(f'/quotes/{quote_b.id}').status_code == 404
    assert client.get(f'/tasks/{task_b.id}/edit').status_code == 404


def test_joined_company_queries_accept_route_filters(client):
    """Joined company-scoped queries use filters for their model columns."""
    company = CompanySettings.query.filter_by(company_name='Test Company').first()
    client_record = Client(
        company_id=company.id,
        name='Lookup Client',
        hourly_rate=100,
        )
    task = Task(
        title='Lookup Task',
        client=client_record,
        status=TaskStatus.TODO.value,
        priority=1,
        )
    entry = TimeEntry(
        client=client_record,
        item='Lookup Entry',
        date=date.today(),
        time_in=datetime.strptime('09:00', '%H:%M').time(),
        time_out=datetime.strptime('10:00', '%H:%M').time(),
        total_hours=1,
        hourly_rate=100,
        )
    db.session.add_all([client_record, task, entry])
    db.session.commit()

    unbilled = client.get(f'/get_unbilled_entries/{client_record.id}')
    assert unbilled.status_code == 200
    assert [item['id'] for item in unbilled.get_json()] == [entry.id]

    unquoted = client.get(f'/get_unquoted_entries/{client_record.id}')
    assert unquoted.status_code == 200
    assert [item['id'] for item in unquoted.get_json()] == [entry.id]

    assert client.get(
        f'/tasks?client_id={client_record.id}&status=todo&priority=1'
        ).status_code == 200
    assert client.get(f'/reports?client_id={client_record.id}').status_code == 200


def test_reports_include_date_filtered_additional_costs(client):
    company = CompanySettings.query.filter_by(company_name='Test Company').first()
    client_record = Client(company_id=company.id, name='Report Client', hourly_rate=100)
    entry = TimeEntry(
        client=client_record, item='Report Service', date=date(2026, 9, 15),
        time_in=datetime.strptime('09:00', '%H:%M').time(),
        time_out=datetime.strptime('10:00', '%H:%M').time(),
        total_hours=1, hourly_rate=100,
        )
    included_cost = AdditionalCost(
        client=client_record, type=AdditionalCostType.MATERIALS_DIRECT.value,
        item='Included Cost', number_of_units=2, cost_per_unit=25,
        created_at=datetime(2026, 9, 20, 12),
        )
    excluded_cost = AdditionalCost(
        client=client_record, type=AdditionalCostType.OTHER.value,
        item='Excluded Cost', number_of_units=1, cost_per_unit=75,
        created_at=datetime(2026, 10, 1, 12),
        )
    db.session.add_all([client_record, entry, included_cost, excluded_cost])
    db.session.commit()

    response = client.get(
        f'/reports?client_id={client_record.id}&start_date=2026-09-01&end_date=2026-09-30'
        )

    assert response.status_code == 200
    assert b'Included Cost' in response.data
    assert b'Excluded Cost' not in response.data
    assert b'$50.0' in response.data
    assert b'$150.0' in response.data


def test_quote_items_filter_by_project_and_sections_are_ordered(client):
    company = CompanySettings.query.filter_by(company_name='Test Company').first()
    client_record = Client(company_id=company.id, name='Quote Project Client', hourly_rate=100)
    project_a = Project(client=client_record, name='Project A')
    project_b = Project(client=client_record, name='Project B')
    entry_a = TimeEntry(
        client=client_record, project=project_a, item='Project A Entry', date=date.today(),
        time_in=datetime.strptime('09:00', '%H:%M').time(),
        time_out=datetime.strptime('10:00', '%H:%M').time(), total_hours=1, hourly_rate=100,
        )
    entry_b = TimeEntry(
        client=client_record, project=project_b, item='Project B Entry', date=date.today(),
        time_in=datetime.strptime('10:00', '%H:%M').time(),
        time_out=datetime.strptime('11:00', '%H:%M').time(), total_hours=1, hourly_rate=100,
        )
    cost_a = AdditionalCost(
        client=client_record, project=project_a, type=AdditionalCostType.FEES_SERVICE.value,
        item='Project A Cost', number_of_units=1, cost_per_unit=25,
        )
    cost_b = AdditionalCost(
        client=client_record, project=project_b, type=AdditionalCostType.OTHER.value,
        item='Project B Cost', number_of_units=1, cost_per_unit=35,
        )
    db.session.add_all([client_record, project_a, project_b, entry_a, entry_b, cost_a, cost_b])
    db.session.commit()

    entries = client.get(f'/get_unquoted_entries/{client_record.id}?project_id={project_a.id}')
    costs = client.get(f'/get_unquoted_additional_costs/{client_record.id}?project_id={project_a.id}')
    assert [item['id'] for item in entries.get_json()] == [entry_a.id]
    assert [item['id'] for item in costs.get_json()] == [cost_a.id]

    page = client.get('/quotes/create')
    assert page.status_code == 200
    body = page.data.decode()
    time_entries_heading = '<h5 class="mb-0">Time Entries</h5>'
    additional_costs_heading = '<h5 class="mb-0">Additional Costs</h5>'
    assert body.index(time_entries_heading) < body.index(additional_costs_heading)
    assert body.count('id="project_id"') == 1
    assert body.index('id="project_id"') < body.index(time_entries_heading)
    assert 'fetch(`/get_unquoted_entries/${clientId}?project_id=${encodeURIComponent(projectId)}`)' in body
    assert 'loadAdditionalCosts(clientId, projectId)' in body


def test_invoice_items_filter_by_project_and_create_invoice(client):
    company = CompanySettings.query.filter_by(company_name='Test Company').first()
    client_record = Client(company_id=company.id, name='Invoice Project Client', hourly_rate=100)
    project_a = Project(client=client_record, name='Project A')
    project_b = Project(client=client_record, name='Project B')
    entry_a = TimeEntry(
        client=client_record, project=project_a, item='Project A Entry', date=date.today(),
        time_in=datetime.strptime('09:00', '%H:%M').time(),
        time_out=datetime.strptime('10:00', '%H:%M').time(), total_hours=1, hourly_rate=100,
        )
    entry_b = TimeEntry(
        client=client_record, project=project_b, item='Project B Entry', date=date.today(),
        time_in=datetime.strptime('10:00', '%H:%M').time(),
        time_out=datetime.strptime('11:00', '%H:%M').time(), total_hours=1, hourly_rate=100,
        )
    cost_a = AdditionalCost(
        client=client_record, project=project_a, type=AdditionalCostType.FEES_SERVICE.value,
        item='Project A Cost', number_of_units=1, cost_per_unit=25,
        )
    cost_b = AdditionalCost(
        client=client_record, project=project_b, type=AdditionalCostType.OTHER.value,
        item='Project B Cost', number_of_units=1, cost_per_unit=35,
        )
    db.session.add_all([client_record, project_a, project_b, entry_a, entry_b, cost_a, cost_b])
    db.session.commit()

    entries = client.get(f'/get_unbilled_entries/{client_record.id}?project_id={project_a.id}')
    costs = client.get(f'/get_unbilled_additional_costs/{client_record.id}?project_id={project_a.id}')
    assert [item['id'] for item in entries.get_json()] == [entry_a.id]
    assert [item['id'] for item in costs.get_json()] == [cost_a.id]

    page = client.get('/invoices/create')
    assert page.status_code == 200
    body = page.data.decode()
    time_entries_heading = '<h5 class="mb-0">Time Entries</h5>'
    additional_costs_heading = '<h5 class="mb-0">Additional Costs</h5>'
    assert body.index(time_entries_heading) < body.index(additional_costs_heading)
    assert body.count('id="project_id"') == 1
    assert body.index('id="project_id"') < body.index(time_entries_heading)
    assert 'fetch(`/get_unbilled_entries/${clientId}?project_id=${encodeURIComponent(projectId)}`)' in body
    assert 'fetch(`/get_unbilled_additional_costs/${clientId}?project_id=${encodeURIComponent(projectId)}`)' in body

    response = client.post('/invoices/create', data={
        'client_id': client_record.id,
        'project_id': project_a.id,
        'date_issued': date.today().strftime('%Y-%m-%d'),
        'time_entries': [entry_a.id],
        'additional_costs': [cost_a.id],
        })
    assert response.status_code == 302
    assert entry_a.invoice_id is not None
    assert entry_b.invoice_id is None
    assert cost_a.is_invoiced is True
    assert cost_b.is_invoiced is False


def test_invoice_number_avoids_existing_numbers_in_other_company(client):
    company_a = CompanySettings.query.filter_by(company_name='Test Company').first()
    company_b = CompanySettings(company_name='Other Company', starting_invoice_number=1000)
    client_a = Client(company=company_a, name='First Company Client', hourly_rate=100)
    client_b = Client(company=company_b, name='Second Company Client', hourly_rate=100)
    entry = TimeEntry(
        client=client_a, item='Consulting', date=date.today(),
        time_in=datetime.strptime('09:00', '%H:%M').time(),
        time_out=datetime.strptime('10:00', '%H:%M').time(), total_hours=1, hourly_rate=100,
        )
    existing_invoice = Invoice(
        invoice_number='INV-1000', client=client_b, date_issued=date.today(),
        subtotal=100, hst_rate=0.13, hst_amount=13, total=113, status='draft',
        )
    db.session.add_all([company_b, client_a, client_b, entry, existing_invoice])
    db.session.commit()
    client.get(f'/companies/{company_a.id}/select')

    response = client.post('/invoices/create', data={
        'client_id': client_a.id,
        'date_issued': date.today().strftime('%Y-%m-%d'),
        'time_entries': [entry.id],
        }, follow_redirects=True)

    assert response.status_code == 200
    new_invoice = Invoice.query.filter_by(client_id=client_a.id).first()
    assert new_invoice is not None
    assert new_invoice.invoice_number == 'INV-1001'


def test_quote_number_avoids_existing_numbers_in_other_company(client):
    company_a = CompanySettings.query.filter_by(company_name='Test Company').first()
    company_b = CompanySettings(company_name='Other Company', starting_quote_number=1000)
    client_a = Client(company=company_a, name='First Company Client', hourly_rate=100)
    client_b = Client(company=company_b, name='Second Company Client', hourly_rate=100)
    entry = TimeEntry(
        client=client_a, item='Consulting', date=date.today(),
        time_in=datetime.strptime('09:00', '%H:%M').time(),
        time_out=datetime.strptime('10:00', '%H:%M').time(), total_hours=1, hourly_rate=100,
        )
    existing_quote = Quote(
        quote_number='QUO-1000', client=client_b, date_issued=date.today(),
        subtotal=100, hst_rate=0.13, hst_amount=13, total=113,
        status=QuoteStatus.PENDING.value,
        )
    db.session.add_all([client_a, client_b, entry, existing_quote])
    db.session.commit()
    client.get(f'/companies/{company_a.id}/select')

    response = client.post('/quotes/create', data={
        'client_id': client_a.id,
        'date_issued': date.today().strftime('%Y-%m-%d'),
        'time_entries': [entry.id],
        }, follow_redirects=True)

    assert response.status_code == 200
    new_quote = Quote.query.filter_by(client_id=client_a.id).first()
    assert new_quote is not None
    assert new_quote.quote_number == 'QUO-1001'


def test_quote_conversion_avoids_existing_invoice_numbers_in_other_company(client):
    company_a = CompanySettings.query.filter_by(company_name='Test Company').first()
    company_b = CompanySettings(company_name='Other Company', starting_invoice_number=1000)
    client_a = Client(company=company_a, name='Quote Company Client', hourly_rate=100)
    client_b = Client(company=company_b, name='Invoice Company Client', hourly_rate=100)
    quote = Quote(
        quote_number='QUO-1000', client=client_a, date_issued=date.today(),
        subtotal=100, hst_rate=0.13, hst_amount=13, total=113,
        status=QuoteStatus.ACCEPTED.value,
        )
    existing_invoice = Invoice(
        invoice_number='INV-1000', client=client_b, date_issued=date.today(),
        subtotal=100, hst_rate=0.13, hst_amount=13, total=113, status='draft',
        )
    db.session.add_all([company_b, client_a, client_b, quote, existing_invoice])
    db.session.commit()

    invoice = quote.convert_to_invoice()

    assert invoice.invoice_number == 'INV-1001'


def test_quote_view_shows_service_cost_and_tax_totals(client):
    company = CompanySettings.query.filter_by(company_name='Test Company').first()
    client_record = Client(company_id=company.id, name='Quote Totals Client', hourly_rate=100)
    entry = TimeEntry(
        client=client_record, item='Service Entry', date=date.today(),
        time_in=datetime.strptime('09:00', '%H:%M').time(),
        time_out=datetime.strptime('11:00', '%H:%M').time(), total_hours=2, hourly_rate=100,
        )
    cost = AdditionalCost(
        client=client_record, type=AdditionalCostType.OTHER.value, item='Materials',
        number_of_units=3, cost_per_unit=25,
        )
    quote = Quote(
        quote_number='QUO-1000', client=client_record, date_issued=date.today(),
        date_valid_until=date.today() + timedelta(days=30), subtotal=275,
        hst_rate=0.13, hst_amount=35.75, total=310.75,
        status=QuoteStatus.PENDING.value,
        )
    db.session.add_all([client_record, entry, cost, quote])
    db.session.commit()
    entry.quote_id = quote.id
    cost.quote_id = quote.id
    db.session.commit()

    response = client.get(f'/quotes/{quote.id}')

    assert response.status_code == 200
    body = response.data.decode()
    assert 'Service Subtotal:' in body
    assert 'Additional Costs Subtotal:' in body
    assert 'Total Invoice Cost (Before Tax):' in body
    assert 'HST (13%):' in body
    assert 'Total Invoice Cost:' in body
    assert body.index('Additional Costs') < body.index('Total Invoice Cost (Before Tax):')
    assert '$200.00' in body
    assert '$75.00' in body
    assert '$275.00' in body
    assert '$35.75' in body
    assert '$310.75' in body


def test_invoice_view_shows_service_cost_and_tax_totals(client):
    company = CompanySettings.query.filter_by(company_name='Test Company').first()
    client_record = Client(company_id=company.id, name='Invoice Totals Client', hourly_rate=100)
    entry = TimeEntry(
        client=client_record, item='Service Entry', date=date.today(),
        time_in=datetime.strptime('09:00', '%H:%M').time(),
        time_out=datetime.strptime('11:00', '%H:%M').time(), total_hours=2, hourly_rate=100,
        )
    cost = AdditionalCost(
        client=client_record, type=AdditionalCostType.OTHER.value, item='Materials',
        number_of_units=3, cost_per_unit=25, is_invoiced=True,
        )
    invoice = Invoice(
        invoice_number='INV-1000', client=client_record, date_issued=date.today(),
        date_due=date.today() + timedelta(days=30), subtotal=275,
        hst_rate=0.13, hst_amount=35.75, total=310.75, status='draft',
        )
    db.session.add_all([client_record, entry, cost, invoice])
    db.session.commit()
    entry.invoice_id = invoice.id
    cost.invoice_id = invoice.id
    db.session.commit()

    response = client.get(f'/invoices/{invoice.id}')

    assert response.status_code == 200
    body = response.data.decode()
    assert 'Service Subtotal:' in body
    assert 'Additional Costs Subtotal:' in body
    assert 'Total Invoice Cost (Before Tax):' in body
    assert 'HST (13%):' in body
    assert 'Total Invoice Cost:' in body
    assert body.index('Additional Costs') < body.index('Total Invoice Cost (Before Tax):')
    assert '$200.00' in body
    assert '$75.00' in body
    assert '$275.00' in body
    assert '$35.75' in body
    assert '$310.75' in body


def test_additional_costs_filter_by_project_without_time_filters(client):
    company = CompanySettings.query.filter_by(company_name='Test Company').first()
    client_record = Client(company_id=company.id, name='Additional Cost Client', hourly_rate=100)
    project_a = Project(client=client_record, name='Project A')
    project_b = Project(client=client_record, name='Project B')
    cost_a = AdditionalCost(
        client=client_record, project=project_a, type=AdditionalCostType.FEES_SERVICE.value,
        item='Project A Cost', number_of_units=1, cost_per_unit=25,
        )
    cost_b = AdditionalCost(
        client=client_record, project=project_b, type=AdditionalCostType.OTHER.value,
        item='Project B Cost', number_of_units=1, cost_per_unit=35,
        )
    db.session.add_all([client_record, project_a, project_b, cost_a, cost_b])
    db.session.commit()

    response = client.get(
        f'/additional_costs?client_id={client_record.id}&project_id={project_a.id}'
        )

    assert response.status_code == 200
    body = response.data.decode()
    assert 'Project A Cost' in body
    assert 'Project B Cost' not in body
    assert 'name="project_id"' in body
    assert 'name="date_from"' not in body
    assert 'name="date_to"' not in body


def test_edit_invoice_can_replace_time_entries_and_additional_costs(client):
    company = CompanySettings.query.filter_by(company_name='Test Company').first()
    client_record = Client(company_id=company.id, name='Editable Invoice Client', hourly_rate=100)
    current_entry = TimeEntry(
        client=client_record, item='Current Service', date=date.today(),
        time_in=datetime.strptime('09:00', '%H:%M').time(),
        time_out=datetime.strptime('10:00', '%H:%M').time(), total_hours=1, hourly_rate=100,
        )
    available_entry = TimeEntry(
        client=client_record, item='New Service', date=date.today(),
        time_in=datetime.strptime('10:00', '%H:%M').time(),
        time_out=datetime.strptime('12:00', '%H:%M').time(), total_hours=2, hourly_rate=100,
        )
    current_cost = AdditionalCost(
        client=client_record, type=AdditionalCostType.OTHER.value, item='Current Cost',
        number_of_units=1, cost_per_unit=25, is_invoiced=True,
        )
    available_cost = AdditionalCost(
        client=client_record, type=AdditionalCostType.MATERIALS_DIRECT.value, item='New Cost',
        number_of_units=2, cost_per_unit=30, apply_hst=True,
        )
    invoice = Invoice(
        invoice_number='INV-EDIT-1000', client=client_record, date_issued=date.today(),
        date_due=date.today() + timedelta(days=30), subtotal=125, hst_rate=0.13,
        hst_amount=16.25, total=141.25, status='draft',
        )
    db.session.add_all([client_record, current_entry, available_entry, current_cost, available_cost, invoice])
    db.session.commit()
    current_entry.invoice_id = invoice.id
    current_cost.invoice_id = invoice.id
    db.session.commit()

    response = client.get(f'/invoices/{invoice.id}/edit')
    assert response.status_code == 200
    body = response.data.decode()
    assert 'Edit Invoice' in body
    assert 'Current Service' in body
    assert 'New Service' in body
    assert 'Current Cost' in body
    assert 'New Cost' in body

    response = client.post(f'/invoices/{invoice.id}/edit', data={
        'time_entries': [available_entry.id],
        'additional_costs': [available_cost.id],
        }, follow_redirects=True)

    assert response.status_code == 200
    db.session.refresh(invoice)
    db.session.refresh(current_entry)
    db.session.refresh(available_entry)
    db.session.refresh(current_cost)
    db.session.refresh(available_cost)
    assert current_entry.invoice_id is None
    assert available_entry.invoice_id == invoice.id
    assert current_cost.invoice_id is None
    assert current_cost.is_invoiced is False
    assert available_cost.invoice_id == invoice.id
    assert available_cost.is_invoiced is True
    assert invoice.subtotal == 260
    assert invoice.hst_amount == 33.8
    assert invoice.total == 293.8


def test_deleting_invoice_makes_additional_costs_available_again(client):
    company = CompanySettings.query.filter_by(company_name='Test Company').first()
    client_record = Client(company_id=company.id, name='Deleted Invoice Client', hourly_rate=100)
    cost = AdditionalCost(
        client=client_record, type=AdditionalCostType.OTHER.value, item='Rebillable Cost',
        number_of_units=2, cost_per_unit=25, is_invoiced=True,
        )
    invoice = Invoice(
        invoice_number='INV-DELETE-1000', client=client_record, date_issued=date.today(),
        subtotal=50, hst_rate=0.13, hst_amount=0, total=50, status='draft',
        )
    db.session.add_all([client_record, cost, invoice])
    db.session.commit()
    cost.invoice_id = invoice.id
    db.session.commit()

    response = client.post(f'/invoices/{invoice.id}/delete')

    assert response.status_code == 302
    db.session.refresh(cost)
    assert cost.invoice_id is None
    assert cost.is_invoiced is False
    available_costs = client.get(f'/get_unbilled_additional_costs/{client_record.id}').get_json()
    assert [item['id'] for item in available_costs] == [cost.id]


def test_paid_invoice_cannot_edit_items(client):
    company = CompanySettings.query.filter_by(company_name='Test Company').first()
    client_record = Client(company_id=company.id, name='Paid Invoice Client', hourly_rate=100)
    current_entry = TimeEntry(
        client=client_record, item='Paid Service', date=date.today(),
        time_in=datetime.strptime('09:00', '%H:%M').time(),
        time_out=datetime.strptime('10:00', '%H:%M').time(), total_hours=1, hourly_rate=100,
        )
    available_entry = TimeEntry(
        client=client_record, item='Blocked Service', date=date.today(),
        time_in=datetime.strptime('10:00', '%H:%M').time(),
        time_out=datetime.strptime('11:00', '%H:%M').time(), total_hours=1, hourly_rate=100,
        )
    invoice = Invoice(
        invoice_number='INV-PAID-1000', client=client_record, date_issued=date.today(),
        date_due=date.today() + timedelta(days=30), subtotal=100, hst_rate=0.13,
        hst_amount=13, total=113, status='paid',
        )
    db.session.add_all([client_record, current_entry, available_entry, invoice])
    db.session.commit()
    current_entry.invoice_id = invoice.id
    db.session.commit()

    response = client.get(f'/invoices/{invoice.id}/edit')
    assert response.status_code == 302
    assert response.headers['Location'].endswith(f'/invoices/{invoice.id}')

    response = client.post(f'/invoices/{invoice.id}/edit', data={
        'time_entries': [available_entry.id],
        }, follow_redirects=True)

    assert response.status_code == 200
    assert b'Paid invoices cannot be edited.' in response.data
    db.session.refresh(current_entry)
    db.session.refresh(available_entry)
    assert current_entry.invoice_id == invoice.id
    assert available_entry.invoice_id is None


def test_additional_cost_apply_hst_form_default_unchecked(client):
    """Verify that the apply_hst checkbox on add additional cost form is unchecked by default."""
    response = client.get('/additional-costs/add')
    assert response.status_code == 200
    body = response.data.decode()
    assert 'name="apply_hst"' in body
    assert 'Apply HST' in body
    # The checkbox should not be checked by default
    assert 'name="apply_hst" checked' not in body


def test_add_additional_cost_apply_hst_in_database(client):
    """Verify that apply_hst flag is saved to additional_cost table according to checkbox state."""
    company = CompanySettings.query.filter_by(company_name='Test Company').first()
    client_record = Client(company_id=company.id, name='HST Client', hourly_rate=100)
    db.session.add(client_record)
    db.session.commit()

    # 1. Add cost without checking apply_hst
    res_unchecked = client.post('/additional-costs/add', data={
        'client_id': client_record.id,
        'type': AdditionalCostType.MATERIALS_DIRECT.value,
        'item': 'Unchecked Cost Item',
        'number_of_units': 1,
        'cost_per_unit': 45.0,
        }, follow_redirects=True)
    assert res_unchecked.status_code == 200

    cost_unchecked = AdditionalCost.query.filter_by(item='Unchecked Cost Item').first()
    assert cost_unchecked is not None
    assert cost_unchecked.apply_hst is False

    # 2. Add cost with checking apply_hst
    res_checked = client.post('/additional-costs/add', data={
        'client_id': client_record.id,
        'type': AdditionalCostType.FEES_SERVICE.value,
        'item': 'Checked Cost Item',
        'number_of_units': 2,
        'cost_per_unit': 50.0,
        'apply_hst': '1',
        }, follow_redirects=True)
    assert res_checked.status_code == 200

    cost_checked = AdditionalCost.query.filter_by(item='Checked Cost Item').first()
    assert cost_checked is not None
    assert cost_checked.apply_hst is True

    # 3. Edit unchecked cost to check apply_hst
    res_edit = client.post(f'/additional-costs/{cost_unchecked.id}/edit', data={
        'client_id': client_record.id,
        'type': AdditionalCostType.MATERIALS_DIRECT.value,
        'item': 'Unchecked Cost Item',
        'number_of_units': 1,
        'cost_per_unit': 45.0,
        'apply_hst': '1',
        }, follow_redirects=True)
    assert res_edit.status_code == 200
    db.session.refresh(cost_unchecked)
    assert cost_unchecked.apply_hst is True


def test_invoice_calculation_with_checked_and_unchecked_additional_costs(client):
    """When calculating cost on invoice, only additional costs with apply_hst=True have HST applied."""
    company = CompanySettings.query.filter_by(company_name='Test Company').first()
    client_record = Client(company_id=company.id, name='Invoice HST Client', hourly_rate=100)

    # Time entry: 1 hr * $100 = $100 (always taxable)
    entry = TimeEntry(
        client=client_record, item='Consulting', date=date.today(),
        time_in=datetime.strptime('09:00', '%H:%M').time(),
        time_out=datetime.strptime('10:00', '%H:%M').time(),
        total_hours=1, hourly_rate=100,
        )
    # Cost 1: unchecked, $50
    cost_no_tax = AdditionalCost(
        client=client_record, type=AdditionalCostType.MATERIALS_DIRECT.value,
        item='Non-Taxable Materials', number_of_units=1, cost_per_unit=50.0,
        apply_hst=False,
        )
    # Cost 2: checked, $50
    cost_with_tax = AdditionalCost(
        client=client_record, type=AdditionalCostType.FEES_SERVICE.value,
        item='Taxable Fees', number_of_units=1, cost_per_unit=50.0,
        apply_hst=True,
        )
    db.session.add_all([client_record, entry, cost_no_tax, cost_with_tax])
    db.session.commit()

    res = client.post('/invoices/create', data={
        'client_id': client_record.id,
        'date_issued': date.today().strftime('%Y-%m-%d'),
        'time_entries': [entry.id],
        'additional_costs': [cost_no_tax.id, cost_with_tax.id],
        }, follow_redirects=True)
    assert res.status_code == 200

    invoice = Invoice.query.first()
    assert invoice is not None
    # Subtotal is sum of all items: 100 + 50 + 50 = 200.00
    assert invoice.subtotal == 200.0
    # HST applies only to entry (100) and cost_with_tax (50): 150 * 0.13 = 19.50
    assert invoice.hst_amount == 19.5
    # Total is subtotal + hst_amount: 200.00 + 19.50 = 219.50
    assert invoice.total == 219.5


def test_edit_invoice_calculation_with_checked_and_unchecked_costs(client):
    """When editing an invoice, verify that HST is only calculated for checked additional costs."""
    company = CompanySettings.query.filter_by(company_name='Test Company').first()
    client_record = Client(company_id=company.id, name='Edit Invoice HST Client', hourly_rate=100)

    entry = TimeEntry(
        client=client_record, item='Service', date=date.today(),
        time_in=datetime.strptime('09:00', '%H:%M').time(),
        time_out=datetime.strptime('10:00', '%H:%M').time(),
        total_hours=1, hourly_rate=100,
        )
    cost_unchecked = AdditionalCost(
        client=client_record, type=AdditionalCostType.MATERIALS_DIRECT.value,
        item='Unchecked Cost', number_of_units=1, cost_per_unit=50.0,
        apply_hst=False,
        )
    cost_checked = AdditionalCost(
        client=client_record, type=AdditionalCostType.FEES_SERVICE.value,
        item='Checked Cost', number_of_units=1, cost_per_unit=50.0,
        apply_hst=True,
        )
    invoice = Invoice(
        invoice_number='INV-HST-1000', client=client_record, date_issued=date.today(),
        date_due=date.today() + timedelta(days=30), subtotal=100, hst_rate=0.13,
        hst_amount=13, total=113, status='draft',
        )
    db.session.add_all([client_record, entry, cost_unchecked, cost_checked, invoice])
    db.session.commit()
    entry.invoice_id = invoice.id
    db.session.commit()

    # Edit invoice to include only cost_unchecked (no HST on cost)
    res = client.post(f'/invoices/{invoice.id}/edit', data={
        'time_entries': [entry.id],
        'additional_costs': [cost_unchecked.id],
        }, follow_redirects=True)
    assert res.status_code == 200
    db.session.refresh(invoice)
    # subtotal = 100 + 50 = 150
    assert invoice.subtotal == 150.0
    # taxable = 100 (only entry), hst = 100 * 0.13 = 13.0
    assert invoice.hst_amount == 13.0
    assert invoice.total == 163.0

    # Now edit invoice to include both costs
    res = client.post(f'/invoices/{invoice.id}/edit', data={
        'time_entries': [entry.id],
        'additional_costs': [cost_unchecked.id, cost_checked.id],
        }, follow_redirects=True)
    assert res.status_code == 200
    db.session.refresh(invoice)
    # subtotal = 100 + 50 + 50 = 200
    assert invoice.subtotal == 200.0
    # taxable = 100 + 50 = 150, hst = 150 * 0.13 = 19.5
    assert invoice.hst_amount == 19.5
    assert invoice.total == 219.5


def test_additional_costs_list_view(client):
    """Verify that /additional_costs and /additional-costs render properly without error."""
    company = CompanySettings.query.filter_by(company_name='Test Company').first()
    client_record = Client(company_id=company.id, name='List Cost Client', hourly_rate=100)
    cost = AdditionalCost(
        client=client_record, type=AdditionalCostType.MATERIALS_DIRECT.value,
        item='Test Listing Cost', number_of_units=3, cost_per_unit=25.0,
        apply_hst=False,
    )
    db.session.add_all([client_record, cost])
    db.session.commit()

    res1 = client.get('/additional-costs')
    assert res1.status_code == 200
    assert 'Test Listing Cost' in res1.data.decode()

    res2 = client.get('/additional_costs')
    assert res2.status_code == 200
    assert 'Test Listing Cost' in res2.data.decode()
