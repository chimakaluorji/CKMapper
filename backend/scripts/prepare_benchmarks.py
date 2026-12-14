"""Turn the public OMAP benchmark files into inputs CKMapper can import.

Inputs (download them yourself, see README section "Reproducing the experiments"):
  --smat     folder with omop_mimic_data.xlsx and omop_synthea_data.xlsx  (github.com/JZCS2018/SMAT, datasets/omap)
  --ddl      OMOPCDM_postgresql_5.4_ddl.sql                               (github.com/OHDSI/CommonDataModel)
  --synthea  folder with the Synthea sample CSV files                     (synthea.mitre.org/downloads)
Outputs (in --out):
  synthea_to_omop/global_schema_omop.sql            the 21 OMOP tables the benchmark uses (import as global schema)
  synthea_to_omop/global_descriptions_omop.csv      their table and column descriptions
  synthea_to_omop/source_data/<table>.csv           the Synthea tables, only the benchmark's columns
  synthea_to_omop/source_descriptions_synthea.csv   descriptions of the Synthea tables and columns
  summary.json
The OMAP files list every (OMOP attribute, source attribute) pair with descriptions. The MIMIC file is read only for
its OMOP attributes (the global schema covers the attributes of both files); nothing MIMIC is written.
Needs `openpyxl` (pip install openpyxl).
"""
import argparse
import csv
import json
import re
from collections import Counter
from pathlib import Path

import openpyxl

# Attributes the benchmark uses that CDM 5.4 no longer has (they come from older CDM versions)
LEGACY_TYPES = {
    "observation-value_as_datetime": "TIMESTAMP", "person-death_datetime": "TIMESTAMP",
    "visit_detail-discharge_to_concept_id": "integer", "visit_detail-discharge_to_source_value": "varchar(50)",
    "visit_detail-visit_detail_parent_id": "integer", "visit_occurrence-discharge_to_concept_id": "integer",
    "visit_occurrence-discharge_to_source_value": "varchar(50)",
}


def read_omap(path: Path) -> list[tuple]:
    wb = openpyxl.load_workbook(path, read_only=True)
    return list(wb.worksheets[0].iter_rows(values_only=True))[1:]


def norm(name: str) -> str:
    """Identifier as CKMapper stores it: lower case, runs of other characters become one underscore."""
    return re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")


def squash(name: str) -> str:
    """Spelling-insensitive form for matching a benchmark column to a CSV header ('body site code' = BODYSITE_CODE)."""
    return re.sub(r"[^a-z0-9]", "", name.lower())


def split(ref: str) -> tuple[str, str]:
    t, c = ref.split("-", 1)
    return norm(t), norm(c)


def parse_ddl(text: str) -> dict[str, list[tuple[str, str]]]:
    tables: dict[str, list[tuple[str, str]]] = {}
    for m in re.finditer(r"CREATE TABLE @cdmDatabaseSchema\.(\w+)\s*\((.*?)\);", text, flags=re.S | re.I):
        cols = []
        for line in m.group(2).splitlines():
            line = line.strip().rstrip(",")
            mm = re.match(r"(\w+)\s+(.+)$", line)
            if line and not line.startswith("--") and mm:
                cols.append((mm.group(1).lower(), mm.group(2)))
        tables[m.group(1).lower()] = cols
    return tables


def write_csv(path: Path, header: list[str], rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--smat", required=True)
    ap.add_argument("--ddl", required=True)
    ap.add_argument("--synthea", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    summary: dict = {"warnings": []}

    data = {n: read_omap(Path(a.smat) / f"omop_{n}_data.xlsx") for n in ("mimic", "synthea")}
    targets = {r[0] for rows in data.values() for r in rows}
    if len({r[0] for r in data["mimic"]} ^ {r[0] for r in data["synthea"]}):
        summary["warnings"].append("MIMIC and Synthea benchmarks use different target attribute sets")

    # ---- global schema: the CDM 5.4 DDL restricted to the benchmark's target attributes
    ddl = parse_ddl(Path(a.ddl).read_text(encoding="utf-8"))
    need: dict[str, list[str]] = {}
    for t in sorted(targets):
        tb, col = split(t)
        need.setdefault(tb, []).append(col)
    lines, legacy = [], []
    for tb, cols in sorted(need.items()):
        have = dict(ddl.get(tb, []))
        parts = []
        for col, typ in ddl.get(tb, []):
            if col in cols:
                parts.append(f"\t{col} {typ}")
        for col in cols:
            if col not in have:
                typ = LEGACY_TYPES.get(f"{tb}-{col}", "varchar(255)")
                parts.append(f"\t{col} {typ} NULL")
                legacy.append(f"{tb}.{col}")
        lines.append(f"CREATE TABLE @cdmDatabaseSchema.{tb} (\n" + ",\n".join(parts) + "\n);\n")
    so = out / "synthea_to_omop"
    so.mkdir(parents=True, exist_ok=True)
    (so / "global_schema_omop.sql").write_text("\n".join(lines), encoding="utf-8")
    summary["omop"] = {"tables": len(need), "columns": len(targets), "legacy_columns_added": legacy}

    # ---- descriptions of the global columns (identical in both benchmarks)
    g_desc: dict[tuple[str, str], str] = {}
    t_desc: dict[str, str] = {}
    for rows in data.values():
        for r in rows:
            tb, col = split(r[0])
            if r[6] and (tb, col) not in g_desc:
                g_desc[(tb, col)] = str(r[6])
            if r[5] and tb not in t_desc:
                t_desc[tb] = str(r[5])
    write_csv(so / "global_descriptions_omop.csv", ["table", "column", "description"],
              [[tb, "", d] for tb, d in t_desc.items()] + [[tb, c, d] for (tb, c), d in g_desc.items()])

    # ---- Synthea: source descriptions and the source CSVs, restricted to the benchmark's columns
    for name, rows in (("synthea", data["synthea"]),):
        d = so
        files = {"desc": "source_descriptions_synthea.csv", "csv": "source_data"}
        pos = sorted({(*split(r[0]), *split(r[1])) for r in rows if str(r[4]).strip() in ("1", "1.0")})
        s_cols = sorted({split(r[1]) for r in rows})
        s_desc: dict[tuple[str, str], str] = {}
        st_desc: dict[str, str] = {}
        for r in rows:
            tb, col = split(r[1])
            if r[8] and (tb, col) not in s_desc:
                s_desc[(tb, col)] = str(r[8])
            if r[7] and tb not in st_desc:
                st_desc[tb] = str(r[7])
        write_csv(d / files["desc"], ["table", "column", "description"],
                  [[tb, "", x] for tb, x in st_desc.items()] + [[tb, c, x] for (tb, c), x in s_desc.items()])
        info = {"pairs": len(rows), "targets": len({r[0] for r in rows}), "source_columns": len(s_cols),
                "source_tables": len({t for t, _ in s_cols}), "positives": len(pos),
                "targets_with_a_match": len({(p[0], p[1]) for p in pos}),
                "targets_with_several_sources": sum(1 for v in Counter((p[0], p[1]) for p in pos).values() if v > 1)}
        want: dict[str, set[str]] = {}
        for t, c in s_cols:
            want.setdefault(t, set()).add(c)
        missing, kept = [], 0
        (d / files["csv"]).mkdir(parents=True, exist_ok=True)
        for t, cols in sorted(want.items()):
            src = Path(a.synthea) / f"{t}.csv"
            if not src.exists():
                missing += [f"{t}.{c}" for c in sorted(cols)]
                continue
            with open(src, newline="", encoding="utf-8-sig") as f, open(d / files["csv"] / f"{t}.csv", "w", newline="", encoding="utf-8") as g:
                reader = csv.reader(f)
                head = next(reader)
                by_squash = {squash(c): c for c in cols}
                picks = [(i, by_squash[squash(h)]) for i, h in enumerate(head) if squash(h) in by_squash]
                missing += [f"{t}.{c}" for c in sorted(cols - {c for _, c in picks})]
                kept += len(picks)
                w = csv.writer(g)
                w.writerow([c for _, c in picks])  # header spelled as in the benchmark
                for row in reader:
                    w.writerow([row[i] if i < len(row) else "" for i, _ in picks])
        gone = {tuple(m.split(".", 1)) for m in missing}
        dropped = [p for p in pos if (p[2], p[3]) in gone]
        pos = [p for p in pos if (p[2], p[3]) not in gone]  # a key row whose source column no longer exists cannot be found
        info.update(columns_loaded=kept, columns_unavailable_in_this_synthea_release=missing,
                    key_rows_dropped_for_missing_columns=len(dropped), positives_after_drop=len(pos),
                    targets_with_a_match_after_drop=len({(p[0], p[1]) for p in pos}))
        summary[name] = info
    (out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
