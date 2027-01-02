"""Targets a quick form publication may write to when a response is accepted.

A fixed list, never "write any field": each target knows its subject model,
the permission the reviewer needs on the subject, how to check its config
against the form, how to work out the value from a response, and how to write
it. Forms reference targets by key in `on_accept`.
"""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Proposal:
    """What a target would write, or why it cannot."""

    ok: bool
    value: Any = None
    display: str = ""
    reason: str = ""
    overridden: bool = False
    note: str = ""
    extra: dict = field(default_factory=dict)

    @classmethod
    def refuse(cls, reason: str) -> "Proposal":
        return cls(ok=False, reason=reason)


class Target:
    key: str = ""
    #: app_label.ModelName of the subject this target writes to.
    subject_model: str = ""
    #: Permission codename the reviewer needs on the subject.
    permission: str = ""
    #: i18n key of the target's name.
    label: str = ""
    #: Previews nothing until every required question is answered.
    needs_required_answers: bool = False
    #: i18n key of the sentence telling respondents what the target does.
    effect: str = ""
    #: Refusals that mean nothing to write by design: they do not hold back
    #: applying the other targets on submit.
    idle_reasons: frozenset[str] = frozenset()
    #: Refusals the reviewer has to settle first: nothing can be accepted.
    blocking_reasons: frozenset[str] = frozenset()
    #: Permission needed in the response's domain to create a missing subject;
    #: empty when the target cannot create one.
    create_permission: str = ""

    def validate_config(self, config: dict, quick_form) -> list[str]:
        """Errors that make the config unusable with this form."""
        return []

    def effects(self, config: dict) -> list[dict]:
        """What the target does with this config, for respondents."""
        return [{"label": self.label, "text": self.effect}]

    def health(self, config: dict, quick_form, cache: dict | None = None) -> list[str]:
        """Why the config cannot apply on this instance: its own errors, plus
        what it names that is missing here. `cache` is shared across the forms
        of one request, for lookups that do not depend on the form."""
        return self.validate_config(config, quick_form)

    def applies_to(self, subject) -> bool:
        """Whether this subject can be assessed for the target at all: no form
        is offered on, nor writes to, a subject it does not apply to."""
        return True

    def current(self, subject) -> tuple[Any, str]:
        """The subject's current value and its display."""
        raise NotImplementedError

    def origin(self, subject, response) -> dict | None:
        """Another form the current value came from, which accepting replaces."""
        return None

    def resolve(self, response, config: dict, override: dict | None = None) -> Proposal:
        raise NotImplementedError

    def apply(self, subject, proposal: Proposal, *, response, user) -> None:
        raise NotImplementedError

    def affects(self, subject, user) -> str:
        """Names of other objects that follow this write, "…" for the ones
        `user` may not view."""
        return ""

    def refusal(self, user, response, config: dict) -> str:
        """Why this user may not write what the target reaches beyond its subject."""
        return ""

    def display(self, value, text: str, user) -> str:
        """`text`, the display of `value`, without what `user` may not view."""
        return text

    def link(self, application, user) -> str | None:
        """Where the applied result lives, when that is not the subject itself."""
        return None

    def new_subject(self, response, config: dict) -> Proposal:
        return Proposal.refuse("noSubject")

    def create_subject(self, fields: dict, response, user):
        raise NotImplementedError


TARGETS: dict[str, Target] = {}


def register(target_cls: type[Target]) -> type[Target]:
    TARGETS[target_cls.key] = target_cls()
    return target_cls


def get_target(key: str) -> Target | None:
    return TARGETS.get(key)
