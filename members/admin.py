from django.contrib import admin
from django.utils.html import format_html
from .models import MemberCategory, MemberSubCategory, Member, MemberDocument


class MemberSubCategoryInline(admin.TabularInline):
    model  = MemberSubCategory
    extra  = 1
    fields = ["name", "fee_override", "is_active"]


@admin.register(MemberCategory)
class MemberCategoryAdmin(admin.ModelAdmin):
    list_display  = ["name", "annual_fee", "is_active", "subcategory_count"]
    list_filter   = ["is_active"]
    search_fields = ["name"]
    inlines       = [MemberSubCategoryInline]

    @admin.display(description="Sub-categories")
    def subcategory_count(self, obj):
        return obj.subcategories.count()


@admin.register(MemberSubCategory)
class MemberSubCategoryAdmin(admin.ModelAdmin):
    list_display  = ["name", "category", "effective_fee", "is_active"]
    list_filter   = ["category", "is_active"]
    search_fields = ["name", "category__name"]


class MemberDocumentInline(admin.TabularInline):
    model            = MemberDocument
    extra            = 0
    fields           = ("doc_type", "title", "file", "is_verified", "notes", "uploaded_by", "uploaded_at")
    readonly_fields  = ("uploaded_by", "uploaded_at")
    show_change_link = True

    def save_model(self, request, obj, form, change):
        if not obj.pk:
            obj.uploaded_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(Member)
class MemberAdmin(admin.ModelAdmin):
    inlines       = [MemberDocumentInline]
    list_display  = [
        "membership_number", "full_name", "category", "status",
        "membership_expiry", "days_left", "is_active_member"
    ]
    list_filter   = ["status", "category", "county", "gender"]
    search_fields = [
        "membership_number", "user__first_name", "user__last_name",
        "user__email", "national_id"
    ]
    readonly_fields     = ["created_at", "updated_at", "is_expired", "days_until_expiry"]
    autocomplete_fields = ["user"]

    fieldsets = (
        ("Account",    {"fields": ("user", "membership_number", "status")}),
        ("Category",   {"fields": ("category", "subcategory")}),
        ("Bio",        {"fields": ("gender", "date_of_birth", "national_id", "kra_pin",
                                   "address", "county", "employer", "qualification",
                                   "profile_photo")}),
        ("Membership", {"fields": ("date_joined", "membership_expiry",
                                   "is_expired", "days_until_expiry")}),
        ("Timestamps", {"fields": ("created_at", "updated_at")}),
    )

    @admin.display(description="Full Name")
    def full_name(self, obj):
        return obj.user.get_full_name()

    @admin.display(description="Days Left")
    def days_left(self, obj):
        d = obj.days_until_expiry
        if d is None:
            return "—"
        color = "green" if d > 30 else ("orange" if d >= 0 else "red")
        return format_html('<span style="color:{}">{}</span>', color, d)

    @admin.display(description="Active?", boolean=True)
    def is_active_member(self, obj):
        return obj.is_active_member

    actions = ["renew_one_year", "sync_expiry_status"]

    @admin.action(description="Renew selected members by 1 year")
    def renew_one_year(self, request, queryset):
        for member in queryset:
            member.renew_membership(years=1)
        self.message_user(request, f"{queryset.count()} member(s) renewed.")

    @admin.action(description="Sync expiry status for selected members")
    def sync_expiry_status(self, request, queryset):
        for member in queryset:
            member.sync_expiry_status()
        self.message_user(request, "Expiry status synced.")


@admin.register(MemberDocument)
class MemberDocumentAdmin(admin.ModelAdmin):
    list_display    = ["member", "doc_type", "title", "is_verified", "uploaded_at", "uploaded_by"]
    list_filter     = ["doc_type", "is_verified"]
    search_fields   = ["member__membership_number", "member__user__last_name", "title"]
    readonly_fields = ["uploaded_at", "uploaded_by"]
