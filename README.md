# São Paulo Urban Sprawl, Environment, and Pollution Pipeline

This repository contains a reproducible pipeline for studying associations between urban expansion, environmental change, and PM2.5 pollution across São Paulo municipalities.

Set `parameters.start_year` and `parameters.end_year` in `config.yml`, and the scripts will select the matching input years and write generic start/end-year columns.

## Pipeline overview

The automated pipeline has four analysis outputs plus one optional dashboard:

```text
raw municipal inputs
        ↓
01_build_climate_environment_changes.py
        ↓
02_build_pollution_plot_tables.py
        ↓
03_generate_figures.ipynb
        ↓
05_summary_tables.ipynb
```

The interactive dashboard is available separately as:

```text
04_dashboard_app.py
```

## Repository structure

```text
urban_sprawl_reproducible_pipeline/
├── README.md
├── config.yml
├── requirements.txt
├── main.py
├── code/
│   ├── 01_build_climate_environment_changes.py
│   ├── 02_build_pollution_plot_tables.py
│   ├── 03_generate_figures.ipynb
│   ├── 04_dashboard_app.py
│   ├── 05_summary_tables.ipynb
│   └── utils/
│       └── generate_data_hash_report.py
├── data/
│   ├── raw/
│   ├── interim/
│   └── processed/
├── outputs/
│   ├── figures/
│   └── tables/
├── docs/
├── logs/
└── manuscript/
```


## Required raw inputs

Edit `config.yml` before running the pipeline.

The required inputs are:

1. `inputs.shp_municipios_path`  
   IBGE municipal boundary shapefile used for municipality names and study-area filtering.

2. `inputs.input_indicadores`  
   Municipal environmental/climate indicators already aggregated by municipality, year, and variable. It must contain the configured `start_year` and `end_year` in the `ano` column.

3. `inputs.input_crescimento_urbano`  
   Precomputed urban-growth table. It must contain `CD_MUN` and urban-area columns for the configured start and end years, for example `area_urbana_km2_<start_year>` and `area_urbana_km2_<end_year>`, or generic columns `area_urbana_km2_start_year` and `area_urbana_km2_end_year`.

4. `inputs.input_pop`  
   Harmonized population table. The column names corresponding to the configured start and end years are set in `parameters.col_pop_start_year` and `parameters.col_pop_end_year`.

5. `inputs.source_pm25`  
   Municipal PM2.5 table with `CD_MUN` and one column per available year. The script detects the columns matching `start_year` and `end_year` by looking for the configured years in the column names. `CD_UF` is optional; if it is absent, the table is assumed to already be restricted to the study area.

## Run the pipeline

After editing `config.yml`:

```bash
python main.py --config config.yml
```

To run only the data-build steps:

```bash
python main.py --config config.yml --stop-after 2
```

To skip figures or summary tables:

```bash
python main.py --config config.yml --skip-figures
python main.py --config config.yml --skip-summary
```

## Run steps individually

```bash
python code/01_build_climate_environment_changes.py --config config.yml
python code/02_build_pollution_plot_tables.py --config config.yml
jupyter nbconvert --to notebook --execute code/03_generate_figures.ipynb
jupyter nbconvert --to notebook --execute code/05_summary_tables.ipynb
```

## Dashboard

After the data-build scripts have produced `data/processed/sp_municipios_base_plot_wide.csv`, run:

```bash
python -m shiny run --reload code/04_dashboard_app.py
```

Then open this address in your browser:
```text
http://127.0.0.1:8000
```

The dashboard loads configured interim and processed CSV outputs and provides:

- Overview tables
- Scatter explorer
- Missingness report
- Data browser

## Main outputs

Intermediate outputs:

```text
data/interim/sp_municipios_variacao_indicadores_com_crescimento_urbano_pop.csv
data/interim/sp_municipios_pm25_preparado.csv
```

Processed outputs:

```text
data/processed/sp_municipios_base_final_com_poluicao.csv
data/processed/sp_municipios_base_plot_wide.csv
```

Figures and tables:

```text
outputs/figures/*.png
outputs/figures/*.pdf
outputs/tables/figure_index.csv
outputs/tables/descriptive_statistics.csv
outputs/tables/correlation_matrix.csv
outputs/tables/targeted_correlations.csv
outputs/tables/data_hash_report.csv
outputs/tables/output_manifest.csv
```

