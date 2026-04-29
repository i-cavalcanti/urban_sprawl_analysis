#!/usr/bin/env python3
"""
01_build_climate_environment_changes.py

Builds the municipal environmental-change table by combining:
1. Municipal environmental/climate indicators by municipality, year, and variable.
2. A precomputed municipal urban-growth table.
3. Municipality names from the municipal boundary shapefile.
4. Municipal population for the configured start and end years.

The script is year-dynamic. It uses parameters.start_year and parameters.end_year
from config.yml.

All input/output paths come from config.yml.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import Any

import geopandas as gpd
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


def extract_years_from_columns(columns: list[str], prefix: str) -> list[int]:
    """Extract years from columns that look like `<prefix>YYYY` or `<prefix>_YYYY`."""
    years: set[int] = set()
    normalized_prefix = re.sub(r"[^a-z0-9]+", "", prefix.lower())
    for col in columns:
        col_str = str(col)
        norm = re.sub(r"[^a-z0-9]+", "", col_str.lower())
        if normalized_prefix not in norm:
            continue
        for match in re.finditer(r"(?:19|20)\d{2}", col_str):
            years.add(int(match.group(0)))
    return sorted(years)


def normalize_colname(col: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(col).lower())


def find_year_column(df: pd.DataFrame, prefix: str, year: int, *, required: bool = True) -> str | None:
    """
    Finds a column that contains both a concept prefix and a year.

    Examples for prefix='area_urbana_km2' and year=2010:
    - area_urbana_km2_2010
    - area urbana km2 2010
    - area.urbana.km2.2010
    """
    year_str = str(year)
    prefix_norm = normalize_colname(prefix)
    matches = [col for col in df.columns if prefix_norm in normalize_colname(col) and year_str in normalize_colname(col)]

    exact_norm = f"{prefix_norm}{year_str}"
    exact_matches = [col for col in matches if normalize_colname(col) == exact_norm]
    if len(exact_matches) == 1:
        return exact_matches[0]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise ValueError(
            f"Multiple columns match prefix '{prefix}' and year {year}: {matches}. "
            "Please rename the intended column to a clearer format."
        )
    if required:
        raise ValueError(
            f"No column found for prefix '{prefix}' and year {year}. "
            f"Available columns: {list(df.columns)}"
        )
    return None


# ============================================================
# Input availability checks
# ============================================================


def check_indicator_years(input_indicators: str | Path, start_year: int, end_year: int) -> None:
    validate_file(input_indicators, "input_indicadores")
    df = pd.read_csv(input_indicators, usecols=lambda c: c in {"ano", "CD_MUN", "variavel"})
    if "ano" not in df.columns:
        raise ValueError("input_indicadores must contain an 'ano' column.")
    years = sorted(pd.to_numeric(df["ano"], errors="coerce").dropna().astype(int).unique().tolist())
    print("Indicator year availability check")
    print(f"- Available years: {years}")
    if start_year not in years or end_year not in years:
        raise ValueError(
            f"Configured years are not available in input_indicadores. "
            f"Required: {start_year}, {end_year}. Available: {years}"
        )
    print(f"- OK: indicators contain start_year={start_year} and end_year={end_year}.")


def check_urban_growth_years(input_urban_growth: str | Path, start_year: int, end_year: int) -> None:
    validate_file(input_urban_growth, "input_crescimento_urbano")
    sample = pd.read_csv(input_urban_growth, nrows=5)
    if "CD_MUN" not in sample.columns:
        raise ValueError("input_crescimento_urbano must contain CD_MUN.")
    years = extract_years_from_columns(list(sample.columns), "area_urbana_km2")
    print("Urban-growth year availability check")
    print(f"- Available urban-area years inferred from columns: {years}")
    has_generic = {"area_urbana_km2_start_year", "area_urbana_km2_end_year"}.issubset(set(sample.columns))
    if has_generic:
        print("- OK: generic urban-area columns are available.")
        return
    if start_year not in years or end_year not in years:
        raise ValueError(
            f"Configured years are not available in input_crescimento_urbano. "
            f"Required columns should include area_urbana_km2_{start_year} and area_urbana_km2_{end_year}. "
            f"Available years inferred from columns: {years}"
        )
    print(f"- OK: urban-growth table contains start_year={start_year} and end_year={end_year}.")


def check_population_columns(input_pop: str | Path, col_pop_start_year: str, col_pop_end_year: str) -> None:
    validate_file(input_pop, "input_pop")
    sample = pd.read_csv(input_pop, nrows=5)
    print("Population column availability check")
    print(f"- Configured start-year population column: {col_pop_start_year}")
    print(f"- Configured end-year population column: {col_pop_end_year}")
    missing = [c for c in ["CD_MUN", col_pop_start_year, col_pop_end_year] if c not in sample.columns]
    if missing:
        raise ValueError(f"Population input is missing required columns: {missing}. Available columns: {list(sample.columns)}")
    print("- OK: population input contains the configured start/end population columns.")


def check_input_year_availability(
    input_indicators: str | Path,
    input_urban_growth: str | Path,
    input_pop: str | Path,
    col_pop_start_year: str,
    col_pop_end_year: str,
    start_year: int,
    end_year: int,
) -> None:
    print("\nChecking whether raw inputs support the configured analysis years...")
    check_indicator_years(input_indicators, start_year, end_year)
    check_urban_growth_years(input_urban_growth, start_year, end_year)
    check_population_columns(input_pop, col_pop_start_year, col_pop_end_year)
    print("All start/end year input checks passed.\n")


# ============================================================
# Step 1: environmental/climate indicators
# ============================================================


def prepare_indicator_changes(input_indicators: str | Path, start_year: int, end_year: int) -> pd.DataFrame:
    validate_file(input_indicators, "input_indicadores")
    print(f"Reading indicators: {input_indicators}")

    df = pd.read_csv(input_indicators, dtype={"CD_MUN": str})

    required_columns = [
        "CD_MUN",
        "ano",
        "variavel",
        "indicador_media_urbana_pond_pop",
        "indicador_media_total_pond_pop",
    ]
    missing = [c for c in required_columns if c not in df.columns]
    if missing:
        raise ValueError(
            "input_indicadores does not contain the required columns: "
            f"{missing}. Available columns: {list(df.columns)}"
        )

    df["CD_MUN"] = standardize_cd_mun(df["CD_MUN"])
    df["ano"] = pd.to_numeric(df["ano"], errors="coerce").astype("Int64")

    for col in ["indicador_media_urbana_pond_pop", "indicador_media_total_pond_pop"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df = df[df["ano"].isin([start_year, end_year])].copy()
    print(f"Indicator rows kept for {start_year} and {end_year}: {len(df):,}")
    print(f"Municipalities in indicators: {df['CD_MUN'].nunique():,}")
    print(f"Variables in indicators: {df['variavel'].nunique():,}")

    assert_unique_keys(
        df,
        ["CD_MUN", "variavel", "ano"],
        "Environmental indicator input after filtering to start/end years",
    )

    df_wide = (
        df.pivot(
            index=["CD_MUN", "variavel"],
            columns="ano",
            values=["indicador_media_urbana_pond_pop", "indicador_media_total_pond_pop"],
        )
        .reset_index()
    )
    df_wide.columns = [f"{col}_{year}" if year != "" else str(col) for col, year in df_wide.columns]

    urban_start = f"indicador_media_urbana_pond_pop_{start_year}"
    urban_end = f"indicador_media_urbana_pond_pop_{end_year}"
    total_start = f"indicador_media_total_pond_pop_{start_year}"
    total_end = f"indicador_media_total_pond_pop_{end_year}"

    for col in [urban_start, urban_end, total_start, total_end]:
        if col not in df_wide.columns:
            df_wide[col] = np.nan

    df_wide["urbana_start_year"] = df_wide[urban_start]
    df_wide["urbana_end_year"] = df_wide[urban_end]
    df_wide["total_start_year"] = df_wide[total_start]
    df_wide["total_end_year"] = df_wide[total_end]
    df_wide["var_urbana"] = df_wide["urbana_end_year"] - df_wide["urbana_start_year"]
    df_wide["var_total"] = df_wide["total_end_year"] - df_wide["total_start_year"]
    df_wide["var_pct_urbana"] = safe_pct_change(df_wide["var_urbana"], df_wide["urbana_start_year"])
    df_wide["var_pct_total"] = safe_pct_change(df_wide["var_total"], df_wide["total_start_year"])

    out = df_wide[
        [
            "CD_MUN",
            "variavel",
            "urbana_start_year",
            "urbana_end_year",
            "total_start_year",
            "total_end_year",
            "var_urbana",
            "var_total",
            "var_pct_urbana",
            "var_pct_total",
        ]
    ].copy()

    print(f"Indicator-change table: {len(out):,} rows")
    return out


# ============================================================
# Step 2: municipality names
# ============================================================


def load_municipality_names(shp_municipios_path: str | Path, uf: str = "35") -> pd.DataFrame:
    validate_file(shp_municipios_path, "shp_municipios_path")
    print(f"Reading municipality names: {shp_municipios_path}")

    gdf = gpd.read_file(shp_municipios_path)
    required = ["CD_MUN", "NM_MUN"]
    missing = [c for c in required if c not in gdf.columns]
    if missing:
        raise ValueError(f"Municipality shapefile is missing columns: {missing}. Available columns: {list(gdf.columns)}")

    gdf["CD_MUN"] = standardize_cd_mun(gdf["CD_MUN"])
    names = gdf[gdf["CD_MUN"].str.startswith(str(uf))][["CD_MUN", "NM_MUN"]].copy()
    assert_unique_keys(names, ["CD_MUN"], "Municipality-name lookup")
    print(f"Municipalities with names loaded: {len(names):,}")
    return names


# ============================================================
# Step 3: population
# ============================================================


def load_municipal_population(
    input_pop: str | Path,
    uf: str,
    col_pop_start_year: str,
    col_pop_end_year: str,
) -> pd.DataFrame:
    validate_file(input_pop, "input_pop")
    print(f"Reading population: {input_pop}")

    pop = pd.read_csv(input_pop, dtype={"CD_MUN": str})
    required = ["CD_MUN", col_pop_start_year, col_pop_end_year]
    missing = [c for c in required if c not in pop.columns]
    if missing:
        raise ValueError(f"Population input is missing required columns: {missing}. Available columns: {list(pop.columns)}")

    pop["CD_MUN"] = standardize_cd_mun(pop["CD_MUN"])
    pop = pop[pop["CD_MUN"].str.startswith(str(uf))].copy()

    pop[col_pop_start_year] = pd.to_numeric(pop[col_pop_start_year], errors="coerce")
    pop[col_pop_end_year] = pd.to_numeric(pop[col_pop_end_year], errors="coerce")

    out = (
        pop.groupby("CD_MUN", as_index=False)
        .agg({col_pop_start_year: "sum", col_pop_end_year: "sum"})
        .rename(
            columns={
                col_pop_start_year: "pop_total_municipio_start_year",
                col_pop_end_year: "pop_total_municipio_end_year",
            }
        )
    )
    out["var_pop_total_municipio"] = out["pop_total_municipio_end_year"] - out["pop_total_municipio_start_year"]
    assert_unique_keys(out, ["CD_MUN"], "Municipal population table after explicit CD_MUN aggregation")
    print(f"Municipalities with population loaded: {len(out):,}")
    return out


# ============================================================
# Step 4: urban growth input
# ============================================================


def load_urban_growth(input_urban_growth: str | Path, start_year: int, end_year: int) -> pd.DataFrame:
    validate_file(input_urban_growth, "input_crescimento_urbano")
    print(f"Reading urban growth: {input_urban_growth}")

    urb = pd.read_csv(input_urban_growth, dtype={"CD_MUN": str})
    if "CD_MUN" not in urb.columns:
        raise ValueError(f"Column CD_MUN not found in urban-growth table. Columns: {list(urb.columns)}")

    urb["CD_MUN"] = standardize_cd_mun(urb["CD_MUN"])
    urb = urb.drop(columns=["NM_MUN"], errors="ignore")

    if "area_urbana_km2_start_year" in urb.columns and "area_urbana_km2_end_year" in urb.columns:
        start_area_col = "area_urbana_km2_start_year"
        end_area_col = "area_urbana_km2_end_year"
    else:
        start_area_col = find_year_column(urb, "area_urbana_km2", start_year)
        end_area_col = find_year_column(urb, "area_urbana_km2", end_year)
        urb = urb.rename(columns={start_area_col: "area_urbana_km2_start_year", end_area_col: "area_urbana_km2_end_year"})
        start_area_col = "area_urbana_km2_start_year"
        end_area_col = "area_urbana_km2_end_year"

    for col in [start_area_col, end_area_col, "AREA_KM2"]:
        if col in urb.columns:
            urb[col] = pd.to_numeric(urb[col], errors="coerce")

    urb["crescimento_absoluto_km2"] = urb[end_area_col] - urb[start_area_col]

    if "AREA_KM2" in urb.columns:
        urb["crescimento_div_area"] = safe_pct_change(urb["crescimento_absoluto_km2"], urb["AREA_KM2"]) / 100
        urb["crescimento_div_log_area"] = np.where(
            urb["AREA_KM2"].notna() & (urb["AREA_KM2"] > 0),
            urb["crescimento_absoluto_km2"] / np.log1p(urb["AREA_KM2"]),
            np.nan,
        )
    else:
        if "crescimento_div_area" not in urb.columns:
            urb["crescimento_div_area"] = np.nan
        if "crescimento_div_log_area" not in urb.columns:
            urb["crescimento_div_log_area"] = np.nan

    urb["crescimento_pct_urbano"] = safe_pct_change(urb["crescimento_absoluto_km2"], urb[start_area_col])

    keep_cols = [
        "CD_MUN",
        "AREA_KM2",
        "area_urbana_km2_start_year",
        "area_urbana_km2_end_year",
        "crescimento_absoluto_km2",
        "crescimento_div_area",
        "crescimento_div_log_area",
        "crescimento_pct_urbano",
    ]
    keep_cols = [c for c in keep_cols if c in urb.columns]
    urb = urb[keep_cols].copy()
    assert_unique_keys(urb, ["CD_MUN"], "Urban-growth input")

    print(f"Municipalities with urban-growth data: {urb['CD_MUN'].nunique():,}")
    return urb


# ============================================================
# Step 5: final merge
# ============================================================


def build_final_table(
    indicator_changes: pd.DataFrame,
    names: pd.DataFrame,
    urban_growth: pd.DataFrame,
    population: pd.DataFrame,
) -> pd.DataFrame:
    for frame in [indicator_changes, names, urban_growth, population]:
        frame["CD_MUN"] = standardize_cd_mun(frame["CD_MUN"])

    assert_unique_keys(indicator_changes, ["CD_MUN", "variavel"], "Indicator-change table")
    assert_unique_keys(names, ["CD_MUN"], "Municipality-name lookup")
    assert_unique_keys(urban_growth, ["CD_MUN"], "Urban-growth table")
    assert_unique_keys(population, ["CD_MUN"], "Municipal population table")

    before = len(indicator_changes)
    final = (
        indicator_changes
        .merge(names, on="CD_MUN", how="left", validate="many_to_one")
        .merge(urban_growth, on="CD_MUN", how="left", validate="many_to_one")
        .merge(population, on="CD_MUN", how="left", validate="many_to_one")
    )

    after = len(final)
    if after != before:
        print(f"Warning: row count changed after merges: before={before:,}, after={after:,}")

    priority_cols = [
        "CD_MUN",
        "NM_MUN",
        "variavel",
        "pop_total_municipio_start_year",
        "pop_total_municipio_end_year",
        "var_pop_total_municipio",
        "AREA_KM2",
        "area_urbana_km2_start_year",
        "area_urbana_km2_end_year",
        "crescimento_absoluto_km2",
        "crescimento_div_area",
        "crescimento_div_log_area",
        "crescimento_pct_urbano",
    ]
    priority_existing = [c for c in priority_cols if c in final.columns]
    remainder = [c for c in final.columns if c not in priority_existing]
    final = final[priority_existing + remainder]

    print("\nMerge QA:")
    print(f"- Final rows: {len(final):,}")
    print(f"- Final municipalities: {final['CD_MUN'].nunique():,}")
    if "NM_MUN" in final.columns:
        print(f"- Missing NM_MUN: {final['NM_MUN'].isna().sum():,}")
    for col in ["crescimento_pct_urbano", "pop_total_municipio_end_year"]:
        if col in final.columns:
            print(f"- {col} missing: {final[col].isna().sum():,}")
    print(f"- Duplicates by CD_MUN + variavel: {int(final.duplicated(['CD_MUN', 'variavel']).sum()):,}")

    return final


# ============================================================
# CLI
# ============================================================


def main() -> None:
    parser = argparse.ArgumentParser(description="Builds environmental changes merged with urban growth and population.")
    parser.add_argument("--config", default="config.yml", help="Path to the YAML config file.")
    args = parser.parse_args()

    config = load_config(args.config)
    ensure_config_dirs(config)
    start_year, end_year = get_start_end_years(config)
    uf = str(get(config, "parameters", "uf_sp", default="35"))

    input_indicators = first_existing_config(config, [("inputs", "input_indicadores"), ("inputs", "indicators_csv")], required=True)
    input_urban_growth = first_existing_config(config, [("inputs", "input_crescimento_urbano")], required=True)
    shp_municipios_path = get(config, "inputs", "shp_municipios_path", required=True)
    input_pop = first_existing_config(config, [("inputs", "input_pop"), ("inputs", "population_csv")], required=True)
    output_final = first_existing_config(
        config,
        [("interim", "variacao_indicadores"), ("outputs", "climate_environment_table")],
        default="data/interim/sp_municipios_variacao_indicadores_com_crescimento_urbano_pop.csv",
    )

    col_pop_start_year = get(config, "parameters", "col_pop_start_year", required=True)
    col_pop_end_year = get(config, "parameters", "col_pop_end_year", required=True)

    print("Step 01 configuration")
    print(f"- Years: {start_year} -> {end_year}")
    print(f"- UF: {uf}")
    print(f"- input_indicadores: {input_indicators}")
    print(f"- input_crescimento_urbano: {input_urban_growth}")
    print(f"- shp_municipios_path: {shp_municipios_path}")
    print(f"- input_pop: {input_pop}")
    print(f"- output_final: {output_final}")

    check_input_year_availability(
        input_indicators=input_indicators,
        input_urban_growth=input_urban_growth,
        input_pop=input_pop,
        col_pop_start_year=col_pop_start_year,
        col_pop_end_year=col_pop_end_year,
        start_year=start_year,
        end_year=end_year,
    )

    indicator_changes = prepare_indicator_changes(input_indicators, start_year, end_year)
    names = load_municipality_names(shp_municipios_path, uf=uf)
    population = load_municipal_population(input_pop, uf=uf, col_pop_start_year=col_pop_start_year, col_pop_end_year=col_pop_end_year)
    urban_growth = load_urban_growth(input_urban_growth, start_year, end_year)

    final = build_final_table(indicator_changes, names, urban_growth, population)

    ensure_parent(output_final)
    final.to_csv(output_final, index=False, encoding="utf-8-sig")
    print(f"\nFile saved: {output_final}")


if __name__ == "__main__":
    main()
