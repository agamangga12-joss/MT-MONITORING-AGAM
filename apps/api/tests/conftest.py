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

from starlette.testclient import TestClient
from mtmonitor import auth
from mtmonitor.db import Session,User,UserSession
TEST_TOKEN='test-session-token'
_original_init=TestClient.__init__
def _logged_in_init(self,*args,**kwargs):
    # Existing tests run as a logged-in admin; auth tests call client.cookies.clear().
    _original_init(self,*args,**kwargs);self.cookies.set(auth.COOKIE,TEST_TOKEN)
TestClient.__init__=_logged_in_init

@pytest.fixture(autouse=True)
def clean_database():
    Base.metadata.create_all(engine)
    auth._failures.clear()
    with Session.begin() as s:
        auth.ensure_default_admin(s);s.flush()
        admin=s.query(User).filter_by(username='admin').one()
        s.add(UserSession(token_hash=auth._hash_token(TEST_TOKEN),user_id=admin.id,
                          expires_at=(auth._now()+auth.timedelta(hours=1)).isoformat()))
    yield
    Base.metadata.drop_all(engine)
