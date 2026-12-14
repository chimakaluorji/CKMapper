import pytest

from app.agent.answers import CommandError, parse_command

COLS = [("patients", "pt_no"), ("patients", "bd"), ("patients", "adm_dt"), ("visits", "adm_dt")]


def test_use_column_with_note():
    assert parse_command("use bd; it means birth date", COLS) == ("accept", ("patients", "bd"), "it means birth date")


def test_use_qualified_column_resolves_ambiguity():
    assert parse_command("use visits.adm_dt", COLS)[1] == ("visits", "adm_dt")
    with pytest.raises(CommandError, match="several"):
        parse_command("use adm_dt", COLS)


def test_reject_and_accept_keywords():
    assert parse_command("reject; not in this source", COLS) == ("reject", None, "not in this source")
    assert parse_command("Accept", COLS) == ("accept", None, None)


def test_unknown_column_and_garbage_are_errors():
    with pytest.raises(CommandError, match="no source column"):
        parse_command("use nothing", COLS)
    with pytest.raises(CommandError):
        parse_command("banana", COLS)
    with pytest.raises(CommandError):
        parse_command("   ", COLS)
