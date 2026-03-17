# events/urls.py
from django.urls import path
from . import views

app_name = "events"

urlpatterns = [
    # ── Fixed paths MUST come before <slug:slug> or Django matches them as slugs
    path("",                                  views.event_list,      name="event-list"),
    path("my-tickets/",                       views.my_tickets,      name="my-tickets"),
    path("tickets/<int:purchase_id>/cancel/", views.cancel_ticket,   name="cancel-ticket"),

    # ── Slug-based routes come last
    path("<slug:slug>/",                      views.event_detail,    name="event-detail"),
    path("<slug:slug>/register/",             views.register_event,  name="register"),
    path("<slug:slug>/checkin/",              views.checkin_landing, name="checkin"),
    path("<slug:slug>/checkin/process/",      views.process_checkin, name="process-checkin"),
]