"""The PowerPoint template engine: tags, native content, sandbox and file check."""

import io
import zipfile

import pytest
from lxml import etree
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches

from core.pptx_decks import deck_chart
from core.pptx_render import (
    PptxFileRejected,
    PptxTemplateError,
    _rgb,
    check_pptx_file,
    render_pptx,
    render_pptx_bounded,
)

BOX = (Inches(1), Inches(1), Inches(6), Inches(4))


def _save(prs):
    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()


def _deck(*slides):
    """A template with one slide per text."""
    prs = Presentation()
    for text in slides:
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        slide.shapes.add_textbox(*BOX).text_frame.text = text
    return _save(prs)


def _open(content):
    return Presentation(io.BytesIO(content))


def _texts(content):
    return [
        "|".join(s.text_frame.text for s in slide.shapes if s.has_text_frame)
        for slide in _open(content).slides
    ]


def _set_alt(shape, text):
    shape._element.xpath(".//p:cNvPr")[0].set("descr", text)


def _alt(shape):
    return shape._element.xpath(".//p:cNvPr")[0].get("descr")


def _table(prs, rows):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    table = slide.shapes.add_table(len(rows), len(rows[0]), *BOX).table
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            table.cell(r, c).text = text
    return table


def test_values_are_text_never_markup_nor_tags():
    content = render_pptx(
        _deck("{{ a|upper }} {{ b }} {{ c }}"),
        {"a": "Risk & Co", "b": "<a:p/>", "c": "{{ 7*7 }}"},
    )
    assert _texts(content) == ["RISK & CO <a:p/> {{ 7*7 }}"]


def test_tag_split_over_runs_and_autocorrected_quotes():
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    paragraph = slide.shapes.add_textbox(*BOX).text_frame.paragraphs[0]
    for text in ("a {", "{ x|defa", "ult(“-”) }", "} b {{ ", "y }}"):
        paragraph.add_run().text = text
    assert _texts(render_pptx(_save(prs), {"x": "X", "y": "Y"})) == ["a X b Y"]


def test_none_prints_nothing_and_takes_the_default():
    """What a report lacks or hides is None, and behaves like a missing value."""
    content = render_pptx(
        _deck(
            "[{{ a }}] [{{ a|default('-') }}] [{{ a|d('-')|truncate(3) }}] [{{ b|default('-') }}]"
        ),
        {"a": None, "b": 0},
    )
    assert _texts(content) == ["[] [-] [-] [0]"]


def test_line_breaks_in_values():
    content = render_pptx(_deck("{{ x }}"), {"x": "one\ntwo"})
    assert _texts(content) == ["one\vtwo"]


def test_slide_tags_drop_and_repeat_slides():
    source = _deck(
        "{%slide if empty %}never",
        "{%slide if items %}{%slide for i in items %}{{ i }} {{ loop.index }}/{{ loop.length }}",
        "end",
    )
    content = render_pptx(source, {"empty": [], "items": ["a", "b", "c"]})
    assert _texts(content) == ["a 1/3", "b 2/3", "c 3/3", "end"]
    with zipfile.ZipFile(io.BytesIO(content)) as package:
        names = package.namelist()
    assert len(names) == len(set(names))
    assert len([n for n in names if n.startswith("ppt/slides/slide")]) == 4


def test_sections_follow_dropped_and_repeated_slides():
    prs = _open(_deck("{%slide if empty %}never", "{%slide for i in items %}{{ i }}"))
    ids = "".join(f'<p14:sldId id="{s.id}"/>' for s in prs.slides._sldIdLst)
    prs.part._element.append(
        etree.fromstring(
            '<p:extLst xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
            '<p:ext uri="{521415D9-36F7-43E2-AB2F-B90AF26B5E84}">'
            '<p14:sectionLst xmlns:p14="http://schemas.microsoft.com/office/powerpoint/2010/main">'
            f'<p14:section name="All" id="{{00000000-0000-0000-0000-000000000001}}">'
            f"<p14:sldIdLst>{ids}</p14:sldIdLst></p14:section></p14:sectionLst></p:ext></p:extLst>"
        )
    )
    content = render_pptx(_save(prs), {"empty": [], "items": ["a", "b"]})
    rendered = _open(content).part._element
    listed = [e.get("id") for e in rendered.iter("{*}sldId") if "2010" in e.tag]
    assert listed == [str(s.id) for s in _open(content).slides._sldIdLst]
    assert len(listed) == 2


def test_table_rows_loop_and_split_over_slides():
    prs = Presentation()
    table = _table(prs, [["Name"], ["{%tr for r in rows %}"], ["{{ r }}"], ["x"]])
    table.cell(3, 0).text = "{%tr endfor %}"
    slide = prs.slides[0]
    slide.shapes.add_textbox(
        *BOX
    ).text_frame.text = "{%slide for rows in all|batch(2) %}"
    content = render_pptx(_save(prs), {"all": ["a", "b", "c"]})
    shown = []
    for slide in _open(content).slides:
        table = next(s for s in slide.shapes if s.has_table).table
        shown.append([row.cells[0].text for row in table.rows])
        ids = [e.get("val") for e in table._tbl.iter() if e.tag.endswith("}rowId")]
        assert len(ids) == len(set(ids)), "PowerPoint repairs duplicate row ids"
    assert shown == [["Name", "a", "b"], ["Name", "c"]]


def test_repeated_charts_keep_their_own_data():
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    slide.shapes.add_textbox(*BOX).text_frame.text = "{%slide for c in charts %}"
    data = CategoryChartData()
    data.categories = ["sample"]
    data.add_series("sample", [1])
    frame = slide.shapes.add_chart(XL_CHART_TYPE.PIE, *BOX, data)
    _set_alt(frame, "{{ chart(c) }}")

    content = render_pptx(
        _save(prs),
        {"charts": [deck_chart(["a", "b"], {"S": [n, 2]}) for n in (1, 5)]},
    )
    frames = [
        shape
        for slide in _open(content).slides
        for shape in slide.shapes
        if shape.has_chart
    ]
    assert [list(f.chart.plots[0].series[0].values) for f in frames] == [
        [1, 2],
        [5, 2],
    ]
    assert [_alt(f) for f in frames] == ["S: a 1, b 2", "S: a 5, b 2"]
    workbooks = {f.chart.part.chart_workbook.xlsx_part.partname for f in frames}
    assert len(workbooks) == 2


def test_matrix_and_badge():
    prs = Presentation()
    _table(prs, [["{{ badge(level) }}"]])
    shape = prs.slides[0].shapes.add_textbox(*BOX)
    _set_alt(shape, "{{ matrix(view) }}")
    cell = {"hexcolor": "#b91c1c", "name": "High"}
    view = {
        "cells": [
            [
                {**cell, "refs": ["R.1"]},
                {**cell, "refs": [f"R.{i}" for i in range(999)]},
            ]
        ],
        "x_axis": [{"name": "Low"}, {"name": "High"}],
        "y_axis": [{"name": "Rare"}],
        "x_title": "Impact",
        "y_title": "Likelihood",
        "alt": "Current risk",
    }
    content = render_pptx(_save(prs), {"level": cell, "view": view})
    table, group = _open(content).slides[0].shapes
    assert table.table.cell(0, 0).text == "High"
    assert str(table.table.cell(0, 0).fill.fore_color.rgb) == "B91C1C"
    assert _alt(group) == "Current risk"
    assert (group.left, group.top) == BOX[:2]
    texts = [s.text_frame.text for s in group.shapes]
    assert "R.1" in texts and {"Impact", "Likelihood", "Rare"} <= set(texts)
    assert any(text.endswith(tuple(f"+{n}" for n in range(1, 999))) for text in texts)


@pytest.mark.parametrize(
    "text, code",
    [
        ("{{ missing.name }}", "unknownVariable"),
        ("{{ x", "syntax"),
        ("{% if x %}a", "syntax"),
        ("{%slide repeat %}", "syntax"),
        ("{{ matrix(x) }}", "misplacedTag"),
        ("{{ ''.__class__ }}", "notAllowed"),
        ("{{ 1 / 0 }}", "wrongValue"),
    ],
)
@pytest.mark.parametrize("render", [render_pptx, render_pptx_bounded])
def test_errors_name_the_slide_and_the_problem(render, text, code):
    with pytest.raises(PptxTemplateError) as error:
        render(_deck("fine", text), {"x": 1})
    assert (error.value.code, error.value.slide) == (code, 2)


@pytest.mark.parametrize(
    "payload",
    [
        "{{ ''.__class__.__mro__[1].__subclasses__() }}",
        "{{ chart.__globals__ }}",
        "{{ matrix.__closure__ }}",
        "{{ cycler.__init__.__globals__.os.popen('id').read() }}",
        "{{ x|attr('__class__') }}",
        "{{ '{0.__class__}'.format(x) }}",
        "{%slide if x.__class__ %}",
        "{%slide for c in ''.__class__.__mro__ %}",
        "{{ range(999999999)|list }}",
        "{% include '/etc/passwd' %}",
    ],
)
def test_templates_cannot_leave_the_sandbox(payload):
    try:
        content = render_pptx(_deck(payload), {"x": "v"})
    except PptxTemplateError:
        return
    assert not any(
        word in "".join(_texts(content)) for word in ("class", "uid=", "root:", "<")
    )


def test_bounded_render():
    assert _texts(render_pptx_bounded(_deck("{{ x }}"), {"x": "v"})) == ["v"]


def _with(source, files=(), rel=None, content_type=None):
    """`source` with extra files, of that type, or a relationship of its first slide."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(source)) as old, zipfile.ZipFile(out, "w") as new:
        for name in old.namelist():
            data = old.read(name)
            if rel and name == "ppt/slides/_rels/slide1.xml.rels":
                root = etree.fromstring(data)
                etree.SubElement(
                    root,
                    f"{{{etree.QName(root).namespace}}}Relationship",
                    Id="rId99",
                    **rel,
                )
                data = etree.tostring(root)
            if content_type and name == "[Content_Types].xml":
                typed = "".join(
                    f'<Override PartName="/{name}" ContentType="{content_type}"/>'
                    for name in files or ["ppt/any.bin"]
                )
                data = data.replace(b"</Types>", f"{typed}</Types>".encode())
            new.writestr(name, data)
        for name, data in dict(files).items():
            new.writestr(name, data)
    return out.getvalue()


REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"


@pytest.mark.parametrize(
    "rel, content_type, reason",
    [
        (
            {"Type": REL + "image", "Target": "https://x.test/a.png"}
            | {"TargetMode": "External"},
            None,
            "externalContent",
        ),
        (
            {"Type": REL + "hyperlink", "Target": "file:///etc/passwd"}
            | {"TargetMode": "External"},
            None,
            "unsupportedLink",
        ),
        (
            {"Type": REL + "oleObject", "Target": "../embeddings/o.bin"},
            None,
            "embeddedObject",
        ),
        (
            {"Type": REL + "package", "Target": "../embeddings/o.xlsx"},
            None,
            "embeddedObject",
        ),
        (
            {"Type": REL + "control", "Target": "../activeX/a.xml"},
            None,
            "activeX",
        ),
        (None, "application/vnd.ms-office.vbaProject", "macros"),
    ],
)
def test_active_or_remote_content_is_rejected(rel, content_type, reason):
    source = _with(_deck("{{ x }}"), rel=rel, content_type=content_type)
    with pytest.raises(PptxFileRejected) as error:
        render_pptx_bounded(source, {"x": 1})
    assert error.value.reasons == [reason]


ACTION = '<x a="%s"/>'
SLIDE_TYPE = "application/vnd.openxmlformats-officedocument.presentationml.slide+xml"


@pytest.mark.parametrize(
    "name, content, reason",
    [
        ("ppt/x.xml", ACTION % "ppaction://program", "macros"),
        ("ppt/x.xml", ACTION % "ppaction://pro&#103;ram", "macros"),
        ("ppt/x.bin", ACTION % "PPACTION://macro?name=x", "macros"),
        (
            "ppt/x.xml",
            '<!DOCTYPE x [<!ENTITY e "program">]>' + ACTION % "ppaction://&e;",
            "invalidFile",
        ),
    ],
)
def test_actions_running_something_are_rejected(name, content, reason):
    source = _with(_deck("x"), files={name: content}, content_type=SLIDE_TYPE)
    with pytest.raises(PptxFileRejected) as error:
        check_pptx_file(source)
    assert error.value.reasons == [reason]


def test_content_printed_by_tags_is_checked_too():
    action = '<a:hlinkClick xmlns:a="{}" action="ppaction://pro\' ~ \'gram"/>'.format(
        "http://schemas.openxmlformats.org/drawingml/2006/main"
    )
    source = _deck("{{ ('%s')|safe }}" % action)
    check_pptx_file(source)
    with pytest.raises(PptxFileRejected) as error:
        render_pptx_bounded(source, {})
    assert error.value.reasons == ["macros"]


def test_an_encoded_content_type_is_rejected():
    source = _with(_deck("x"), content_type="application/vnd.ms-office.&#118;baProject")
    with pytest.raises(PptxFileRejected) as error:
        check_pptx_file(source)
    assert error.value.reasons == ["macros"]


def test_characters_xml_cannot_hold_become_spaces():
    content = render_pptx(_deck("{{ x }}"), {"x": "a\x0bb\x1bc\uffffd\te 🔒"})
    assert _texts(content) == ["a b c d\te 🔒"]


@pytest.mark.parametrize(
    "color, expected",
    [("#59bbb2", "59BBB2"), ("#f00", "FF0000"), ("red", "F9FAFB"), (None, "F9FAFB")],
)
def test_matrix_colours_never_break_a_deck(color, expected):
    assert str(_rgb(color)) == expected


@pytest.mark.parametrize("source", [b"", b"not a zip", b"PK\x05\x06" + b"\0" * 18])
def test_other_files_are_rejected(source):
    with pytest.raises(PptxFileRejected) as error:
        check_pptx_file(source)
    assert error.value.reasons == ["invalidFile"]


def test_web_links_and_native_charts_are_accepted():
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    run = slide.shapes.add_textbox(*BOX).text_frame.paragraphs[0].add_run()
    run.text = "site"
    run.hyperlink.address = "https://example.com"
    data = CategoryChartData()
    data.categories = ["a"]
    data.add_series("s", [1])
    slide.shapes.add_chart(XL_CHART_TYPE.PIE, *BOX, data)
    check_pptx_file(_save(prs))


def _chart_deck():
    prs = Presentation()
    data = CategoryChartData()
    data.categories = ["a"]
    data.add_series("s", [1])
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    slide.shapes.add_chart(XL_CHART_TYPE.PIE, *BOX, data)
    return _save(prs)


def rewritten(package, name, edit):
    """`package` with its entry `name` passed through `edit`."""
    out = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(package)) as old,
        zipfile.ZipFile(out, "w") as new,
    ):
        for entry in old.namelist():
            data = old.read(entry)
            new.writestr(entry, edit(data) if entry == name else data)
    return out.getvalue()


def _with_workbook_rel(source, rel):
    """`source` whose chart workbook has a relationship `rel` more."""
    with zipfile.ZipFile(io.BytesIO(source)) as package:
        [workbook] = [n for n in package.namelist() if n.endswith(".xlsx")]
    extra = f'<Relationship Id="rId99" {rel}/></Relationships>'.encode()
    return rewritten(
        source,
        workbook,
        lambda book: rewritten(
            book,
            "xl/_rels/workbook.xml.rels",
            lambda rels: rels.replace(b"</Relationships>", extra),
        ),
    )


REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


@pytest.mark.parametrize(
    "rel, reason",
    [
        (
            f'Type="{REL}/externalLink" Target="https://example.com/b.xlsx" '
            'TargetMode="External"',
            "externalContent",
        ),
        (f'Type="{REL}/package" Target="embeddings/other.xlsx"', "embeddedObject"),
    ],
)
def test_chart_workbooks_are_checked_too(rel, reason):
    source = _chart_deck()
    check_pptx_file(source)
    with pytest.raises(PptxFileRejected) as error:
        check_pptx_file(_with_workbook_rel(source, rel))
    assert error.value.reasons == [reason]


def test_absolute_workbook_targets_are_checked_too():
    source = _chart_deck()
    with zipfile.ZipFile(io.BytesIO(source)) as package:
        [rels] = [n for n in package.namelist() if n.startswith("ppt/charts/_rels/")]
    absolute = rewritten(
        source, rels, lambda data: data.replace(b'Target="../', b'Target="/ppt/')
    )
    assert b'Target="/ppt/' in zipfile.ZipFile(io.BytesIO(absolute)).read(rels)
    check_pptx_file(absolute)
    hostile = _with_workbook_rel(absolute, f'Type="{REL}/package" Target="x.xlsx"')
    with pytest.raises(PptxFileRejected) as error:
        check_pptx_file(hostile)
    assert error.value.reasons == ["embeddedObject"]
