import os
import sys
from pathlib import Path
import tempfile
import atexit
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'apps/api'))
TEST_DIR=tempfile.TemporaryDirectory(prefix='mtmonitor-tests-')
test_url=os.environ.get('TEST_DATABASE_URL','sqlite:///'+(Path(TEST_DIR.name)/'test.db').as_posix())
if not test_url.startswith('sqlite') and not test_url.rsplit('/',1)[-1].startswith('mtmonitor_test_'):
    raise RuntimeError('Database pengujian wajib memiliki prefix mtmonitor_test_')
os.environ['DATABASE_URL']=test_url
import pytest
from mtmonitor.db import Base,engine
atexit.register(engine.dispose)

@pytest.fixture(autouse=True)
def clean_database():
    Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)
