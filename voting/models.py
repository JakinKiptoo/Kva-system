from django.db import models
from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils import timezone
import uuid


class Election(models.Model):
    class Status(models.TextChoices):
        DRAFT      = "DRAFT",      "Draft"
        NOMINATION = "NOMINATION", "Nomination Open"
        VOTING     = "VOTING",     "Voting Open"
        CLOSED     = "CLOSED",     "Closed"
        RESULTS    = "RESULTS",    "Results Published"

    title             = models.CharField(max_length=200)
    description       = models.TextField(blank=True)
    status            = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)

    nomination_start  = models.DateTimeField()
    nomination_end    = models.DateTimeField()
    voting_start      = models.DateTimeField()
    voting_end        = models.DateTimeField()

    created_by        = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="elections_created"
    )
    created_at        = models.DateTimeField(auto_now_add=True)
    updated_at        = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name        = "Election"
        verbose_name_plural = "Elections"
        ordering            = ["-voting_start"]

    def __str__(self):
        return f"{self.title} ({self.status})"

    @property
    def is_voting_open(self):
        now = timezone.now()
        return (
            self.status == self.Status.VOTING
            and self.voting_start <= now <= self.voting_end
        )

    @property
    def is_nomination_open(self):
        now = timezone.now()
        return (
            self.status == self.Status.NOMINATION
            and self.nomination_start <= now <= self.nomination_end
        )

    def total_votes_cast(self):
        return Vote.objects.filter(ballot__election=self).count()


class ElectionPosition(models.Model):
    """A post being contested in an election e.g. President, Secretary."""
    election    = models.ForeignKey(Election, on_delete=models.CASCADE, related_name="positions")
    title       = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    max_winners = models.PositiveSmallIntegerField(default=1)
    order       = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering            = ["order", "title"]
        verbose_name        = "Election Position"
        verbose_name_plural = "Election Positions"
        unique_together     = ("election", "title")

    def __str__(self):
        return f"{self.title} – {self.election.title}"


class Candidate(models.Model):
    class NominationStatus(models.TextChoices):
        PENDING  = "PENDING",  "Pending Review"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"
        WITHDRAWN= "WITHDRAWN","Withdrawn"

    position     = models.ForeignKey(ElectionPosition, on_delete=models.CASCADE, related_name="candidates")
    member       = models.ForeignKey(
        "members.Member", on_delete=models.PROTECT, related_name="candidacies"
    )
    manifesto    = models.TextField(blank=True)
    photo        = models.ImageField(upload_to="voting/candidates/", null=True, blank=True)
    status       = models.CharField(
        max_length=10, choices=NominationStatus.choices, default=NominationStatus.PENDING
    )
    nominated_by = models.ForeignKey(
        "members.Member", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="nominations_made"
    )
    nominated_at = models.DateTimeField(auto_now_add=True)
    reviewed_by  = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="nominations_reviewed"
    )
    review_notes = models.TextField(blank=True)

    class Meta:
        verbose_name        = "Candidate"
        verbose_name_plural = "Candidates"
        unique_together     = ("position", "member")
        ordering            = ["position", "member__membership_number"]

    def __str__(self):
        return f"{self.member.user.get_full_name()} for {self.position.title}"

    def clean(self):
        # Candidate must be an active member
        if not self.member.is_active_member:
            raise ValidationError(
                f"{self.member.user.get_full_name()} is not an active member and cannot be nominated."
            )

    @property
    def vote_count(self):
        return self.votes.count()


class Ballot(models.Model):
    """
    Represents a voter's participation token for a given election.
    Created once per eligible member per election to enforce One-Member-One-Vote.
    """
    election  = models.ForeignKey(Election, on_delete=models.CASCADE, related_name="ballots")
    voter     = models.ForeignKey(
        "members.Member", on_delete=models.PROTECT, related_name="ballots"
    )
    token     = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    has_voted = models.BooleanField(default=False)
    voted_at  = models.DateTimeField(null=True, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        verbose_name        = "Ballot"
        verbose_name_plural = "Ballots"
        unique_together     = ("election", "voter")  # ← one ballot per member per election

    def __str__(self):
        voted = "✓" if self.has_voted else "✗"
        return f"{self.voter} | {self.election.title} [{voted}]"

    def clean(self):
        if not self.voter.is_active_member:
            raise ValidationError(
                f"{self.voter.user.get_full_name()} must be an active member to receive a ballot."
            )

    def mark_voted(self, ip=None):
        if self.has_voted:
            raise ValidationError("This ballot has already been used.")
        self.has_voted = True
        self.voted_at  = timezone.now()
        if ip:
            self.ip_address = ip
        self.save(update_fields=["has_voted", "voted_at", "ip_address"])


class Vote(models.Model):
    """
    An individual vote cast by a member for a candidate in a position.
    Linked to a Ballot to ensure the member voted and cannot vote again.
    The voter's identity is intentionally NOT stored here to preserve anonymity;
    only the Ballot (which has a UUID token) is linked.

    `position` is a direct FK (denormalised from candidate.position) so that
    Django's unique_together constraint can be expressed on concrete columns —
    Django cannot follow relationship spans (candidate__position) in constraints.
    It is populated automatically in save() and should never be set manually.
    """
    ballot    = models.ForeignKey(Ballot, on_delete=models.PROTECT, related_name="votes")
    candidate = models.ForeignKey(Candidate, on_delete=models.PROTECT, related_name="votes")
    position  = models.ForeignKey(
        ElectionPosition, on_delete=models.PROTECT, related_name="votes",
        editable=False,
        help_text="Auto-populated from candidate.position — do not set manually.",
    )
    cast_at   = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name        = "Vote"
        verbose_name_plural = "Votes"
        # One vote per position per ballot — enforced at DB level on concrete columns.
        unique_together = ("ballot", "position")
        ordering        = ["-cast_at"]

    def __str__(self):
        return f"Vote for {self.candidate} (ballot {self.ballot.token})"

    def save(self, *args, **kwargs):
        # Always sync position from candidate before hitting the DB.
        self.position = self.candidate.position
        super().save(*args, **kwargs)

    def clean(self):
        voter = self.ballot.voter

        # ── Eligibility gate 1: membership status must be ACTIVE ──────────────
        # Re-checked at cast time because a member's status could be suspended
        # or cancelled *after* their ballot was issued.
        if voter.status != voter.Status.ACTIVE:
            raise ValidationError(
                f"{voter.user.get_full_name()}'s membership status is "
                f"'{voter.get_status_display()}' — only Active members may vote."
            )

        # ── Eligibility gate 2: membership must not have expired ──────────────
        if voter.is_expired:
            raise ValidationError(
                f"{voter.user.get_full_name()}'s membership expired on "
                f"{voter.membership_expiry}. Please renew before voting."
            )

        # ── Election window check ─────────────────────────────────────────────
        if not self.ballot.election.is_voting_open:
            raise ValidationError("Voting is not currently open for this election.")

        # ── Cross-election integrity check ────────────────────────────────────
        if self.candidate.position.election != self.ballot.election:
            raise ValidationError("Candidate does not belong to this election.")

        # ── One-vote-per-position guard (DB unique_together is the final backstop) ──
        already_voted = Vote.objects.filter(
            ballot=self.ballot,
            position=self.candidate.position,
        ).exists()
        if already_voted:
            raise ValidationError("You have already voted for this position.")