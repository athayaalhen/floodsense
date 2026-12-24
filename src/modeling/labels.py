"""Label risiko dari persentil debit per lokasi. Persentil HANYA dari data latih (anti-bocor).

Level: 0 = AMAN, 1 = WASPADA (>= P75), 2 = SIAGA (>= P90).
"""
from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

from src.common.constants import LEVEL_NAMES

LEVEL_OF = {n: i for i, n in enumerate(LEVEL_NAMES)}


def calibrate_thresholds(df: DataFrame, percentiles: dict, date_before=None, date_until=None) -> dict:
    """Hitung P(waspada) dan P(siaga) per lokasi dari debit TERAMATI.
    date_before: hanya tanggal < nilai ini; date_until: hanya tanggal <= nilai ini (format 'YYYY-MM-DD')."""
    d = df.filter(F.col("discharge_obs").isNotNull())
    if date_before is not None:
        d = d.filter(F.col("date") < F.lit(date_before).cast("date"))
    if date_until is not None:
        d = d.filter(F.col("date") <= F.lit(date_until).cast("date"))
    pw, ps = percentiles["waspada"] / 100.0, percentiles["siaga"] / 100.0
    rows = (d.groupBy("location_id")
             .agg(F.expr(f"percentile(discharge_obs, {pw})").alias("waspada"),
                  F.expr(f"percentile(discharge_obs, {ps})").alias("siaga"),
                  F.count("*").alias("n_hari"))
             .collect())
    return {r["location_id"]: {"waspada": float(r["waspada"]), "siaga": float(r["siaga"]), "n_hari": int(r["n_hari"])}
            for r in rows}


def _level_expr(value_col: str):
    v = F.col(value_col)
    return (F.when(v.isNull() | F.isnan(v), F.lit(None).cast("int"))
             .when(v >= F.col("th_siaga"), F.lit(2))
             .when(v >= F.col("th_waspada"), F.lit(1))
             .otherwise(F.lit(0)))


def apply_labels(df: DataFrame, thresholds: dict, spark: SparkSession = None) -> DataFrame:
    """Tambah level_now (dari q hari ini), level_next (dari target t+1), dan risk_label (nama kelas besok)."""
    spark = spark or df.sparkSession
    th = spark.createDataFrame(
        [(k, v["waspada"], v["siaga"]) for k, v in thresholds.items()],
        "location_id string, th_waspada double, th_siaga double")
    out = df.join(th, "location_id", "inner")                      # lokasi tanpa ambang tidak ikut
    out = (out.withColumn("level_now", _level_expr("q"))
              .withColumn("level_next", _level_expr("target_discharge_t1")))
    names = F.array(*[F.lit(n) for n in LEVEL_NAMES])
    return out.withColumn("risk_label", F.element_at(names, F.col("level_next") + 1))


def class_weights(levels: list) -> dict:
    """Bobot kebalikan frekuensi kelas: total / (jumlah_kelas * jumlah_kelas_ini)."""
    from collections import Counter
    c = Counter(levels)
    total, k = sum(c.values()), len(c)
    return {lvl: total / (k * n) for lvl, n in c.items()}
