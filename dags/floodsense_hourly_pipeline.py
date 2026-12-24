
"""Hourly FloodSense pipeline: API ingestion -> incremental ETL -> inference."""

from datetime import timedelta

import pendulum
from airflow import DAG
from airflow.operators.bash import BashOperator


default_args = {
    "owner": "floodsense",
    "depends_on_past": False,
    "retries": 1,
    "retry_delay": timedelta(minutes=5),
    "execution_timeout": timedelta(minutes=15),
}


with DAG(
    dag_id="floodsense_hourly_pipeline",
    description=(
        "Ingest weather/discharge APIs, "
        "update daily features, and assess current level and escalation alert."
    ),
    default_args=default_args,
    start_date=pendulum.datetime(
        2025, 1, 1, tz="Asia/Jakarta"
    ),
    schedule="0 * * * *",
    catchup=False,
    max_active_runs=1,
    dagrun_timeout=timedelta(minutes=50),
    is_paused_upon_creation=True,
    tags=["floodsense", "big-data", "spark", "mongodb"],
) as dag:

    ingest_api = BashOperator(
        task_id="ingest_api",
        bash_command="python -m scripts.ingest_forecast",
        cwd="/app",
    )

    incremental_etl = BashOperator(
        task_id="incremental_etl",
        bash_command="python -m src.processing.etl_recent",
        cwd="/app",
    )

    predict = BashOperator(
        task_id="predict_risk",
        bash_command="python -m src.modeling.predict",
        cwd="/app",
    )

    ingest_api >> incremental_etl >> predict
