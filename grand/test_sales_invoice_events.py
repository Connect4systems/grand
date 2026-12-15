"""Run with bench --site <site> run-tests --module grand.test_sales_invoice_events."""
from unittest import TestCase
from unittest.mock import patch

import frappe

from grand.sales_invoice_events import create_deduction_je, deduction_project, validate_deductions


class TestSalesInvoiceDeductions(TestCase):
    def invoice(self, **values):
        doc = frappe.get_doc({
            "doctype": "Sales Invoice", "name": "TEST-DEDUCTION-INVOICE",
            "company": "Test Company", "customer": "Test Customer",
            "debit_to": "Receivable", "currency": "EGP", "conversion_rate": 1,
            "rounded_total": 100000, "grand_total": 100000,
            "docstatus": 1, "posting_date": "2026-12-15",
            "deductions": [{"account": "Retention", "percent": 10, "value": 10000}],
            **values,
        })
        return doc

    def test_percent_calculates_value(self):
        doc = self.invoice(deductions=[{"account": "Retention", "percent": 10}])
        with patch.object(doc, "get_doc_before_save", return_value=None):
            validate_deductions(doc)
        self.assertEqual(doc.deductions[0].value, 10000)

    def test_value_calculates_percent(self):
        doc = self.invoice(deductions=[{"account": "Retention", "value": 2500}])
        with patch.object(doc, "get_doc_before_save", return_value=None):
            validate_deductions(doc)
        self.assertEqual(doc.deductions[0].percent, 2.5)

    def test_draft_entry_has_nonzero_account_currency_amounts(self):
        doc = self.invoice(project="TEST-PROJECT")
        created = []
        real_get_doc = frappe.get_doc

        def get_doc(*args):
            if isinstance(args[0], dict):
                je = real_get_doc(args[0])
                created.append(je)
                je.insert = lambda: None
                return je
            return doc

        with patch("grand.sales_invoice_events.frappe.get_doc", side_effect=get_doc), \
             patch.object(doc, "check_permission"), patch.object(doc, "reload"), \
             patch("grand.sales_invoice_events.frappe.db.sql"), \
             patch("grand.sales_invoice_events.frappe.db.get_value", return_value=None), \
             patch("grand.sales_invoice_events.frappe.get_cached_value", return_value="EGP"):
            create_deduction_je(doc.name)
        je = created[0]
        self.assertEqual(je.docstatus, 0)
        self.assertEqual(len(je.accounts), 2)
        self.assertEqual(je.accounts[0].credit_in_account_currency, 10000)
        self.assertEqual(je.accounts[1].debit_in_account_currency, 10000)
        self.assertEqual(je.accounts[0].party, doc.customer)
        self.assertEqual(je.grand_deduction_invoice, doc.name)
        self.assertTrue(all(row.project == "TEST-PROJECT" for row in je.accounts))
        self.assertEqual(je.accounts[0].reference_type, "Sales Invoice")
        self.assertEqual(je.accounts[0].reference_name, doc.name)

    def test_project_falls_back_to_single_item_project(self):
        doc = self.invoice(items=[{"project": "TEST-PROJECT"}, {"project": "TEST-PROJECT"}])
        self.assertEqual(deduction_project(doc), "TEST-PROJECT")

    def test_multiple_item_projects_are_not_assigned_arbitrarily(self):
        doc = self.invoice(items=[{"project": "PROJECT-A"}, {"project": "PROJECT-B"}])
        self.assertIsNone(deduction_project(doc))

    def test_invoice_project_takes_priority(self):
        doc = self.invoice(project="INVOICE-PROJECT", items=[{"project": "ITEM-PROJECT"}])
        self.assertEqual(deduction_project(doc), "INVOICE-PROJECT")

    def test_duplicate_request_returns_existing_entry(self):
        doc = self.invoice()
        with patch("grand.sales_invoice_events.frappe.get_doc", return_value=doc), \
             patch.object(doc, "check_permission"), patch.object(doc, "reload"), \
             patch("grand.sales_invoice_events.frappe.db.sql"), \
             patch("grand.sales_invoice_events.frappe.db.get_value", return_value="TEST-JE"):
            self.assertEqual(create_deduction_je(doc.name), "TEST-JE")

    def test_unsubmitted_invoice_is_rejected(self):
        doc = self.invoice(docstatus=0)
        with patch("grand.sales_invoice_events.frappe.get_doc", return_value=doc), \
             patch.object(doc, "check_permission"), patch.object(doc, "reload"), \
             patch("grand.sales_invoice_events.frappe.db.sql"):
            with self.assertRaises(frappe.ValidationError):
                create_deduction_je(doc.name)
