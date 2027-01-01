"""PowerPoint decks rendered from .pptx templates carrying Jinja tags.

Same language and sandbox as the Word templates, plus what slides need:

- `{%slide if X %}` / `{%slide for x in X %}` anywhere on a slide keep, drop or
  repeat that slide, each copy with its own `loop.index` and `loop.length`;
- `{%tr X %}` / `{%p X %}` replace the table row or paragraph holding them;
- `{{ chart(data) }}` in the alt text of a native chart fills its data;
- `{{ matrix(data) }}` in the alt text of a shape draws a risk matrix in its place,
  `radar(data)` an ecosystem radar and `killchain(data)` an attack graph;
- `{{ badge(level) }}` alone in a table cell writes a level on its colour.
"""

import copy
import html
import io
import math
import posixpath
import re
import secrets
import textwrap
import zipfile
from collections.abc import Iterator
from multiprocessing.connection import Connection

from jinja2 import StrictUndefined
from jinja2.filters import do_default
from jinja2.exceptions import (
    SecurityError,
    TemplateError,
    TemplateNotFound,
    TemplateSyntaxError,
    UndefinedError,
)
from lxml import etree
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.dml import MSO_LINE, MSO_THEME_COLOR
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.opc.package import Part, PartFactory, _Relationship
from pptx.opc.packuri import PackURI
from pptx.oxml import parse_xml
from pptx.oxml.ns import nsdecls, qn
from pptx.util import Pt

from .generators import (
    DocxRenderError,
    DocxReportSandbox,
    DocxTemplateProblem,
    run_bounded,
    send_render,
)

PPTX_CONTENT_TYPE = (
    "application/vnd.openxmlformats-officedocument.presentationml.presentation"
)

A_P, A_R, A_T, A_TC = qn("a:p"), qn("a:r"), qn("a:t"), qn("a:tc")
ROW_ID = "{http://schemas.microsoft.com/office/drawing/2014/main}rowId"
SECTION_SLIDE_ID = "{http://schemas.microsoft.com/office/powerpoint/2010/main}sldId"

TAG = re.compile(r"\{\{.*?\}\}|\{%.*?%\}|\{#.*?#\}", re.S)
SLIDE_TAG = re.compile(r"\{%-?\s*slide\s+(.*?)\s*-?%\}", re.S)
SLIDE_FOR = re.compile(r"for\s+([\w\s,]+?)\s+in\s+(.+)", re.S)
LIFTED_TAGS = {
    qn("a:tr"): re.compile(r"\{%-?\s*tr\s+(.*?)\s*-?%\}", re.S),
    A_P: re.compile(r"\{%-?\s*p\s+(.*?)\s*-?%\}", re.S),
}
# PowerPoint autocorrects what is typed inside a tag.
TYPOGRAPHY = str.maketrans("“”„‘’  ", '"""\'\'  ')

# What copies of a slide may share; they each get their own of anything else.
SHARED_RELS = {"slideLayout", "slide", "notesMaster", "image", "media", "video"} | {
    "audio",
    "hyperlink",
}


class PptxTemplateError(TemplateError):
    """The template is wrong. `code` is one of a fixed list, the only part shown
    with the `slide` number; the message is for the logs."""

    def __init__(self, code: str, message: str = "", slide: int | None = None):
        self.code, self.slide = code, slide
        super().__init__(message or code)


class PptxFileRejected(PptxTemplateError):
    """The file carries content we never pass on; `reasons` are fixed codes."""

    def __init__(self, reasons: set[str]):
        self.reasons = sorted(reasons)
        super().__init__("rejected", ", ".join(self.reasons))


# ------------------------------------------------------------------ file check

MAX_UNPACKED_SIZE = 200 * 1024 * 1024
REJECTED_RELS = {
    "vbaProject": "macros",
    "attachedToolbars": "macros",
    "oleObject": "embeddedObject",
    "package": "embeddedObject",
    "control": "activeX",
    "activeXControlBinary": "activeX",
    "webextension": "webExtension",
    "webextensiontaskpanes": "webExtension",
}
RUN_ACTION = re.compile(r"ppaction://(program|macro|ole)", re.I)
REJECTED_CONTENT_TYPES = {
    "macroenabled": "macros",
    "vbaproject": "macros",
    "oleobject": "embeddedObject",
    "activex": "activeX",
}


class _ActionScan:
    """Parser target telling whether an attribute runs a program, macro or object,
    without building the tree."""

    def __init__(self):
        self.found = False

    def start(self, _tag, attributes):
        self.found |= any(RUN_ACTION.search(v) for v in attributes.values())

    def doctype(self, *_):
        # Office writes none, and its entities could hide an action.
        raise PptxFileRejected({"invalidFile"})

    def close(self):
        return self.found


def check_pptx_file(source: bytes) -> None:
    """Raise `PptxFileRejected` when the file holds active or remote content.

    The sandbox only governs tags: whatever else a template carries would reach
    everyone who exports with it.
    """
    try:
        reasons = _package_reasons(source, [MAX_UNPACKED_SIZE], charts=True)
    except (
        zipfile.BadZipFile,
        etree.XMLSyntaxError,
        KeyError,
        NotImplementedError,
        RuntimeError,
        UnicodeDecodeError,
    ) as e:
        raise PptxFileRejected({"invalidFile"}) from e
    if reasons:
        raise PptxFileRejected(reasons)


def _package_reasons(source: bytes, budget: list[int], charts: bool) -> set[str]:
    """What `source` carries that we refuse. A native chart keeps its data in a
    workbook of its own, checked in turn (`charts`); `budget` is the unpacked size
    left for the presentation and its workbooks together."""
    reasons, workbooks = set(), []
    strict = etree.XMLParser(resolve_entities=False, no_network=True)
    with zipfile.ZipFile(io.BytesIO(source)) as package:
        entries = package.infolist()
        budget[0] -= sum(entry.file_size for entry in entries)
        if budget[0] < 0:
            raise PptxFileRejected({"tooLarge"})
        names = [entry.filename for entry in entries]
        if (charts and "ppt/presentation.xml" not in names) or len(
            {n.lower() for n in names}
        ) != len(names):
            raise PptxFileRejected({"invalidFile"})

        # Parts are XML by their declared type, whatever their name ends with.
        types = {}
        for entry in etree.fromstring(package.read("[Content_Types].xml"), strict):
            content_type = entry.get("ContentType", "").lower()
            part = entry.get("PartName") or "." + entry.get("Extension", "")
            types[part.lower()] = content_type
            reasons |= {
                reason
                for marker, reason in REJECTED_CONTENT_TYPES.items()
                if marker in content_type
            }
        for name in names:
            # PowerPoint ignores the case of part names.
            lower = name.lower()
            extension = posixpath.splitext(lower)[1]
            declared = types.get("/" + lower) or types.get(extension, "")
            if extension == ".rels":
                for rel in etree.fromstring(package.read(name), strict):
                    if charts and _is_chart_workbook(name, rel):
                        folder = posixpath.dirname(posixpath.dirname(name))
                        workbooks.append(
                            posixpath.normpath(
                                posixpath.join(folder, rel.get("Target"))
                            ).lstrip("/")
                        )
                    else:
                        reasons |= _rejected_rel(rel)
            elif extension == ".xml" or (
                declared.endswith("xml") and "svg" not in declared
            ):
                scan = etree.XMLParser(
                    target=_ActionScan(), resolve_entities=False, no_network=True
                )
                if etree.fromstring(package.read(name), scan):
                    reasons.add("macros")
        for workbook in workbooks:
            reasons |= _package_reasons(package.read(workbook), budget, charts=False)
    return reasons


def _is_chart_workbook(name: str, rel) -> bool:
    return (
        posixpath.basename(rel.get("Type", "")) == "package"
        and rel.get("TargetMode") != "External"
        and "/charts/" in name
        and rel.get("Target", "").endswith(".xlsx")
    )


def _rejected_rel(rel) -> set[str]:
    kind = posixpath.basename(rel.get("Type", ""))
    target = rel.get("Target", "")
    if rel.get("TargetMode") == "External":
        if kind != "hyperlink":
            return {"externalContent"}
        web = target.lower().startswith(("http://", "https://", "mailto:", "#"))
        return set() if web else {"unsupportedLink"}
    return {REJECTED_RELS[kind]} if kind in REJECTED_RELS else set()


# ------------------------------------------------------------------- rendering


# What XML 1.0 cannot hold. Text pasted from Word brings vertical tabs.
NOT_XML = dict.fromkeys(
    [
        *range(0x09),
        0x0B,
        0x0C,
        *range(0x0E, 0x20),
        *range(0xD800, 0xE000),
        0xFFFE,
        0xFFFF,
    ],
    " ",
)


def _xml_safe(value):
    """`value` with a space for each character that would break the file."""
    if isinstance(value, str):
        return value.translate(NOT_XML)
    if isinstance(value, dict):
        return {key: _xml_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(map(_xml_safe, value))
    return value


# What a report lacks or hides is None: printed as nothing, replaced by default().
def _none_as_empty(value):
    return "" if value is None else value


def _default(value, default_value="", boolean=False):
    return default_value if value is None else do_default(value, default_value, boolean)


def render_pptx(source: bytes, context: dict) -> bytes:
    """Render the template `source` with `context`, in this process."""
    context = _xml_safe(context)
    prs = Presentation(io.BytesIO(source))
    native = _NativeContent()
    env = DocxReportSandbox(
        autoescape=True, undefined=StrictUndefined, finalize=_none_as_empty
    )
    env.filters["default"] = env.filters["d"] = _default
    env.globals.update(
        chart=native.binder(_fill_chart),
        matrix=native.binder(_draw_matrix),
        badge=native.binder(_color_cell),
        radar=native.binder(_draw_radar),
        killchain=native.binder(_draw_kill_chain),
    )
    for number, part, slide_context in _expand_slides(prs, env, context):
        with _slide_errors(number):
            _render_part(part, env, slide_context)
            for rel in part.rels.values():
                if rel.reltype == RT.NOTES_SLIDE:
                    _render_part(rel.target_part, env, slide_context)
            native.apply(part.slide)
    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()


def render_pptx_bounded(source: bytes, context: dict) -> bytes:
    """Render an uploaded template in a child process bounded in time and memory,
    as `render_docx_report_bounded`: checked, rendered, and its output checked."""
    outcome = run_bounded(_render_pptx_in_child, source, context)
    if isinstance(outcome, DocxTemplateProblem):
        raise DocxRenderError
    if isinstance(outcome, list):
        raise PptxFileRejected(set(outcome))
    if isinstance(outcome, tuple):
        raise PptxTemplateError(*outcome)
    return outcome


def _render_pptx_in_child(source: bytes, context: dict, conn: Connection) -> None:
    def render():
        try:
            check_pptx_file(source)
            out = render_pptx(source, context)
            # Tags can print XML: what the check refuses must not come out either.
            check_pptx_file(out)
            return out
        except PptxFileRejected as e:
            return e.reasons
        except PptxTemplateError as e:
            return e.code, e.message, e.slide

    send_render(conn, render)


# First match wins: the last one is the parent of the others.
TEMPLATE_ERRORS = (
    (UndefinedError, "unknownVariable"),
    ((SecurityError, TemplateNotFound), "notAllowed"),
    (TemplateSyntaxError, "syntax"),
    (etree.XMLSyntaxError, "misplacedTag"),
    (
        (TemplateError, ArithmeticError, AttributeError)
        + (LookupError, TypeError, ValueError),
        "wrongValue",
    ),
)


class _slide_errors:
    """Say on which slide of the template a tag failed."""

    def __init__(self, number: int):
        self.number = number

    def __enter__(self):
        return self

    def __exit__(self, _type, error, _traceback):
        if isinstance(error, PptxTemplateError):
            error.slide = self.number
            return
        for kinds, code in TEMPLATE_ERRORS:
            if isinstance(error, kinds):
                raise PptxTemplateError(code, str(error), self.number) from error


def _text(element) -> str:
    return "".join(t.text or "" for t in element.iter(A_T))


def _expand_slides(prs, env, context) -> list[tuple[int, Part, dict]]:
    """Apply the slide tags: each kept slide as (template number, part, context)."""
    sld_ids, prs_part, kept = prs.slides._sldIdLst, prs.part, []
    names = {str(part.partname) for part in prs_part.package.iter_parts()}
    for number, sld_id in enumerate(list(sld_ids), 1):
        part = prs_part.related_part(sld_id.rId)
        with _slide_errors(number):
            _join_split_tags(part._element)
            contexts = [context]
            for tag in SLIDE_TAG.findall(_text(part._element)):
                contexts = _apply_slide_tag(tag.translate(TYPOGRAPHY), env, contexts)
        # Copied before any rendering, while the slide still holds its tags.
        parts = [part, *(_copy_part(part, names) for _ in contexts[1:])]
        _list_slides(prs_part, sld_ids, sld_id, parts[1:] if contexts else None)
        kept += [(number, *pair) for pair in zip(parts, contexts)]
    return kept


def _apply_slide_tag(tag: str, env, contexts: list[dict]) -> list[dict]:
    def evaluate(expression, context):
        compiled = env.compile_expression(expression, undefined_to_none=False)
        return compiled(**context)

    if tag in ("endif", "endfor"):
        return contexts
    if tag.startswith("if "):
        return [c for c in contexts if evaluate(tag[3:], c)]
    if not (loop := SLIDE_FOR.fullmatch(tag)):
        raise PptxTemplateError("syntax", "unknown slide tag")
    names = [name.strip() for name in loop[1].split(",")]
    expanded = []
    for context in contexts:
        items = list(evaluate(loop[2], context))
        for index, item in enumerate(items, 1):
            values = [item] if len(names) == 1 else item
            position = {"loop": {"index": index, "length": len(items)}}
            expanded.append(
                {**context, **position, **dict(zip(names, values, strict=True))}
            )
    return expanded


def _list_slides(prs_part, sld_ids, sld_id, copies: list[Part] | None) -> None:
    """List `copies` after their original, or drop the original when None.
    Sections list slides by id too: a stale one makes PowerPoint repair the file."""
    in_sections = [
        e
        for e in prs_part._element.iter(SECTION_SLIDE_ID)
        if e.get("id") == str(sld_id.id)
    ]
    if copies is None:
        prs_part.drop_rel(sld_id.rId)
        for element in (sld_id, *in_sections):
            element.getparent().remove(element)
        return
    for part in reversed(copies):
        new = copy.deepcopy(sld_id)
        new.set("id", str(max(int(s.get("id")) for s in sld_ids) + 1))
        new.set(qn("r:id"), prs_part.relate_to(part, RT.SLIDE))
        sld_id.addnext(new)
        for listed in in_sections:
            entry = copy.deepcopy(listed)
            entry.set("id", new.get("id"))
            listed.addnext(entry)


def _copy_part(part: Part, names: set[str], owner: Part | None = None) -> Part:
    """A copy of `part` with its own notes, charts and workbooks."""
    stem = re.sub(r"\d*(\.\w+)$", r"%d\1", str(part.partname))
    number = next(n for n in range(1, len(names) + 2) if stem % n not in names)
    names.add(stem % number)
    new = PartFactory(
        PackURI(stem % number), part.content_type, part.package, part.blob
    )
    for rid, rel in part.rels.items():
        if rel.is_external:
            mode, target = "External", rel.target_ref
        else:
            mode, target = "Internal", rel.target_part
            kind = posixpath.basename(rel.reltype)
            if kind == "slide" and owner is not None:
                target = owner  # a notes page points back at its slide
            elif kind not in SHARED_RELS:
                target = _copy_part(target, names, new)
        # Same ids, so the copied XML needs no rewriting.
        new.rels._rels[rid] = _Relationship(
            new.partname.baseURI, rid, rel.reltype, mode, target
        )
    return new


def _render_part(part: Part, env, context: dict) -> None:
    root = part._element
    _join_split_tags(root)
    for paragraph in root.iter(A_P):
        if re.search(r"\{\{|\{%", TAG.sub("", _text(paragraph))):
            raise PptxTemplateError("syntax", "a tag is not closed")
    for t in root.iter(A_T):
        t.text = SLIDE_TAG.sub("", t.text or "")
    for element, tag in LIFTED_TAGS.items():
        _lift_tags(root, element, tag)

    xml = etree.tostring(root, encoding="unicode")
    if not TAG.search(xml):
        return
    xml = TAG.sub(lambda m: html.unescape(m[0]).translate(TYPOGRAPHY), xml)
    rendered = parse_xml(env.from_string(xml).render(context).encode())

    for t in list(rendered.iter(A_T)):
        if t.getparent().tag == A_R and "\n" in (t.text or ""):
            _break_lines(t)
    for table in rendered.iter(qn("a:tbl")):
        for number, row_id in enumerate(table.iter(ROW_ID), 10000):
            row_id.set("val", str(number))
    # A text body needs a paragraph, even when a loop had nothing to write.
    for body in [*rendered.iter(qn("p:txBody")), *rendered.iter(qn("a:txBody"))]:
        if body.find(A_P) is None:
            body.append(body.makeelement(A_P))
    root[:] = rendered[:]


def _join_split_tags(root) -> None:
    """PowerPoint splits a tag over several runs: gather it in its first one."""
    for paragraph in root.iter(A_P):
        texts = list(paragraph.iterfind(f"{A_R}/{A_T}"))
        for tag in reversed(list(TAG.finditer("".join(t.text or "" for t in texts)))):
            position, first = 0, None
            for t in texts:
                text = t.text or ""
                start = max(tag.start() - position, 0)
                end = min(tag.end() - position, len(text))
                position += len(text)
                if start >= end:
                    continue
                if first is None:
                    first, t.text = t, text[:start] + tag[0] + text[end:]
                else:
                    t.text = text[end:]


def _lift_tags(root, element: str, tag: re.Pattern) -> None:
    """Replace each `element` holding a lifted tag with the bare Jinja tag."""
    for node in list(root.iter(element)):
        found = tag.findall(_text(node))
        if not found:
            continue
        if len(found) > 1:
            raise PptxTemplateError(
                "misplacedTag", "only one {%tr %} or {%p %} tag per row or line"
            )
        bare = "{%% %s %%}%s" % (found[0], node.tail or "")
        parent, previous = node.getparent(), node.getprevious()
        if previous is None:
            parent.text = (parent.text or "") + bare
        else:
            previous.tail = (previous.tail or "") + bare
        node.tail = None
        parent.remove(node)


def _break_lines(t) -> None:
    run, (first, *others) = t.getparent(), t.text.split("\n")
    t.text = first
    for line in others:
        following = copy.deepcopy(run)
        following.find(A_T).text = line
        line_break = run.makeelement(qn("a:br"))
        if (style := run.find(qn("a:rPr"))) is not None:
            line_break.append(copy.deepcopy(style))
        run.addnext(line_break)
        line_break.addnext(following)
        run = following


# -------------------------------------------------------------- native content


class _NativeContent:
    """Data a template attaches to a chart, a shape or a cell.

    The tag writes a token; once the slide is rendered, the data behind each
    token fills the object that carries it.
    """

    def __init__(self):
        self.prefix = f"@{secrets.token_hex(8)}:"
        self.bound = {}

    def binder(self, fill):
        def bind(data):
            token = f"{self.prefix}{len(self.bound)}"
            self.bound[token] = (fill, data)
            return token

        return bind

    def apply(self, slide) -> None:
        for shape in list(_walk(slide.shapes)):
            alt_text = shape._element.xpath(".//p:cNvPr")[0].get("descr", "")
            if alt_text in self.bound:
                fill, data = self.bound.pop(alt_text)
                fill(slide, shape, data)
            elif getattr(shape, "has_table", False) and shape.has_table:
                for cell in shape.table.iter_cells():
                    if cell.text in self.bound:
                        fill, data = self.bound.pop(cell.text)
                        fill(slide, cell, data)
        if self.bound:
            raise PptxTemplateError(
                "misplacedTag",
                "badge() goes alone in a table cell, the others in an alt text",
            )


def _walk(shapes) -> Iterator:
    for shape in shapes:
        yield shape
        if hasattr(shape, "shapes"):
            yield from _walk(shape.shapes)


def _set_alt_text(shape, text: str) -> None:
    shape._element.xpath(".//p:cNvPr")[0].set("descr", text)


def _fill_chart(slide, shape, data) -> None:
    if not getattr(shape, "has_chart", False) or not isinstance(data, dict):
        raise PptxTemplateError(
            "misplacedTag", "chart() needs chart data, and a chart to fill"
        )
    chart_data = CategoryChartData()
    chart_data.categories = data["categories"]
    for name, values in data["series"].items():
        chart_data.add_series(name, values)
    chart = shape.chart
    chart.replace_data(chart_data)
    series = chart.plots[0].series
    # One colour per series, or per category when there is a single series.
    for item, color in zip(
        series if len(series) > 1 else series[0].points, data.get("colors", ())
    ):
        item.format.fill.solid()
        item.format.fill.fore_color.rgb = _rgb(color)
    if scale := data.get("scale"):
        chart.value_axis.minimum_scale, chart.value_axis.maximum_scale = scale
    _set_alt_text(shape, data["alt"])


def _rgb(color: str) -> RGBColor:
    """A CSS hex colour. Matrix colours are not validated: any other is neutral."""
    digits = str(color).lstrip("#")
    if len(digits) == 3:
        digits = "".join(digit * 2 for digit in digits)
    if not re.fullmatch("[0-9a-fA-F]{6}", digits):
        digits = "f9fafb"
    return RGBColor.from_string(digits.upper())


def _ink_on(color: str) -> RGBColor:
    """Black or white, whichever reads better on `color`."""
    red, green, blue = _rgb(color)
    light = 0.299 * red + 0.587 * green + 0.114 * blue > 115
    return RGBColor(0x1F, 0x29, 0x37) if light else RGBColor(0xFF, 0xFF, 0xFF)


def _color_cell(slide, cell, level) -> None:
    if not hasattr(cell, "is_merge_origin") or not isinstance(level, dict):
        raise PptxTemplateError(
            "misplacedTag", "badge() needs a level, alone in a table cell"
        )
    run = next(r for p in cell.text_frame.paragraphs for r in p.runs if r.text)
    run.text = level["name"]
    run.font.color.rgb = _ink_on(level["hexcolor"])
    cell.fill.solid()
    cell.fill.fore_color.rgb = _rgb(level["hexcolor"])


def _fit_refs(refs: list[str], width: float, height: float) -> tuple[str, int]:
    """`refs` at the largest size that fits a cell, in points, cut with "+N"."""
    for size in (14, 12, 10, 8):
        room = int(width / (size * 0.6)) * int(height / (size * 1.25))
        if len(", ".join(refs)) <= room:
            return ", ".join(refs), size
    shown = len(refs)
    while shown and len(", ".join(refs[:shown])) + 6 > room:
        shown -= 1
    return ", ".join([*refs[:shown], f"+{len(refs) - shown}"]), size


def _panel(shape) -> None:
    """A shade of the slide background: the second one can be a vivid brand colour."""
    shape.fill.solid()
    shape.fill.fore_color.theme_color = MSO_THEME_COLOR.BACKGROUND_1
    shape.fill.fore_color.brightness = -0.05


def _text_box(shapes, x, y, width, height, text, size, fill=None, bold=False, ink=None):
    """Centred `text`. `fill` is a colour, `ink` a theme colour."""
    # A text box: shapes also inherit the shadow and outline of the theme.
    shape = shapes.add_textbox(int(x), int(y), int(width), int(height))
    frame = shape.text_frame
    frame.word_wrap, frame.vertical_anchor = True, MSO_ANCHOR.MIDDLE
    frame.margin_left = frame.margin_right = frame.margin_top = Pt(3)
    frame.margin_bottom = Pt(3)
    frame.text = text
    paragraph = frame.paragraphs[0]
    paragraph.alignment = PP_ALIGN.CENTER
    paragraph.font.size, paragraph.font.bold = Pt(size), bold
    if fill:
        shape.fill.solid()
        shape.fill.fore_color.rgb = _rgb(fill)
        shape.line.color.theme_color = MSO_THEME_COLOR.BACKGROUND_1
        shape.line.width = Pt(2)
        paragraph.font.color.rgb = _ink_on(fill)
    if ink:
        paragraph.font.color.theme_color = ink
    return shape


def _put_in_place(group, box, alt_text: str) -> None:
    """Put the drawing where the template has `box`."""
    _set_alt_text(group, alt_text)
    box._element.addprevious(group._element)
    box._element.getparent().remove(box._element)


def _draw_matrix(slide, box, data) -> None:
    """Draw a matrix view of `risk_assessment_context` inside `box`, as shapes."""
    if not hasattr(box, "left") or not isinstance(data, dict):
        raise PptxTemplateError(
            "misplacedTag", "matrix() needs a risk matrix, and a shape to fill"
        )
    rows, columns = data["cells"], data["x_axis"]
    title_size, label_width = Pt(22), int(box.width * 0.16)
    label_height = int(box.height * 0.11)
    left, top = box.left + title_size + label_width, box.top
    cell_width = (box.width - title_size - label_width) // len(columns)
    cell_height = (box.height - title_size - label_height) // len(rows)
    grid_width, grid_height = cell_width * len(columns), cell_height * len(rows)
    group = slide.shapes.add_group_shape()

    def add(*box, text, size, **style):
        return _text_box(group.shapes, *box, text, size, **style)

    for r, (row, label) in enumerate(zip(rows, data["y_axis"])):
        y = top + r * cell_height
        add(
            left - label_width, y, label_width, cell_height, text=label["name"], size=11
        )
        for c, cell in enumerate(row):
            text, size = _fit_refs(
                cell["refs"], cell_width / 12700, cell_height / 12700
            )
            x = left + c * cell_width
            add(
                x,
                y,
                cell_width,
                cell_height,
                text=text,
                size=size,
                fill=cell["hexcolor"],
            )
    for c, label in enumerate(columns):
        x = left + c * cell_width
        add(x, top + grid_height, cell_width, label_height, text=label["name"], size=11)
    bottom = top + grid_height + label_height
    add(left, bottom, grid_width, title_size, text=data["x_title"], size=12, bold=True)
    title = add(
        box.left, top, title_size, grid_height, text=data["y_title"], size=12, bold=True
    )
    # Turned text, not a turned shape: that one would widen the group's bounds.
    title.text_frame._txBody.bodyPr.set("vert", "vert270")

    _put_in_place(group, box, data["alt"])


def _plain(shape):
    """`shape` without the shadow and outline of the theme."""
    if (style := shape._element.find(qn("p:style"))) is not None:
        shape._element.remove(style)
    return shape


def _draw_radar(slide, box, data) -> None:
    """Draw a radar of `ebios_deck_context` inside `box`, as shapes."""
    if not hasattr(box, "left") or not isinstance(data, dict):
        raise PptxTemplateError(
            "misplacedTag", "radar() needs a radar, and a shape to fill"
        )
    # Sector names go around the circle.
    label_width, label_height = box.width * 0.18, Pt(30)
    radius = min(box.width / 2 - label_width, box.height / 2 - label_height)
    center_x, center_y = box.left + box.width / 2, box.top + box.height / 2
    group = slide.shapes.add_group_shape()

    def at(distance, angle):
        turn = math.radians(angle)
        return (
            center_x + distance * math.cos(turn),
            center_y + distance * math.sin(turn),
        )

    def disc(x, y, size):
        left, top = int(x - size / 2), int(y - size / 2)
        return _plain(
            group.shapes.add_shape(MSO_SHAPE.OVAL, left, top, int(size), int(size))
        )

    edge = disc(center_x, center_y, 2 * radius)
    _panel(edge)
    edge.line.fill.background()
    for sector in data["sectors"]:
        if len(data["sectors"]) > 1:
            ends = (*at(0, 0), *at(radius, sector["start"]))
            line = _plain(
                group.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, *map(int, ends))
            )
            line.line.color.theme_color = MSO_THEME_COLOR.ACCENT_2
            line.line.width, line.line.dash_style = Pt(1), MSO_LINE.DASH
        # Beside the circle names are narrow, above and below they have room.
        side = math.cos(math.radians(sector["middle"]))
        width = label_width * (1 + 2 * (1 - abs(side)))
        x = center_x + side * (radius + width / 2)
        y = at(radius + label_height / 2, sector["middle"])[1]
        text, size = _fit_text(sector["name"], width, label_height, 12)
        _text_box(
            group.shapes,
            *(x - width / 2, y - label_height / 2, width, label_height, text, size),
            bold=True,
        )
    for zone in data["zones"]:
        ring = disc(center_x, center_y, 2 * radius * zone["radius"])
        ring.fill.background()
        ring.line.color.rgb, ring.line.width = _rgb(zone["color"]), Pt(2.5)
    for point in data["points"]:
        dot = disc(
            *at(radius * point["radius"], point["angle"]), Pt(13 + 8 * point["size"])
        )
        dot.name = point["name"]
        dot.fill.solid()
        dot.fill.fore_color.rgb = _rgb(point["color"])
        dot.line.color.theme_color = MSO_THEME_COLOR.BACKGROUND_1
        dot.line.width = Pt(1)
        frame = dot.text_frame
        frame.margin_left = frame.margin_right = 0
        frame.margin_top = frame.margin_bottom = 0
        frame.word_wrap, frame.vertical_anchor = False, MSO_ANCHOR.MIDDLE
        frame.text = point["label"]
        paragraph = frame.paragraphs[0]
        paragraph.alignment = PP_ALIGN.CENTER
        paragraph.font.size, paragraph.font.bold = Pt(9), True
        paragraph.font.color.rgb = _ink_on(point["color"])
    _put_in_place(group, box, data["alt"])


def _fit_text(text: str, width: float, height: float, largest=12) -> tuple[str, int]:
    """`text` at the largest size that fits a box, in points, cut with "…"."""
    for size in range(largest, 7, -1):
        columns = max(int((width - Pt(6)) / Pt(size * 0.55)), 1)
        rows = max(int((height - Pt(6)) / Pt(size * 1.2)), 1)
        # A word cut in two reads worse than a smaller one.
        lines = textwrap.wrap(text, columns, break_long_words=size == 8)
        if len(lines) <= rows and all(len(line) <= columns for line in lines):
            return text, size
    return (
        textwrap.shorten(text, columns * rows, placeholder="…")
        if " " in text.strip()[: columns * rows]
        else text[: columns * rows - 1] + "…"
    ), size


def _draw_kill_chain(slide, box, data) -> None:
    """Draw a kill chain of `ebios_deck_context` inside `box`: a column per stage,
    boxes and the arrows that hold them together."""
    if not hasattr(box, "left") or not isinstance(data, dict):
        raise PptxTemplateError(
            "misplacedTag", "killchain() needs a kill chain, and a shape to fill"
        )
    group = slide.shapes.add_group_shape()
    stages, nodes = data["stages"], data["nodes"]
    lane_width = box.width / sum(stage["lanes"] for stage in stages)
    header, margin = Pt(26), Pt(14)
    top, room = box.top + header + margin, box.height - header - 2 * margin

    first_lane, x = [], box.left
    for stage in stages:
        first_lane.append(x)
        width = stage["lanes"] * lane_width
        column = _text_box(
            group.shapes, x + Pt(2), box.top, width - Pt(4), box.height, "", 12
        )
        _panel(column)
        text, size = _fit_text(stage["name"], width - Pt(4), header, 13)
        _text_box(
            group.shapes,
            *(x + Pt(2), box.top, width - Pt(4), header, text, size),
            bold=True,
            ink=MSO_THEME_COLOR.TEXT_2,
        )
        x += width

    lanes = {}
    for index, node in enumerate(nodes):
        lanes.setdefault((node["stage"], node["lane"]), []).append(index)
    pitch = min(room / max(map(len, lanes.values())), Pt(90))
    height = pitch * 0.76
    width = min(lane_width * 0.76, Pt(180))

    # Where the editor has them, closer or further apart to fill the box.
    ys = [node["y"] for node in nodes]
    span = max(ys) - min(ys)
    scale = min((room - height) / span, pitch / 60) if span else 0
    middle, centre = (max(ys) + min(ys)) / 2, top + room / 2
    tops = {}
    for lane in lanes.values():
        lane.sort(key=lambda index: ys[index])
        placed = [centre + (ys[i] - middle) * scale - height / 2 for i in lane]
        # Never over one another: push down, then back up from the bottom.
        for i in range(1, len(placed)):
            placed[i] = max(placed[i], placed[i - 1] + pitch)
        limit = top + room - height
        for i in reversed(range(len(placed))):
            placed[i] = limit = min(placed[i], limit)
            limit -= pitch
        tops.update(zip(lane, placed))

    boxes = []
    for index, node in enumerate(nodes):
        x = first_lane[node["stage"]] + node["lane"] * lane_width
        text, size = _fit_text(node["name"], width, height, 14)
        strong = node["is_highlighted"]
        shape = _text_box(
            group.shapes,
            *(x + (lane_width - width) / 2, tops[index], width, height, text, size),
            bold=strong,
            ink=MSO_THEME_COLOR.BACKGROUND_1 if strong else MSO_THEME_COLOR.TEXT_1,
        )
        shape.name = node["name"]
        shape.fill.solid()
        shape.fill.fore_color.theme_color = (
            MSO_THEME_COLOR.ACCENT_1 if strong else MSO_THEME_COLOR.BACKGROUND_1
        )
        shape.line.color.theme_color = (
            MSO_THEME_COLOR.ACCENT_1 if strong else MSO_THEME_COLOR.ACCENT_2
        )
        shape.line.width = Pt(1)
        boxes.append(shape)

    for edge in data["edges"]:
        source, target = nodes[edge["source"]], nodes[edge["target"]]
        arrow = _plain(group.shapes.add_connector(MSO_CONNECTOR.CURVE, 0, 0, 0, 0))
        # Connection sites of a rectangle: 1 is its left side, 3 its right side.
        arrow.begin_connect(boxes[edge["source"]], 3)
        arrow.end_connect(boxes[edge["target"]], 1)
        strong = source["is_highlighted"] and target["is_highlighted"]
        arrow.line.color.theme_color = (
            MSO_THEME_COLOR.ACCENT_1 if strong else MSO_THEME_COLOR.ACCENT_2
        )
        arrow.line.width = Pt(2.25 if strong else 1.25)
        arrow.line._get_or_add_ln().append(
            parse_xml(f'<a:tailEnd {nsdecls("a")} type="triangle"/>')
        )
        # Behind the boxes, unless it skips a lane: hidden by the box it passes,
        # it would read as two arrows.
        if not edge["skips"]:
            boxes[0]._element.addprevious(arrow._element)
    for node, shape in zip(nodes, boxes):
        if node["operator"]:
            mark = _text_box(
                group.shapes,
                *(shape.left - Pt(8), shape.top - Pt(8), Pt(26), Pt(14)),
                *(node["operator"], 8),
                bold=True,
                ink=MSO_THEME_COLOR.BACKGROUND_1,
            )
            mark.text_frame.margin_left = mark.text_frame.margin_right = 0
            mark.text_frame.margin_top = mark.text_frame.margin_bottom = 0
            mark.fill.solid()
            mark.fill.fore_color.theme_color = MSO_THEME_COLOR.TEXT_2
    _put_in_place(group, box, data["alt"])
