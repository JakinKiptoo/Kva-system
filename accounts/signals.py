from django.contrib.auth.models import Group, Permission
from django.db.models.signals import post_migrate
from django.dispatch import receiver


@receiver(post_migrate)
def create_roles(sender, **kwargs):

    # Get permissions
    all_permissions = Permission.objects.all()

    view_permissions = Permission.objects.filter(codename__startswith='view')

    edit_permissions = Permission.objects.filter(
        codename__startswith='add'
    ) | Permission.objects.filter(
        codename__startswith='change'
    )

    delete_permissions = Permission.objects.filter(
        codename__startswith='delete'
    )

    approve_permissions = Permission.objects.filter(
        codename__startswith='approve'
    )

    # Define role permissions
    roles = {
        "Super Admin": all_permissions,

        "Admin": view_permissions | edit_permissions | delete_permissions | approve_permissions,

        "Secretariat": view_permissions | edit_permissions,

        "Member": view_permissions,

        "Auditor": view_permissions,
    }

    for role_name, permissions in roles.items():
        group, created = Group.objects.get_or_create(name=role_name)
        group.permissions.set(permissions)