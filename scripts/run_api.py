import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'apps/api'))
from mtmonitor.config import settings
import uvicorn
if __name__=='__main__': uvicorn.run('mtmonitor.main:app',host='127.0.0.1',port=settings.api_port,log_config=None)
