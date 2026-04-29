# Codebook

This codebook describes the main variables created by the pipeline. The package uses generic start/end-year column names so the same code can run with different configured years.

## Identifiers

- `CD_MUN`: seven-digit IBGE municipality code.
- `NM_MUN`: municipality name.
- `variavel`: environmental/climate indicator name in the long analytical table.

## Urban growth

- `AREA_KM2`: municipal area in square kilometers.
- `area_urbana_km2_start_year`: urban area in the configured start year.
- `area_urbana_km2_end_year`: urban area in the configured end year.
- `crescimento_absoluto_km2`: absolute urban-area growth between the configured years.
- `crescimento_div_area`: urban-area growth divided by municipality area.
- `crescimento_div_log_area`: urban-area growth divided by log-transformed municipality area.
- `crescimento_pct_urbano`: percentage growth relative to start-year urban area.

## Population

- `pop_total_municipio_start_year`: municipal population in the configured start year.
- `pop_total_municipio_end_year`: municipal population in the configured end year.
- `var_pop_total_municipio`: end-year population minus start-year population.

## Environmental/climate indicators

These columns appear in the long analytical table:

- `urbana_start_year`: population-weighted urban indicator value in the configured start year.
- `urbana_end_year`: population-weighted urban indicator value in the configured end year.
- `total_start_year`: population-weighted total-municipality indicator value in the configured start year.
- `total_end_year`: population-weighted total-municipality indicator value in the configured end year.
- `var_urbana`: urban end-year value minus urban start-year value.
- `var_total`: total end-year value minus total start-year value.
- `var_pct_urbana`: percentage change in the urban indicator.
- `var_pct_total`: percentage change in the total-municipality indicator.

In the wide plotting table, each environmental variable is appended to these prefixes. Example:

```text
var_pct_urbana_ndvi_median_annual
urbana_start_year_ndvi_median_annual
```

## PM2.5

- `pm25_start_year`: PM2.5 value in the configured start year.
- `pm25_end_year`: PM2.5 value in the configured end year.
- `variacao_pm25`: end-year PM2.5 minus start-year PM2.5.
- `variacao_percentual_pm25`: percentage change in PM2.5.
