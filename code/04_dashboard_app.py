#!/usr/bin/env python3
"""
Interactive Shiny dashboard for exploring pipeline outputs.

Run from the project root with:

    python -m shiny run --reload code/04_dashboard_app.py

The dashboard reads `config.yml`, loads configured interim and processed
CSV outputs that exist on disk, and provides an overview plus an interactive
scatter explorer.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import yaml
from shiny import App, Inputs, Outputs, Session, reactive, render, ui


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG_PATH = ROOT / "config.yml"


DATASET_LABELS = {
    "df_plot_wide": "Wide plotting table",
    "base_final": "Final long analytical base",
    "crescimento_urbano": "Urban growth metrics",
    "variacao_indicadores": "Environmental indicator changes",
    "pm25_preparado": "Prepared PM2.5 table",
    }


DEFAULT_VARIABLES = {
    "x": "crescimento_pct_urbano",
    "y": "variacao_percentual_pm25",
    "size": "pop_total_municipio_end_year",
    "color": "pm25_start_year",
}


def load_config() -> dict[str, Any]:
    env_path = os.environ.get("CONFIG_PATH")
    config_path = Path(env_path) if env_path else DEFAULT_CONFIG_PATH
    if not config_path.is_absolute():
        config_path = ROOT / config_path
    if not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")
    with config_path.open("r", encoding="utf-8") as f:
        config = yaml.safe_load(f)
    if not isinstance(config, dict):
        raise ValueError(f"Invalid config file: {config_path}")
    return config


CONFIG = load_config()


def resolve_repo_path(path_value: str | None) -> Path | None:
    if not path_value:
        return None
    path = Path(path_value)
    if path.is_absolute():
        return path
    return ROOT / path


def configured_dataset_paths(config: dict[str, Any]) -> dict[str, Path]:
    paths: dict[str, Path] = {}
    for section in ("processed", "interim"):
        for key, value in config.get(section, {}).items():
            path = resolve_repo_path(value)
            if path is not None:
                paths[key] = path
    return paths


DATASET_PATHS = configured_dataset_paths(CONFIG)


def available_dataset_choices() -> dict[str, str]:
    choices: dict[str, str] = {}
    for key, path in DATASET_PATHS.items():
        label = DATASET_LABELS.get(key, key.replace("_", " ").title())
        suffix = "" if path.exists() else " (not found)"
        choices[key] = f"{label}{suffix}"
    return choices


def load_dataset(key: str) -> pd.DataFrame:
    path = DATASET_PATHS.get(key)
    if path is None:
        return pd.DataFrame()
    if not path.exists():
        return pd.DataFrame()
    return pd.read_csv(path)


def numeric_columns(df: pd.DataFrame) -> list[str]:
    if df.empty:
        return []
    out: list[str] = []
    for col in df.columns:
        converted = pd.to_numeric(df[col], errors="coerce")
        if converted.notna().sum() > 0:
            out.append(col)
    return out


def text_columns(df: pd.DataFrame) -> list[str]:
    if df.empty:
        return []
    return [col for col in df.columns if col not in numeric_columns(df)]


def default_or_first(columns: list[str], preferred: str) -> str | None:
    if preferred in columns:
        return preferred
    return columns[0] if columns else None


def coerce_numeric_series(df: pd.DataFrame, column: str) -> pd.Series:
    return pd.to_numeric(df[column], errors="coerce")


def filtered_by_population(df: pd.DataFrame, min_population: float) -> pd.DataFrame:
    pop_col = "pop_total_municipio_end_year"
    if pop_col not in df.columns:
        return df
    pop = pd.to_numeric(df[pop_col], errors="coerce")
    return df.loc[(pop.isna()) | (pop >= min_population)].copy()


def scaled_point_sizes(values: pd.Series, base_size: float = 35.0) -> np.ndarray:
    clean = pd.to_numeric(values, errors="coerce")
    if clean.notna().sum() == 0:
        return np.repeat(base_size, len(values))
    ranks = clean.rank(pct=True).fillna(0.5)
    return (base_size + 220.0 * ranks).to_numpy()


def summary_rows(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for col in numeric_columns(df):
        values = pd.to_numeric(df[col], errors="coerce")
        rows.append(
            {
                "column": col,
                "non_missing": int(values.notna().sum()),
                "mean": values.mean(),
                "median": values.median(),
                "min": values.min(),
                "max": values.max(),
            }
        )
    return pd.DataFrame(rows)


app_ui = ui.page_fluid(
    ui.tags.style(
        """
        body { max-width: 1500px; margin: 0 auto; }
        .small-note { color: #666; font-size: 0.9rem; }
        .metric-card { border: 1px solid #ddd; border-radius: 12px; padding: 14px; margin-bottom: 10px; }
        .metric-value { font-size: 1.8rem; font-weight: 700; }
        """
    ),
    ui.h2("São Paulo Urban Sprawl Exploration Dashboard"),
    ui.p(
        "Explore the interim and processed datasets created by the pipeline. ",
        "Run the data-build scripts before using the final wide table.",
        class_="small-note",
    ),
    ui.layout_sidebar(
        ui.sidebar(
            ui.input_select(
                "dataset_key",
                "Dataset",
                choices=available_dataset_choices(),
                selected=CONFIG.get("dashboard", {}).get("default_dataset", "df_plot_wide") if CONFIG.get("dashboard", {}).get("default_dataset", "df_plot_wide") in DATASET_PATHS else next(iter(DATASET_PATHS), None),
            ),
            ui.output_ui("dataset_path_ui"),
            ui.hr(),
            ui.input_numeric(
                "min_population",
                "Minimum end-year population filter",
                value=float(CONFIG.get("dashboard", {}).get("dashboard_min_population", 0)),
                min=0,
                step=10000,
            ),
            ui.input_text("municipality_search", "Municipality name contains", value=""),
            ui.input_checkbox("drop_missing_xy", "Drop rows with missing x or y", value=True),
            ui.hr(),
            ui.output_ui("scatter_controls"),
            width=360,
        ),
        ui.navset_tab(
            ui.nav_panel(
                "Overview",
                ui.layout_columns(
                    ui.div(ui.h5("Rows"), ui.output_text("n_rows"), class_="metric-card"),
                    ui.div(ui.h5("Columns"), ui.output_text("n_cols"), class_="metric-card"),
                    ui.div(ui.h5("Municipalities"), ui.output_text("n_municipalities"), class_="metric-card"),
                    col_widths=(4, 4, 4),
                ),
                ui.h4("Numeric summary"),
                ui.output_data_frame("numeric_summary"),
            ),
            ui.nav_panel(
                "Scatter explorer",
                ui.output_plot("scatter_plot", height="650px"),
                ui.h4("Selected variables"),
                ui.output_table("scatter_diagnostics"),
            ),
        ),
    ),
)


def server(input: Inputs, output: Outputs, session: Session) -> None:
    @reactive.Calc
    def current_raw_dataset() -> pd.DataFrame:
        return load_dataset(input.dataset_key())

    @reactive.Calc
    def current_dataset() -> pd.DataFrame:
        df = current_raw_dataset().copy()
        if df.empty:
            return df

        df = filtered_by_population(df, float(input.min_population() or 0))

        search = (input.municipality_search() or "").strip().lower()
        if search and "NM_MUN" in df.columns:
            names = df["NM_MUN"].astype(str).str.lower()
            df = df.loc[names.str.contains(search, na=False)].copy()

        return df

    @output
    @render.ui
    def dataset_path_ui():
        key = input.dataset_key()
        path = DATASET_PATHS.get(key)
        if path is None:
            return ui.p("No path is configured for this dataset.", class_="small-note")
        status = "found" if path.exists() else "not found"
        try:
            shown = path.relative_to(ROOT).as_posix()
        except ValueError:
            shown = str(path)
        return ui.div(
            ui.strong("Source: "),
            ui.code(shown),
            ui.br(),
            ui.span(f"Status: {status}", class_="small-note"),
        )

    @output
    @render.ui
    def scatter_controls():
        df = current_raw_dataset()
        num_cols = numeric_columns(df)
        if not num_cols:
            return ui.p("No numeric columns are available for plotting.", class_="small-note")

        none_plus_numeric = ["None"] + num_cols
        x_default = default_or_first(num_cols, CONFIG.get("dashboard", {}).get("default_x", DEFAULT_VARIABLES["x"]))
        y_default = default_or_first(num_cols, CONFIG.get("dashboard", {}).get("default_y", DEFAULT_VARIABLES["y"]))
        size_default = default_or_first(num_cols, CONFIG.get("dashboard", {}).get("default_size", DEFAULT_VARIABLES["size"]))
        color_default = default_or_first(num_cols, CONFIG.get("dashboard", {}).get("default_color", DEFAULT_VARIABLES["color"]))

        return ui.TagList(
            ui.input_selectize("x_col", "X variable", choices=num_cols, selected=x_default),
            ui.input_selectize("y_col", "Y variable", choices=num_cols, selected=y_default),
            ui.input_selectize("size_col", "Point size", choices=none_plus_numeric, selected=size_default or "None"),
            ui.input_selectize("color_col", "Point color", choices=none_plus_numeric, selected=color_default or "None"),
            ui.input_checkbox("add_regression", "Add linear trend line", value=True),
            ui.input_numeric("label_top_n", "Label top N extreme points", value=8, min=0, max=30, step=1),
        )

    @output
    @render.text
    def n_rows() -> str:
        return f"{len(current_dataset()):,}"

    @output
    @render.text
    def n_cols() -> str:
        return f"{current_dataset().shape[1]:,}"

    @output
    @render.text
    def n_municipalities() -> str:
        df = current_dataset()
        if "CD_MUN" in df.columns:
            return f"{df['CD_MUN'].nunique():,}"
        if "NM_MUN" in df.columns:
            return f"{df['NM_MUN'].nunique():,}"
        return "Not available"

    @output
    @render.data_frame
    def numeric_summary():
        df = current_dataset()
        summary = summary_rows(df)
        if summary.empty:
            summary = pd.DataFrame({"message": ["No numeric columns available."]})
        return render.DataGrid(summary.round(4), filters=True)

    @output
    @render.plot
    def scatter_plot():
        df = current_dataset().copy()
        fig, ax = plt.subplots(figsize=(10, 7))
        if df.empty:
            ax.text(0.5, 0.5, "No data available", ha="center", va="center", transform=ax.transAxes)
            ax.set_axis_off()
            return fig

        x_col = input.x_col()
        y_col = input.y_col()
        if not x_col or not y_col or x_col not in df.columns or y_col not in df.columns:
            ax.text(0.5, 0.5, "Select valid x and y variables", ha="center", va="center", transform=ax.transAxes)
            ax.set_axis_off()
            return fig

        df["__x"] = coerce_numeric_series(df, x_col)
        df["__y"] = coerce_numeric_series(df, y_col)
        if input.drop_missing_xy():
            df = df.dropna(subset=["__x", "__y"]).copy()

        if df.empty:
            ax.text(0.5, 0.5, "No observations after filtering", ha="center", va="center", transform=ax.transAxes)
            ax.set_axis_off()
            return fig

        size_col = input.size_col()
        if size_col and size_col != "None" and size_col in df.columns:
            sizes = scaled_point_sizes(df[size_col])
        else:
            sizes = np.repeat(60.0, len(df))

        color_col = input.color_col()
        if color_col and color_col != "None" and color_col in df.columns:
            colors = coerce_numeric_series(df, color_col)
            scatter = ax.scatter(df["__x"], df["__y"], s=sizes, c=colors, alpha=0.72, edgecolors="black", linewidths=0.3)
            cbar = fig.colorbar(scatter, ax=ax)
            cbar.set_label(color_col)
        else:
            ax.scatter(df["__x"], df["__y"], s=sizes, alpha=0.72, edgecolors="black", linewidths=0.3)

        ax.axhline(0, linewidth=0.8, linestyle="--")
        ax.axvline(0, linewidth=0.8, linestyle="--")

        if input.add_regression() and df[["__x", "__y"]].dropna().shape[0] >= 3:
            fit_df = df[["__x", "__y"]].dropna()
            try:
                slope, intercept = np.polyfit(fit_df["__x"], fit_df["__y"], 1)
                x_line = np.linspace(fit_df["__x"].min(), fit_df["__x"].max(), 100)
                ax.plot(x_line, slope * x_line + intercept, linewidth=1.5)
            except np.linalg.LinAlgError:
                pass

        label_top_n = int(input.label_top_n() or 0)
        if label_top_n > 0 and "NM_MUN" in df.columns:
            label_df = df.copy()
            label_df["__score"] = label_df["__x"].abs().rank(pct=True) + label_df["__y"].abs().rank(pct=True)
            for _, row in label_df.nlargest(label_top_n, "__score").iterrows():
                ax.annotate(str(row["NM_MUN"]), (row["__x"], row["__y"]), fontsize=8, xytext=(4, 4), textcoords="offset points")

        ax.set_xlabel(x_col)
        ax.set_ylabel(y_col)
        ax.set_title(f"{DATASET_LABELS.get(input.dataset_key(), input.dataset_key())}: {y_col} vs {x_col}")
        ax.grid(True, alpha=0.25)
        fig.tight_layout()
        return fig

    @output
    @render.table
    def scatter_diagnostics():
        df = current_dataset().copy()
        x_col = input.x_col()
        y_col = input.y_col()
        rows = []
        for col in [x_col, y_col, input.size_col(), input.color_col()]:
            if col and col != "None" and col in df.columns:
                values = coerce_numeric_series(df, col)
                rows.append(
                    {
                        "variable": col,
                        "non_missing": int(values.notna().sum()),
                        "mean": round(values.mean(), 4) if values.notna().any() else np.nan,
                        "min": round(values.min(), 4) if values.notna().any() else np.nan,
                        "max": round(values.max(), 4) if values.notna().any() else np.nan,
                    }
                )
        return pd.DataFrame(rows)



app = App(app_ui, server)
