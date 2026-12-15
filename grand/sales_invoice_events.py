import frappe
from frappe import _
from frappe.utils import flt, nowdate


def deduction_base(doc):
    return flt(doc.get("grand_total") if doc.get("disable_rounded_total") else
               (doc.get("rounded_total") or doc.get("grand_total")))


def deduction_project(doc):
    """Use the invoice project, or its item project when all assigned items agree."""
    if doc.get("project"):
        return doc.project
    projects = {row.project for row in doc.get("items") or [] if row.get("project")}
    return next(iter(projects)) if len(projects) == 1 else None


def validate_deductions(doc, method=None):
    """Keep deduction percentages, amounts and currency totals consistent."""
    base = deduction_base(doc)
    previous = doc.get_doc_before_save()
    old_rows = {row.name: row for row in (previous.get("deductions") or [])} if previous else {}
    for row in doc.get("deductions") or []:
        old = old_rows.get(row.name)
        value_changed = old and flt(row.value) != flt(old.value)
        if value_changed or (not old and row.value):
            if not base and flt(row.value):
                frappe.throw(_("Cannot calculate deduction percent when the invoice total is zero."))
            row.percent = flt(flt(row.value) * 100 / base, row.precision("percent")) if base else 0
        else:
            row.value = flt(base * flt(row.percent) / 100, row.precision("value"))
        if flt(row.value) < 0:
            frappe.throw(_("Deduction values must not be negative."))
    total = sum(flt(row.value) for row in doc.get("deductions") or [])
    if doc.meta.has_field("total_deductions"):
        doc.total_deductions = flt(total, doc.precision("total_deductions"))
    if doc.meta.has_field("base_total_deductions"):
        doc.base_total_deductions = flt(total * (flt(doc.get("conversion_rate")) or 1),
                                        doc.precision("base_total_deductions"))


@frappe.whitelist()
def create_deduction_je(sinv_name):
    """Create one draft deduction entry per submitted invoice."""
    sinv = frappe.get_doc("Sales Invoice", sinv_name)
    sinv.check_permission("read")
    frappe.db.sql("select name from `tabSales Invoice` where name=%s for update", (sinv_name,))
    sinv.reload()
    if sinv.docstatus != 1:
        frappe.throw(_("Submit the Sales Invoice before creating a deduction entry."))
    remark = f"Deductions for Sales Invoice {sinv.name}"
    existing = frappe.db.get_value("Journal Entry", {
        "grand_deduction_invoice": sinv.name, "docstatus": ["!=", 2]
    }, "name") or frappe.db.get_value("Journal Entry", {
        "user_remark": remark, "company": sinv.company, "docstatus": ["!=", 2]
    }, "name")
    if existing:
        je = frappe.get_doc("Journal Entry", existing)
        je.check_permission("read")
        project = deduction_project(sinv)
        if je.docstatus == 0 and project and any(not row.get("project") for row in je.accounts):
            je.check_permission("write")
            for row in je.accounts:
                if not row.get("project"):
                    row.project = project
            je.save()
        return existing
    if not sinv.debit_to or not sinv.customer:
        frappe.throw(_("A receivable account and customer are required."))
    company_currency = frappe.get_cached_value("Company", sinv.company, "default_currency")
    rate = flt(sinv.get("conversion_rate")) or 1
    project = deduction_project(sinv)

    def account_row(account, amount, credit=False, source=None):
        currency = frappe.get_cached_value("Account", account, "account_currency") or company_currency
        if currency not in (company_currency, sinv.currency):
            frappe.throw(_("Deduction accounts must use the company or invoice currency."))
        exchange_rate = rate if currency != company_currency else 1
        account_amount = amount if currency != company_currency else amount * rate
        return {
            "account": account, "account_currency": currency, "exchange_rate": exchange_rate,
            "debit_in_account_currency": 0 if credit else account_amount,
            "credit_in_account_currency": account_amount if credit else 0,
            "cost_center": (source.get("cost_center") if source else None) or sinv.get("cost_center"),
            "project": (source.get("project") if source else None) or project,
        }

    accounts = []
    total = 0
    for row in sinv.get("deductions") or []:
        amount = flt(row.value, 2)
        if amount < 0:
            frappe.throw(_("Deduction values must not be negative."))
        if not amount:
            continue
        if not row.account:
            frappe.throw(_("Each deduction must have an account."))
        accounts.append(account_row(row.account, amount, source=row))
        total += amount
    if not accounts:
        frappe.throw(_("No non-zero deductions found in the Deductions table."))
    receivable = account_row(sinv.debit_to, flt(total, 2), credit=True)
    receivable.update({
        "party_type": "Customer", "party": sinv.customer,
        "reference_type": "Sales Invoice", "reference_name": sinv.name,
    })
    je = frappe.get_doc({
        "doctype": "Journal Entry", "voucher_type": "Journal Entry",
        "company": sinv.company, "posting_date": sinv.posting_date or nowdate(),
        "multi_currency": int(sinv.currency != company_currency),
        "grand_deduction_invoice": sinv.name,
        "user_remark": remark, "accounts": [receivable, *accounts],
    })
    je.insert()
    return je.name
