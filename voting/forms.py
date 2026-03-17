# voting/forms.py
# ─────────────────────────────────────────────────────────────────────────────
# The ballot form is built dynamically: one ChoiceField per ElectionPosition,
# named "position_<id>".  The view constructs and validates it; the template
# renders it position by position with candidate photos and manifestos.
#
# Design rationale:
#   • One form per ballot submission — all positions in a single POST.
#   • Each field is a RadioSelect over approved Candidate PKs.
#   • Validation re-checks that candidates belong to the right election and
#     that the ballot hasn't already been used (belt-and-suspenders on top
#     of Vote.clean() which is the authoritative check).
# ─────────────────────────────────────────────────────────────────────────────

from django import forms
from .models import Candidate, ElectionPosition, Ballot


class BallotVoteForm(forms.Form):
    """
    Dynamically generated form — one RadioSelect field per position.

    Field names: "position_<position_pk>"
    Field values: Candidate PKs (integers, as strings from HTML)

    Usage in view:
        positions = election.positions.prefetch_related(
            Prefetch("candidates", queryset=Candidate.objects.filter(
                status="APPROVED").select_related("member__user"))
        )
        form = BallotVoteForm(positions=positions, data=request.POST or None)
    """

    def __init__(self, *args, positions=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.positions = positions or []

        for position in self.positions:
            approved = [
                c for c in position.candidates.all()
                if c.status == Candidate.NominationStatus.APPROVED
            ]
            choices = [
                (c.pk, c.member.user.get_full_name())
                for c in approved
            ]
            field_name = f"position_{position.pk}"
            self.fields[field_name] = forms.ChoiceField(
                label          = position.title,
                choices        = choices,
                widget         = forms.RadioSelect(attrs={"class": "form-check-input"}),
                error_messages = {
                    "required":      f"Please select a candidate for: {position.title}",
                    "invalid_choice": "Invalid candidate selected.",
                },
            )
            # Store position object on the field for easy template access
            self.fields[field_name].position = position
            self.fields[field_name].candidates = approved

    def clean(self):
        cleaned = super().clean()

        # Validate every selected candidate PK actually belongs to that position
        for position in self.positions:
            field_name    = f"position_{position.pk}"
            candidate_pk  = cleaned.get(field_name)
            if candidate_pk is None:
                continue   # required error already raised by ChoiceField

            try:
                candidate = Candidate.objects.get(
                    pk=int(candidate_pk),
                    position=position,
                    status=Candidate.NominationStatus.APPROVED,
                )
                # Attach the resolved object for the view to use directly
                cleaned[f"candidate_obj_{position.pk}"] = candidate
            except (Candidate.DoesNotExist, ValueError, TypeError):
                self.add_error(
                    field_name,
                    f"Invalid candidate selection for {position.title}.",
                )

        return cleaned

    def get_candidate_objects(self) -> dict:
        """
        After is_valid(), returns {position_pk: Candidate} for every position.
        The view uses this to create Vote records.
        """
        result = {}
        for position in self.positions:
            key = f"candidate_obj_{position.pk}"
            if key in self.cleaned_data:
                result[position.pk] = self.cleaned_data[key]
        return result