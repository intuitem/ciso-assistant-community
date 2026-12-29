from core.utils import escape_excel_formula, sanitize_xlsx_value


def test_formula_hidden_behind_control_chars_is_escaped():
    assert sanitize_xlsx_value(escape_excel_formula("\x01=cmd()")) == "'=cmd()"


def test_plain_text_is_unchanged():
    assert escape_excel_formula("Global") == "Global"
