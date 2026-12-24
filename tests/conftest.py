import copy
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["FLOODSENSE_MONGOMOCK"] = "1"                 # tes memakai MongoDB tiruan
os.environ.setdefault("SPARK_MASTER", "local[1]")
os.environ.setdefault("SPARK_DRIVER_MEMORY", "1g")


@pytest.fixture(scope="session")
def spark():
    from src.common.config import load_settings
    from src.processing.features import get_spark
    s = get_spark(load_settings(), "FloodSense-Test")
    s.sparkContext.setLogLevel("ERROR")
    yield s
    s.stop()


@pytest.fixture
def cfg(tmp_path):
    from src.common.config import load_settings
    cfg = copy.deepcopy(load_settings())
    cfg["model"]["reports_dir"] = str(tmp_path / "reports")
    return cfg
