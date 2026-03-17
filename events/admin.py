# events/admin.py

from django.contrib import admin
from django.utils.html import format_html
from .models import EventCategory, Event, Ticket, TicketPurchase, Attendance


@admin.register(EventCategory)
class EventCategoryAdmin(admin.ModelAdmin):
    list_display  = ["name", "is_active", "event_count"]
    list_filter   = ["is_active"]
    search_fields = ["name"]

    @admin.display(description="Events")
    def event_count(self, obj):
        return obj.events.count()


class TicketInline(admin.TabularInline):
    model  = Ticket
    extra  = 1
    fields = ["name", "ticket_type", "price", "quota", "is_active", "sale_start", "sale_end"]


class AttendanceInline(admin.TabularInline):
    model         = Attendance
    extra         = 0
    readonly_fields = ["member", "checked_in_at", "check_in_method", "checked_in_by"]
    fields        = readonly_fields + ["checked_out_at", "notes"]
    can_delete    = False


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display    = [
        "title", "category", "status", "start_datetime",
        "venue", "capacity", "seats_remaining", "is_full"
    ]
    list_filter     = ["status", "category", "is_virtual", "county"]
    search_fields   = ["title", "venue", "county"]
    prepopulated_fields = {"slug": ("title",)}
    readonly_fields = [
        "created_at", "updated_at", "seats_remaining", "is_registration_open", "is_full"
    ]
    inlines         = [TicketInline, AttendanceInline]

    fieldsets = (
        ("Identity",   {"fields": ("title", "slug", "category", "description", "banner", "status")}),
        ("Schedule",   {"fields": ("start_datetime", "end_datetime", "registration_deadline")}),
        ("Venue",      {"fields": ("venue", "county", "is_virtual", "virtual_link")}),
        ("Capacity",   {"fields": ("capacity", "seats_remaining", "is_full")}),
        ("Metadata",   {"fields": ("created_by", "created_at", "updated_at", "is_registration_open")}),
    )

    @admin.display(description="Seats Left")
    def seats_remaining(self, obj):
        r = obj.seats_remaining
        if r is None:
            return "∞"
        color = "green" if r > 10 else ("orange" if r > 0 else "red")
        return format_html('<span style="color:{}">{}</span>', color, r)

    @admin.display(description="Full?", boolean=True)
    def is_full(self, obj):
        return obj.is_full


class TicketPurchaseInline(admin.TabularInline):
    model         = TicketPurchase
    extra         = 0
    readonly_fields = ["reference_code", "member", "status", "purchased_at", "confirmed_at"]
    fields        = readonly_fields + ["invoice", "quantity", "notes"]
    can_delete    = False


@admin.register(Ticket)
class TicketAdmin(admin.ModelAdmin):
    list_display  = [
        "name", "event", "ticket_type", "price", "quota",
        "tickets_sold", "quota_remaining", "is_on_sale"
    ]
    list_filter   = ["ticket_type", "is_active", "event__category"]
    search_fields = ["name", "event__title"]
    inlines       = [TicketPurchaseInline]

    @admin.display(description="Sold")
    def tickets_sold(self, obj):
        return obj.tickets_sold

    @admin.display(description="Remaining")
    def quota_remaining(self, obj):
        r = obj.quota_remaining
        return "∞" if r is None else r

    @admin.display(description="On Sale?", boolean=True)
    def is_on_sale(self, obj):
        return obj.is_on_sale


@admin.register(TicketPurchase)
class TicketPurchaseAdmin(admin.ModelAdmin):
    list_display    = [
        "reference_code", "member", "ticket", "status",
        "invoice", "purchased_at", "confirmed_at"
    ]
    list_filter     = ["status", "ticket__event"]
    search_fields   = [
        "reference_code", "member__membership_number",
        "member__user__first_name", "member__user__last_name"
    ]
    readonly_fields = ["reference_code", "purchased_at", "confirmed_at", "cancelled_at"]
    autocomplete_fields = ["member"]

    actions = ["confirm_purchases", "cancel_purchases"]

    @admin.action(description="Confirm selected purchases")
    def confirm_purchases(self, request, queryset):
        for p in queryset.filter(status=TicketPurchase.PurchaseStatus.PENDING):
            p.confirm()
        self.message_user(request, "Selected purchases confirmed.")

    @admin.action(description="Cancel selected purchases")
    def cancel_purchases(self, request, queryset):
        for p in queryset:
            p.cancel()
        self.message_user(request, "Selected purchases cancelled.")


@admin.register(Attendance)
class AttendanceAdmin(admin.ModelAdmin):
    list_display  = [
        "member", "event", "check_in_method",
        "checked_in_at", "checked_out_at", "duration_minutes"
    ]
    list_filter   = ["event", "check_in_method"]
    search_fields = [
        "member__membership_number", "member__user__first_name",
        "member__user__last_name", "event__title"
    ]
    readonly_fields = ["checked_in_at", "duration_minutes"]

    @admin.display(description="Duration (min)")
    def duration_minutes(self, obj):
        return obj.duration_minutes or "—"