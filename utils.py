from reportlab.lib.pagesizes import letter
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image
from reportlab.lib.units import inch
from datetime import datetime, date
import io
import os


def calculate_hours(time_in, time_out):
    """Calculate hours between two time objects"""
    # We need to handle overnight shifts
    hours_diff = time_out.hour - time_in.hour
    minutes_diff = time_out.minute - time_in.minute

    if hours_diff < 0:  # Overnight shift
        hours_diff += 24

    total_minutes = hours_diff * 60 + minutes_diff
    total_hours = total_minutes / 60.0

    return round(total_hours, 2)


def get_company_logo_path(company):
    """Find the logo file path for the given company or fallback to default logo"""
    if company and getattr(company, 'logo_filename', None):
        custom_logo = os.path.join('static', 'images', 'company_logos', company.logo_filename)
        if os.path.exists(custom_logo):
            return custom_logo
    default_logo = os.path.join('static', 'images', 'logo.png')
    if os.path.exists(default_logo):
        return default_logo
    return None


def generate_invoice_pdf(invoice, company):
    """Generate a PDF invoice"""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        rightMargin=0.5 * inch,
        leftMargin=0.5 * inch,
        topMargin=0.5 * inch,
        bottomMargin=0.5 * inch
        )

    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(
        name='RightAlign',
        parent=styles['Normal'],
        alignment=2  # right alignment
        ))
    styles.add(ParagraphStyle(
        name='RightHeading2',
        parent=styles['Heading2'],
        alignment=2  # right alignment
        ))

    elements = []

    # Add company logo and name
    logo_path = get_company_logo_path(company)
    if logo_path and os.path.exists(logo_path):
        try:
            from PIL import Image as PILImage
            with PILImage.open(logo_path) as img:
                img.verify()
            logo = Image(logo_path, width=2 * inch, height=0.5 * inch)
            elements.append(logo)
            elements.append(Spacer(1, 0.1 * inch))
        except Exception:
            pass

    # Company details
    company_address = []
    if company.address:
        company_address.append(company.address)
    if company.city and company.province and company.postal_code:
        company_address.append(f"{company.city}, {company.province} {company.postal_code}")
    if company.phone:
        company_address.append(f"Phone: {company.phone}")
    if company.email:
        company_address.append(f"Email: {company.email}")
    if company.website:
        company_address.append(f"Website: {company.website}")
    if company.tax_number:
        company_address.append(f"Tax Number: {company.tax_number}")

    company_info = [Paragraph(f"<b>{company.company_name}</b>", styles['Heading1'])]
    company_info.extend(Paragraph(line, styles['Normal']) for line in company_address)

    if getattr(company, 'etransfer_email', None):
        company_info.extend([
            Spacer(1, 0.1 * inch),
            Paragraph(f"Email Transfers to <b>{company.etransfer_email}</b>", styles['Normal']),
            ])

    invoice_details = [
        Paragraph("<b>INVOICE</b>", styles['RightHeading2']),
        Paragraph(f"<b>INVOICE # {invoice.invoice_number}</b>", styles['RightAlign']),
        Paragraph(f"<b>Date Issued:</b> {invoice.date_issued.strftime('%B %d, %Y')}", styles['RightAlign']),
        Paragraph(
            f"<b>Date Due:</b> {invoice.date_due.strftime('%B %d, %Y') if invoice.date_due else '-'}",
            styles['RightAlign'],
            ),
        ]
    invoice_header = Table(
        [[company_info, invoice_details]],
        colWidths=[5 * inch, 2.5 * inch],
        hAlign='LEFT'
        )
    invoice_header.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ]))
    elements.append(invoice_header)

    elements.append(Spacer(1, 0.1 * inch))

    # Client details
    client = invoice.client
    elements.append(Paragraph("<b>BILL TO:</b>", styles['Heading3']))
    elements.append(Spacer(1, 0.1 * inch))

    client_address = [client.name]
    if client.contact_person:
        client_address.append(f"Attn: {client.contact_person}")
    if client.address:
        client_address.append(client.address)
    if client.city and client.province and client.postal_code:
        client_address.append(f"{client.city}, {client.province} {client.postal_code}")
    if client.phone:
        client_address.append(f"Phone: {client.phone}")
    if client.email:
        client_address.append(f"Email: {client.email}")

    for line in client_address:
        elements.append(Paragraph(line, styles['Normal']))

    elements.append(Spacer(1, 0.3 * inch))

    # Services
    elements.append(Paragraph("<b>SERVICES:</b>", styles['Heading3']))
    elements.append(Spacer(1, 0.1 * inch))

    time_data = [
        ["Date", "Description", "Location", "Hours", "Rate", "Amount"]
        ]

    for entry in invoice.time_entries:
        amount = entry.total_hours * entry.hourly_rate
        time_data.append([
            entry.date.strftime("%Y-%m-%d"),
            entry.item,
            entry.location or "",
            f"{entry.total_hours:.2f}",
            f"${entry.hourly_rate:.2f}",
            f"${amount:.2f}"
            ])

    service_subtotal = sum(entry.total_hours * entry.hourly_rate for entry in invoice.time_entries)
    time_subtotal_row = len(time_data)
    time_data.append(["Service Subtotal:", "", "", "", "", f"${service_subtotal:.2f}"])
    col_widths = [1 * inch, 2 * inch, 1.5 * inch, 0.75 * inch, 0.75 * inch, 1 * inch]
    time_table = Table(time_data, colWidths=col_widths)
    time_table.setStyle(TableStyle([
        ('ALIGN', (0, 0), (-1, 0), 'CENTER'),  # Header alignment
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),  # Header font
        ('ALIGN', (3, 1), (-1, -1), 'RIGHT'),  # Right align numbers
        ('LINEBELOW', (0, 0), (-1, 0), 1, colors.black),  # Header underline
        ('SPAN', (0, time_subtotal_row), (4, time_subtotal_row)),
        ('ALIGN', (0, time_subtotal_row), (4, time_subtotal_row), 'RIGHT'),
        ('LINEABOVE', (0, time_subtotal_row), (-1, time_subtotal_row), 1, colors.black),
        ('FONTNAME', (0, time_subtotal_row), (-1, time_subtotal_row), 'Helvetica-Bold'),
        ]))
    elements.append(time_table)

    elements.append(Spacer(1, 0.2 * inch))
    elements.append(Paragraph("<b>ADDITIONAL COSTS:</b>", styles['Heading3']))
    elements.append(Spacer(1, 0.1 * inch))
    cost_data = [["Type", "Item", "Units", "Unit Cost", "Amount"]]
    for cost in invoice.additional_costs:
        cost_data.append([
            cost.type,
            cost.item,
            str(cost.number_of_units),
            f"${cost.cost_per_unit:.2f}",
            f"${cost.total:.2f}",
            ])
    if not invoice.additional_costs:
        elements.append(Paragraph("No additional costs.", styles['Normal']))
    additional_cost_subtotal = sum(cost.total for cost in invoice.additional_costs)
    cost_subtotal_row = len(cost_data)
    cost_data.append(["Additional Costs Subtotal:", "", "", "", f"${additional_cost_subtotal:.2f}"])
    cost_table = Table(cost_data, colWidths=[1.2 * inch, 2.5 * inch, 0.75 * inch, 1.25 * inch, 1.3 * inch])
    cost_table.setStyle(TableStyle([
        ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('ALIGN', (2, 1), (-1, -1), 'RIGHT'),
        ('LINEBELOW', (0, 0), (-1, 0), 1, colors.black),
        ('SPAN', (0, cost_subtotal_row), (3, cost_subtotal_row)),
        ('ALIGN', (0, cost_subtotal_row), (3, cost_subtotal_row), 'RIGHT'),
        ('LINEABOVE', (0, cost_subtotal_row), (-1, cost_subtotal_row), 1, colors.black),
        ('FONTNAME', (0, cost_subtotal_row), (-1, cost_subtotal_row), 'Helvetica-Bold'),
        ]))
    elements.append(cost_table)

    elements.append(Spacer(1, 0.2 * inch))
    elements.append(Paragraph("<b>INVOICE TOTALS:</b>", styles['Heading3']))
    totals_data = [
        ["Service Subtotal:", f"${service_subtotal:.2f}"],
        ["Additional Costs Subtotal:", f"${additional_cost_subtotal:.2f}"],
        ["Total Invoice Cost (Before Tax):", f"${invoice.subtotal:.2f}"],
        [f"HST ({invoice.hst_rate * 100:.0f}%):", f"${invoice.hst_amount:.2f}"],
        ["Total Invoice Cost:", f"${invoice.total:.2f}"],
        ]
    totals_table = Table(totals_data, colWidths=[5.5 * inch, 1.5 * inch], hAlign='RIGHT')
    totals_table.setStyle(TableStyle([
        ('ALIGN', (0, 0), (-1, -1), 'RIGHT'),
        ('FONTNAME', (0, 0), (-1, -1), 'Helvetica-Bold'),
        ('LINEABOVE', (0, -1), (-1, -1), 2, colors.black),
        ]))
    elements.append(totals_table)

    # Add invoice notes if any
    if invoice.notes:
        elements.append(Spacer(1, 0.3 * inch))
        elements.append(Paragraph("<b>NOTES:</b>", styles['Heading3']))
        elements.append(Paragraph(invoice.notes, styles['Normal']))

    # Add payment terms
    elements.append(Spacer(1, 0.3 * inch))
    elements.append(Paragraph("<b>PAYMENT TERMS:</b>", styles['Heading3']))
    elements.append(Paragraph("Payment is due within 30 days of invoice date.", styles['Normal']))

    # Build the PDF document
    doc.build(elements)

    # Get the value of the BytesIO buffer
    pdf_data = buffer.getvalue()
    buffer.close()

    return pdf_data


def generate_quote_pdf(quote, company):
    """Generate a PDF quote"""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=letter,
        rightMargin=0.5 * inch,
        leftMargin=0.5 * inch,
        topMargin=0.5 * inch,
        bottomMargin=0.5 * inch
        )

    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(
        name='RightAlign',
        parent=styles['Normal'],
        alignment=2  # right alignment
        ))
    styles.add(ParagraphStyle(
        name='RightHeading2',
        parent=styles['Heading2'],
        alignment=2  # right alignment
        ))

    elements = []

    # Add company logo and name
    logo_path = get_company_logo_path(company)
    if logo_path and os.path.exists(logo_path):
        try:
            from PIL import Image as PILImage
            with PILImage.open(logo_path) as img:
                img.verify()
            logo = Image(logo_path, width=2 * inch, height=0.5 * inch)
            elements.append(logo)
            elements.append(Spacer(1, 0.1 * inch))
        except Exception:
            pass

    # Company details
    company_address = []
    if company.address:
        company_address.append(company.address)
    if company.city and company.province and company.postal_code:
        company_address.append(f"{company.city}, {company.province} {company.postal_code}")
    if company.phone:
        company_address.append(f"Phone: {company.phone}")
    if company.email:
        company_address.append(f"Email: {company.email}")
    if company.website:
        company_address.append(f"Website: {company.website}")
    if company.tax_number:
        company_address.append(f"Tax Number: {company.tax_number}")

    company_info = [Paragraph(f"<b>{company.company_name}</b>", styles['Heading1'])]
    company_info.extend(Paragraph(line, styles['Normal']) for line in company_address)

    quote_details = [
        Paragraph("<b>QUOTE</b>", styles['RightHeading2']),
        Paragraph(f"<b>QUOTE # {quote.quote_number}</b>", styles['RightAlign']),
        Paragraph(f"<b>Date Issued:</b> {quote.date_issued.strftime('%B %d, %Y')}", styles['RightAlign']),
        Paragraph(f"<b>Valid Until:</b> {quote.date_valid_until.strftime('%B %d, %Y')}", styles['RightAlign']),
        ]
    quote_header = Table(
        [[company_info, quote_details]],
        colWidths=[5 * inch, 2.5 * inch],
        hAlign='LEFT'
        )
    quote_header.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ]))
    elements.append(quote_header)

    elements.append(Spacer(1, 0.1 * inch))

    # Client details
    client = quote.client
    elements.append(Paragraph("<b>PREPARED FOR:</b>", styles['Heading3']))
    elements.append(Spacer(1, 0.1 * inch))

    client_address = [client.name]
    if client.contact_person:
        client_address.append(f"Attn: {client.contact_person}")
    if client.address:
        client_address.append(client.address)
    if client.city and client.province and client.postal_code:
        client_address.append(f"{client.city}, {client.province} {client.postal_code}")
    if client.phone:
        client_address.append(f"Phone: {client.phone}")
    if client.email:
        client_address.append(f"Email: {client.email}")

    for line in client_address:
        elements.append(Paragraph(line, styles['Normal']))

    elements.append(Spacer(1, 0.3 * inch))

    # Services
    elements.append(Paragraph("<b>SERVICES:</b>", styles['Heading3']))
    elements.append(Spacer(1, 0.1 * inch))

    time_data = [
        ["Description", "Location", "Hours", "Rate", "Amount"]
        ]

    for entry in quote.time_entries:
        amount = entry.total_hours * entry.hourly_rate
        time_data.append([
            entry.item,
            entry.location or "",
            f"{entry.total_hours:.2f}",
            f"${entry.hourly_rate:.2f}",
            f"${amount:.2f}"
            ])

    service_subtotal = sum(entry.total_hours * entry.hourly_rate for entry in quote.time_entries)
    time_subtotal_row = len(time_data)
    time_data.append(["Service Subtotal:", "", "", "", f"${service_subtotal:.2f}"])
    col_widths = [2.5 * inch, 2 * inch, 0.75 * inch, 0.75 * inch, 1 * inch]
    time_table = Table(time_data, colWidths=col_widths)
    time_table.setStyle(TableStyle([
        ('ALIGN', (0, 0), (-1, 0), 'CENTER'),  # Header alignment
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),  # Header font
        ('ALIGN', (2, 1), (4, -1), 'RIGHT'),  # Right align numbers
        ('LINEBELOW', (0, 0), (-1, 0), 1, colors.black),  # Header underline
        ('SPAN', (0, time_subtotal_row), (3, time_subtotal_row)),
        ('ALIGN', (0, time_subtotal_row), (3, time_subtotal_row), 'RIGHT'),
        ('LINEABOVE', (0, time_subtotal_row), (-1, time_subtotal_row), 1, colors.black),
        ('FONTNAME', (0, time_subtotal_row), (-1, time_subtotal_row), 'Helvetica-Bold'),
        ]))
    elements.append(time_table)

    elements.append(Spacer(1, 0.2 * inch))
    elements.append(Paragraph("<b>ADDITIONAL COSTS:</b>", styles['Heading3']))
    elements.append(Spacer(1, 0.1 * inch))
    cost_data = [["Type", "Item", "Units", "Unit Cost", "Amount"]]
    for cost in quote.additional_costs:
        cost_data.append([
            cost.type,
            cost.item,
            str(cost.number_of_units),
            f"${cost.cost_per_unit:.2f}",
            f"${cost.total:.2f}",
            ])
    if not quote.additional_costs:
        elements.append(Paragraph("No additional costs.", styles['Normal']))
    additional_cost_subtotal = sum(cost.total for cost in quote.additional_costs)
    cost_subtotal_row = len(cost_data)
    cost_data.append(["Additional Costs Subtotal:", "", "", "", f"${additional_cost_subtotal:.2f}"])
    cost_table = Table(cost_data, colWidths=[1.2 * inch, 2.5 * inch, 0.75 * inch, 1.25 * inch, 1.3 * inch])
    cost_table.setStyle(TableStyle([
        ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('ALIGN', (2, 1), (-1, -1), 'RIGHT'),
        ('LINEBELOW', (0, 0), (-1, 0), 1, colors.black),
        ('SPAN', (0, cost_subtotal_row), (3, cost_subtotal_row)),
        ('ALIGN', (0, cost_subtotal_row), (3, cost_subtotal_row), 'RIGHT'),
        ('LINEABOVE', (0, cost_subtotal_row), (-1, cost_subtotal_row), 1, colors.black),
        ('FONTNAME', (0, cost_subtotal_row), (-1, cost_subtotal_row), 'Helvetica-Bold'),
        ]))
    elements.append(cost_table)

    elements.append(Spacer(1, 0.2 * inch))
    elements.append(Paragraph("<b>QUOTE TOTALS:</b>", styles['Heading3']))
    totals_data = [
        ["Service Subtotal:", f"${service_subtotal:.2f}"],
        ["Additional Costs Subtotal:", f"${additional_cost_subtotal:.2f}"],
        ["Total Quote Cost (Before Tax):", f"${quote.subtotal:.2f}"],
        [f"HST ({quote.hst_rate * 100:.0f}%):", f"${quote.hst_amount:.2f}"],
        ["Total Quote Cost:", f"${quote.total:.2f}"],
        ]
    totals_table = Table(totals_data, colWidths=[5.5 * inch, 1.5 * inch], hAlign='RIGHT')
    totals_table.setStyle(TableStyle([
        ('ALIGN', (0, 0), (-1, -1), 'RIGHT'),
        ('FONTNAME', (0, 0), (-1, -1), 'Helvetica-Bold'),
        ('LINEABOVE', (0, -1), (-1, -1), 2, colors.black),
        ]))
    elements.append(totals_table)

    # Add quote notes if any
    if quote.notes:
        elements.append(Spacer(1, 0.3 * inch))
        elements.append(Paragraph("<b>NOTES:</b>", styles['Heading3']))
        elements.append(Paragraph(quote.notes, styles['Normal']))

    # Add quote terms
    elements.append(Spacer(1, 0.3 * inch))
    elements.append(Paragraph("<b>TERMS AND CONDITIONS:</b>", styles['Heading3']))
    elements.append(
        Paragraph("This quote is valid until the date specified above. To accept this quote, please contact us.",
                  styles['Normal']))

    # Build the PDF document
    doc.build(elements)

    # Get the value of the BytesIO buffer
    pdf_data = buffer.getvalue()
    buffer.close()

    return pdf_data
