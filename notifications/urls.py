# notifications/urls.py
from django.urls import path
from . import views

app_name = "notifications"

urlpatterns = [
    path("",                     views.notification_dashboard, name="dashboard"),
    path("sms/send/",            views.send_sms_view,          name="send-sms"),
    path("email/send/",          views.send_email_view,        name="send-email"),
    path("batches/",             views.batch_list,             name="batch-list"),
    path("batches/<int:batch_id>/", views.batch_detail,        name="batch-detail"),
    path("webhooks/sms/delivery/", views.sms_delivery_webhook, name="sms-delivery-webhook"),
]