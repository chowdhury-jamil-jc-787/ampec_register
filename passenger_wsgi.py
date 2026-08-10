import os
import sys

BASE_DIR = "/home/ampecportal/register.ampecportal.com"
INTERP = f"{BASE_DIR}/venv/bin/python"

if sys.executable != INTERP:
    os.execl(INTERP, INTERP, *sys.argv)

sys.path.insert(0, BASE_DIR)

from a2wsgi import ASGIMiddleware
from main import app

application = ASGIMiddleware(app)