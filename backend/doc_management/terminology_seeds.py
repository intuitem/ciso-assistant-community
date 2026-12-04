# Built-in document types (Terminology field_path "document.type").
# Names are the stable keys stored by clients (portal tiles, template frontmatter,
# workflow libraries) and used by the frontend for icons, so never rename them.
DEFAULT_DOCUMENT_TYPES = [
    {
        "name": name,
        "builtin": True,
        "field_path": "document.type",
        "is_visible": True,
        "translations": translations,
    }
    for name, translations in [
        ("policy", {"en": "Policy", "fr": "Politique"}),
        ("procedure", {"en": "Procedure", "fr": "Procédure"}),
        ("charter", {"en": "Charter", "fr": "Charte"}),
        ("record", {"en": "Record", "fr": "Enregistrement"}),
        ("meeting_minutes", {"en": "Meeting minutes", "fr": "Compte rendu"}),
        ("other", {"en": "Other", "fr": "Autre"}),
    ]
]
