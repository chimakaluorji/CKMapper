import io
from datetime import datetime, timezone

import pytest

from app.profiler.profiler import column_shape, profile_table
from app.schemas import catalog
from app.schemas.catalog import from_text, normalize_type, to_text
from app.schemas.importer import (TypeInferer, apply_descriptions, create_schema_only_tables, import_global_ddl,
                                  load_csv, prepare_global_ddl, run_script)
from app.schemas.sqlparse import parse_inserts, parse_schema, split_statements
from app.schemas.util import sanitize_identifier, unique_names, validate_source_name


def infer(values):
    t = TypeInferer()
    for v in values:
        t.add(v)
    return t.result()


def test_type_inference():
    assert infer(["1", "2", ""]) == "integer"
    assert infer(["1", "3000000000"]) == "bigint"
    assert infer(["1", "2.5"]) == "numeric"
    assert infer(["1985-03-12", "2020-01-31"]) == "date"
    assert infer(["2020-01-31 10:15:00", "2020-02-01T00:00"]) == "timestamp"
    assert infer(["true", "False"]) == "boolean"
    assert infer(["007", "012"]) == "text"          # leading zeros are identifiers, keep them
    assert infer(["2020-13-45"]) == "text"          # not a real date
    assert infer(["", "NULL"]) == "text"            # all null


def test_column_shape():
    assert column_shape("1985-03-12") == "9999-99-99"
    assert column_shape("AB-12") == "AA-99"


def test_identifiers():
    assert sanitize_identifier("Birth Date!") == "birth_date"
    assert sanitize_identifier("1st") == "c_1st"
    assert sanitize_identifier("MaxCIDAContr") == "max_cida_contr"           # camelCase keeps word boundaries
    assert sanitize_identifier("AgencyID") == "agency_id"
    assert sanitize_identifier("AddrL1") == "addr_l1"
    assert sanitize_identifier("BIRTHDATE") == "birthdate"                   # ALLCAPS unchanged (Synthea headers)
    assert sanitize_identifier("Maximum CIDA contribution (project-level)") == "maximum_cida_contribution_project_level"
    assert unique_names(["A", "a", "b"]) == ["a", "a_2", "b"]
    assert validate_source_name(" Clinic_B ") == "clinic_b"
    for bad in ["", "1abc", "a-b", "x" * 60]:
        with pytest.raises(ValueError):
            validate_source_name(bad)


def test_omop_placeholder():
    assert "global_schema.PERSON" in prepare_global_ddl("CREATE TABLE @cdmDatabaseSchema.PERSON (x int);")


def test_types_and_values():
    assert normalize_type("VARCHAR(50)") == ("character varying", "character varying(50)")
    assert normalize_type("TIMESTAMP") == ("timestamp without time zone",) * 2
    assert normalize_type("float") == ("double precision",) * 2
    with pytest.raises(ValueError):
        normalize_type("geometry")
    d = from_text("1985-03-12", "date")
    assert d == datetime(1985, 3, 12, tzinfo=timezone.utc) and to_text(d, "date") == "1985-03-12"
    assert to_text(from_text("2020-01-31 10:15:00", "timestamp"), "timestamp") == "2020-01-31 10:15:00"
    assert to_text(True, "boolean") == "true" and to_text(12.0, "numeric") == "12"


DDL = """
-- comment; with a semicolon
CREATE TABLE @cdmDatabaseSchema.PERSON (
    person_id integer NOT NULL,
    gender_concept_id integer NOT NULL,
    birth_datetime TIMESTAMP NULL,
    person_source_value varchar(50) NULL );
CREATE TABLE @cdmDatabaseSchema.DEATH (person_id integer PRIMARY KEY, cause_source_value varchar(50),
    CONSTRAINT fpk FOREIGN KEY (person_id) REFERENCES person (person_id));
ALTER TABLE @cdmDatabaseSchema.PERSON ADD CONSTRAINT xpk_person PRIMARY KEY (person_id);
COMMENT ON COLUMN @cdmDatabaseSchema.person.person_source_value IS 'The person''s id in the source';
SET search_path TO app; DROP SCHEMA app CASCADE;
"""


def test_ddl_is_parsed_not_executed():
    assert len(split_statements("a 'x;y'; b; -- c;\n d")) == 3
    t = parse_schema(prepare_global_ddl(DDL))
    assert set(t) == {"person", "death"}
    assert [c["name"] for c in t["person"]["columns"]] == ["person_id", "gender_concept_id", "birth_datetime",
                                                          "person_source_value"]
    assert t["person"]["pk"] == {"person_id"} and t["death"]["pk"] == {"person_id"} and t["death"]["fk"] == {"person_id"}
    assert t["person"]["comments"]["person_source_value"] == "The person's id in the source"
    assert t["person"]["columns"][1]["nullable"] is False and t["person"]["columns"][2]["nullable"] is True


def test_global_import_descriptions_and_replace(mdb):
    assert import_global_ddl(DDL, replace=False) == ["death", "person"]
    person = next(x for x in catalog.list_tables("global_schema") if x["table"] == "person")
    pid = person["columns"][0]
    assert (pid["is_pk"], pid["is_key"], pid["nullable"], pid["data_type"]) == (True, True, False, "integer")
    assert person["columns"][2]["data_type"] == "timestamp without time zone"
    assert person["columns"][3]["full_type"] == "character varying(50)"
    with pytest.raises(FileExistsError, match="death, person"):          # same tables again: refused
        import_global_ddl(DDL, replace=False)
    assert import_global_ddl("CREATE TABLE @cdmDatabaseSchema.prospect (agency_id varchar(30));", replace=False) \
        == ["prospect"]                                                  # another file adds its table
    assert catalog.table_names("global_schema") == ["death", "person", "prospect"]
    res = apply_descriptions("global_schema", [{"table": "person", "column": "", "description": "A person"},
                                               {"table": "person", "column": "gender_concept_id", "description": "Sex"},
                                               {"table": "nope", "column": "x", "description": "?"}])
    assert res == {"applied": 2, "skipped": 1}
    person = catalog.get_table("global_schema", "person")
    assert person["description"] == "A person" and person["columns"][1]["description"] == "Sex"
    assert import_global_ddl("CREATE TABLE @cdmDatabaseSchema.note (note_id int);", replace=True) == ["note"]


def test_sql_dump_csv_and_schema_only_sources(mdb):
    dump = ("CREATE TABLE public.patients (pt_no integer, bd date, note text, ok boolean);\n"
            "INSERT INTO public.patients (pt_no, bd, note, ok) VALUES (1, '1990-01-02', 'it''s, fine', true), "
            "(2, NULL, 'x', false);\nINSERT INTO public.patients VALUES (3, '2001-05-06'::date, NULL, NULL);")
    assert parse_inserts(dump)["patients"]["rows"][0] == ["1", "1990-01-02", "it's, fine", "true"]
    assert run_script("src_a", dump) == {"tables": 1, "rows": 3}
    docs = list(catalog.data("src_a", "patients").find({}, {"_id": 0}).sort("pt_no", 1))
    assert docs[0] == {"pt_no": 1, "bd": datetime(1990, 1, 2, tzinfo=timezone.utc), "note": "it's, fine", "ok": True}
    assert docs[1] == {"pt_no": 2, "note": "x", "ok": False} and docs[2]["bd"].year == 2001
    with pytest.raises(ValueError):
        run_script("src_a", "INSERT INTO other VALUES (1);")

    info = load_csv("src_a", "Visits.csv", io.BytesIO(b"id,visit_date,cost\n1,2020-01-01,12.5\n2,,7\n"))
    assert info == {"table": "visits", "rows": 2, "columns": 3}
    cols = {c["name"]: c["data_type"] for c in catalog.list_tables("src_a")[1]["columns"]}
    assert cols == {"id": "integer", "visit_date": "date", "cost": "numeric"}
    prof = profile_table("src_a", "visits", catalog.list_tables("src_a")[1]["columns"], 10)
    assert prof["visit_date"]["null_rate"] == 0.5 and prof["visit_date"]["samples"] == ["2020-01-01"]
    assert prof["id"]["distinct_ratio"] == 1.0 and (prof["cost"]["min"], prof["cost"]["max"]) == ("7", "12.5")
    assert prof["visit_date"]["format"]["pattern"] == "9999-99-99"

    assert create_schema_only_tables("src_b", [{"table": "Admissions", "column": "Admit Time", "type": "timestamp"}]) \
        == {"tables": 1, "columns": 1}
    assert catalog.list_tables("src_b")[0]["columns"][0]["name"] == "admit_time"
    catalog.drop_namespace("src_a")
    assert not catalog.namespace_exists("src_a") and "src_a.visits" not in mdb.list_collection_names()
