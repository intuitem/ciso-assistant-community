"""Decision labels of a quick form: the words shown for accepting and rejecting.

A form may name the two decision buttons (`accept`, `reject`) and the two
results they produce (`accepted`, `rejected`). Stored values and the API keep
`accepted`/`rejected`; only the displayed wording changes.
"""

DECISION_LABEL_KEYS = ("accept", "accepted", "reject", "rejected")
DECISION_LABEL_PAIRS = (("accept", "accepted"), ("reject", "rejected"))
DECISION_LABEL_MAX_LENGTH = 40


def _labels_block_error(labels, where: str) -> str | None:
    if labels is None:
        return None
    if not isinstance(labels, dict):
        return f"{where} must be an object"
    # A YAML key may be a number or a boolean.
    unknown = sorted(str(key) for key in labels if key not in DECISION_LABEL_KEYS)
    if unknown:
        return (
            f"{where} has unknown key(s): {', '.join(unknown)} "
            f"(allowed: {', '.join(DECISION_LABEL_KEYS)})"
        )
    for key in DECISION_LABEL_KEYS:
        if key not in labels:
            continue
        value = labels[key]
        if not isinstance(value, str) or not value.strip():
            return f"{where}.{key} must be a non-empty text"
        if len(value) > DECISION_LABEL_MAX_LENGTH:
            return (
                f"{where}.{key} must be at most {DECISION_LABEL_MAX_LENGTH} characters"
            )
    for first, second in DECISION_LABEL_PAIRS:
        if (first in labels) != (second in labels):
            return f"{where}.{first} and {where}.{second} must be declared together"
    return None


def decision_labels_error(quick_form_data: dict) -> str | None:
    """Why a quick form document's decision labels cannot be shown, or None.

    Checked on the original labels and on every translation, at library load
    and update where the other structural errors of a form are reported."""
    if not isinstance(quick_form_data, dict):
        return None
    if "decision_labels" in quick_form_data:
        error = _labels_block_error(
            quick_form_data.get("decision_labels"), "decision_labels"
        )
        if error:
            return error
    translations = quick_form_data.get("translations")
    if isinstance(translations, dict):
        for locale, translation in translations.items():
            if not isinstance(translation, dict):
                continue
            if "decision_labels" not in translation:
                continue
            error = _labels_block_error(
                translation.get("decision_labels"),
                f"translations.{locale}.decision_labels",
            )
            if error:
                return error
    return None
