"""pytest loads this file before the tests.
CI has no .env, so set placeholder values. They are never used to call GCP.
setdefault keeps your real values when you run locally."""
import os

os.environ.setdefault("PROJECT_ID", "test-project")
os.environ.setdefault("DOCAI_LOCATION", "us")
os.environ.setdefault("INVOICE_PROCESSOR_ID", "test-processor")