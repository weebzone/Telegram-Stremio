import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


#----- Keep the thumbnail disk cache inside pytest's temp folder
@pytest.fixture(autouse=True)
def _thumb_cache_dir(tmp_path, monkeypatch):
    from Backend.helper import thumb_cache
    monkeypatch.setattr(thumb_cache, "_CACHE_DIR", str(tmp_path / "thumbs"))
    yield
