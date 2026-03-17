from django.contrib import admin
from django.utils.html import format_html
from .models import Election, ElectionPosition, Candidate, Ballot, Vote


class ElectionPositionInline(admin.TabularInline):
    model  = ElectionPosition
    extra  = 1
    fields = ["title", "description", "max_winners", "order"]


@admin.register(Election)
class ElectionAdmin(admin.ModelAdmin):
    list_display    = [
        "title", "status", "nomination_start", "nomination_end",
        "voting_start", "voting_end", "total_votes_cast"
    ]
    list_filter     = ["status"]
    search_fields   = ["title"]
    readonly_fields = ["created_at", "updated_at", "total_votes_cast"]
    inlines         = [ElectionPositionInline]

    fieldsets = (
        ("General",    {"fields": ("title", "description", "status", "created_by")}),
        ("Nomination", {"fields": ("nomination_start", "nomination_end")}),
        ("Voting",     {"fields": ("voting_start", "voting_end")}),
        ("Metadata",   {"fields": ("created_at", "updated_at", "total_votes_cast")}),
    )

    @admin.display(description="Total Votes Cast")
    def total_votes_cast(self, obj):
        return obj.total_votes_cast()


@admin.register(ElectionPosition)
class ElectionPositionAdmin(admin.ModelAdmin):
    list_display  = ["title", "election", "max_winners", "candidate_count"]
    list_filter   = ["election"]
    search_fields = ["title", "election__title"]

    @admin.display(description="Candidates")
    def candidate_count(self, obj):
        return obj.candidates.filter(status="APPROVED").count()


@admin.register(Candidate)
class CandidateAdmin(admin.ModelAdmin):
    list_display    = [
        "member", "position", "status", "vote_count", "nominated_at"
    ]
    list_filter     = ["status", "position__election"]
    search_fields   = [
        "member__membership_number", "member__user__first_name",
        "member__user__last_name", "position__title"
    ]
    readonly_fields = ["nominated_at", "vote_count"]
    autocomplete_fields = ["member"]

    @admin.display(description="Votes")
    def vote_count(self, obj):
        return obj.vote_count

    actions = ["approve_candidates", "reject_candidates"]

    @admin.action(description="Approve selected candidates")
    def approve_candidates(self, request, queryset):
        updated = queryset.update(status="APPROVED", reviewed_by=request.user)
        self.message_user(request, f"{updated} candidate(s) approved.")

    @admin.action(description="Reject selected candidates")
    def reject_candidates(self, request, queryset):
        updated = queryset.update(status="REJECTED", reviewed_by=request.user)
        self.message_user(request, f"{updated} candidate(s) rejected.")


@admin.register(Ballot)
class BallotAdmin(admin.ModelAdmin):
    list_display    = ["voter", "election", "has_voted", "voted_at", "ip_address"]
    list_filter     = ["has_voted", "election"]
    search_fields   = ["voter__membership_number", "voter__user__email"]
    readonly_fields = ["token", "has_voted", "voted_at", "ip_address"]

    def has_add_permission(self, request):
        return False  # Ballots created programmatically only


@admin.register(Vote)
class VoteAdmin(admin.ModelAdmin):
    """
    Votes are sensitive — restricted to read-only in admin for audit purposes.
    Voter identity is intentionally hidden; only ballot token and candidate are shown.
    """
    list_display    = ["ballot_token", "candidate", "cast_at"]
    list_filter     = ["candidate__position__election", "candidate__position"]
    readonly_fields = ["ballot", "candidate", "cast_at"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False  # Votes must never be deleted

    @admin.display(description="Ballot Token")
    def ballot_token(self, obj):
        return str(obj.ballot.token)[:8] + "…"