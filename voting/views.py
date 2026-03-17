# voting/views.py
# ─────────────────────────────────────────────────────────────────────────────
# Member-facing election portal.
#
# Views
# ─────
#   election_list        — all VOTING/RESULTS elections visible to members
#   ballot_view          — the main voting page; renders positions + candidates
#   submit_vote          — POST target; validates and persists all votes atomically
#   vote_confirmation    — success page shown after a ballot is cast
#   election_results     — public results page (only when election.status=RESULTS)
#
# Security model
# ──────────────
#   • login_required on every view
#   • _get_member_or_403 — non-members (staff, auditors) cannot enter the portal
#   • Ballot must exist for this member+election (secretariat issues ballots)
#   • ballot.has_voted guard prevents re-submission at view layer
#   • Vote.clean() is the authoritative 3-layer eligibility check (re-checks
#     member status + expiry at the instant of casting)
#   • The entire vote submission is wrapped in transaction.atomic() so a partial
#     failure (e.g. ValidationError on position 3 of 5) rolls back ALL votes
# ─────────────────────────────────────────────────────────────────────────────

import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.views.decorators.cache import never_cache
from django.db import IntegrityError
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import BallotVoteForm
from .models import Ballot, Candidate, Election, ElectionPosition, Vote

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _get_member_or_403(request):
    """
    Return the Member profile for the logged-in user.
    Non-member staff are redirected to /dashboard/ with a message
    rather than receiving a bare 403.
    Raises _StaffRedirect sentinel — each view must catch and redirect.
    """
    try:
        return request.user.member_profile
    except Exception:
        raise _StaffRedirect()


class _StaffRedirect(Exception):
    """Sentinel: user is authenticated but has no Member profile."""
    pass


def _get_client_ip(request) -> str:
    """Extract the real client IP, honouring X-Forwarded-For if set."""
    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    if xff:
        return xff.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR", "")


def _positions_with_approved_candidates(election: Election):
    """
    Return ElectionPositions for this election, each with its approved
    Candidates pre-fetched (including member + user for display).
    """
    approved_qs = (
        Candidate.objects
        .filter(status=Candidate.NominationStatus.APPROVED)
        .select_related("member__user", "member__category")
        .order_by("member__membership_number")
    )
    return (
        election.positions
        .prefetch_related(Prefetch("candidates", queryset=approved_qs))
        .order_by("order", "title")
    )


# ─────────────────────────────────────────────────────────────────────────────
# 1. Election List
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def election_list(request):
    """
    Show all elections in VOTING or RESULTS status.
    DRAFT and NOMINATION elections are admin-only and not shown here.

    Template: voting/election_list.html
    Context:
        elections_open    — Election QS (status=VOTING, voting window active)
        elections_closed  — Election QS (status=RESULTS, results published)
        member            — Member instance
        member_ballots    — {election_id: Ballot} — pre-loaded for this member
    """
    try:
        member = _get_member_or_403(request)
    except _StaffRedirect:
        messages.info(request, "Staff accounts use the admin panel, not the member voting portal.")
        return redirect("/dashboard/")

    visible_statuses = [Election.Status.VOTING, Election.Status.RESULTS]
    elections = (
        Election.objects
        .filter(status__in=visible_statuses)
        .prefetch_related("positions")
        .order_by("-voting_start")
    )

    # Pre-load this member's ballots for quick lookup in template
    ballot_qs = Ballot.objects.filter(
        election__in=elections,
        voter=member,
    ).select_related("election")
    member_ballots = {b.election_id: b for b in ballot_qs}

    elections_open   = [e for e in elections if e.status == Election.Status.VOTING]
    elections_closed = [e for e in elections if e.status == Election.Status.RESULTS]

    return render(request, "voting/election_list.html", {
        "member":           member,
        "elections_open":   elections_open,
        "elections_closed": elections_closed,
        "member_ballots":   member_ballots,
    })


# ─────────────────────────────────────────────────────────────────────────────
# 2. Ballot View (GET — display the ballot paper)
# ─────────────────────────────────────────────────────────────────────────────

@login_required
@never_cache
def ballot_view(request, election_id: int):
    """
    Render the ballot paper for a specific election.

    Pre-conditions checked:
        • Member has a Ballot record for this election
        • Ballot has not already been used (has_voted=False)
        • Election is currently in VOTING status and within the time window
        • Member is still active + non-expired (Vote.clean() re-checks, but we
          give a friendly message here rather than a raw ValidationError)

    Template: voting/ballot.html
    Context:
        election    — Election
        ballot      — Ballot
        member      — Member
        positions   — QS of ElectionPosition (each with .candidates pre-fetched)
        form        — BallotVoteForm (unbound on GET)
        voted_positions — set of position PKs already voted on (always empty on
                          first visit; shown on error re-render after partial fail)
    """
    try:
        member = _get_member_or_403(request)
    except _StaffRedirect:
        messages.info(request, "Staff accounts use the admin panel, not the member voting portal.")
        return redirect("/dashboard/")
    election = get_object_or_404(Election, pk=election_id)

    # ── Gate 1: election must be in voting status ────────────────────────────
    if election.status != Election.Status.VOTING:
        messages.error(
            request,
            f"Voting for '{election.title}' is not currently open."
        )
        return redirect("voting:election-list")

    # ── Gate 2: voting window must be active ─────────────────────────────────
    if not election.is_voting_open:
        messages.warning(
            request,
            f"The voting window for '{election.title}' has not started yet "
            f"or has already closed."
        )
        return redirect("voting:election-list")

    # ── Gate 3: member must have a ballot ────────────────────────────────────
    try:
        ballot = Ballot.objects.get(election=election, voter=member)
    except Ballot.DoesNotExist:
        messages.error(
            request,
            "You do not have a ballot for this election. "
            "Please contact the KVA secretariat if you believe this is an error."
        )
        return redirect("voting:election-list")

    # ── Gate 4: ballot not already used ──────────────────────────────────────
    if ballot.has_voted:
        messages.info(
            request,
            f"You have already cast your vote for '{election.title}'."
        )
        return redirect("voting:vote-confirmation", election_id=election_id)

    # ── Gate 5: member still active ──────────────────────────────────────────
    if not member.is_active_member:
        messages.error(
            request,
            "Your membership is not currently active. "
            "Only active members may vote. Please contact the secretariat."
        )
        return redirect("voting:election-list")

    positions = _positions_with_approved_candidates(election)
    form      = BallotVoteForm(positions=positions)

    return render(request, "voting/ballot.html", {
        "election":        election,
        "ballot":          ballot,
        "member":          member,
        "positions":       positions,
        "form":            form,
        "voted_positions": set(),
    })


# ─────────────────────────────────────────────────────────────────────────────
# 3. Submit Vote (POST)
# ─────────────────────────────────────────────────────────────────────────────

@login_required
@require_POST
@never_cache
def submit_vote(request, election_id: int):
    """
    POST /voting/<election_id>/vote/submit/

    Validates the submitted ballot form and persists all votes atomically.

    On success  → redirect to vote-confirmation
    On failure  → re-render ballot.html with form errors intact

    Atomicity guarantee: if ANY vote fails (ValidationError from Vote.clean()
    or IntegrityError from the DB unique_together backstop), ALL votes for
    this submission are rolled back and the member may try again.
    """
    try:
        member = _get_member_or_403(request)
    except _StaffRedirect:
        messages.info(request, "Staff accounts use the admin panel, not the member voting portal.")
        return redirect("/dashboard/")
    election = get_object_or_404(Election, pk=election_id)

    # Re-run the same gates as ballot_view — never trust that the POST
    # comes from a page that passed the GET checks.
    if not election.is_voting_open:
        messages.error(request, "Voting is no longer open for this election.")
        return redirect("voting:election-list")

    try:
        ballot = Ballot.objects.get(election=election, voter=member)
    except Ballot.DoesNotExist:
        messages.error(request, "No ballot found for your account in this election.")
        return redirect("voting:election-list")

    # ── Security check 1: duplicate vote guard ───────────────────────────────
    # Checked at view layer; DB unique_together on (election, voter) is backstop.
    if ballot.has_voted:
        messages.warning(request, "You have already submitted your ballot for this election.")
        return redirect("voting:vote-confirmation", election_id=election_id)

    # ── Security check 2: membership must be ACTIVE ───────────────────────────
    if member.status != member.Status.ACTIVE:
        messages.error(
            request,
            f"Your membership status is '{member.get_status_display()}'. "
            "Only Active members may cast a vote."
        )
        return redirect("voting:election-list")

    # ── Security check 3: membership must not be expired ─────────────────────
    if member.is_expired:
        messages.error(
            request,
            f"Your membership expired on {member.membership_expiry}. "
            "Please renew your membership before voting."
        )
        return redirect("voting:election-list")

    positions = _positions_with_approved_candidates(election)
    form      = BallotVoteForm(positions=positions, data=request.POST)

    if not form.is_valid():
        # Re-render ballot with validation errors — member sees which positions
        # they missed or where an invalid selection was made.
        messages.error(
            request,
            "Please make a selection for every position before submitting."
        )
        return render(request, "voting/ballot.html", {
            "election":        election,
            "ballot":          ballot,
            "member":          member,
            "positions":       positions,
            "form":            form,
            "voted_positions": set(),
        })

    # ── Persist all votes atomically ─────────────────────────────────────────
    candidate_map = form.get_candidate_objects()  # {position_pk: Candidate}
    ip            = _get_client_ip(request)

    try:
        with transaction.atomic():
            for position_pk, candidate in candidate_map.items():
                vote = Vote(ballot=ballot, candidate=candidate)
                vote.full_clean()   # triggers Vote.clean() — all 3 eligibility layers
                vote.save()

            ballot.mark_voted(ip=ip)

        logger.info(
            "VOTE_CAST  election_id=%s  ballot_token=%s  member=%s  ip=%s",
            election_id,
            str(ballot.token)[:8] + "…",
            member.membership_number,
            ip,
        )
        messages.success(request, "Your vote has been recorded. Thank you for participating.")
        return redirect("voting:vote-confirmation", election_id=election_id)

    except ValidationError as exc:
        # Vote.clean() raised an eligibility error after form validation passed
        messages.error(request, f"Your vote could not be recorded: {exc.message}")
        logger.warning(
            "VOTE_VALIDATION_ERROR  election_id=%s  member=%s  error=%s",
            election_id, member.membership_number, exc.message
        )
        return render(request, "voting/ballot.html", {
            "election":        election,
            "ballot":          ballot,
            "member":          member,
            "positions":       positions,
            "form":            form,
            "voted_positions": set(),
        })

    except IntegrityError:
        # DB unique_together backstop fired — member somehow submitted twice
        messages.warning(
            request,
            "It appears your vote was already recorded. "
            "If you believe this is an error, please contact the secretariat."
        )
        logger.error(
            "VOTE_INTEGRITY_ERROR  election_id=%s  member=%s  (duplicate detected)",
            election_id, member.membership_number
        )
        return redirect("voting:vote-confirmation", election_id=election_id)


# ─────────────────────────────────────────────────────────────────────────────
# 4. Vote Confirmation
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def vote_confirmation(request, election_id: int):
    """
    Shown after a ballot is successfully cast.
    Also shown if a member navigates here having already voted.

    Template: voting/vote_confirmation.html
    Context:
        election — Election
        ballot   — Ballot (has_voted=True, voted_at timestamp)
        member   — Member
    """
    try:
        member = _get_member_or_403(request)
    except _StaffRedirect:
        messages.info(request, "Staff accounts use the admin panel, not the member voting portal.")
        return redirect("/dashboard/")
    election = get_object_or_404(Election, pk=election_id)

    try:
        ballot = Ballot.objects.get(election=election, voter=member)
    except Ballot.DoesNotExist:
        return redirect("voting:election-list")

    return render(request, "voting/vote_confirmation.html", {
        "election": election,
        "ballot":   ballot,
        "member":   member,
    })


# ─────────────────────────────────────────────────────────────────────────────
# 5. Public Election Results
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def election_results(request, election_id: int):
    """
    Display the official results for a completed election.
    Only available once election.status == RESULTS (set by the secretariat).

    For each position, candidates are listed in descending vote-count order.
    max_winners is shown so members can see if it was a multi-winner race.

    Template: voting/election_results.html
    Context:
        election        — Election
        member          — Member
        positions_data  — list of dicts:
            {
              "position":    ElectionPosition,
              "candidates":  [Candidate, …] ordered by vote_count desc,
              "winner_count": int (number of seats won = min(max_winners, approved)),
              "total_votes": int,
            }
        total_ballots_issued  — int
        total_votes_cast      — int
        turnout_pct           — float (0–100)
        show_download         — bool (True if reports app URL is available)
    """
    try:
        member = _get_member_or_403(request)
    except _StaffRedirect:
        messages.info(request, "Staff accounts use the admin panel, not the member voting portal.")
        return redirect("/dashboard/")
    election = get_object_or_404(Election, pk=election_id)

    if election.status != Election.Status.RESULTS:
        messages.info(
            request,
            "Results for this election have not been published yet."
        )
        return redirect("voting:election-list")

    # Fetch positions with approved candidates, annotate vote counts in Python
    # (avoids a custom DB annotation while keeping Vote.vote_count readable)
    positions_data = []
    for position in election.positions.order_by("order", "title"):
        candidates = list(
            position.candidates
            .filter(status=Candidate.NominationStatus.APPROVED)
            .select_related("member__user", "member__category")
            .prefetch_related("votes")
        )
        # Sort by vote count descending — stable sort keeps nomination order for ties
        candidates.sort(key=lambda c: c.vote_count, reverse=True)
        total_pos_votes = sum(c.vote_count for c in candidates)

        positions_data.append({
            "position":     position,
            "candidates":   candidates,
            "winner_count": min(position.max_winners, len(candidates)),
            "total_votes":  total_pos_votes,
        })

    total_ballots_issued = election.ballots.count()
    total_ballots_used   = election.ballots.filter(has_voted=True).count()
    turnout_pct = (
        (total_ballots_used / total_ballots_issued * 100)
        if total_ballots_issued > 0 else 0
    )

    return render(request, "voting/election_results.html", {
        "election":             election,
        "member":               member,
        "positions_data":       positions_data,
        "total_ballots_issued": total_ballots_issued,
        "total_votes_cast":     total_ballots_used,
        "turnout_pct":          round(turnout_pct, 1),
        "show_download":        True,
    })