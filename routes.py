from flask import render_template, request, redirect, url_for, flash, jsonify, send_file, abort, session
from sqlalchemy import func, desc
from app import app, db
from models import Client, TimeEntry, Invoice, CompanySettings, Task, TaskStatus, HourlyRate, Quote, QuoteStatus, CalendarEvent
from utils import generate_invoice_pdf, generate_quote_pdf, calculate_hours
from datetime import datetime, date, timedelta
import os
import io

def get_current_company():
    company_id = session.get('company_id')
    if company_id:
        company = CompanySettings.query.get(company_id)
        if company:
            return company
    company = CompanySettings.query.first()
    if company:
        session['company_id'] = company.id
        return company
    return None

# Add utility function for template context
@app.context_processor
def utility_processor():
    def current_year():
        return datetime.now().year
    return dict(current_year=current_year)

# Task routes
@app.route('/tasks')
def tasks():
    # Get filter parameters
    client_id = request.args.get('client_id')
    status = request.args.get('status')
    priority = request.args.get('priority', type=int)

    # Base query
    query = Task.query

    # Apply filters
    if client_id:
        query = query.filter_by(client_id=client_id)
    if status:
        query = query.filter_by(status=status)
    if priority is not None:  # Check for None since priority can be 0 (low)
        query = query.filter_by(priority=priority)

    # Order by priority (high to low) and due date (oldest first)
    tasks = query.order_by(Task.priority.desc(), Task.due_date).all()
    clients = Client.query.order_by(Client.name).all()

    return render_template('tasks.html', 
                          tasks=tasks,
                          clients=clients,
                          selected_client_id=client_id,
                          status=status,
                          priority=priority)

@app.route('/tasks/add', methods=['GET', 'POST'])
def add_task():
    if request.method == 'POST':
        # Extract data from form
        title = request.form.get('title')
        client_id = request.form.get('client_id')
        description = request.form.get('description')
        status = request.form.get('status')
        priority = int(request.form.get('priority'))
        due_date_str = request.form.get('due_date')
        estimated_hours = request.form.get('estimated_hours')

        # Parse due date if provided
        due_date = None
        if due_date_str:
            due_date = datetime.strptime(due_date_str, '%Y-%m-%d').date()

        # Parse estimated hours if provided
        est_hours = None
        if estimated_hours:
            est_hours = float(estimated_hours)

        # Create new task
        new_task = Task(
            title=title,
            client_id=client_id,
            description=description,
            status=status,
            priority=priority,
            due_date=due_date,
            estimated_hours=est_hours
        )

        db.session.add(new_task)
        db.session.commit()

        flash('Task added successfully!', 'success')
        return redirect(url_for('tasks'))

    # GET request - show the form
    clients = Client.query.order_by(Client.name).all()
    return render_template('add_task.html', clients=clients)

@app.route('/tasks/<string:task_id>/edit', methods=['GET', 'POST'])
def edit_task(task_id):
    task = Task.query.get_or_404(task_id)

    if request.method == 'POST':
        # Extract data from form
        task.title = request.form.get('title')
        task.client_id = request.form.get('client_id')
        task.description = request.form.get('description')
        task.status = request.form.get('status')
        task.priority = int(request.form.get('priority'))

        due_date_str = request.form.get('due_date')
        if due_date_str:
            task.due_date = datetime.strptime(due_date_str, '%Y-%m-%d').date()
        else:
            task.due_date = None

        estimated_hours = request.form.get('estimated_hours')
        if estimated_hours:
            task.estimated_hours = float(estimated_hours)
        else:
            task.estimated_hours = None

        db.session.commit()

        flash('Task updated successfully!', 'success')
        return redirect(url_for('tasks'))

    # GET request - show the form with task data
    clients = Client.query.order_by(Client.name).all()
    return render_template('edit_task.html', task=task, clients=clients)

@app.route('/tasks/<string:task_id>/delete', methods=['POST'])
def delete_task(task_id):
    task = Task.query.get_or_404(task_id)

    db.session.delete(task)
    db.session.commit()

    flash('Task deleted successfully!', 'success')
    return redirect(url_for('tasks'))

@app.route('/timer/task/<string:task_id>')
def timer_with_task(task_id):
    task = Task.query.get_or_404(task_id)
    clients = Client.query.all()
    today = date.today()

    # Pre-fill the timer form with task information
    return render_template('timer.html', 
                          clients=clients, 
                          selected_client_id=task.client_id,
                          item=task.title,
                          task_id=task.id,
                          today=today)

# Default start page: Company listing and creation
@app.route('/')
@app.route('/companies', methods=['GET', 'POST'])
def companies():
    if request.method == 'POST':
        try:
            company_name = request.form.get('company_name')
            if not company_name or not company_name.strip():
                flash('Company name is required.', 'danger')
                return redirect(url_for('companies'))

            address = request.form.get('address')
            city = request.form.get('city')
            province = request.form.get('province')
            postal_code = request.form.get('postal_code')
            phone = request.form.get('phone')
            email = request.form.get('email')
            etransfer_email = request.form.get('etransfer_email')
            website = request.form.get('website')
            tax_number = request.form.get('tax_number')

            hst_rate_str = request.form.get('default_hst_rate', '13')
            try:
                hst_rate_val = float(hst_rate_str)
                if hst_rate_val > 1.0:
                    default_hst_rate = hst_rate_val / 100.0
                else:
                    default_hst_rate = hst_rate_val
            except ValueError:
                default_hst_rate = 0.13

            starting_invoice_number = int(request.form.get('starting_invoice_number', 1000))
            starting_quote_number = int(request.form.get('starting_quote_number', 1000))
            if starting_invoice_number < 1000:
                starting_invoice_number = 1000
            if starting_quote_number < 1000:
                starting_quote_number = 1000

            theme = request.form.get('theme', 'nord')

            new_company = CompanySettings(
                company_name=company_name.strip(),
                address=address,
                city=city,
                province=province,
                postal_code=postal_code,
                phone=phone,
                email=email,
                etransfer_email=etransfer_email,
                website=website,
                tax_number=tax_number,
                default_hst_rate=default_hst_rate,
                starting_invoice_number=starting_invoice_number,
                starting_quote_number=starting_quote_number,
                theme=theme
            )
            db.session.add(new_company)
            db.session.commit()

            session['company_id'] = new_company.id
            flash(f'Company "{new_company.company_name}" created successfully!', 'success')
            return redirect(url_for('dashboard'))
        except Exception as e:
            db.session.rollback()
            flash(f'Error creating company: {str(e)}', 'danger')
            return redirect(url_for('companies'))

    all_companies = CompanySettings.query.order_by(CompanySettings.company_name).all()
    selected_company_id = session.get('company_id')
    return render_template('companies.html', companies=all_companies, selected_company_id=selected_company_id)

@app.route('/companies/<string:company_id>/select')
def select_company(company_id):
    company = CompanySettings.query.get_or_404(company_id)
    session['company_id'] = company.id
    flash(f'Switched to company: {company.company_name}', 'info')
    return redirect(url_for('dashboard'))

# Company Dashboard
@app.route('/dashboard')
@app.route('/companies/<string:company_id>/dashboard')
def dashboard(company_id=None):
    if company_id:
        company = CompanySettings.query.get_or_404(company_id)
        session['company_id'] = company.id
    else:
        company = get_current_company()

    if not company:
        flash('Please create or select a company first.', 'info')
        return redirect(url_for('companies'))

    # Get stats for the dashboard
    total_clients = Client.query.count()
    total_unbilled_hours = db.session.query(func.sum(TimeEntry.total_hours)).filter(TimeEntry.invoice_id.is_(None)).scalar() or 0
    total_unbilled_amount = db.session.query(
        func.sum(TimeEntry.total_hours * TimeEntry.hourly_rate)
    ).filter(TimeEntry.invoice_id.is_(None)).scalar() or 0

    recent_time_entries = TimeEntry.query.order_by(TimeEntry.date.desc()).limit(5).all()
    recent_invoices = Invoice.query.order_by(Invoice.date_issued.desc()).limit(5).all()

    return render_template('index.html', 
                         company=company,
                         total_clients=total_clients,
                         total_unbilled_hours=total_unbilled_hours,
                         total_unbilled_amount=total_unbilled_amount,
                         recent_time_entries=recent_time_entries,
                         recent_invoices=recent_invoices)

# Alias for backwards compatibility
@app.route('/index')
def index():
    return redirect(url_for('companies'))

# Client routes
@app.route('/clients')
def clients():
    clients = Client.query.order_by(Client.name).all()
    return render_template('clients.html', clients=clients)

@app.route('/clients/add', methods=['GET', 'POST'])
def add_client():
    if request.method == 'POST':
        try:
            name = request.form['name']
            address = request.form['address']
            city = request.form['city']
            province = request.form['province']
            postal_code = request.form['postal_code']
            phone = request.form['phone']
            email = request.form['email']
            contact_person = request.form['contact_person']
            hourly_rate = float(request.form['hourly_rate'])

            new_client = Client(
                name=name,
                address=address,
                city=city,
                province=province,
                postal_code=postal_code,
                phone=phone,
                email=email,
                contact_person=contact_person,
                hourly_rate=hourly_rate
            )

            db.session.add(new_client)
            db.session.commit()  # Commit to get the client ID

            # Process hourly rates
            rate_names = request.form.getlist('rate_names[]')
            rate_values = request.form.getlist('rate_values[]')
            default_rate_index = request.form.get('default_rate')

            if rate_names and rate_values:
                for i, (name, value) in enumerate(zip(rate_names, rate_values)):
                    if name and value:
                        is_default = str(i) == default_rate_index
                        rate = HourlyRate(
                            client_id=new_client.id,
                            name=name,
                            rate=float(value),
                            is_default=is_default
                        )
                        db.session.add(rate)

            # If no custom rates were added, create a default one based on the hourly_rate field
            if not (rate_names and rate_values):
                default_rate = HourlyRate(
                    client_id=new_client.id,
                    name="Default Rate",
                    rate=hourly_rate,
                    is_default=True
                )
                db.session.add(default_rate)

            db.session.commit()

            flash('Client added successfully!', 'success')
            return redirect(url_for('clients'))
        except Exception as e:
            db.session.rollback()
            flash(f'Error adding client: {str(e)}', 'danger')

    return render_template('add_client.html')

@app.route('/clients/<string:client_id>/edit', methods=['GET', 'POST'])
def edit_client(client_id):
    client = Client.query.get_or_404(client_id)

    if request.method == 'POST':
        try:
            client.name = request.form['name']
            client.address = request.form['address']
            client.city = request.form['city']
            client.province = request.form['province']
            client.postal_code = request.form['postal_code']
            client.phone = request.form['phone']
            client.email = request.form['email']
            client.contact_person = request.form['contact_person']
            client.hourly_rate = float(request.form['hourly_rate'])

            # Process hourly rates
            rate_ids = request.form.getlist('rate_ids[]')
            rate_names = request.form.getlist('rate_names[]')
            rate_values = request.form.getlist('rate_values[]')
            default_rate_index = request.form.get('default_rate')

            # First, reset all default flags
            for rate in client.hourly_rates:
                rate.is_default = False

            # Track which rates we've updated
            updated_rate_ids = []

            # Update existing rates and add new ones
            if rate_names and rate_values:
                for i, (name, value) in enumerate(zip(rate_names, rate_values)):
                    if name and value:
                        rate_id = rate_ids[i] if i < len(rate_ids) and rate_ids[i] else None
                        is_default = str(i) == default_rate_index

                        if rate_id:
                            # Update existing rate
                            rate = HourlyRate.query.get(rate_id)
                            if rate:
                                rate.name = name
                                rate.rate = float(value)
                                rate.is_default = is_default
                                updated_rate_ids.append(rate_id)
                        else:
                            # Add new rate
                            rate = HourlyRate(
                                client_id=client.id,
                                name=name,
                                rate=float(value),
                                is_default=is_default
                            )
                            db.session.add(rate)

            # Delete rates that weren't in the form
            for rate in client.hourly_rates:
                if rate.id not in updated_rate_ids and rate_ids:
                    db.session.delete(rate)

            # If no rates exist after processing, create a default one
            if not client.hourly_rates or (not rate_names and not rate_values):
                default_rate = HourlyRate(
                    client_id=client.id,
                    name="Default Rate",
                    rate=client.hourly_rate,
                    is_default=True
                )
                db.session.add(default_rate)

            db.session.commit()

            flash('Client updated successfully!', 'success')
            return redirect(url_for('clients'))
        except Exception as e:
            db.session.rollback()
            flash(f'Error updating client: {str(e)}', 'danger')

    return render_template('edit_client.html', client=client)

@app.route('/clients/<string:client_id>/delete', methods=['POST'])
def delete_client(client_id):
    client = Client.query.get_or_404(client_id)

    try:
        db.session.delete(client)
        db.session.commit()
        flash('Client deleted successfully!', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Error deleting client: {str(e)}', 'danger')

    return redirect(url_for('clients'))

# Time Entry routes
@app.route('/time-entries')
def time_entries():
    entries = TimeEntry.query.order_by(TimeEntry.date.desc(), TimeEntry.time_in.desc()).all()
    clients = Client.query.order_by(Client.name).all()
    return render_template('time_entries.html', entries=entries, clients=clients)

@app.route('/timer')
def timer():
    resume_entry_id = request.args.get('resume_entry_id') or request.args.get('entry_id')
    entry = None
    if resume_entry_id:
        entry = TimeEntry.query.get(resume_entry_id)

    clients = Client.query.order_by(Client.name).all()
    today = date.today()

    # Get active tasks for task selector
    tasks = Task.query.filter(Task.status != TaskStatus.ARCHIVED.value).order_by(Task.priority.desc()).all()

    return render_template('timer.html', 
                          clients=clients, 
                          today=today,
                          tasks=tasks,
                          entry=entry,
                          selected_client_id=entry.client_id if entry else None,
                          item=entry.item if entry else None,
                          task_id=entry.task_id if entry else None)

@app.route('/save-timer', methods=['POST'])
def save_timer():
    try:
        client_id = request.form['client_id']
        client = Client.query.get_or_404(client_id)

        item = request.form['item']
        location = request.form.get('location', '')
        entry_date = datetime.strptime(request.form['date'], '%Y-%m-%d').date()
        time_in_str = request.form.get('time_in', '')
        time_out_str = request.form.get('time_out', '')

        if time_in_str:
            time_in = datetime.strptime(time_in_str, '%H:%M').time()
        else:
            time_in = datetime.utcnow().time()

        if time_out_str:
            time_out = datetime.strptime(time_out_str, '%H:%M').time()
        else:
            time_out = datetime.utcnow().time()

        total_hours = float(request.form.get('total_hours', 0.0) or 0.0)

        # Get the hourly rate
        hourly_rate = float(request.form.get('hourly_rate', 0.0) or 0.0)

        # Get rate_id if it exists and is not 'default'
        rate_id = request.form.get('rate_id')
        if rate_id and rate_id != 'default':
            # Verify this rate belongs to the client
            rate = HourlyRate.query.get(rate_id)
            if rate and rate.client_id == client_id:
                hourly_rate = rate.rate
        elif hourly_rate == 0.0:
            hourly_rate = client.get_default_rate()

        # Get task_id if it exists
        task_id = request.form.get('task_id')
        if task_id and task_id.strip() and task_id.strip() not in ('None', 'null', ''):
            # If a task is linked, update its status to in_progress if it's in todo
            task = Task.query.get(task_id.strip())
            if task and task.client_id == client_id:
                task_id = task.id
                if task.status == TaskStatus.TODO.value:
                    task.status = TaskStatus.IN_PROGRESS.value
            else:
                task_id = None
        else:
            task_id = None

        entry_id = request.form.get('entry_id')
        entry = None
        if entry_id:
            entry = TimeEntry.query.get(entry_id)

        if entry:
            entry.client_id = client_id
            entry.location = location
            entry.item = item
            entry.task_id = task_id
            entry.date = entry_date
            entry.time_in = time_in
            entry.time_out = time_out
            entry.total_hours = total_hours
            entry.hourly_rate = hourly_rate
        else:
            entry = TimeEntry(
                client_id=client_id,
                location=location,
                item=item,
                task_id=task_id,
                date=entry_date,
                time_in=time_in,
                time_out=time_out,
                total_hours=total_hours,
                hourly_rate=hourly_rate
            )
            db.session.add(entry)

        db.session.commit()

        flash('Time entry saved successfully!', 'success')
        return redirect(url_for('time_entries'))
    except Exception as e:
        db.session.rollback()
        flash(f'Error saving time entry: {str(e)}', 'danger')
        return redirect(url_for('timer'))

@app.route('/time-entries/add', methods=['GET', 'POST'])
def add_time_entry():
    clients = Client.query.order_by(Client.name).all()

    if request.method == 'POST':
        try:
            client_id = request.form['client_id']
            client = Client.query.get_or_404(client_id)

            location = request.form['location']
            item = request.form['item']
            date_str = request.form['date']
            time_in_str = request.form.get('time_in')
            time_out_str = request.form.get('time_out')
            entry_mode = request.form.get('entry_mode', 'time')  # 'time' or 'manual'
            manual_total_hours_str = request.form.get('manual_total_hours')
            task_id_str = request.form.get('task_id')

            entry_date = datetime.strptime(date_str, '%Y-%m-%d').date()
            # Default parse time fields (required by DB), but allow manual hours override
            if not time_in_str or not time_out_str:
                # Fallback to 00:00 -> 00:00 if not provided (should not happen with current UI)
                time_in = datetime.strptime('00:00', '%H:%M').time()
                time_out = datetime.strptime('00:00', '%H:%M').time()
            else:
                time_in = datetime.strptime(time_in_str, '%H:%M').time()
                time_out = datetime.strptime(time_out_str, '%H:%M').time()

            # Determine total hours: from manual input or calculated
            if entry_mode == 'manual' and manual_total_hours_str:
                total_hours = float(manual_total_hours_str)
            else:
                total_hours = calculate_hours(time_in, time_out)

            # Get the hourly rate
            hourly_rate = float(request.form['hourly_rate'])

            # Get rate_id if it exists and is not 'default'
            rate_id = request.form.get('rate_id')
            if rate_id and rate_id != 'default':
                # Verify this rate belongs to the client
                rate = HourlyRate.query.get(rate_id)
                if rate and rate.client_id == client_id:
                    hourly_rate = rate.rate

            # Optional link to a task
            task_id = None
            if task_id_str and task_id_str.strip() and task_id_str.strip() not in ('None', 'null', ''):
                task = Task.query.get(task_id_str.strip())
                if task and task.client_id == client_id:
                    task_id = task.id

            new_entry = TimeEntry(
                client_id=client_id,
                location=location,
                item=item,
                task_id=task_id,
                date=entry_date,
                time_in=time_in,
                time_out=time_out,
                total_hours=total_hours,
                hourly_rate=hourly_rate
            )

            db.session.add(new_entry)
            db.session.commit()

            flash('Time entry added successfully!', 'success')
            return redirect(url_for('time_entries'))
        except Exception as e:
            db.session.rollback()
            flash(f'Error adding time entry: {str(e)}', 'danger')

    return render_template('add_time_entry.html', clients=clients, today=date.today())

@app.route('/clients/<string:client_id>/tasks', methods=['GET'])
def get_tasks_for_client(client_id: str):
    """Return JSON list of tasks for a client, ordered by priority desc then due_date."""
    client = Client.query.get_or_404(client_id)
    tasks = Task.query.filter_by(client_id=client.id).order_by(Task.priority.desc(), Task.due_date).all()
    return jsonify([
        {
            'id': t.id,
            'title': t.title,
            'status': t.status,
            'priority': t.priority,
            'due_date': t.due_date.strftime('%Y-%m-%d') if t.due_date else None
        } for t in tasks
    ])

@app.route('/tasks/quick-add', methods=['POST'])
def quick_add_task():
    """Create a task quickly from a modal. Accepts JSON or form data. Returns JSON."""
    title = request.values.get('title') or (request.json.get('title') if request.is_json else None)
    client_id = request.values.get('client_id') or (request.json.get('client_id') if request.is_json else None)
    description = request.values.get('description') or (request.json.get('description') if request.is_json else None)
    if not title or not client_id:
        return jsonify({'error': 'Missing title or client_id'}), 400

    client = Client.query.get_or_404(client_id)
    new_task = Task(
        title=title.strip(),
        client_id=client.id,
        description=(description or '').strip(),
        status=TaskStatus.TODO.value,
        priority=0
    )
    db.session.add(new_task)
    db.session.commit()
    return jsonify({'id': new_task.id, 'title': new_task.title})

@app.route('/time-entries/<string:entry_id>/edit', methods=['GET', 'POST'])
def edit_time_entry(entry_id):
    entry = TimeEntry.query.get_or_404(entry_id)
    clients = Client.query.order_by(Client.name).all()

    if request.method == 'POST':
        try:
            client_id = request.form['client_id']
            client = Client.query.get_or_404(client_id)

            entry.client_id = client_id
            entry.location = request.form['location']
            entry.item = request.form['item']
            entry.date = datetime.strptime(request.form['date'], '%Y-%m-%d').date()

            # Support manual entry mode similar to add_time_entry
            time_in_str = request.form.get('time_in')
            time_out_str = request.form.get('time_out')
            entry_mode = request.form.get('entry_mode', 'time')
            manual_total_hours_str = request.form.get('manual_total_hours')

            # Default parse time fields (required by DB), but allow manual hours override
            if not time_in_str or not time_out_str:
                time_in = datetime.strptime('00:00', '%H:%M').time()
                time_out = datetime.strptime('00:00', '%H:%M').time()
            else:
                time_in = datetime.strptime(time_in_str, '%H:%M').time()
                time_out = datetime.strptime(time_out_str, '%H:%M').time()

            entry.time_in = time_in
            entry.time_out = time_out

            # Determine total hours: from manual input or calculated
            if entry_mode == 'manual' and manual_total_hours_str:
                entry.total_hours = float(manual_total_hours_str)
            else:
                entry.total_hours = calculate_hours(entry.time_in, entry.time_out)

            # Get the hourly rate
            hourly_rate = float(request.form['hourly_rate'])

            # Get rate_id if it exists and is not 'default'
            rate_id = request.form.get('rate_id')
            if rate_id and rate_id != 'default':
                # Verify this rate belongs to the client
                rate = HourlyRate.query.get(rate_id)
                if rate and rate.client_id == client_id:
                    hourly_rate = rate.rate

            entry.hourly_rate = hourly_rate

            # Optional link to a task
            task_id_str = request.form.get('task_id')
            new_task_id = None
            if task_id_str and task_id_str.strip() and task_id_str.strip() not in ('None', 'null', ''):
                task = Task.query.get(task_id_str.strip())
                if task and task.client_id == client_id:
                    new_task_id = task.id
            entry.task_id = new_task_id

            db.session.commit()

            flash('Time entry updated successfully!', 'success')
            return redirect(url_for('time_entries'))
        except Exception as e:
            db.session.rollback()
            flash(f'Error updating time entry: {str(e)}', 'danger')

    return render_template('edit_time_entry.html', entry=entry, clients=clients)

@app.route('/time-entries/<string:entry_id>/delete', methods=['POST'])
def delete_time_entry(entry_id):
    entry = TimeEntry.query.get_or_404(entry_id)

    try:
        db.session.delete(entry)
        db.session.commit()
        flash('Time entry deleted successfully!', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Error deleting time entry: {str(e)}', 'danger')

    return redirect(url_for('time_entries'))

# Invoice routes
@app.route('/invoices')
def invoices():
    invoices = Invoice.query.order_by(Invoice.date_issued.desc()).all()
    return render_template('invoices.html', invoices=invoices)

@app.route('/invoices/create', methods=['GET', 'POST'])
def create_invoice():
    clients = Client.query.order_by(Client.name).all()

    if request.method == 'POST':
        try:
            client_id = request.form['client_id']
            client = Client.query.get_or_404(client_id)

            # Find the next invoice number
            company = get_current_company()
            starting_num = company.starting_invoice_number if company and company.starting_invoice_number else 1000
            all_invoices = Invoice.query.all()
            max_num = starting_num - 1
            for inv in all_invoices:
                try:
                    num = int(inv.invoice_number.split('-')[-1])
                    if num > max_num:
                        max_num = num
                except (ValueError, IndexError):
                    pass
            next_num = max(starting_num, max_num + 1)
            invoice_number = f"INV-{next_num}"

            date_issued = datetime.strptime(request.form['date_issued'], '%Y-%m-%d').date()

            # Calculate due date (30 days from issue)
            date_due = date_issued + timedelta(days=30)

            # Get the selected time entries
            selected_entries = request.form.getlist('time_entries')
            if not selected_entries:
                flash('Please select at least one time entry for the invoice', 'danger')
                return redirect(url_for('create_invoice'))

            # Calculate the subtotal and total
            entries = TimeEntry.query.filter(TimeEntry.id.in_(selected_entries)).all()
            subtotal = sum(entry.total_hours * entry.hourly_rate for entry in entries)

            # Get company settings for HST rate
            hst_rate = company.default_hst_rate if company else 0.13  # Default to 13% if not set

            hst_amount = subtotal * hst_rate
            total = subtotal + hst_amount

            new_invoice = Invoice(
                invoice_number=invoice_number,
                client_id=client_id,
                date_issued=date_issued,
                date_due=date_due,
                subtotal=subtotal,
                hst_rate=hst_rate,
                hst_amount=hst_amount,
                total=total,
                status='draft',
                notes=request.form.get('notes', '')
            )

            db.session.add(new_invoice)
            db.session.commit()

            # Update the time entries to link them to this invoice
            for entry in entries:
                entry.invoice_id = new_invoice.id

            db.session.commit()

            flash('Invoice created successfully!', 'success')
            return redirect(url_for('view_invoice', invoice_id=new_invoice.id))
        except Exception as e:
            db.session.rollback()
            flash(f'Error creating invoice: {str(e)}', 'danger')
            return redirect(url_for('create_invoice'))

    return render_template('create_invoice.html', clients=clients)

@app.route('/get_unbilled_entries/<string:client_id>')
def get_unbilled_entries(client_id):
    entries = TimeEntry.query.filter_by(client_id=client_id, invoice_id=None).order_by(TimeEntry.date).all()

    entries_data = []
    for entry in entries:
        amount = entry.total_hours * entry.hourly_rate
        entries_data.append({
            'id': entry.id,
            'date': entry.date.strftime('%Y-%m-%d'),
            'item': entry.item,
            'location': entry.location or '',
            'hours': f"{entry.total_hours:.2f}",
            'rate': f"${entry.hourly_rate:.2f}",
            'amount': f"${amount:.2f}"
        })

    return jsonify(entries_data)

@app.route('/invoices/<string:invoice_id>')
def view_invoice(invoice_id):
    invoice = Invoice.query.get_or_404(invoice_id)
    company = get_current_company()

    return render_template('view_invoice.html', invoice=invoice, company=company)

@app.route('/invoices/<string:invoice_id>/update_status', methods=['POST'])
@app.route('/invoices/<string:invoice_id>/status', methods=['POST'])
def update_invoice_status(invoice_id):
    invoice = Invoice.query.get_or_404(invoice_id)

    try:
        status = request.form['status']
        invoice.status = status
        db.session.commit()
        flash(f'Invoice status updated to {status}!', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Error updating invoice status: {str(e)}', 'danger')

    return redirect(url_for('view_invoice', invoice_id=invoice_id))

@app.route('/invoices/<string:invoice_id>/delete', methods=['POST'])
def delete_invoice(invoice_id):
    invoice = Invoice.query.get_or_404(invoice_id)

    try:
        # First, unlink all time entries
        for entry in invoice.time_entries:
            entry.invoice_id = None

        db.session.delete(invoice)
        db.session.commit()
        flash('Invoice deleted successfully!', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Error deleting invoice: {str(e)}', 'danger')

    return redirect(url_for('invoices'))

@app.route('/invoices/<string:invoice_id>/download')
def download_invoice(invoice_id):
    invoice = Invoice.query.get_or_404(invoice_id)
    company = get_current_company()

    if not company:
        flash('Please set up your company information first', 'danger')
        return redirect(url_for('company_settings'))

    try:
        pdf_data = generate_invoice_pdf(invoice, company)

        # Create a BytesIO object
        pdf_io = io.BytesIO(pdf_data)
        pdf_io.seek(0)

        return send_file(
            pdf_io,
            as_attachment=True,
            download_name=f"Invoice_{invoice.invoice_number}.pdf",
            mimetype='application/pdf'
        )
    except Exception as e:
        flash(f'Error generating PDF: {str(e)}', 'danger')
        return redirect(url_for('view_invoice', invoice_id=invoice_id))

# Quote routes
@app.route('/quotes')
def quotes():
    quotes = Quote.query.order_by(Quote.date_issued.desc()).all()
    return render_template('quotes.html', quotes=quotes)

@app.route('/quotes/create', methods=['GET', 'POST'])
def create_quote():
    clients = Client.query.order_by(Client.name).all()

    if request.method == 'POST':
        try:
            client_id = request.form['client_id']
            client = Client.query.get_or_404(client_id)

            # Find the next quote number
            company = get_current_company()
            starting_num = company.starting_quote_number if company and company.starting_quote_number else 1000
            all_quotes = Quote.query.all()
            max_num = starting_num - 1
            for q in all_quotes:
                try:
                    num = int(q.quote_number.split('-')[-1])
                    if num > max_num:
                        max_num = num
                except (ValueError, IndexError):
                    pass
            next_num = max(starting_num, max_num + 1)
            quote_number = f"QUO-{next_num}"

            date_issued = datetime.strptime(request.form['date_issued'], '%Y-%m-%d').date()
            
            # Calculate valid until date (30 days from issue by default)
            date_valid_until = date_issued + timedelta(days=30)
            if request.form.get('date_valid_until'):
                date_valid_until = datetime.strptime(request.form['date_valid_until'], '%Y-%m-%d').date()

            # Get the selected time entries
            selected_entries = request.form.getlist('time_entries')
            if not selected_entries:
                flash('Please select at least one time entry for the quote', 'danger')
                return redirect(url_for('create_quote'))

            # Calculate the subtotal and total
            entries = TimeEntry.query.filter(TimeEntry.id.in_(selected_entries)).all()
            subtotal = sum(entry.total_hours * entry.hourly_rate for entry in entries)

            # Get company settings for HST rate
            hst_rate = company.default_hst_rate if company else 0.13  # Default to 13% if not set

            hst_amount = subtotal * hst_rate
            total = subtotal + hst_amount

            new_quote = Quote(
                quote_number=quote_number,
                client_id=client_id,
                date_issued=date_issued,
                date_valid_until=date_valid_until,
                subtotal=subtotal,
                hst_rate=hst_rate,
                hst_amount=hst_amount,
                total=total,
                status=QuoteStatus.PENDING.value,
                notes=request.form.get('notes', '')
            )

            db.session.add(new_quote)
            db.session.commit()

            # Update the time entries to link them to this quote
            for entry in entries:
                entry.quote_id = new_quote.id

            db.session.commit()

            flash('Quote created successfully!', 'success')
            return redirect(url_for('view_quote', quote_id=new_quote.id))
        except Exception as e:
            db.session.rollback()
            flash(f'Error creating quote: {str(e)}', 'danger')
            return redirect(url_for('create_quote'))

    return render_template('create_quote.html', clients=clients)

@app.route('/get_unquoted_entries/<string:client_id>')
def get_unquoted_entries(client_id):
    entries = TimeEntry.query.filter_by(client_id=client_id, invoice_id=None, quote_id=None).order_by(TimeEntry.date).all()

    entries_data = []
    for entry in entries:
        amount = entry.total_hours * entry.hourly_rate
        entries_data.append({
            'id': entry.id,
            'date': entry.date.strftime('%Y-%m-%d'),
            'item': entry.item,
            'location': entry.location or '',
            'hours': f"{entry.total_hours:.2f}",
            'rate': f"${entry.hourly_rate:.2f}",
            'amount': f"${amount:.2f}"
        })

    return jsonify(entries_data)

@app.route('/quotes/<string:quote_id>')
def view_quote(quote_id):
    quote = Quote.query.get_or_404(quote_id)
    company = get_current_company()

    return render_template('view_quote.html', quote=quote, company=company)

@app.route('/quotes/<string:quote_id>/update_status', methods=['POST'])
@app.route('/quotes/<string:quote_id>/status', methods=['POST'])
def update_quote_status(quote_id):
    quote = Quote.query.get_or_404(quote_id)

    try:
        status = request.form['status']
        quote.status = status
        db.session.commit()
        flash(f'Quote status updated to {status}!', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Error updating quote status: {str(e)}', 'danger')

    return redirect(url_for('view_quote', quote_id=quote_id))

@app.route('/quotes/<string:quote_id>/delete', methods=['POST'])
def delete_quote(quote_id):
    quote = Quote.query.get_or_404(quote_id)

    try:
        # First, unlink all time entries
        for entry in quote.time_entries:
            entry.quote_id = None

        db.session.delete(quote)
        db.session.commit()
        flash('Quote deleted successfully!', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Error deleting quote: {str(e)}', 'danger')

    return redirect(url_for('quotes'))

@app.route('/quotes/<string:quote_id>/convert', methods=['POST'])
def convert_quote_to_invoice(quote_id):
    quote = Quote.query.get_or_404(quote_id)

    try:
        # Check if quote is already invoiced
        if quote.status == QuoteStatus.INVOICED.value:
            flash('This quote has already been converted to an invoice.', 'warning')
            return redirect(url_for('view_quote', quote_id=quote_id))

        # Convert quote to invoice
        invoice = quote.convert_to_invoice()
        
        flash('Quote successfully converted to invoice!', 'success')
        return redirect(url_for('view_invoice', invoice_id=invoice.id))
    except Exception as e:
        db.session.rollback()
        flash(f'Error converting quote to invoice: {str(e)}', 'danger')
        return redirect(url_for('view_quote', quote_id=quote_id))

@app.route('/quotes/<string:quote_id>/download')
def download_quote(quote_id):
    quote = Quote.query.get_or_404(quote_id)
    company = get_current_company()

    if not company:
        flash('Please set up your company information first', 'danger')
        return redirect(url_for('company_settings'))

    try:
        pdf_data = generate_quote_pdf(quote, company)

        # Create a BytesIO object
        pdf_io = io.BytesIO(pdf_data)
        pdf_io.seek(0)

        return send_file(
            pdf_io,
            as_attachment=True,
            download_name=f"Quote_{quote.quote_number}.pdf",
            mimetype='application/pdf'
        )
    except Exception as e:
        flash(f'Error generating PDF: {str(e)}', 'danger')
        return redirect(url_for('view_quote', quote_id=quote_id))

# Reports route
@app.route('/reports')
def reports():
    clients = Client.query.order_by(Client.name).all()

    # Default to current month
    today = date.today()
    start_date = date(today.year, today.month, 1)
    end_date = (date(today.year, today.month + 1, 1) - timedelta(days=1)) if today.month < 12 else date(today.year, 12, 31)

    # Get query parameters
    client_id = request.args.get('client_id')
    start_date_str = request.args.get('start_date')
    end_date_str = request.args.get('end_date')

    if start_date_str:
        start_date = datetime.strptime(start_date_str, '%Y-%m-%d').date()

    if end_date_str:
        end_date = datetime.strptime(end_date_str, '%Y-%m-%d').date()

    # Build the query
    query = TimeEntry.query.filter(TimeEntry.date.between(start_date, end_date))

    if client_id:
        query = query.filter_by(client_id=client_id)

    entries = query.order_by(TimeEntry.date).all()

    # Calculate totals
    total_hours = sum(entry.total_hours for entry in entries)
    total_amount = sum(entry.total_hours * entry.hourly_rate for entry in entries)

    # Group by client
    client_summary = {}
    for entry in entries:
        if entry.client_id not in client_summary:
            client_summary[entry.client_id] = {
                'name': entry.client.name,
                'hours': 0,
                'amount': 0
            }

        client_summary[entry.client_id]['hours'] += entry.total_hours
        client_summary[entry.client_id]['amount'] += entry.total_hours * entry.hourly_rate

    return render_template('reports.html', 
                        clients=clients,
                        entries=entries,
                        total_hours=total_hours,
                        total_amount=total_amount,
                        client_summary=client_summary,
                        start_date=start_date,
                        end_date=end_date,
                        selected_client_id=client_id)

# Company Settings routes
@app.route('/company-settings', methods=['GET', 'POST'])
@app.route('/companies/<string:company_id>/settings', methods=['GET', 'POST'])
def company_settings(company_id=None):
    if company_id:
        company = CompanySettings.query.get_or_404(company_id)
        session['company_id'] = company.id
    else:
        company = get_current_company()

    if not company:
        company = CompanySettings(
            company_name="Your Company Name",
            default_hst_rate=0.13,
            starting_invoice_number=1000,
            starting_quote_number=1000
        )
        db.session.add(company)
        db.session.commit()
        session['company_id'] = company.id

    if request.method == 'POST':
        try:
            # Handle logo upload
            if 'logo' in request.files:
                logo_file = request.files['logo']
                if logo_file and logo_file.filename != '':
                    logo_dir = os.path.join(app.root_path, 'static', 'images', 'company_logos')
                    os.makedirs(logo_dir, exist_ok=True)
                    _, ext = os.path.splitext(logo_file.filename)
                    if not ext:
                        ext = '.png'
                    filename = f"logo_{company.id}{ext.lower()}"
                    logo_path = os.path.join(logo_dir, filename)
                    logo_file.save(logo_path)
                    company.logo_filename = filename

            # Starting invoice & quote numbers validation
            starting_invoice_number = int(request.form.get('starting_invoice_number', company.starting_invoice_number or 1000))
            starting_quote_number = int(request.form.get('starting_quote_number', company.starting_quote_number or 1000))

            all_invoices = Invoice.query.all()
            max_invoice_num = 0
            for inv in all_invoices:
                try:
                    num = int(inv.invoice_number.split('-')[-1])
                    if num > max_invoice_num:
                        max_invoice_num = num
                except (ValueError, IndexError):
                    pass

            all_quotes = Quote.query.all()
            max_quote_num = 0
            for q in all_quotes:
                try:
                    num = int(q.quote_number.split('-')[-1])
                    if num > max_quote_num:
                        max_quote_num = num
                except (ValueError, IndexError):
                    pass

            if starting_invoice_number < 1000:
                flash('Starting invoice number cannot be less than 1000.', 'danger')
                return redirect(url_for('company_settings', company_id=company.id))
            if starting_invoice_number < max_invoice_num:
                flash(f'Starting invoice number cannot be less than the highest existing invoice number ({max_invoice_num}).', 'danger')
                return redirect(url_for('company_settings', company_id=company.id))

            if starting_quote_number < 1000:
                flash('Starting quote number cannot be less than 1000.', 'danger')
                return redirect(url_for('company_settings', company_id=company.id))
            if starting_quote_number < max_quote_num:
                flash(f'Starting quote number cannot be less than the highest existing quote number ({max_quote_num}).', 'danger')
                return redirect(url_for('company_settings', company_id=company.id))

            company.company_name = request.form.get('company_name', company.company_name)
            company.address = request.form.get('address', company.address)
            company.city = request.form.get('city', company.city)
            company.province = request.form.get('province', company.province)
            company.postal_code = request.form.get('postal_code', company.postal_code)
            company.phone = request.form.get('phone', company.phone)
            company.email = request.form.get('email', company.email)
            company.etransfer_email = request.form.get('etransfer_email', company.etransfer_email)
            company.website = request.form.get('website', company.website)
            company.tax_number = request.form.get('tax_number', company.tax_number)
            if 'default_hst_rate' in request.form:
                company.default_hst_rate = float(request.form['default_hst_rate'])
            company.starting_invoice_number = starting_invoice_number
            company.starting_quote_number = starting_quote_number
            company.theme = request.form.get('theme', company.theme or 'nord')
            company.updated_at = datetime.utcnow()

            db.session.commit()

            flash('Company settings updated successfully!', 'success')
            return redirect(url_for('company_settings', company_id=company.id))
        except Exception as e:
            db.session.rollback()
            flash(f'Error updating company settings: {str(e)}', 'danger')

    return render_template('company_settings.html', company=company)

# Calendar Routes

@app.route('/calendar')
def calendar():
    clients = Client.query.order_by(Client.name).all()
    tasks = Task.query.order_by(Task.title).all()
    return render_template('calendar.html', clients=clients, tasks=tasks)

@app.route('/api/calendar-events')
def get_calendar_events():
    start = request.args.get('start')
    end = request.args.get('end')
    
    query = CalendarEvent.query
    if start:
        try:
            # Handle possible 'Z' at the end of ISO string
            start_dt = datetime.fromisoformat(start.replace('Z', '+00:00'))
            query = query.filter(CalendarEvent.start_time >= start_dt)
        except ValueError:
            pass
    if end:
        try:
            end_dt = datetime.fromisoformat(end.replace('Z', '+00:00'))
            query = query.filter(CalendarEvent.end_time <= end_dt)
        except ValueError:
            pass
    
    events = query.all()
    events_list = []
    for event in events:
        events_list.append({
            'id': event.id,
            'title': event.title,
            'start': event.start_time.isoformat(),
            'end': event.end_time.isoformat(),
            'allDay': event.all_day,
            'extendedProps': {
                'location': event.location,
                'client_id': event.client_id,
                'client_name': event.client.name,
                'task_id': event.task_id,
                'task_title': event.task.title if event.task else None,
                'is_billable': event.is_billable
            }
        })
    return jsonify(events_list)

@app.route('/calendar/add', methods=['POST'])
def add_calendar_event():
    try:
        title = request.form.get('title')
        location = request.form.get('location')
        all_day = 'all_day' in request.form
        start_time_str = request.form.get('start_time')
        end_time_str = request.form.get('end_time')
        client_id_str = request.form.get('client_id')
        task_id = request.form.get('task_id')
        is_billable = 'is_billable' in request.form

        if not client_id_str:
            flash('Client is required', 'danger')
            return redirect(url_for('calendar'))
            
        client_id = client_id_str
        # Handle ISO strings from datetime-local input (YYYY-MM-DDTHH:MM)
        start_time = datetime.fromisoformat(start_time_str)
        end_time = datetime.fromisoformat(end_time_str)

        if task_id and task_id != '':
            task_id = task_id
        else:
            task_id = None

        new_event = CalendarEvent(
            title=title,
            location=location,
            all_day=all_day,
            start_time=start_time,
            end_time=end_time,
            client_id=client_id,
            task_id=task_id,
            is_billable=is_billable
        )

        db.session.add(new_event)
        
        if is_billable:
            # Create a time entry
            client = Client.query.get(client_id)
            new_entry = TimeEntry(
                client_id=client_id,
                location=location,
                item=title,
                task_id=task_id,
                date=start_time.date(),
                time_in=start_time.time(),
                time_out=end_time.time(),
                total_hours=calculate_hours(start_time.time(), end_time.time()),
                hourly_rate=client.get_default_rate()
            )
            db.session.add(new_entry)

        db.session.commit()
        flash('Event added successfully!', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Error adding event: {str(e)}', 'danger')
    
    return redirect(url_for('calendar'))

@app.route('/calendar/edit/<string:event_id>', methods=['POST'])
def edit_calendar_event(event_id):
    event = CalendarEvent.query.get_or_404(event_id)
    try:
        event.title = request.form.get('title')
        event.location = request.form.get('location')
        event.all_day = 'all_day' in request.form
        event.start_time = datetime.fromisoformat(request.form.get('start_time'))
        event.end_time = datetime.fromisoformat(request.form.get('end_time'))
        
        client_id_str = request.form.get('client_id')
        if client_id_str:
            event.client_id = client_id_str
            
        task_id = request.form.get('task_id')
        if task_id and task_id != '':
            event.task_id = task_id
        else:
            event.task_id = None
            
        new_is_billable = 'is_billable' in request.form
        if new_is_billable and not event.is_billable:
            client = Client.query.get(event.client_id)
            new_entry = TimeEntry(
                client_id=event.client_id,
                location=event.location,
                item=event.title,
                task_id=event.task_id,
                date=event.start_time.date(),
                time_in=event.start_time.time(),
                time_out=event.end_time.time(),
                total_hours=calculate_hours(event.start_time.time(), event.end_time.time()),
                hourly_rate=client.get_default_rate()
            )
            db.session.add(new_entry)
        
        event.is_billable = new_is_billable
        db.session.commit()
        flash('Event updated successfully!', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Error updating event: {str(e)}', 'danger')
    
    return redirect(url_for('calendar'))

@app.route('/calendar/delete/<string:event_id>', methods=['POST'])
def delete_calendar_event(event_id):
    event = CalendarEvent.query.get_or_404(event_id)
    try:
        db.session.delete(event)
        db.session.commit()
        flash('Event deleted successfully!', 'success')
    except Exception as e:
        db.session.rollback()
        flash(f'Error deleting event: {str(e)}', 'danger')
    
    return redirect(url_for('calendar'))

@app.route('/calendar/from-task/<string:task_id>')
def create_event_from_task(task_id):
    task = Task.query.get_or_404(task_id)
    return redirect(url_for('calendar', prefill_task_id=task_id))
