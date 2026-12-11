import uuid
from app import db
from datetime import datetime, timedelta
from enum import Enum


def _default_company_id():
    """Use the selected company for clients created outside a route as well."""
    try:
        from flask import has_app_context, has_request_context, session
        if not has_app_context():
            return None
        if has_request_context():
            company_id = session.get('company_id')
            if company_id:
                return company_id
        company = CompanySettings.query.order_by(CompanySettings.created_at).first()
        return company.id if company else None
    except (ImportError, RuntimeError):
        return None


class TaskStatus(Enum):
    TODO = "todo"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    ARCHIVED = "archived"


class QuoteStatus(Enum):
    PENDING = "pending"
    SENT = "sent"
    ACCEPTED = "accepted"
    INVOICED = "invoiced"
    REJECTED = "rejected"


class AdditionalCostType(Enum):
    FEES_SERVICE = "Fees Service"
    REIMBURSABLE = "Reimbursable"
    MATERIALS_DIRECT = "Materials & Direct"
    PASS_THROUGH = "Pass-Through"
    SURCHARGES = "Surcharges"
    OTHER = "Other"


class HourlyRate(db.Model):
    id = db.Column(db.String(36), primary_key=True, default=lambda:str(uuid.uuid4()))
    client_id = db.Column(db.String(36), db.ForeignKey('client.id'), nullable=False)
    name = db.Column(db.String(100), nullable=False)  # Name/description of the rate
    rate = db.Column(db.Float, nullable=False)
    is_default = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def __repr__(self):
        return f'<HourlyRate {self.name}: ${self.rate} for client {self.client_id}>'


class Client(db.Model):
    id = db.Column(db.String(36), primary_key=True, default=lambda:str(uuid.uuid4()))
    company_id = db.Column(db.String(36), db.ForeignKey('company_settings.id'), nullable=True,
                           default=_default_company_id, index=True)
    company = db.relationship('CompanySettings', backref=db.backref('clients', lazy=True))
    name = db.Column(db.String(100), nullable=False)
    address = db.Column(db.Text, nullable=True)
    city = db.Column(db.String(50), nullable=True)
    province = db.Column(db.String(50), nullable=True)
    postal_code = db.Column(db.String(20), nullable=True)
    phone = db.Column(db.String(20), nullable=True)
    email = db.Column(db.String(100), nullable=True)
    contact_person = db.Column(db.String(100), nullable=True)
    hourly_rate = db.Column(db.Float, nullable=False, default=0.0)  # Kept for backward compatibility
    time_entries = db.relationship('TimeEntry', backref='client', lazy=True, cascade="all, delete-orphan")
    invoices = db.relationship('Invoice', backref='client', lazy=True, cascade="all, delete-orphan")
    hourly_rates = db.relationship('HourlyRate', backref='client', lazy=True, cascade="all, delete-orphan")
    projects = db.relationship('Project', backref='client', lazy=True, cascade="all, delete-orphan")
    additional_costs = db.relationship('AdditionalCost', backref='client', lazy=True, cascade="all, delete-orphan")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def __repr__(self):
        return f'<Client {self.name}>'

    def get_default_rate(self):
        # First try to get a rate marked as default
        default_rate = HourlyRate.query.filter_by(client_id=self.id, is_default=True).first()
        if default_rate:
            return default_rate.rate

        # If no default rate is set, use the legacy hourly_rate field
        return self.hourly_rate


class TimeEntry(db.Model):
    id = db.Column(db.String(36), primary_key=True, default=lambda:str(uuid.uuid4()))
    client_id = db.Column(db.String(36), db.ForeignKey('client.id'), nullable=False)
    location = db.Column(db.String(100), nullable=True)
    item = db.Column(db.String(100), nullable=False)  # Task or service provided
    task_id = db.Column(db.String(36), db.ForeignKey('task.id'), nullable=True)  # Link to a task if applicable
    project_id = db.Column(db.String(36), db.ForeignKey('project.id'), nullable=True)
    date = db.Column(db.Date, nullable=False)
    entry_mode = db.Column(db.String(10), default='time')  # 'time' or 'manual'
    time_in = db.Column(db.Time, nullable=False)
    time_out = db.Column(db.Time, nullable=False)
    total_hours = db.Column(db.Float, nullable=False)  # Stored for quick access
    hourly_rate = db.Column(db.Float, nullable=False)  # Store the rate at the time of entry
    timer_status = db.Column(db.String(10), nullable=False, default='stopped')
    timer_elapsed_seconds = db.Column(db.Integer, nullable=False, default=0)
    timer_started_at = db.Column(db.DateTime, nullable=True)
    invoice_id = db.Column(db.String(36), db.ForeignKey('invoice.id'), nullable=True)
    quote_id = db.Column(db.String(36), db.ForeignKey('quote.id'), nullable=True)  # Link to a quote if applicable
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


    def __repr__(self):
        return f'<TimeEntry {self.id}: {self.item} for {self.client_id} on {self.date}>'


class Project(db.Model):
    id = db.Column(db.String(36), primary_key=True, default=lambda:str(uuid.uuid4()))
    client_id = db.Column(db.String(36), db.ForeignKey('client.id'), nullable=False, index=True)
    name = db.Column(db.String(200), nullable=True)
    description = db.Column(db.Text, nullable=True)
    start_date = db.Column(db.DateTime, nullable=True)
    end_date = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

    time_entries = db.relationship('TimeEntry', backref='project', lazy=True)
    tasks = db.relationship('Task', backref='project', lazy=True)
    quotes = db.relationship('Quote', backref='project', lazy=True)
    calendar_events = db.relationship('CalendarEvent', backref='project', lazy=True)
    additional_costs = db.relationship('AdditionalCost', backref='project', lazy=True)

    def __repr__(self):
        return f'<Project {self.name or self.id} for {self.client_id}>'


class AdditionalCost(db.Model):
    id = db.Column(db.String(36), primary_key=True, default=lambda:str(uuid.uuid4()))
    client_id = db.Column(db.String(36), db.ForeignKey('client.id'), nullable=False, index=True)
    project_id = db.Column(db.String(36), db.ForeignKey('project.id'), nullable=True, index=True)
    type = db.Column(db.String(50), nullable=False, default=AdditionalCostType.OTHER.value)
    item = db.Column(db.String(200), nullable=False)
    number_of_units = db.Column(db.Integer, nullable=False, default=1)
    cost_per_unit = db.Column(db.Float, nullable=False, default=0.0)
    apply_hst = db.Column(db.Boolean, nullable=False, default=False)
    is_invoiced = db.Column(db.Boolean, nullable=False, default=False)
    invoice_id = db.Column(db.String(36), db.ForeignKey('invoice.id'), nullable=True, index=True)
    quote_id = db.Column(db.String(36), db.ForeignKey('quote.id'), nullable=True, index=True)
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

    invoice = db.relationship('Invoice', backref=db.backref('additional_costs', lazy=True))
    quote = db.relationship('Quote', backref=db.backref('additional_costs', lazy=True))

    @property
    def total(self):
        return (self.number_of_units or 0) * (self.cost_per_unit or 0.0)

    def __repr__(self):
        return f'<AdditionalCost {self.item} for {self.client_id}>'


class Invoice(db.Model):
    id = db.Column(db.String(36), primary_key=True, default=lambda:str(uuid.uuid4()))
    invoice_number = db.Column(db.String(20), nullable=False, unique=True)
    client_id = db.Column(db.String(36), db.ForeignKey('client.id'), nullable=False)
    date_issued = db.Column(db.Date, nullable=False, default=datetime.utcnow().date)
    date_due = db.Column(db.Date, nullable=True)
    subtotal = db.Column(db.Float, nullable=False, default=0.0)
    hst_rate = db.Column(db.Float, nullable=False, default=0.13)  # 13% is typical HST rate
    hst_amount = db.Column(db.Float, nullable=False, default=0.0)
    total = db.Column(db.Float, nullable=False, default=0.0)
    status = db.Column(db.String(20), nullable=False, default='draft')  # draft, sent, paid
    notes = db.Column(db.Text, nullable=True)
    time_entries = db.relationship('TimeEntry', backref='invoice', lazy=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def __repr__(self):
        return f'<Invoice {self.invoice_number} for {self.client_id}>'


class Task(db.Model):
    id = db.Column(db.String(36), primary_key=True, default=lambda:str(uuid.uuid4()))
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=True)
    client_id = db.Column(db.String(36), db.ForeignKey('client.id'), nullable=False)
    project_id = db.Column(db.String(36), db.ForeignKey('project.id'), nullable=True)
    status = db.Column(db.String(20), nullable=False, default=TaskStatus.TODO.value)
    priority = db.Column(db.Integer, nullable=False, default=0)  # 0=low, 1=medium, 2=high
    due_date = db.Column(db.Date, nullable=True)
    estimated_hours = db.Column(db.Float, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Add relationships
    client = db.relationship('Client', backref=db.backref('tasks', lazy=True, cascade="all, delete-orphan"))
    time_entries = db.relationship('TimeEntry', backref='task', lazy=True)

    def __repr__(self):
        return f'<Task {self.id}: {self.title}>'


def get_next_invoice_number(starting_num=1000, company_id=None):
    invoices = Invoice.query
    if company_id is not None:
        invoices = invoices.join(Client, Invoice.client_id == Client.id).filter(
            Client.company_id == company_id
            )

    max_num = starting_num - 1
    for invoice in invoices.all():
        try:
            num = int(invoice.invoice_number.split('-')[-1])
            if num > max_num:
                max_num = num
        except (ValueError, IndexError):
            pass

    next_num = max(starting_num, max_num + 1)
    while Invoice.query.filter_by(invoice_number=f'INV-{next_num}').first() is not None:
        next_num += 1
    return f'INV-{next_num}'


class Quote(db.Model):
    id = db.Column(db.String(36), primary_key=True, default=lambda:str(uuid.uuid4()))
    quote_number = db.Column(db.String(20), nullable=False, unique=True)
    client_id = db.Column(db.String(36), db.ForeignKey('client.id'), nullable=False)
    project_id = db.Column(db.String(36), db.ForeignKey('project.id'), nullable=True)
    date_issued = db.Column(db.Date, nullable=False, default=datetime.utcnow().date)
    date_valid_until = db.Column(db.Date, nullable=True)
    subtotal = db.Column(db.Float, nullable=False, default=0.0)
    hst_rate = db.Column(db.Float, nullable=False, default=0.13)  # 13% is typical HST rate
    hst_amount = db.Column(db.Float, nullable=False, default=0.0)
    total = db.Column(db.Float, nullable=False, default=0.0)
    status = db.Column(db.String(20), nullable=False, default=QuoteStatus.PENDING.value)
    notes = db.Column(db.Text, nullable=True)
    invoice_id = db.Column(db.String(36), db.ForeignKey('invoice.id'), nullable=True)  # Link to invoice if converted
    time_entries = db.relationship('TimeEntry', backref='quote', lazy=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Add relationship to client
    client = db.relationship('Client', backref=db.backref('quotes', lazy=True, cascade="all, delete-orphan"))
    # Add relationship to invoice if converted
    invoice = db.relationship('Invoice', backref=db.backref('quote', uselist=False), lazy=True)

    def __repr__(self):
        return f'<Quote {self.quote_number} for {self.client_id}>'

    def convert_to_invoice(self):
        """Convert this quote to an invoice"""
        from app import db

        company = CompanySettings.query.filter_by(id=self.client.company_id).first()
        starting_num = company.starting_invoice_number if company and company.starting_invoice_number else 1000
        invoice_number = get_next_invoice_number(starting_num, self.client.company_id)

        # Create a new invoice based on this quote
        invoice = Invoice(
            invoice_number=invoice_number,
            client_id=self.client_id,
            date_issued=datetime.utcnow().date(),
            date_due=datetime.utcnow().date() + timedelta(days=30),
            subtotal=self.subtotal,
            hst_rate=self.hst_rate,
            hst_amount=self.hst_amount,
            total=self.total,
            status='draft',
            notes=self.notes
            )

        db.session.add(invoice)
        db.session.flush()  # Get the invoice ID

        # Link the quote to the invoice
        self.invoice_id = invoice.id
        self.status = QuoteStatus.INVOICED.value

        # Link the time entries to the invoice
        for entry in self.time_entries:
            entry.invoice_id = invoice.id

        for cost in self.additional_costs:
            cost.invoice_id = invoice.id
            cost.is_invoiced = True

        db.session.commit()
        return invoice


def get_next_quote_number(starting_num=1000, company_id=None):
    quotes = Quote.query
    if company_id is not None:
        quotes = quotes.join(Client, Quote.client_id == Client.id).filter(
            Client.company_id == company_id
            )

    max_num = starting_num - 1
    for quote in quotes.all():
        try:
            num = int(quote.quote_number.split('-')[-1])
            if num > max_num:
                max_num = num
        except (ValueError, IndexError):
            pass

    next_num = max(starting_num, max_num + 1)
    while Quote.query.filter_by(quote_number=f'QUO-{next_num}').first() is not None:
        next_num += 1
    return f'QUO-{next_num}'


class CompanySettings(db.Model):
    id = db.Column(db.String(36), primary_key=True, default=lambda:str(uuid.uuid4()))
    company_name = db.Column(db.String(100), nullable=False)
    address = db.Column(db.Text, nullable=True)
    city = db.Column(db.String(50), nullable=True)
    province = db.Column(db.String(50), nullable=True)
    postal_code = db.Column(db.String(20), nullable=True)
    phone = db.Column(db.String(20), nullable=True)
    email = db.Column(db.String(100), nullable=True)
    etransfer_email = db.Column(db.String(100), nullable=True)
    website = db.Column(db.String(100), nullable=True)
    tax_number = db.Column(db.String(50), nullable=True)  # For HST/GST number
    default_hst_rate = db.Column(db.Float, nullable=False, default=0.13)
    starting_invoice_number = db.Column(db.Integer, nullable=False, default=1000)
    starting_quote_number = db.Column(db.Integer, nullable=False, default=1000)
    theme = db.Column(db.String(20), nullable=False, default='outlook')  # Theme: outlook, nord, dracula
    logo_filename = db.Column(db.String(255), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def __repr__(self):
        return f'<CompanySettings {self.company_name}>'


class CalendarEvent(db.Model):
    id = db.Column(db.String(36), primary_key=True, default=lambda:str(uuid.uuid4()))
    title = db.Column(db.String(200), nullable=False)
    location = db.Column(db.String(200), nullable=True)
    all_day = db.Column(db.Boolean, default=False)
    start_time = db.Column(db.DateTime, nullable=False)
    end_time = db.Column(db.DateTime, nullable=False)
    client_id = db.Column(db.String(36), db.ForeignKey('client.id'), nullable=False)
    task_id = db.Column(db.String(36), db.ForeignKey('task.id'), nullable=True)
    project_id = db.Column(db.String(36), db.ForeignKey('project.id'), nullable=True)
    is_billable = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    client = db.relationship('Client', backref=db.backref('calendar_events', lazy=True, cascade="all, delete-orphan"))
    task = db.relationship('Task', backref=db.backref('calendar_events', lazy=True))

    def __repr__(self):
        return f'<CalendarEvent {self.id}: {self.title}>'
