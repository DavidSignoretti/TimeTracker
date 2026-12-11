/**
 * Time Tracker & Invoicing Application
 * Global JavaScript functionality
 */

document.addEventListener('DOMContentLoaded', function() {
    initSidebar();
    // Initialize Bootstrap tooltips if any
    const tooltipTriggerList = [].slice.call(document.querySelectorAll('[data-bs-toggle="tooltip"]'));
    tooltipTriggerList.map(function(tooltipTriggerEl) {
        return new bootstrap.Tooltip(tooltipTriggerEl);
    });

    // Initialize Bootstrap popovers if any
    const popoverTriggerList = [].slice.call(document.querySelectorAll('[data-bs-toggle="popover"]'));
    popoverTriggerList.map(function(popoverTriggerEl) {
        return new bootstrap.Popover(popoverTriggerEl);
    });

    // Handle hourly rates in client forms
    initHourlyRatesManager();

    // Auto-close alert messages after 5 seconds
    const alertList = document.querySelectorAll('.alert:not(.alert-permanent)');
    alertList.forEach(function(alert) {
        setTimeout(function() {
            const bsAlert = new bootstrap.Alert(alert);
            bsAlert.close();
        }, 5000);
    });

    // Format currency inputs
    const currencyInputs = document.querySelectorAll('.currency-input');
    currencyInputs.forEach(function(input) {
        input.addEventListener('blur', function() {
            const value = parseFloat(this.value.replace(/[^\d.-]/g, ''));
            if (!isNaN(value)) {
                this.value = '$' + value.toFixed(2);
            }
        });

        input.addEventListener('focus', function() {
            this.value = this.value.replace(/[^\d.-]/g, '');
        });
    });

    // Format percentage inputs
    const percentInputs = document.querySelectorAll('.percent-input');
    percentInputs.forEach(function(input) {
        input.addEventListener('blur', function() {
            const value = parseFloat(this.value.replace(/[^\d.-]/g, ''));
            if (!isNaN(value)) {
                this.value = value.toFixed(2) + '%';
            }
        });

        input.addEventListener('focus', function() {
            this.value = this.value.replace(/[^\d.-]/g, '');
        });
    });

    // Confirm delete actions
    const confirmDeleteForms = document.querySelectorAll('.confirm-delete-form');
    confirmDeleteForms.forEach(function(form) {
        form.addEventListener('submit', function(e) {
            if (!confirm('Are you sure you want to delete this item? This action cannot be undone.')) {
                e.preventDefault();
            }
        });
    });

    // Print invoice button functionality
    const printInvoiceBtn = document.getElementById('printInvoiceBtn');
    if (printInvoiceBtn) {
        printInvoiceBtn.addEventListener('click', function() {
            window.print();
        });
    }

    // Time duration calculator
    function updateTimeDuration() {

         const entryModeElement = document.getElementById('entry_mode');
    if (entryModeElement && entryModeElement.value === 'manual') {
        return;
    }
        const timeInElement = document.getElementById('time_in');
        const timeOutElement = document.getElementById('time_out');
        const totalHoursElement = document.getElementById('total_hours');

        if (timeInElement && timeOutElement && totalHoursElement) {
            const timeIn = timeInElement.value;
            const timeOut = timeOutElement.value;

            if (timeIn && timeOut) {
                // Parse the time values
                const [inHours, inMinutes] = timeIn.split(':').map(Number);
                const [outHours, outMinutes] = timeOut.split(':').map(Number);

                // Calculate duration in minutes
                let durationMinutes = (outHours * 60 + outMinutes) - (inHours * 60 + inMinutes);

                // Handle overnight shifts
                if (durationMinutes < 0) {
                    durationMinutes += 24 * 60;
                }

                // Convert to hours with 2 decimal places
                const durationHours = (durationMinutes / 60).toFixed(2);
                totalHoursElement.value = durationHours;

                // Update total amount if rate is available
                const hourlyRateElement = document.getElementById('hourly_rate');
                const totalAmountElement = document.getElementById('total_amount');

                if (hourlyRateElement && totalAmountElement) {
                    const hourlyRate = parseFloat(hourlyRateElement.value);
                    if (!isNaN(hourlyRate)) {
                        const totalAmount = (hourlyRate * durationHours).toFixed(2);
                        totalAmountElement.value = '$' + totalAmount;
                    }
                }
            }
        }
    }

    // Add event listeners for time calculation
    const timeInputs = document.querySelectorAll('#time_in, #time_out');
    timeInputs.forEach(function(input) {
        input.addEventListener('change', updateTimeDuration);
    });

    // Run the time calculation once on page load in case fields are pre-filled
    updateTimeDuration();
});

function initSidebar() {
    const sidebarToggle = document.getElementById('sidebarToggle');
    const sidebarBackdrop = document.getElementById('sidebarBackdrop');
    const appSidebar = document.getElementById('appSidebar');

    if (!sidebarToggle || !appSidebar) {
        return;
    }

    const mobileQuery = window.matchMedia('(max-width: 767.98px)');
    const collapsedPreference = localStorage.getItem('sidebarCollapsed') === 'true';

    document.body.classList.toggle('sidebar-collapsed', collapsedPreference);

    function updateExpandedState() {
        const expanded = mobileQuery.matches
            ? document.body.classList.contains('sidebar-open')
            : !document.body.classList.contains('sidebar-collapsed');
        sidebarToggle.setAttribute('aria-expanded', String(expanded));
    }

    function closeMobileSidebar() {
        document.body.classList.remove('sidebar-open');
        updateExpandedState();
    }

    sidebarToggle.addEventListener('click', function() {
        if (mobileQuery.matches) {
            document.body.classList.toggle('sidebar-open');
        } else {
            const collapsed = document.body.classList.toggle('sidebar-collapsed');
            localStorage.setItem('sidebarCollapsed', String(collapsed));
        }
        updateExpandedState();
    });

    if (sidebarBackdrop) {
        sidebarBackdrop.addEventListener('click', closeMobileSidebar);
    }

    appSidebar.querySelectorAll('a').forEach(function(link) {
        link.addEventListener('click', function() {
            if (mobileQuery.matches) {
                closeMobileSidebar();
            }
        });
    });

    document.addEventListener('keydown', function(event) {
        if (event.key === 'Escape' && document.body.classList.contains('sidebar-open')) {
            closeMobileSidebar();
        }
    });

    mobileQuery.addEventListener('change', function() {
        closeMobileSidebar();
        updateExpandedState();
    });

    updateExpandedState();
}

// Custom filter functionality for tables
function filterTable(tableId, inputId) {
    const input = document.getElementById(inputId);
    const filter = input.value.toUpperCase();
    const table = document.getElementById(tableId);
    const rows = table.getElementsByTagName('tr');

    for (let i = 1; i < rows.length; i++) { // Start at 1 to skip header row
        let visible = false;
        const cells = rows[i].getElementsByTagName('td');

        for (let j = 0; j < cells.length; j++) {
            const cell = cells[j];
            if (cell) {
                const text = cell.textContent || cell.innerText;
                if (text.toUpperCase().indexOf(filter) > -1) {
                    visible = true;
                    break;
                }
            }
        }

        rows[i].style.display = visible ? '' : 'none';
    }
}

// Hourly rates manager for client forms
function initHourlyRatesManager() {
    const addRateBtn = document.getElementById('add-rate-btn');
    const ratesContainer = document.getElementById('hourly-rates-container');

    if (!addRateBtn || !ratesContainer) {
        return; // Not on a client form page
    }

    // Add a new rate row
    addRateBtn.addEventListener('click', function() {
        // Remove the "no rates" message if it exists
        const noRatesMsg = ratesContainer.querySelector('.alert-info');
        if (noRatesMsg) {
            noRatesMsg.remove();
        }

        // Get the template and clone it
        const template = document.getElementById('rate-row-template');
        const clone = document.importNode(template.content, true);

        // Set the default rate radio value to the current row count
        const rowCount = ratesContainer.querySelectorAll('.hourly-rate-row').length;
        const radioBtn = clone.querySelector('.default-rate-checkbox');
        radioBtn.value = rowCount;

        // Add event listener for the remove button
        const removeBtn = clone.querySelector('.remove-rate');
        removeBtn.addEventListener('click', function() {
            this.closest('.hourly-rate-row').remove();
            updateDefaultRateRadios();

            // If no rates left, show the "no rates" message
            if (ratesContainer.querySelectorAll('.hourly-rate-row').length === 0) {
                const noRatesMsg = document.createElement('div');
                noRatesMsg.className = 'alert alert-info';
                noRatesMsg.textContent = 'No hourly rates defined yet. Add your first rate below.';
                ratesContainer.appendChild(noRatesMsg);
            }
        });

        // Append the new row
        ratesContainer.appendChild(clone);
    });

    // Add event listeners to existing remove buttons
    const removeButtons = ratesContainer.querySelectorAll('.remove-rate');
    removeButtons.forEach(function(btn) {
        btn.addEventListener('click', function() {
            this.closest('.hourly-rate-row').remove();
            updateDefaultRateRadios();

            // If no rates left, show the "no rates" message
            if (ratesContainer.querySelectorAll('.hourly-rate-row').length === 0) {
                const noRatesMsg = document.createElement('div');
                noRatesMsg.className = 'alert alert-info';
                noRatesMsg.textContent = 'No hourly rates defined yet. Add your first rate below.';
                ratesContainer.appendChild(noRatesMsg);
            }
        });
    });

    // Function to update the default rate radio values
    function updateDefaultRateRadios() {
        const rows = ratesContainer.querySelectorAll('.hourly-rate-row');
        rows.forEach(function(row, index) {
            const radio = row.querySelector('.default-rate-checkbox');
            radio.value = index;
        });
    }
}

// Date helper functions for reports
function getFirstDayOfMonth(date) {
    return new Date(date.getFullYear(), date.getMonth(), 1);
}

function getLastDayOfMonth(date) {
    return new Date(date.getFullYear(), date.getMonth() + 1, 0);
}

function getFirstDayOfYear(date) {
    return new Date(date.getFullYear(), 0, 1);
}

function getLastDayOfYear(date) {
    return new Date(date.getFullYear(), 11, 31);
}

function formatDateForInput(date) {
    const year = date.getFullYear();
    const month = String(date.getMonth() + 1).padStart(2, '0');
    const day = String(date.getDate()).padStart(2, '0');
    return `${year}-${month}-${day}`;
}
