frappe.ui.form.on("Sales Invoice", {
    onload(frm) { set_sales_invoice_item_query(frm); },
    refresh(frm) {
        set_sales_invoice_item_query(frm);
        // Compatibility until the site's schema migration has run.
        if (frm.fields_dict.deduction_table) frm.toggle_display("deduction_table", false);
        const grid = frm.fields_dict.deductions && frm.fields_dict.deductions.grid;
        if (grid) {
            grid.update_docfield_property("value", "read_only", 0);
            grid.update_docfield_property("percent", "reqd", 0);
        }
        if (frm.doc.docstatus === 1 && (frm.doc.deductions || []).length) {
            frm.add_custom_button(__("Deduction Entry"), () => {
                frappe.confirm(__("Create or open the draft deduction Journal Entry?"), () => {
                    frappe.call({
                        method: "grand.sales_invoice_events.create_deduction_je",
                        args: { sinv_name: frm.doc.name },
                        freeze: true,
                        callback(r) {
                            if (r.message) frappe.set_route("Form", "Journal Entry", r.message);
                        }
                    });
                });
            }, __("Create"));
        }
    },
    rounded_total: recalculate_deductions,
    grand_total: recalculate_deductions,
    disable_rounded_total: recalculate_deductions,
    conversion_rate: compute_deduction_totals,
    async selling_deductions_template(frm) {
        if (!frm.doc.selling_deductions_template) return;
        const r = await frappe.call({
            method: "contractor.www.api.get_deductions",
            args: {
                master_doctype: frappe.meta.get_docfield(frm.doc.doctype, "selling_deductions_template").options,
                master_name: frm.doc.selling_deductions_template
            }
        });
        if (!r.exc) {
            await frm.set_value("deductions", r.message || []);
            await recalculate_deductions(frm);
        }
    }
});

function deduction_base(frm) {
    return flt(frm.doc.disable_rounded_total ? frm.doc.grand_total :
        (frm.doc.rounded_total || frm.doc.grand_total));
}

async function sync_deduction(frm, cdt, cdn, source) {
    if (frm.doc.docstatus !== 0) return;
    const row = locals[cdt][cdn];
    frm.__syncing_deductions = frm.__syncing_deductions || new Set();
    if (frm.__syncing_deductions.has(cdn)) return;
    const base = deduction_base(frm);
    if (source === "value" && !base && flt(row.value)) {
        frappe.msgprint(__("Cannot calculate deduction percent when the invoice total is zero."));
        return;
    }
    frm.__syncing_deductions.add(cdn);
    try {
        const field = source === "percent" ? "value" : "percent";
        const value = source === "percent" ? base * flt(row.percent) / 100 :
            (base ? flt(row.value) * 100 / base : 0);
        await frappe.model.set_value(cdt, cdn, field, flt(value, precision(field, row)));
    } finally {
        frm.__syncing_deductions.delete(cdn);
    }
    await compute_deduction_totals(frm);
}

async function recalculate_deductions(frm) {
    if (frm.doc.docstatus !== 0) return;
    for (const row of frm.doc.deductions || []) {
        await sync_deduction(frm, row.doctype, row.name, "percent");
    }
    await compute_deduction_totals(frm);
}

frappe.ui.form.on("Deduction", {
    percent(frm, cdt, cdn) { return sync_deduction(frm, cdt, cdn, "percent"); },
    value(frm, cdt, cdn) { return sync_deduction(frm, cdt, cdn, "value"); },
    deductions_add: compute_deduction_totals,
    deductions_remove: compute_deduction_totals
});

async function compute_deduction_totals(frm) {
    if (frm.doc.docstatus !== 0) return;
    const total = (frm.doc.deductions || []).reduce((sum, row) => sum + flt(row.value), 0);
    for (const [field, value] of [
        ["total_deductions", total],
        ["base_total_deductions", total * (flt(frm.doc.conversion_rate) || 1)]
    ]) {
        if (frappe.meta.get_docfield(frm.doc.doctype, field)) {
            await frm.set_value(field, flt(value, precision(field, frm.doc)));
        }
    }
}

function set_sales_invoice_item_query(frm) {
    frm.set_query("item_code", "items", () => ({
        query: "erpnext.controllers.queries.item_query",
        filters: { is_sales_item: 1, disabled: 0, has_variants: 0 }
    }));
}
