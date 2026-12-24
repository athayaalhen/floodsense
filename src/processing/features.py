"""Logika fitur FloodSense: SATU-SATUNYA tempat fitur dihitung.

Dipakai bersama oleh ETL historis dan (nanti) ETL micro-batch, supaya tidak ada logika ganda.

Alur: cuaca per jam -> cleaning -> ringkas ke harian -> gabung debit harian -> fitur -> target t+1.
Aturan anti-bocor: semua fitur pada hari t hanya memakai data hari t dan sebelumnya.
Jendela memakai kalender hari (rangeBetween pada nomor hari), bukan jumlah baris,
sehingga hari yang hilang tidak diam-diam menggeser lag/rolling.
"""
import tempfile
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
from pyspark.sql import DataFrame, SparkSession, Window
from pyspark.sql import functions as F

# Fitur model (urutan tetap), semua hanya dari hari t dan sebelumnya.
from src.common.constants import FEATURE_COLUMNS

WEATHER_VARS = ["precipitation", "temperature_2m", "relative_humidity_2m", "wind_speed_10m", "pressure_msl"]



# ---------------------------------------------------------------- Spark & Parquet
def get_spark(cfg: dict, app_name: str = "FloodSense") -> SparkSession:
    """Spark mode lokal yang ringan untuk laptop 8 GB. Bisa di-override env SPARK_MASTER / SPARK_DRIVER_MEMORY."""
    import os
    s = cfg["spark"]
    return (
        SparkSession.builder.appName(app_name)
        .master(os.getenv("SPARK_MASTER", s["master"]))
        .config("spark.driver.memory", os.getenv("SPARK_DRIVER_MEMORY", s["driver_memory"]))
        .config("spark.sql.shuffle.partitions", str(s["shuffle_partitions"]))
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.ui.enabled", "false")
        .getOrCreate()
    )


def stage_parquet(path, staging_dir=None) -> str:
    """Spark 3.5 gagal membaca timestamp nanodetik. Jika ada, tulis salinan mikrodetik; jika tidak, pakai file asli."""
    schema = pq.read_schema(str(path))
    has_ns = any(pa.types.is_timestamp(f.type) and f.type.unit == "ns" for f in schema)
    if not has_ns:
        return str(path)
    staging = Path(staging_dir or tempfile.mkdtemp(prefix="floodsense_stage_"))
    staging.mkdir(parents=True, exist_ok=True)
    out = staging / Path(path).name
    table = pq.read_table(str(path))
    fields = [pa.field(f.name, pa.timestamp("us", tz=f.type.tz) if pa.types.is_timestamp(f.type) else f.type)
              for f in table.schema]
    pq.write_table(table.cast(pa.schema(fields), safe=False), str(out))
    return str(out)


def read_parquet(spark: SparkSession, path, staging_dir=None) -> DataFrame:
    return spark.read.parquet(stage_parquet(path, staging_dir))


# ---------------------------------------------------------------- cleaning
def clean_weather(df: DataFrame, ranges: dict) -> DataFrame:
    """Cast tipe, nilai di luar rentang fisik -> NaN (baris tidak dibuang), buang duplikat, tambah kolom date."""
    cols = [c for c in WEATHER_VARS if c in df.columns]
    out = df.select("location_id", F.col("timestamp").cast("timestamp").alias("timestamp"),
                    *[F.col(c).cast("double").alias(c) for c in cols])
    for c in cols:
        if c in ranges:
            lo, hi = ranges[c]
            # NaN atau di luar rentang fisik -> null (baris tetap ada)
            out = out.withColumn(c, F.when(~F.isnan(F.col(c)) & F.col(c).between(lo, hi), F.col(c)))
    return (out.filter(F.col("location_id").isNotNull() & F.col("timestamp").isNotNull())
               .dropDuplicates(["location_id", "timestamp"])
               .withColumn("date", F.to_date("timestamp")))


def clean_discharge(df: DataFrame) -> DataFrame:
    """Debit harian: cast tipe, negatif -> null, satu baris per (lokasi, tanggal). Null TIDAK diubah menjadi nol."""
    out = df.select("location_id", F.to_date(F.col("date")).alias("date"),
                    F.col("river_discharge").cast("double").alias("river_discharge"))
    ok = F.col("river_discharge").isNotNull() & ~F.isnan(F.col("river_discharge")) & (F.col("river_discharge") >= 0) & (F.col("river_discharge") < float("inf"))
    out = out.withColumn("river_discharge", F.when(ok, F.col("river_discharge")))   # NaN/negatif -> null
    return (out.filter(F.col("location_id").isNotNull() & F.col("date").isNotNull())
               .groupBy("location_id", "date").agg(F.avg("river_discharge").alias("river_discharge")))


# ---------------------------------------------------------------- agregasi harian
def daily_weather(df: DataFrame, min_hours: int) -> DataFrame:
    """Ringkas cuaca per jam menjadi 1 baris per lokasi-hari. Agregat hanya dihitung jika >= min_hours jam valid.
    Hujan tidak pernah diisi; hari dengan jam valid kurang menghasilkan null."""
    def ok(var, agg):
        return F.when(F.count(var) >= min_hours, agg(var))
    return df.groupBy("location_id", "date").agg(
        F.count("*").alias("n_hours"),
        ok("precipitation", F.sum).alias("rain_1d"),
        ok("temperature_2m", F.avg).alias("temp_mean"),
        ok("temperature_2m", F.max).alias("temp_max"),
        ok("relative_humidity_2m", F.avg).alias("rh_mean"),
        ok("relative_humidity_2m", F.max).alias("rh_max"),
        ok("wind_speed_10m", F.avg).alias("wind_mean"),
        ok("pressure_msl", F.avg).alias("pressure_mean"),
    )


def location_eligibility(discharge: DataFrame, min_unique: int, max_zero_fraction: float) -> DataFrame:
    """Lokasi layak untuk model jika debit: tidak semua kosong, >= min_unique nilai unik, dan nol < max_zero_fraction."""
    agg = discharge.groupBy("location_id").agg(
        F.count("river_discharge").alias("n_valid"),
        F.countDistinct("river_discharge").alias("n_unique"),
        F.avg(F.when(F.col("river_discharge").isNotNull(), (F.col("river_discharge") == 0).cast("double"))).alias("zero_fraction"),
    )
    return agg.withColumn(
        "use_for_model",
        (F.col("n_valid") > 0) & (F.col("n_unique") >= min_unique) & (F.coalesce(F.col("zero_fraction"), F.lit(1.0)) < max_zero_fraction),
    )


# ---------------------------------------------------------------- fitur
def build_features(weather_clean: DataFrame, discharge_clean: DataFrame, cfg: dict) -> DataFrame:
    """Bangun tabel fitur: 1 baris per lokasi-hari. Kolom target_discharge_t1 = debit TERAMATI hari berikutnya."""
    q_cfg = cfg["quality"]
    daily = daily_weather(weather_clean, q_cfg["min_hours_per_day"])
    df = daily.join(discharge_clean.withColumnRenamed("river_discharge", "discharge_obs"), ["location_id", "date"], "left")
    df = df.withColumn("date_num", F.datediff(F.col("date"), F.lit("1970-01-01").cast("date")))

    w = Window.partitionBy("location_id").orderBy("date_num")

    def rng(a, b):
        return w.rangeBetween(a, b)

    # Isi maju debit maksimal N hari (hanya dari masa lalu), diberi penanda. Tidak pernah diisi 0.
    n = int(q_cfg["discharge_ffill_days"])
    prev_valid = F.last("discharge_obs", ignorenulls=True).over(rng(-n, -1))
    df = (df.withColumn("q", F.coalesce(F.col("discharge_obs"), prev_valid))
            .withColumn("q_filled", F.col("discharge_obs").isNull() & F.col("q").isNotNull()))

    # Fitur debit: lag memakai kalender hari (null jika hari itu tidak ada)
    for k in (1, 2, 3):
        df = df.withColumn(f"q_lag{k}", F.max("q").over(rng(-k, -k)))
    df = (df.withColumn("q_delta", F.col("q") - F.col("q_lag1"))
            .withColumn("q_ratio", F.when(F.col("q_lag1") > 0, F.col("q") / F.col("q_lag1"))))

    # Hujan kumulatif: hanya dihitung jika seluruh hari dalam jendela tersedia
    for days in (3, 7):
        full = F.count("rain_1d").over(rng(-(days - 1), 0)) == days
        df = df.withColumn(f"rain_{days}d", F.when(full, F.sum("rain_1d").over(rng(-(days - 1), 0))))

    df = (df.withColumn("month", F.month("date").cast("double"))
            .withColumn("rainy_season", F.when(F.month("date").isin(11, 12, 1, 2, 3, 4), 1.0).otherwise(0.0)))

    # Target masa depan t+1: debit TERAMATI esok hari (bukan hasil isi maju). Bukan fitur.
    df = (df.withColumn("target_discharge_t1", F.max("discharge_obs").over(rng(1, 1)))
            .withColumn("target_date", F.date_add(F.col("date"), 1)))

    return df.select("location_id", "date", "target_date", "discharge_obs", "q_filled", "n_hours",
                     *FEATURE_COLUMNS, "target_discharge_t1")
