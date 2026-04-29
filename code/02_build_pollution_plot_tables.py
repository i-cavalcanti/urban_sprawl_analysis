#!/usr/bin/env python3
"""
02_build_pollution_plot_tables.py

Adds municipal PM2.5 data to the environmental/urban-growth table, saves the
final long analytical table, and creates the wide plotting table.

The script is year-dynamic. It selects PM2.5 columns by finding columns that
contain the configured start_year and end_year, then writes generic columns:
- pm25_start_year
- pm25_end_year
- variacao_pm25
- variacao_percentual_pm25

All paths come from config.yml.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

try:
    import yaml
except ImportError as exc:
    raise SystemExit("PyYAML is not installed. Install it with: pip install PyYAML") from exc


# ============================================================
# Configuration and shared utilities
# ============================================================


def load_config(config_path: str | Path) -> dict[str, Any]:
    config_path = Path(config_path)
    if not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")
    with config_path.open("r", encoding="utf-8") as f:
        config = yaml.safe_load(f)
    if not isinstance(config, dict):
        raise ValueError(f"Invalid or empty config file: {config_path}")
    return config


def get(config: dict[str, Any], *keys: str, default: Any = None, required: bool = False) -> Any:
    current: Any = config
    for key in keys:
        if not isinstance(current, dict) or key not in current:
            if required:
                raise KeyError(f"Missing required config field: {'.'.join(keys)}")
            return default
        current = current[key]
    return current


def first_existing_config(
    config: dict[str, Any],
    paths: list[tuple[str, ...]],
    default: Any = None,
    required: bool = False,
) -> Any:
    for path in paths:
        value = get(config, *path, default=None, required=False)
        if value is not None:
            return value
    if required:
        options = ", ".join(".".join(p) for p in paths)
        raise KeyError(f"None of these config fields was found: {options}")
    return default


def ensure_parent(path: str | Path) -> Path:
    path = Path(path).expanduser()
    if str(path.parent) not in {"", "."}:
        path.parent.mkdir(parents=True, exist_ok=True)
    return path


def ensure_config_dirs(config: dict[str, Any]) -> None:
    for key in ["data_dir", "raw_dir", "interim_dir", "processed_dir", "outputs_dir", "figures_dir", "tables_dir", "logs_dir"]:
        value = get(config, "paths", key, default=None)
        if value:
            Path(value).mkdir(parents=True, exist_ok=True)


def validate_file(path: str | Path, label: str) -> None:
    if not Path(path).exists():
        raise FileNotFoundError(f"{label} not found: {path}")


def standardize_cd_mun(series: pd.Series) -> pd.Series:
    return series.astype(str).str.strip().str.replace(r"\.0$", "", regex=True).str.zfill(7)


def get_start_end_years(config: dict[str, Any]) -> tuple[int, int]:
    start_year = int(get(config, "parameters", "start_year", default=2000))
    end_year = int(get(config, "parameters", "end_year", default=2022))
    if start_year >= end_year:
        raise ValueError("parameters.start_year must be smaller than parameters.end_year.")
    return start_year, end_year


def safe_pct_change(numerator: pd.Series, denominator: pd.Series) -> pd.Series:
    denominator = pd.to_numeric(denominator, errors="coerce")
    numerator = pd.to_numeric(numerator, errors="coerce")
    return pd.Series(np.where(denominator != 0, (numerator / denominator) * 100, np.nan), index=numerator.index)


def normalize_column_name(col: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(col).lower())


def assert_unique_keys(df: pd.DataFrame, keys: list[str], label: str) -> None:
    """Raise a clear error if a table is not unique at the expected key level."""
    missing = [c for c in keys if c not in df.columns]
    if missing:
        raise ValueError(f"{label} is missing key columns required for uniqueness check: {missing}")

    duplicated = df[df.duplicated(keys, keep=False)].copy()
    if not duplicated.empty:
        sample_cols = list(dict.fromkeys(keys + [c for c in duplicated.columns if c not in keys]))
        sample = duplicated[sample_cols].sort_values(keys).head(20)
        raise ValueError(
            f"{label} is not unique by keys {keys}. "
            f"Found {len(duplicated):,} duplicated rows. "
            "Resolve the duplicates upstream or aggregate them explicitly before running the pipeline. "
            f"Sample duplicates:\n{sample.to_string(index=False)}"
        )

    print(f"OK: {label} is unique by {keys}")


def collapse_constant_columns(df: pd.DataFrame, key: str, columns: list[str], label: str) -> pd.DataFrame:
    """Collapse repeated rows by key only after proving each column is constant within key."""
    records: list[dict[str, Any]] = []
    for key_value, group in df[[key] + columns].groupby(key, sort=False, dropna=False):
        row: dict[str, Any] = {key: key_value}
        for col in columns:
            values = group[col].dropna().unique()
            if len(values) > 1:
                sample = group[[key, col]].head(20)
                raise ValueError(
                    f"{label}: column '{col}' is not constant within {key}={key_value}. "
                    "This must be resolved before creating the wide plotting table. "
                    f"Sample rows:\n{sample.to_string(index=False)}"
                )
            row[col] = values[0] if len(values) == 1 else np.nan
        records.append(row)

    out = pd.DataFrame.from_records(records)
    assert_unique_keys(out, [key], f"{label} after constant-column collapse")
    return out


def extract_years_from_columns(columns: list[str], keyword: str | None = None) -> list[int]:
    years: set[int] = set()
    keyword_norm = normalize_column_name(keyword) if keyword else None
    for col in columns:
        norm = normalize_column_name(col)
        if keyword_norm and keyword_norm not in norm:
            continue
        for match in re.finditer(r"(?:19|20)\d{2}", str(col)):
            years.add(int(match.group(0)))
    return sorted(years)


# ============================================================
# PM2.5 year-column discovery and availability checks
# ============================================================


def find_pm25_year_column(pm25: pd.DataFrame, year: int) -> str:
    """
    Find the PM2.5 column for a given year.

    Priority:
    1. Exact normalized match: pm25_YYYY, PM25 YYYY, pm25.YYYY, etc.
    2. Any column containing both 'pm25' and the year.
    3. Any non-ID column containing the year.
    """
    year_str = str(year)
    columns = list(pm25.columns)
    normalized = {col: normalize_column_name(col) for col in columns}

    exact = [col for col, norm in normalized.items() if norm == f"pm25{year_str}"]
    if len(exact) == 1:
        return exact[0]

    preferred = [col for col, norm in normalized.items() if "pm25" in norm and year_str in norm]
    if len(preferred) == 1:
        return preferred[0]
    if len(preferred) > 1:
        raise ValueError(
            f"Multiple PM2.5 columns found for year {year}: {preferred}. "
            "Please rename the intended column to something like pm25_YYYY."
        )

    id_keywords = {
        "cdmun", "codmun", "nmmun", "municipio", "municipality",
        "cduf", "uf", "state", "geom", "geometry", "lat", "lon",
    }
    fallback = [
        col for col, norm in normalized.items()
        if year_str in norm and not any(key in norm for key in id_keywords)
    ]
    if len(fallback) == 1:
        return fallback[0]
    if len(fallback) > 1:
        raise ValueError(
            f"Multiple columns containing year {year} found: {fallback}. "
            "Please rename the intended PM2.5 column to something like pm25_YYYY."
        )

    raise ValueError(f"No PM2.5 column found for year {year}. Columns available: {columns}")


def check_pm25_years(source_pm25: str | Path, start_year: int, end_year: int) -> tuple[str, str]:
    validate_file(source_pm25, "source_pm25")
    sample = pd.read_csv(source_pm25, nrows=5)
    if "CD_MUN" not in sample.columns:
        raise ValueError(f"PM2.5 table must contain CD_MUN. Columns: {list(sample.columns)}")

    available_years = extract_years_from_columns(list(sample.columns), keyword="pm25")
    start_col = find_pm25_year_column(sample, start_year)
    end_col = find_pm25_year_column(sample, end_year)

    print("PM2.5 year availability check")
    print(f"- Available PM2.5 years inferred from columns: {available_years}")
    print(f"- Selected start-year column for {start_year}: {start_col}")
    print(f"- Selected end-year column for {end_year}: {end_col}")
    print("- OK: PM2.5 input supports the configured start/end years.")
    return start_col, end_col


# ============================================================
# Data loading and preparation
# ============================================================


def load_main_table(input_main: str | Path) -> pd.DataFrame:
    validate_file(input_main, "intermediate environmental table")
    print(f"Reading intermediate environmental table: {input_main}")
    df = pd.read_csv(input_main, dtype={"CD_MUN": str})
    if "CD_MUN" not in df.columns:
        raise ValueError(f"Column CD_MUN not found in {input_main}. Columns: {list(df.columns)}")
    df["CD_MUN"] = standardize_cd_mun(df["CD_MUN"])

    numeric_cols = [
        "AREA_KM2",
        "area_urbana_km2_start_year",
        "area_urbana_km2_end_year",
        "crescimento_absoluto_km2",
        "crescimento_div_area",
        "crescimento_div_log_area",
        "crescimento_pct_urbano",
        "pop_total_municipio_start_year",
        "pop_total_municipio_end_year",
        "var_pop_total_municipio",
        "urbana_start_year",
        "urbana_end_year",
        "total_start_year",
        "total_end_year",
        "var_urbana",
        "var_total",
        "var_pct_urbana",
        "var_pct_total",
    ]
    for col in numeric_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    if "variavel" in df.columns:
        assert_unique_keys(df, ["CD_MUN", "variavel"], "Intermediate environmental table")

    print(f"Intermediate table: {df.shape[0]:,} rows | {df['CD_MUN'].nunique():,} municipalities")
    return df


def prepare_pm25(source_pm25: str | Path, uf: str, start_year: int, end_year: int) -> pd.DataFrame:
    validate_file(source_pm25, "source_pm25")
    print(f"Reading PM2.5 table: {source_pm25}")
    pm25 = pd.read_csv(source_pm25)

    if "CD_MUN" not in pm25.columns:
        raise ValueError(f"PM2.5 table must contain CD_MUN. Columns: {list(pm25.columns)}")

    start_col = find_pm25_year_column(pm25, start_year)
    end_col = find_pm25_year_column(pm25, end_year)
    print(f"PM2.5 start-year column selected for {start_year}: {start_col}")
    print(f"PM2.5 end-year column selected for {end_year}: {end_col}")

    keep_input_cols = ["CD_MUN", start_col, end_col]
    if "CD_UF" in pm25.columns:
        keep_input_cols.append("CD_UF")
    if "NM_MUN" in pm25.columns:
        keep_input_cols.append("NM_MUN")
    keep_input_cols = list(dict.fromkeys(keep_input_cols))

    pm25 = pm25[keep_input_cols].copy()
    pm25["CD_MUN"] = standardize_cd_mun(pm25["CD_MUN"])

    if "CD_UF" in pm25.columns:
        before_filter = len(pm25)
        pm25["CD_UF"] = pm25["CD_UF"].astype(str).str.replace(r"\.0$", "", regex=True).str.zfill(2)
        pm25 = pm25[pm25["CD_UF"] == str(uf).zfill(2)].copy()
        print(f"PM2.5 state filter using CD_UF={str(uf).zfill(2)}: {before_filter:,} -> {len(pm25):,} rows")
    else:
        print("PM2.5 table has no CD_UF column; assuming it is already restricted to the study area.")

    pm25["pm25_start_year"] = pd.to_numeric(pm25[start_col], errors="coerce")
    pm25["pm25_end_year"] = pd.to_numeric(pm25[end_col], errors="coerce")
    pm25["variacao_pm25"] = pm25["pm25_end_year"] - pm25["pm25_start_year"]
    pm25["variacao_percentual_pm25"] = safe_pct_change(pm25["variacao_pm25"], pm25["pm25_start_year"])

    keep_cols = [
        "CD_MUN",
        "pm25_start_year",
        "pm25_end_year",
        "variacao_pm25",
        "variacao_percentual_pm25",
    ]
    if "NM_MUN" in pm25.columns:
        keep_cols.append("NM_MUN")

    pm25 = pm25[keep_cols].copy()
    assert_unique_keys(pm25, ["CD_MUN"], "PM2.5 input")
    print(f"PM2.5 prepared: {len(pm25):,} municipalities")
    return pm25


def build_final_table(df_main: pd.DataFrame, pm25: pd.DataFrame) -> pd.DataFrame:
    assert_unique_keys(df_main, ["CD_MUN", "variavel"], "Intermediate environmental table")
    assert_unique_keys(pm25, ["CD_MUN"], "PM2.5 table")

    df_final = df_main.merge(pm25, on="CD_MUN", how="left", suffixes=("", "_pm25"), validate="many_to_one")
    if "NM_MUN_pm25" in df_final.columns:
        df_final = df_final.drop(columns=["NM_MUN_pm25"])

    print("\nFinal merge QA:")
    print(f"- input rows: {df_main.shape[0]:,}")
    print(f"- output rows: {df_final.shape[0]:,}")
    print(f"- municipalities: {df_final['CD_MUN'].nunique():,}")
    for col in ["pm25_start_year", "pm25_end_year", "variacao_percentual_pm25"]:
        if col in df_final.columns:
            print(f"- {col} missing: {df_final[col].isna().sum():,}")
    return df_final


def build_plot_wide(df_final: pd.DataFrame) -> pd.DataFrame:
    if "variavel" not in df_final.columns:
        raise ValueError("Column variavel not found. The final table must be in long format by indicator variable.")

    assert_unique_keys(df_final, ["CD_MUN", "variavel"], "Final long table before wide reshape")

    id_cols = [
        "CD_MUN",
        "NM_MUN",
        "AREA_KM2",
        "area_urbana_km2_start_year",
        "area_urbana_km2_end_year",
        "crescimento_absoluto_km2",
        "crescimento_div_area",
        "crescimento_div_log_area",
        "crescimento_pct_urbano",
        "var_pop_total_municipio",
        "pop_total_municipio_start_year",
        "pop_total_municipio_end_year",
        "pm25_start_year",
        "pm25_end_year",
        "variacao_pm25",
        "variacao_percentual_pm25",
    ]
    value_cols = [
        "urbana_start_year",
        "urbana_end_year",
        "total_start_year",
        "total_end_year",
        "var_urbana",
        "var_total",
        "var_pct_urbana",
        "var_pct_total",
    ]
    id_cols_existing = list(dict.fromkeys(c for c in id_cols if c in df_final.columns))
    value_cols_existing = list(dict.fromkeys(c for c in value_cols if c in df_final.columns))

    if "CD_MUN" not in id_cols_existing:
        raise ValueError("CD_MUN is required to build df_plot_wide.")
    if not value_cols_existing:
        raise ValueError("No value columns were found to reshape into df_plot_wide.")

    # Context columns should be municipality-level constants. Collapse them only after
    # verifying that they do not vary within each municipality.
    context_cols = [c for c in id_cols_existing if c != "CD_MUN"]
    id_base = collapse_constant_columns(
        df_final,
        key="CD_MUN",
        columns=context_cols,
        label="Context columns for df_plot_wide",
    )

    values_long = df_final[["CD_MUN", "variavel"] + value_cols_existing].copy()
    assert_unique_keys(values_long, ["CD_MUN", "variavel"], "Long indicator values for df_plot_wide")

    values_wide = (
        values_long
        .pivot(
            index="CD_MUN",
            columns="variavel",
            values=value_cols_existing,
        )
        .reset_index()
    )
    values_wide.columns = [
        "_".join(str(x) for x in col if str(x) != "") if isinstance(col, tuple) else str(col)
        for col in values_wide.columns
    ]

    assert_unique_keys(values_wide, ["CD_MUN"], "Wide indicator values")
    df_plot_wide = id_base.merge(values_wide, on="CD_MUN", how="left", validate="one_to_one")

    print(f"df_plot_wide: {df_plot_wide.shape[0]:,} rows | {df_plot_wide.shape[1]:,} columns")
    return df_plot_wide

# ============================================================
# CLI
# ============================================================


def main() -> None:
    parser = argparse.ArgumentParser(description="Adds PM2.5 data and creates final analysis tables.")
    parser.add_argument("--config", default="config.yml", help="Path to the YAML config file.")
    args = parser.parse_args()

    config = load_config(args.config)
    ensure_config_dirs(config)
    start_year, end_year = get_start_end_years(config)
    uf = str(get(config, "parameters", "uf_sp", default="35"))

    input_main = first_existing_config(config, [("interim", "variacao_indicadores"), ("outputs", "climate_environment_table")], required=True)
    source_pm25 = first_existing_config(config, [("inputs", "source_pm25"), ("inputs", "pollution_csv")], required=True)
    output_pm25 = get(config, "interim", "pm25_preparado", default="data/interim/sp_municipios_pm25_preparado.csv")
    output_final = get(config, "processed", "base_final", default="data/processed/sp_municipios_base_final_com_poluicao.csv")
    output_plot_wide = get(config, "processed", "df_plot_wide", default="data/processed/sp_municipios_base_plot_wide.csv")

    print("Step 02 configuration")
    print(f"- Years: {start_year} -> {end_year}")
    print(f"- UF: {uf}")
    print(f"- input_main: {input_main}")
    print(f"- source_pm25: {source_pm25}")
    print(f"- output_final: {output_final}")
    print(f"- output_plot_wide: {output_plot_wide}")

    print("\nChecking whether PM2.5 input supports the configured analysis years...")
    check_pm25_years(source_pm25, start_year, end_year)
    print("PM2.5 start/end year input checks passed.\n")

    df_main = load_main_table(input_main)
    pm25 = prepare_pm25(source_pm25, uf=uf, start_year=start_year, end_year=end_year)

    ensure_parent(output_pm25)
    pm25.to_csv(output_pm25, index=False, encoding="utf-8-sig")
    print(f"PM2.5 intermediate table saved to: {output_pm25}")

    df_final = build_final_table(df_main, pm25)
    ensure_parent(output_final)
    df_final.to_csv(output_final, index=False, encoding="utf-8-sig")
    print(f"Final long table saved to: {output_final}")

    df_plot_wide = build_plot_wide(df_final)
    ensure_parent(output_plot_wide)
    df_plot_wide.to_csv(output_plot_wide, index=False, encoding="utf-8-sig")
    print(f"Wide plotting table saved to: {output_plot_wide}")

    print("\nDone.")


if __name__ == "__main__":
    main()
