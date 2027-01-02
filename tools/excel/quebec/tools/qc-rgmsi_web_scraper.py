"""Scrape the Québec « Référentiel gouvernemental des mesures de sécurité de
l'information » into a framework Excel file.

The publisher's web tool (https://www.cyber.gouv.qc.ca/referentiel) serves one
page per family and one page per measure or enhancement. The PDF edition
(https://www.cyber.gouv.qc.ca/referentiel/document) is generated from the same
data.

Usage:
    python qc-rgmsi_web_scraper.py [-o qc-rgmsi.xlsx] [--cache-dir DIR]
        [--missing-output missing.yaml]
    python ../../../convert_library_v2.py qc-rgmsi.xlsx
"""

import argparse
import html
import http.client
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import yaml
from openpyxl import Workbook

# ========= CONFIG =========
BASE_URL = "https://www.cyber.gouv.qc.ca"
FAMILIES_PATH = "/referentiel/familles"
OUTPUT_XLSX = "qc-rgmsi.xlsx"
USER_AGENT = "Mozilla/5.0 (compatible; QC-RGMSI-Scraper/1.0)"
REQUEST_DELAY = 0.25  # seconds between two requests
# The referential is published in French only. It adapts ITSP.10.033, whose
# French and English editions are in the library below: an English text is
# taken from it wherever the French one is the same. The other texts (Québec
# additions and rewordings) are translated in TRANSLATIONS_FILE.
TOOLS_DIR = Path(__file__).resolve().parent
ITSP_LIBRARY = TOOLS_DIR.parents[3] / "backend/library/libraries/itsp.10.033.yaml"
TRANSLATIONS_FILE = TOOLS_DIR / "qc-rgmsi_en.yaml"
# ==========================

SLUG = "qc-rgmsi"
REF_ID = "QC-RGMSI"
FR_NAME = "Référentiel gouvernemental des mesures de sécurité de l’information (Québec)"
EN_NAME = "Government reference framework of information security measures (Québec)"
FR_DESCRIPTION = """Le Référentiel gouvernemental des mesures de sécurité de l’information encadre la protection des actifs informationnels et la sécurité des données numériques gouvernementales. Il est destiné aux organismes publics du Québec et aux intervenantes et intervenants responsables de mettre en place les mesures de sécurité appropriées.

Il identifie les mesures de sécurité à mettre en place pour assurer une prise en charge cohérente des cybermenaces et des cyberattaques, et standardise les paramètres opérationnels de ces mesures. Chaque mesure ou amélioration porte un profil indiquant, pour la confidentialité, l’intégrité et la disponibilité, le niveau à partir duquel elle s’applique; certaines sont obligatoires et assorties d’une date limite de mise en oeuvre.

Source : https://www.cyber.gouv.qc.ca/referentiel"""
EN_DESCRIPTION = """The Government reference framework of information security measures governs the protection of information assets and the security of government digital data. It is intended for Québec public bodies and for those responsible for implementing the appropriate security measures.

It identifies the security measures to put in place for a consistent handling of cyber threats and cyber attacks, and standardises the operational parameters of these measures. Each measure or enhancement carries a profile giving, for confidentiality, integrity and availability, the level from which it applies; some are mandatory and come with an implementation deadline.

The referential is published in French only. The English text is taken from ITSP.10.033 (Communications Security Establishment Canada), which the referential adapts, wherever the French text is the same; the Québec additions and rewordings are an unofficial translation by the packager. Source: https://www.cyber.gouv.qc.ca/referentiel"""
COPYRIGHT = (
    "© Gouvernement du Québec, 15 juillet 2026. "
    "Centre gouvernemental de cyberdéfense, Secrétariat du Conseil du trésor. "
    "Contient de l’information visée par la "
    "[Licence du gouvernement ouvert – Canada]"
    "(https://ouvert.canada.ca/fr/licence-du-gouvernement-ouvert-canada). "
    "Source : https://www.cyber.gouv.qc.ca/referentiel. "
    "English text adapted from ITSP.10.033, "
    "© Communications Security Establishment Canada, "
    "[Open Government Licence – Canada]"
    "(https://open.canada.ca/en/open-government-licence-canada)."
)
PROVIDER = "Centre gouvernemental de cyberdéfense (Gouvernement du Québec)"

LIBRARY_META_ROWS = [
    ("type", "library"),
    ("urn", f"urn:intuitem:risk:library:{SLUG}"),
    ("version", "1"),
    ("locale", "fr"),
    ("ref_id", REF_ID),
    ("name", FR_NAME),
    ("description", FR_DESCRIPTION),
    ("copyright", COPYRIGHT),
    ("publication_date", "2026-07-15"),
    ("provider", PROVIDER),
    ("packager", "intuitem"),
    ("labels", "BASELINE GOVERNMENT CANADA"),
    ("name[en]", EN_NAME),
    ("description[en]", EN_DESCRIPTION),
]

FWK_META_ROWS = [
    ("type", "framework"),
    ("base_urn", f"urn:intuitem:risk:req_node:{SLUG}"),
    ("urn", f"urn:intuitem:risk:framework:{SLUG}"),
    ("ref_id", REF_ID),
    ("name", FR_NAME),
    ("description", FR_DESCRIPTION),
    ("implementation_groups_definition", "imp_grp"),
    ("name[en]", EN_NAME),
    ("description[en]", EN_DESCRIPTION),
]

IMP_GRP_META_ROWS = [
    ("type", "implementation_groups"),
    ("name", "imp_grp"),
]
IMP_GRP_HEADER = ["ref_id", "name", "description", "name[en]", "description[en]"]

# The profile shown after each title, e.g. "(FF-)", gives for confidentiality,
# integrity and availability (the order of the filters of the web tool) the
# lowest level at which the item applies; "-" means the dimension does not
# call for it.
# (code in the profile, ref_id suffix, FR level, EN level)
LEVELS = [
    ("Tf", "TF", "très faible", "very low"),
    ("F", "F", "faible", "low"),
    ("M", "M", "modérée", "moderate"),
    ("E", "E", "élevée", "high"),
    ("Te", "TE", "très élevée", "very high"),
]
# (ref_id prefix, FR name, EN name)
DIMENSIONS = [
    ("C", "Confidentialité", "Confidentiality"),
    ("I", "Intégrité", "Integrity"),
    ("D", "Disponibilité", "Availability"),
]
MANDATORY_GROUP = "OBL"
PROFILE_RE = re.compile(r"\(((?:Tf|Te|F|M|E|-){3})\)")
PROFILE_CODE_RE = re.compile(r"Tf|Te|F|M|E|-")

CONTENT_HEADER = [
    "assessable",
    "depth",
    "ref_id",
    "name",
    "description",
    "annotation",
    "implementation_groups",
    "importance",
    "name[en]",
    "description[en]",
    "annotation[en]",
]

# Labels written in the description and the annotation.
TEXTS = {
    "fr": {
        "colon": " :",
        "Énoncés (Québec)": "Énoncés (Québec)",
        "Paramètres": "Paramètres",
        "Discussion": "Discussion",
        "Discussion (Québec)": "Discussion (Québec)",
        "level": "Niveau d’exigence",
        "mandatory": "Obligatoire",
        "optional": "Facultatif",
        "Responsable": "Responsable",
        "deadline": "Date limite de mise en oeuvre",
        "profile": "Profil",
        "owners": {"Aucun": "Aucun", "OP": "OP", "Partagée": "Partagée"},
    },
    "en": {
        "colon": ":",
        "Énoncés (Québec)": "Statements (Québec)",
        "Paramètres": "Parameters",
        "Discussion": "Discussion",
        "Discussion (Québec)": "Discussion (Québec)",
        "level": "Requirement level",
        "mandatory": "Mandatory",
        "optional": "Optional",
        "Responsable": "Responsible",
        "deadline": "Implementation deadline",
        "profile": "Profile",
        "owners": {
            "Aucun": "None",
            "OP": "Public body (OP)",
            "Partagée": "Shared",
        },
    },
}
LANGUAGE_INDEX = {"fr": 0, "en": 1}
# A list label (a. a.1. aaQC. (a) 1. A.1.a.) or a bullet, at the start of a line.
LINE_LABEL_RE = re.compile(
    r"^(?:[A-Za-z]{1,2}(?:QC)?\.(?:\d+\.)*(?:[a-z]\.)?|\([a-z]+\)|\d+\.|[•\-–])\s+"
)

FAMILY_REF_RE = re.compile(r"^[A-Z]{2}$")
ITEM_REF_RE = re.compile(r"^([A-Z]{2})-(\d+)(?:\((\d+)\))?$")
TITLE_RE = re.compile(
    r"^(?P<ref>\S+) - (?P<name>.+?) \((?P<profile>(?:Tf|Te|F|M|E|-){3})\)"
    r"(?P<mandatory> \(Obligatoire\))?$"
)

# Sections of an item page, in the order the page gives them.
SECTION_LABELS = [
    "Énoncés",
    "Énoncés (Québec)",
    "Paramètres",
    "Responsable",
    "Date limite de mise en oeuvre",
    "Discussion",
    "Discussion (Québec)",
]
SECTION_RE = re.compile(
    r"<strong>("
    + "|".join(re.escape(label) for label in SECTION_LABELS)
    + r") :</strong>"
)
# Everything else is reported, so that a change of the pages gets noticed.
KNOWN_TAG_RE = re.compile(
    r"</?(?:p|div|span|strong|em|b|i|u|ul|ol|li|a|sup|sub)(?:\s[^>]*)?>|<br\s*/?>"
)
NESTED_LABEL_RE = re.compile(r'<strong style="margin-left: (\d+)px">([^<]*)</strong>')
INDENT_STEP = 16  # px of margin per nesting level
# Sections whose list labels are made hierarchical (a. > 1. becomes a.1.).
LIST_SECTIONS = {"Énoncés", "Énoncés (Québec)", "Paramètres"}

# ========= SOURCE FIXES =========
# Defects of the pages (the PDF edition has them too). A fix that no longer
# applies raises, so that a corrected page gets noticed.
# path: [(markup on the page, fixed markup)]
SOURCE_FIXES = {
    # "999999." ends a sentence: the site takes it for a list label.
    "/referentiel/si-19(04)": [
        (
            'XXXXXX ou <br/><strong style="margin-left: 16px">999999.</strong> Les',
            "XXXXXX ou 999999. Les",
        ),
    ],
}
# ================================


def fetch_html(path: str, cache_dir: Path | None, retries: int = 5) -> str:
    """Fetch a page of the publisher's site, through the cache when given."""
    if not path.startswith("/referentiel/"):
        raise ValueError(f"Refusing to fetch outside /referentiel/: {path}")
    cache_file = None
    if cache_dir is not None:
        cache_file = cache_dir / (urllib.parse.quote(path, safe="") + ".html")
        if cache_file.exists():
            return cache_file.read_text(encoding="utf-8")
    url = BASE_URL + urllib.parse.quote(path, safe="/()")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:  # nosec B310
                page = response.read().decode("utf-8")
        except (OSError, http.client.HTTPException) as error:
            # Client errors are final, except rate limiting.
            if (
                isinstance(error, urllib.error.HTTPError)
                and error.code < 500
                and error.code != 429
            ):
                raise
            print(f"⚠️  [WARNING] {url}: {error}, retrying")
            page = ""
        if "</main>" in page:
            if cache_file is not None:
                cache_file.write_text(page, encoding="utf-8")
            time.sleep(REQUEST_DELAY)
            return page
        time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"No usable page after {retries} attempts: {url}")


def main_content(page: str) -> str:
    start, end = page.find("<main"), page.find("</main>")
    if start < 0 or end < 0:
        raise ValueError("Page without a <main> element")
    return page[start:end]


def clean_inline(text: str) -> str:
    # A few pages carry stray C1 control characters (e.g. U+0092 next to an
    # apostrophe).
    text = re.sub(r"[\x80-\x9f]", "", html.unescape(text))
    return re.sub(r"[ \t\xa0]+", " ", text).strip()


def strip_tags(markup: str) -> str:
    return clean_inline(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", markup)))


def render_block(markup: str, where: str, hierarchical: bool) -> str:
    """Render the markup of a section as plain lines.

    With `hierarchical`, nested list labels are prefixed with their parents
    (a. > 1. becomes a.1.), which is how the « Paramètres » sections cite them,
    and keeps a markdown renderer from renumbering them as a list.
    """
    # Key names such as <CTRL> are written unescaped.
    markup = re.sub(r"<([A-Z]+)>", r"&lt;\1&gt;", markup)
    if unknown := set(re.findall(r"<[^>]+>", KNOWN_TAG_RE.sub("", markup))):
        raise ValueError(f"{where}: unexpected markup {sorted(unknown)}")

    # One marker per label: \x01<level>\x02<label>\x03
    def nested(match: re.Match) -> str:
        level, remainder = divmod(int(match.group(1)), INDENT_STEP)
        if remainder or level < 1:
            raise ValueError(f"{where}: unexpected label margin {match.group(0)}")
        return f"\x01{level}\x02{match.group(2)}\x03"

    # A line break of the source sits right before each <br/>.
    text = re.sub(r"[ \t]*\n[ \t]*(?=<br\s*/?>)", "", markup)
    text = NESTED_LABEL_RE.sub(nested, text)
    text = re.sub(r"<br\s*/?>\s*<strong>([^<]*)</strong>", "\n\x010\x02\\1\x03", text)
    text = re.sub(r"<p>\s*<strong>([^<]*)</strong>", "\n\n\x010\x02\\1\x03", text)
    text = re.sub(r"<br\s*/?>", "\n", text)
    text = re.sub(r"</(?:p|div|ul|ol)>|<(?:p|div|ul|ol)(?:\s[^>]*)?>", "\n\n", text)
    text = re.sub(r"<li(?:\s[^>]*)?>", "\n- ", text)
    text = re.sub(r"<[^>]+>", "", text)

    lines = []
    parents: dict[int, str] = {}
    for raw_line in text.split("\n"):
        line = clean_inline(raw_line)
        if match := re.match(r"^\x01(\d+)\x02(.*?)\x03 ?(.*)$", line):
            level, label, rest = int(match.group(1)), match.group(2), match.group(3)
            # Only list labels (a. 1. aaQC.) take part in the hierarchy.
            if hierarchical and re.fullmatch(r"[0-9A-Za-z.()]+", label):
                parents = {k: v for k, v in parents.items() if k < level}
                if level and level - 1 not in parents:
                    raise ValueError(f"{where}: label {label!r} without a parent")
                label = parents.get(level - 1, "") + label
                parents[level] = label
            line = f"{label} {rest}".strip()
        if "\x01" in line:
            raise ValueError(f"{where}: label in the middle of a line: {line!r}")
        lines.append(line)
    rendered = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return rendered


def parse_profile(profile: str) -> list[str]:
    """Implementation groups of a profile: every level from the one given."""
    codes = PROFILE_CODE_RE.findall(profile)
    groups = []
    for (prefix, _, _), code in zip(DIMENSIONS, codes, strict=True):
        if code == "-":
            continue
        start = [level[0] for level in LEVELS].index(code)
        groups += [f"{prefix}-{level[1]}" for level in LEVELS[start:]]
    return groups


def describe_profile(profile: str, lang: str) -> str:
    codes = PROFILE_CODE_RE.findall(profile)
    index = LANGUAGE_INDEX[lang]
    colon = TEXTS[lang]["colon"]
    names = {level[0]: level[2 + index] for level in LEVELS} | {"-": "-"}
    parts = [
        f"{dimension[1 + index].lower()}{colon} {names[code]}"
        for dimension, code in zip(DIMENSIONS, codes, strict=True)
    ]
    return f"{TEXTS[lang]['profile']}{colon} {profile} ({'; '.join(parts)})"


def compose(item: dict, lang: str, sections: dict[str, str]) -> tuple[str, str]:
    """Description and annotation of an item, from its sections in `lang`."""
    texts = TEXTS[lang]
    colon = texts["colon"]
    description = [sections["Énoncés"]]
    for label in ("Énoncés (Québec)", "Paramètres"):
        if sections.get(label):
            description.append(f"{texts[label]}{colon}\n{sections[label]}")
    level = texts["mandatory"] if item["mandatory"] else texts["optional"]
    facts = [
        f"{texts['level']}{colon} {level}",
        f"{texts['Responsable']}{colon} {texts['owners'][item['owner']]}",
    ]
    if item["deadline"]:
        facts.append(f"{texts['deadline']}{colon} {item['deadline']}")
    facts.append(describe_profile(item["profile"], lang))
    annotation = ["\n".join(facts)]
    for label in ("Discussion", "Discussion (Québec)"):
        if sections.get(label):
            annotation.append(f"{texts[label]}{colon}\n{sections[label]}")
    return "\n\n".join(description), "\n\n".join(annotation)


def parse_item_page(page: str, path: str) -> dict:
    content = main_content(page)
    for defect, fixed in SOURCE_FIXES.get(path, []):
        if content.count(defect) != 1:
            raise ValueError(f"{path}: source fix no longer applies: {defect!r}")
        content = content.replace(defect, fixed)
    title_match = re.search(r'<h1 class="article_title">([\s\S]*?)</h1>', content)
    if title_match is None:
        raise ValueError(f"{path}: no title")
    title = TITLE_RE.match(strip_tags(title_match.group(1)))
    if title is None:
        raise ValueError(
            f"{path}: unexpected title {strip_tags(title_match.group(1))!r}"
        )
    ref_id = title["ref"]
    if ITEM_REF_RE.match(ref_id) is None or path != f"/referentiel/{ref_id.lower()}":
        raise ValueError(f"{path}: unexpected reference {ref_id!r}")

    body = content[title_match.end() :]
    # Drop the "Générer la sélection en PDF" button.
    body = re.sub(
        r"<div style='margin-bottom: 15px;'>[\s\S]*?</div>", "", body, count=1
    )
    marks = list(SECTION_RE.finditer(body))
    found = [mark.group(1) for mark in marks]
    if found != [label for label in SECTION_LABELS if label in found]:
        raise ValueError(f"{path}: unexpected sections {found}")
    if strip_tags(body[: marks[0].start()]):
        raise ValueError(f"{path}: text before the first section")
    sections = {}
    for mark, following in zip(marks, [*marks[1:], None]):
        end = following.start() if following else len(body)
        sections[mark.group(1)] = render_block(
            body[mark.end() : end],
            f"{path} [{mark.group(1)}]",
            hierarchical=mark.group(1) in LIST_SECTIONS,
        )
    if not sections.get("Énoncés"):
        raise ValueError(f"{path}: no statement")
    if not sections.get("Responsable"):
        raise ValueError(f"{path}: no « Responsable »")

    if sections["Responsable"] not in TEXTS["fr"]["owners"]:
        raise ValueError(
            f"{path}: unexpected « Responsable » {sections['Responsable']!r}"
        )

    mandatory = title["mandatory"] is not None
    groups = parse_profile(title["profile"])
    if mandatory:
        groups.insert(0, MANDATORY_GROUP)
    item = {
        "ref_id": ref_id,
        "name": title["name"],
        "sections": sections,
        "owner": sections["Responsable"],
        "deadline": sections.get("Date limite de mise en oeuvre"),
        "implementation_groups": groups,
        "mandatory": mandatory,
        "profile": title["profile"],
    }
    item["description"], item["annotation"] = compose(item, "fr", sections)
    return item


def parse_listing(page: str, path: str) -> list[dict]:
    """Entries of a listing page: link, headline, teaser and announced count."""
    content = main_content(page)
    announced = re.search(r'<div class="count-msg">\s*(\d+) ', content)
    entries = []
    for article in content.split('<div class="article ')[1:]:
        link = re.search(r'<a itemprop="url"[^>]* href="([^"]+)"', article)
        headline = re.search(r'<span itemprop="headline">([\s\S]*?)</span>', article)
        teaser = re.search(r'<div itemprop="description">([\s\S]*?)</div>', article)
        if not (link and headline and teaser):
            raise ValueError(f"{path}: unexpected listing entry")
        entries.append(
            {
                "path": html.unescape(link.group(1)),
                "headline": strip_tags(headline.group(1)),
                "teaser": strip_tags(teaser.group(1)),
            }
        )
    if announced is None or int(announced.group(1)) != len(entries):
        raise ValueError(f"{path}: {len(entries)} entries, another count announced")
    return entries


def scrape(cache_dir: Path | None) -> list[dict]:
    rows = []
    families = parse_listing(fetch_html(FAMILIES_PATH, cache_dir), FAMILIES_PATH)
    for family in families:
        ref_id, _, name = family["headline"].partition(" - ")
        if FAMILY_REF_RE.match(ref_id) is None or not name:
            raise ValueError(f"Unexpected family {family['headline']!r}")
        if family["path"] != f"/referentiel/{ref_id.lower()}":
            raise ValueError(f"Unexpected family link {family['path']!r}")
        print(f"⌛ Downloading family {ref_id}...")
        rows.append(
            {
                "ref_id": ref_id,
                "name": name,
                "description": family["teaser"],
                "depth": 1,
                "assessable": False,
            }
        )
        controls = set()
        listing = parse_listing(fetch_html(family["path"], cache_dir), family["path"])
        for entry in listing:
            item = parse_item_page(fetch_html(entry["path"], cache_dir), entry["path"])
            family_ref, number, enhancement = ITEM_REF_RE.match(item["ref_id"]).groups()
            if family_ref != ref_id:
                raise ValueError(f"{item['ref_id']} listed in family {ref_id}")
            if entry["headline"] != f"{item['ref_id']} - {item['name']}":
                raise ValueError(f"{entry['path']}: listing and page titles differ")
            control = f"{family_ref}-{number}"
            if enhancement is None:
                controls.add(control)
            # An enhancement goes under its measure; when the referential does
            # not retain the measure itself, it sits directly in the family.
            item["depth"] = 3 if enhancement is not None and control in controls else 2
            item["assessable"] = True
            rows.append(item)
    return rows


def match_key(text: str) -> str:
    """What two French texts share when they only differ by their typography."""
    text = unicodedata.normalize("NFKC", text).replace("œ", "oe").lower()
    return re.sub(r"[\W_]+", "", text)


def split_label(line: str) -> tuple[str, str]:
    match = LINE_LABEL_RE.match(line)
    return (match.group(0), line[match.end() :]) if match else ("", line)


def text_lines(text: str | None) -> list[str]:
    return [line.strip() for line in (text or "").split("\n") if line.strip()]


class Translator:
    """English texts: from ITSP.10.033 first, else from the translations file."""

    def __init__(self):
        library = yaml.safe_load(ITSP_LIBRARY.read_text(encoding="utf-8"))
        self.itsp = {
            node["ref_id"]: node
            for node in library["objects"]["frameworks"][0]["requirement_nodes"]
        }
        entries = yaml.safe_load(TRANSLATIONS_FILE.read_text(encoding="utf-8")) or []
        self.translations = {entry["fr"]: entry["en"] for entry in entries}
        if len(self.translations) != len(entries):
            raise ValueError(f"{TRANSLATIONS_FILE.name}: duplicate « fr » text")
        self.used: set[str] = set()
        self.missing: dict[str, str] = {}  # French text: where it was first met
        self.reused = 0
        self.translated = 0

    def own(self, text: str, where: str) -> str:
        """Translation of a text that ITSP.10.033 does not have."""
        if text in self.translations:
            self.used.add(text)
            self.translated += 1
            return self.translations[text]
        self.missing.setdefault(text, where)
        return text

    def itsp_pairs(
        self, ref_id: str, field: str, ours: list[str]
    ) -> list[tuple[str, str]]:
        """(key of the French line, English line) of an ITSP.10.033 item.
        `ours` are the lines of the referential."""
        node = self.itsp.get(ref_id)
        if node is None:
            return []
        french = text_lines(node.get("translations", {}).get("fr", {}).get(field))
        english = text_lines(node.get(field))
        if len(french) != len(english):
            # The two editions are not laid out alike: keep what comes before
            # their first labelled section (**Related controls...**), if alike.
            french, english = (
                self.before_sections(french),
                self.before_sections(english),
            )
            if len(french) != len(english):
                # Same text, cut like the English edition?
                if len(ours) == len(english) and "".join(
                    match_key(split_label(line)[1]) for line in ours
                ) == "".join(match_key(split_label(line)[1]) for line in french):
                    french = ours
                else:
                    return []
        return [
            (match_key(split_label(fr)[1]), split_label(en)[1])
            for fr, en in zip(french, english)
        ]

    @staticmethod
    def before_sections(lines: list[str]) -> list[str]:
        for index, line in enumerate(lines):
            if line.startswith("**"):
                return lines[:index]
        return lines

    def block(self, text: str, ref_id: str, field: str | None) -> str:
        """Translate a section line by line, keeping its labels. `field` is
        where ITSP.10.033 holds it, None for a Québec addition."""
        pairs = self.itsp_pairs(ref_id, field, text_lines(text)) if field else []
        by_key = dict(pairs)
        keys = [key for key, _ in pairs]
        lines = text.split("\n")
        result = []
        index = 0
        while index < len(lines):
            label, body = split_label(lines[index])
            key = match_key(body)
            if not key:
                result.append(lines[index])
            elif key in by_key:
                self.reused += 1
                result.append(label + by_key[key])
            elif spanned := self.spanned(lines, index, keys):
                # The referential cuts its lines otherwise.
                consumed, first, last = spanned
                self.reused += consumed
                result.append(
                    label + " ".join(english for _, english in pairs[first:last])
                )
                index += consumed - 1
            else:
                result.append(label + self.own(body, ref_id))
            index += 1
        return "\n".join(result)

    @staticmethod
    def spanned(lines: list[str], index: int, keys: list[str]):
        """Lines from `index` that, put together, are a run of ITSP.10.033
        lines: (number of lines, first ITSP line, last ITSP line + 1)."""
        for first in range(len(keys)):
            for consumed in range(1, len(lines) - index + 1):
                ours = "".join(
                    match_key(split_label(line)[1])
                    for line in lines[index : index + consumed]
                )
                theirs, last = "", first
                while last < len(keys) and len(theirs) < len(ours):
                    theirs += keys[last]
                    last += 1
                if ours and ours == theirs and (consumed > 1 or last - first > 1):
                    return consumed, first, last
                if not theirs.startswith(ours):
                    break
        return None

    def name(self, item: dict) -> str:
        node = self.itsp.get(item["ref_id"])
        if node is not None:
            french = node.get("translations", {}).get("fr", {}).get("name", "")
            english = node["name"]
            # ITSP.10.033 titles an enhancement "Control: Enhancement".
            control = self.itsp.get(item["ref_id"].partition("(")[0])
            if control is not node and control is not None:
                french_control = control["translations"]["fr"]["name"]
                if french.startswith(f"{french_control} : ") and english.startswith(
                    f"{control['name']}: "
                ):
                    french = french[len(french_control) + 3 :]
                    english = english[len(control["name"]) + 2 :]
            if match_key(french) == match_key(item["name"]):
                self.reused += 1
                return english
            # ... sometimes with another wording of the control's title.
            french_title = french.partition(" : ")[2]
            english_title = english.partition(": ")[2]
            if english_title and match_key(french_title) == match_key(item["name"]):
                self.reused += 1
                return english_title
        return self.own(item["name"], item["ref_id"])

    def translate(self, row: dict) -> None:
        """Add the English name, description and annotation of a row."""
        if not row["assessable"]:
            row["name_en"] = self.own(row["name"], row["ref_id"])
            row["description_en"] = self.own(row["description"], row["ref_id"])
            row["annotation_en"] = None
            return
        fields = {
            "Énoncés": "description",
            "Énoncés (Québec)": None,
            "Paramètres": None,
            "Discussion": "annotation",
            "Discussion (Québec)": None,
        }
        sections = {
            label: self.block(row["sections"][label], row["ref_id"], field)
            for label, field in fields.items()
            if row["sections"].get(label)
        }
        row["name_en"] = self.name(row)
        row["description_en"], row["annotation_en"] = compose(row, "en", sections)


def implementation_group_rows() -> list[list[str]]:
    rows = [
        [
            MANDATORY_GROUP,
            "Obligatoire",
            "Mesures et améliorations dont le niveau d’exigence est « Obligatoire ».",
            "Mandatory",
            "Measures and enhancements whose requirement level is “Obligatoire” (mandatory).",
        ]
    ]
    for prefix, fr_dimension, en_dimension in DIMENSIONS:
        for _, suffix, fr_level, en_level in LEVELS:
            rows.append(
                [
                    f"{prefix}-{suffix}",
                    f"{fr_dimension} : {fr_level}",
                    f"Mesures et améliorations applicables lorsque le niveau de {fr_dimension.lower()} est « {fr_level} » (celles des niveaux inférieurs comprises).",
                    f"{en_dimension}: {en_level}",
                    f"Measures and enhancements that apply when the {en_dimension.lower()} level is “{en_level}” (those of the lower levels included).",
                ]
            )
    return rows


def write_key_value_sheet(workbook: Workbook, title: str, rows) -> None:
    sheet = workbook.create_sheet(title)
    for row in rows:
        sheet.append(list(row))


def build_excel(
    output_xlsx: str, cache_dir: Path | None, missing_output: Path | None
) -> str:
    rows = scrape(cache_dir)
    refs = [row["ref_id"] for row in rows]
    if len(refs) != len(set(refs)):
        raise ValueError("Duplicate ref_id")

    translator = Translator()
    for row in rows:
        translator.translate(row)
    if translator.missing:
        if missing_output is not None:
            missing_output.write_text(
                yaml.safe_dump(
                    [
                        {"where": where, "fr": text, "en": ""}
                        for text, where in translator.missing.items()
                    ],
                    allow_unicode=True,
                    sort_keys=False,
                    width=10000,
                ),
                encoding="utf-8",
            )
        raise ValueError(
            f"{len(translator.missing)} texts have no English translation, e.g. "
            f"{next(iter(translator.missing))!r}: add them to "
            f"{TRANSLATIONS_FILE.name} (--missing-output lists them)"
        )
    if unused := set(translator.translations) - translator.used:
        raise ValueError(
            f"{TRANSLATIONS_FILE.name}: {len(unused)} translations no longer used, "
            f"e.g. {next(iter(unused))!r}"
        )

    workbook = Workbook()
    workbook.remove(workbook.active)
    write_key_value_sheet(workbook, "library_meta", LIBRARY_META_ROWS)
    write_key_value_sheet(workbook, "fwk_meta", FWK_META_ROWS)
    content = workbook.create_sheet("fwk_content")
    content.append(CONTENT_HEADER)
    for row in rows:
        content.append(
            [
                "x" if row["assessable"] else "",
                row["depth"],
                row["ref_id"],
                row["name"],
                row["description"] or None,
                row.get("annotation") or None,
                ", ".join(row.get("implementation_groups", [])) or None,
                "mandatory" if row.get("mandatory") else None,
                row["name_en"],
                row["description_en"],
                row["annotation_en"],
            ]
        )
    write_key_value_sheet(workbook, "imp_grp_meta", IMP_GRP_META_ROWS)
    write_key_value_sheet(
        workbook, "imp_grp_content", [IMP_GRP_HEADER, *implementation_group_rows()]
    )
    workbook.save(output_xlsx)

    items = [row for row in rows if row["assessable"]]
    print(
        f"   > {len(rows) - len(items)} families, {len(items)} measures and "
        f"enhancements, {sum(row['mandatory'] for row in items)} mandatory"
    )
    print(
        f"   > English: {translator.reused} texts from ITSP.10.033, "
        f"{translator.translated} from {TRANSLATIONS_FILE.name}"
    )
    return output_xlsx


def main():
    parser = argparse.ArgumentParser(
        description="Scrape the Québec Référentiel gouvernemental des mesures de sécurité de l'information into a framework Excel."
    )
    parser.add_argument(
        "-o",
        "--output",
        default=OUTPUT_XLSX,
        help=f"Output Excel file path (default: {OUTPUT_XLSX})",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        help="Directory keeping the downloaded pages, to rerun without downloading again",
    )
    parser.add_argument(
        "--missing-output",
        type=Path,
        help="YAML file receiving the texts that have no English translation yet",
    )
    args = parser.parse_args()
    if args.cache_dir is not None:
        args.cache_dir.mkdir(parents=True, exist_ok=True)
    print(
        f'✅ Export complete: "{build_excel(args.output, args.cache_dir, args.missing_output)}"'
    )


if __name__ == "__main__":
    main()
