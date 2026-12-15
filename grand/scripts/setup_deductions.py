import frappe


def create_doctype_if_missing(name, module, fields, istable=0):
    if frappe.db.exists("DocType", name):
        return

    doctype = frappe.get_doc({
        "doctype": "DocType",
        "name": name,
        "module": module,
        "custom": 1,
        "istable": istable,
        "fields": fields,
    })
    doctype.insert()


def create_custom_field_if_missing(dt, fieldname, label, fieldtype, options=None, insert_after=None):
    cf_name = f"{dt}-{fieldname}"
    if frappe.db.exists("Custom Field", {"dt": dt, "fieldname": fieldname}):
        return

    data = {
        "doctype": "Custom Field",
        "dt": dt,
        "fieldname": fieldname,
        "label": label,
        "fieldtype": fieldtype,
        "insert_after": insert_after or "items",
    }
    if options:
        data["options"] = options

    frappe.get_doc(data).insert()


def create_all():
    """Create Deduction doctypes and Sales Invoice custom fields if missing.

    Run with:
      bench --site <site> execute grand.scripts.setup_deductions.create_all
    """
    # Deduction doctype (child table)
    deduction_fields = [
        {"fieldname": "account", "fieldtype": "Link", "label": "Account", "options": "Account", "reqd": 1},
        {"fieldname": "percent", "fieldtype": "Percent", "label": "Percent"},
        {"fieldname": "value", "fieldtype": "Float", "label": "Value", "read_only": 0},
        {"fieldname": "project", "fieldtype": "Link", "label": "Project", "options": "Project"},
    ]
    create_doctype_if_missing("Deduction", "Grand", deduction_fields, istable=1)

    # Custom fields on Sales Invoice
    create_custom_field_if_missing("Sales Invoice", "deductions", "Deductions", "Table", options="Deduction", insert_after="items")
    # Additional fields to support contractor deductions and templates
    create_custom_field_if_missing("Sales Invoice", "selling_deductions_template", "Selling Deductions Template", "Link", options="Selling Deductions Template", insert_after="deductions")
    create_custom_field_if_missing("Sales Invoice", "contractor_order", "A Contractor Order?", "Check", insert_after="selling_deductions_template")
    create_custom_field_if_missing("Sales Invoice", "sect_totals", "", "Section Break", insert_after="contractor_order")
    create_custom_field_if_missing("Sales Invoice", "base_total_deductions", "Base Total Deductions", "Currency", insert_after="sect_totals")
    create_custom_field_if_missing("Sales Invoice", "total_deductions", "Total Deductions", "Currency", insert_after="base_total_deductions")
    # Link to Clearence doc (used by contractor app mapping)
    create_custom_field_if_missing("Sales Invoice", "clearence", "Clearence", "Link", options="Clearence", insert_after="total_deductions")

    configure_single_deduction_table()

def configure_single_deduction_table():
    """Remove the alternate form field; Frappe retains its stored child rows."""
    from frappe.custom.doctype.property_setter.property_setter import make_property_setter
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

    create_custom_fields({"Journal Entry": [{
        "fieldname": "grand_deduction_invoice", "label": "Deduction Sales Invoice",
        "fieldtype": "Link", "options": "Sales Invoice", "read_only": 1,
        "no_copy": 1, "insert_after": "user_remark",
    }]})

    field = frappe.db.get_value("Custom Field", {"dt": "Sales Invoice", "fieldname": "deduction_table"}, "name")
    if field:
        frappe.delete_doc("Custom Field", field)
    elif frappe.get_meta("Sales Invoice").has_field("deduction_table"):
        make_property_setter("Sales Invoice", "deduction_table", "hidden", 1, "Check")
    template_field = frappe.db.get_value("Custom Field", {
        "dt": "Sales Invoice", "fieldname": "selling_deductions_template"
    }, "name")
    if template_field:
        frappe.db.set_value("Custom Field", template_field, "insert_after", "deductions")
    make_property_setter("Deduction", "value", "read_only", 0, "Check")
    make_property_setter("Deduction", "percent", "reqd", 0, "Check")
    frappe.clear_cache(doctype="Sales Invoice")
    frappe.clear_cache(doctype="Deduction")
