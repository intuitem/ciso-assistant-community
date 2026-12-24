import json
from pathlib import Path

# Built-in document types (Terminology field_path "document.type").
# Names are the stable keys stored by clients (portal tiles, template frontmatter,
# workflow libraries) and used by the frontend for icons, so never rename them.
# Labels: same as frontend/messages, minus those two types share in a language.
_TRANSLATIONS = json.loads(
    (Path(__file__).parent / "document_type_translations.json").read_text(
        encoding="utf-8"
    )
)

DEFAULT_DOCUMENT_TYPES = [
    {
        "name": name,
        "builtin": True,
        "field_path": "document.type",
        "is_visible": True,
        "translations": translations,
    }
    for name, translations in _TRANSLATIONS.items()
]
