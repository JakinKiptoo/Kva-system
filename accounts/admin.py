from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.utils.translation import gettext_lazy as _
from .models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    ordering          = ["email"]
    list_display      = ["email", "first_name", "last_name", "role", "is_active", "date_joined"]
    list_filter       = ["role", "is_active", "is_staff"]
    search_fields     = ["email", "first_name", "last_name", "phone_number"]
    readonly_fields   = ["date_joined", "last_login"]

    fieldsets = (
        (None,               {"fields": ("email", "password")}),
        (_("Personal Info"), {"fields": ("first_name", "last_name", "phone_number")}),
        (_("Roles & Perms"), {"fields": ("role", "is_active", "is_staff", "is_superuser",
                                         "groups", "user_permissions")}),
        (_("Timestamps"),    {"fields": ("date_joined", "last_login")}),
    )
    add_fieldsets = (
        (None, {
            "classes": ("wide",),
            "fields":  ("email", "first_name", "last_name", "role",
                        "phone_number", "password1", "password2"),
        }),
    )
