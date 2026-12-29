"""pytest loads this file before any test.
On your laptop: real settings from .env (and your Google login), so live tests use the real cloud.
In CI without a Google login: placeholders, only so pure-code tests (test_docai.py) can import."""
import os

from dotenv import load_dotenv

load_dotenv()
for key, value in {"PROJECT_ID": "test-project", "DOCAI_LOCATION": "us",
                   "INVOICE_PROCESSOR_ID": "test-processor"}.items():
    os.environ.setdefault(key, value)       # never overrides a real value