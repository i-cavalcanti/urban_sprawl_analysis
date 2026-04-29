## Data availability

Example raw data required to run the São Paulo analysis are included in `data/raw/`.

This repository is configured for the state of São Paulo and for the default analysis period defined in `config.yml`:

- `start_year: 2000`
- `end_year: 2022`

The example files in `data/raw/` include compatible inputs for municipal environmental/climate indicators, precomputed urban growth, population, and PM2.5 for those years. They are provided so the pipeline can be executed and inspected with the default configuration.

Users who want to run the pipeline with different data, a different state, or a different start/end year should replace the example files in `data/raw/` or update `config.yml` with the correct local paths. The scripts check whether the configured `start_year` and `end_year` are available in the input files before building the analytical outputs.
