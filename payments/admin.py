from django.contrib import admin
from django.utils.html import format_html
from .models import Invoice, MpesaTransaction, PaymentReceipt


class MpesaTransactionInline(admin.TabularInline):
    model       = MpesaTransaction
    extra       = 0
    readonly_fields = [
        "checkout_request_id", "mpesa_receipt_number",
        "amount", "status", "result_code", "created_at"
    ]
    fields      = readonly_fields
    can_delete  = False


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display  = [
        "invoice_number", "member", "invoice_type", "amount",
        "amount_paid", "balance_due", "status", "due_date", "created_at"
    ]
    list_filter   = ["status", "invoice_type"]
    search_fields = ["invoice_number", "member__membership_number",
                     "member__user__first_name", "member__user__last_name"]
    readonly_fields = ["invoice_number", "balance_due", "created_at", "updated_at"]
    inlines       = [MpesaTransactionInline]

    @admin.display(description="Balance Due")
    def balance_due(self, obj):
        b = obj.balance_due
        color = "red" if b > 0 else "green"
        return format_html('<span style="color:{}">{}</span>', color, b)


@admin.register(MpesaTransaction)
class MpesaTransactionAdmin(admin.ModelAdmin):
    list_display  = [
        "checkout_request_id", "member", "phone_number", "amount",
        "status", "mpesa_receipt_number", "result_code", "created_at"
    ]
    list_filter   = ["status"]
    search_fields = [
        "checkout_request_id", "mpesa_receipt_number",
        "phone_number", "member__membership_number"
    ]
    readonly_fields = [
        "checkout_request_id", "merchant_request_id", "mpesa_receipt_number",
        "result_code", "result_desc", "raw_response", "created_at", "updated_at"
    ]


@admin.register(PaymentReceipt)
class PaymentReceiptAdmin(admin.ModelAdmin):
    list_display  = ["receipt_number", "invoice", "issued_at"]
    search_fields = ["receipt_number", "invoice__invoice_number"]
    readonly_fields = ["receipt_number", "issued_at"]