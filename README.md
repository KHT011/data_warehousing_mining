# MovieLens 20M warehouse

MovieLens + TMDB → PySpark ETL → Parquet → DuckDB warehouse → OLAP → regression and clustering

## 0. Repository and Dataset preparation

Clone the repository

```sh
git clone https://github.com/KHT011/data_warehousing_mining.git
cd data_warehousing_mining
```

Download the dataset

```sh
curl -O https://files.grouplens.org/datasets/movielens/ml-20m.zip
```

## 1. Start the project

Use Docker Desktop with Linux containers and about 8 GB of memory. Run these commands from the project folder:

Docker automatically extracts the six CSVs from `ml-20m.zip` into `data/raw/` at startup, skips existing files, and fills in missing files. Without the ZIP, you can still run the synthetic smoke demo.

```sh
docker compose build
docker compose up -d
docker compose exec project python run_pipeline.py smoke
```

The smoke run uses synthetic MovieLens and cached synthetic TMDB data. It needs no API token and does not change the full warehouse. Dependencies are installed inside Docker; the initial build needs internet access.

## 2. Build the full warehouse

### Optional browser control panel

After preparing Docker and the dataset above, you can run the core commands
from a local Streamlit page instead of typing each command:

```sh
docker compose -f compose.yaml -f compose.ui.yaml up -d --build project
```

Open [localhost:8501](http://localhost:8501). Choose **Smoke demo**, **Full build**,
**Refresh**, **OLAP**, or **Mining**, then click **Run**. Smoke demo is the default
and needs no dataset or token. Smoke/full builds can **Include mining**;
OLAP/mining can **Use smoke warehouse** after a smoke build. Full builds and
refreshes use the real dataset. Every action uses cached/offline TMDB data.

The page shows the command, live console output (latest 2,000 lines), and success
or failure. One panel action runs at a time across all browser tabs. You can
refresh or close the tab and reconnect while the server stays running. Restarting
or stopping the container ends active work and clears the panel's job history.
The existing pipeline locks also prevent conflicting Airflow/CLI work; a conflict
appears in the console as a failed command. Close DuckDB UI before running jobs.
The panel does not start or stop DuckDB UI.

To stop the panel:

```sh
docker compose -f compose.yaml -f compose.ui.yaml stop project
```

To return to the ordinary command-line container:

```sh
docker compose up -d --build project
```

The panel is optional and published only on localhost. Its separate image adds
Streamlit; the normal image and Airflow do not require it. Existing command-line
commands below still work in the panel container.

### Command-line build

```sh
docker compose exec project python run_pipeline.py
```

This audits the source, transforms it with Spark, loads DuckDB, checks data quality and benchmarks five OLAP queries. Allow several gigabytes of free disk space for data, staging and a temporary warehouse copy. TMDB uses cached data only by default.

## 3. Explore with DuckDB UI

```sh
docker compose exec project python run_pipeline.py ui
```

Open [localhost:4213](http://localhost:4213), create a notebook, and select **movielens** in the SQL cell's database dropdown. Paste queries from [sql/olap_queries.sql](sql/olap_queries.sql) or [sql/analysis_queries.sql](sql/analysis_queries.sql).

The UI needs internet for frontend assets. Press **Ctrl+C** before running another load or refresh. If the UI is running in the background, close it with `docker compose restart project`.

## 4. Run through Airflow

Open [localhost:8080](http://localhost:8080) and log in as **admin**. Get the password privately:

```sh
docker compose exec airflow cat /opt/airflow/standalone_admin_password.txt
```

Enable and trigger **movielens_pipeline**. Choose `smoke=true` for a demo or `smoke=false` for the full dataset. Keep `live=false` to run offline.

The five tasks are **extract → transform → load → validate → olap**.

## 5. Run data mining

```sh
docker compose exec project python run_pipeline.py mine
```

Close DuckDB UI before starting. Mining reads the warehouse without changing it. XGBoost uses up to one million sampled examples enriched with full, past-only warehouse histories. Two expanding temporal validation folds select depth and early stopping; global/movie averages and regularized user/movie bias are references. Overall, known-user/movie and cold-start errors are reported separately.

Descriptive mining uses centered genre affinity, L2 normalization, PCA and EM soft clustering, with MiniBatch K-Means on the same features as a reference. Internal validation and seed/bootstrap stability include convergence checks. Zero-affinity users stay recorded as uninformative (`-1`), and EM is allowed to select one component.

Read [mining results](reports/results/MINING.md) and [verification evidence](reports/results/mining-verification.json). Plots, predictions, model files, preprocessing and cluster assignments are saved in isolated run folders under `reports/mining/` and `data/processed/mining/`.

```sh
docker compose exec project python run_pipeline.py smoke --with-mining # Isolated synthetic demo
docker compose exec project python run_pipeline.py run --with-mining   # Entire warehouse + mining flow
```

## Useful commands

```sh
docker compose exec project bash                    # Explore the container
docker compose exec project python -m pytest -q     # Run tests
docker compose stop                                # Stop both services
docker compose start                               # Start them again
```

Containers stay running until stopped. Data remains in the project folder; Airflow state uses a Docker volume.
