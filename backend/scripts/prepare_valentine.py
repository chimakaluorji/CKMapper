"""Prepare the two non-hospital benchmarks from the Valentine datasets (Koutras et al., ICDE 2021; Zenodo record
5084605, CC-BY-4.0) for CKMapper.

Usage:  python scripts/prepare_valentine.py <Valentine-datasets.zip> <benchmark_data/ready>

From each dataset one "Unionable" pair is used (every column has a counterpart), with abbreviated column names on
one side (variant ac2) and clean values (ev):
  OpenData  miller2_horizontal_0_ac2_ev   Canadian International Development Agency (CIDA) project records
  TPC-DI    prospect_horizontal_0_ac2_ev  brokerage prospects (TPC-DI benchmark)

Valentine's sides are swapped so that the global schema has the clean, readable names (as a standard schema would)
and the source has the abbreviated names plus all its rows:
  global table  <- Valentine "_source" side: names + types only (a CREATE TABLE file)
  source table  <- Valentine "_target" side: the CSV with all rows, uploaded as a data source

Writes, per benchmark folder (opendata_to_cida_project/, tpcdi_to_prospect/):
  global_schema_<table>.sql            the global table (import under Schemas > Global schema; adds to OMOP)
  source_data/<source table>.csv       the source rows
The description files (global_descriptions_<table>.csv, source_descriptions_<benchmark>.csv) are kept by hand:
TPC-DI's global ones from its specification, the others written from the column names and values (Valentine ships
none).
"""
import csv
import io
import json
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.schemas.util import sanitize_identifier, unique_names  # noqa: E402

PAIRS = [
    # (Valentine dataset, pair, global table, benchmark folder, source file stem)
    ("OpenData", "miller2_horizontal_0_ac2_ev", "cida_project", "opendata_to_cida_project", "projects"),
    ("TPC-DI", "prospect_horizontal_0_ac2_ev", "prospect", "tpcdi_to_prospect", "prospects"),
]

TYPE_MAP = {"text": "text", "int": "integer", "real": "double precision"}


def ddl_type(t: str) -> str:
    t = t.strip().lower()
    if t in TYPE_MAP:
        return TYPE_MAP[t]
    if t.startswith("varchar") or t.startswith("numeric"):
        return t
    raise ValueError(f"unknown Valentine type {t!r}")


def main(zip_path: str, ready: str) -> None:
    ready_dir = Path(ready)
    z = zipfile.ZipFile(zip_path)
    for ds, pair, gtable, folder, stem in PAIRS:
        root = f"Valentine-datasets/{ds}/Unionable/{pair}/{pair}"
        clean = json.loads(z.read(root + "_source.json"))          # clean names -> global schema
        raw_csv = z.read(root + "_target.csv").decode("utf-8")       # abbreviated names + rows -> source
        header = next(csv.reader(io.StringIO(raw_csv)))

        gnames = dict(zip(clean, unique_names(list(clean))))
        cols = [f"\t{gnames[c]} {ddl_type(spec['type'])} NULL" for c, spec in clean.items()]
        out = ready_dir / folder
        (out / "source_data").mkdir(parents=True, exist_ok=True)
        (out / f"global_schema_{gtable}.sql").write_text(
            f"-- Global table {gtable} for the {folder} benchmark (Valentine {ds}, pair {pair}).\n"
            f"-- Import under Schemas > Global schema; it is added next to the OMOP tables.\n"
            f"CREATE TABLE @cdmDatabaseSchema.{gtable} (\n" + ",\n".join(cols) + "\n);\n", encoding="utf-8")
        (out / "source_data" / f"{stem}.csv").write_text(raw_csv, encoding="utf-8", newline="")
        stable = sanitize_identifier(stem, "table")
        rows = raw_csv.count("\n") - 1
        print(f"{folder}: global {gtable} ({len(clean)} columns) <- source {stable} ({len(header)} columns, {rows} rows)")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
