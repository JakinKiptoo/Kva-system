# voting/urls.py
# ─────────────────────────────────────────────────────────────────────────────
# Include in config/urls.py:
#   path("voting/", include("voting.urls", namespace="voting")),
# ─────────────────────────────────────────────────────────────────────────────

from django.urls import path
from . import views

app_name = "voting"

urlpatterns = [
    # Election list — shows all open/past elections for the member
    path(
        "",
        views.election_list,
        name="election-list",
    ),

    # Ballot page — GET renders the ballot, POST goes to submit-vote
    path(
        "<int:election_id>/ballot/",
        views.ballot_view,
        name="ballot",
    ),

    # Vote submission — POST only
    path(
        "<int:election_id>/vote/submit/",
        views.submit_vote,
        name="submit-vote",
    ),

    # Confirmation page shown after a successful submission
    path(
        "<int:election_id>/vote/confirmation/",
        views.vote_confirmation,
        name="vote-confirmation",
    ),

    # Published results page
    path(
        "<int:election_id>/results/",
        views.election_results,
        name="election-results",
    ),
]