"""Step 5 local test: run the cloud function on your computer before deploying it.
Uploads one sample to gs://<bucket>/incoming/, calls handle_upload() the way Cloud Storage would,
then prints the result the function wrote to processed/.
"""
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

from dotenv import load_dotenv
from google.cloud import storage

from main import handle_upload

load_dotenv()
bucket = storage.Client().bucket(os.environ["BUCKET_NAME"])
sample = Path(sys.argv[1] if len(sys.argv) > 1 else "samples/invoice_math_error.pdf")

# 1. upload the sample into incoming/
name = f"incoming/{sample.name}"
bucket.blob(name).upload_from_filename(str(sample))
print(f"Uploaded {sample} -> gs://{bucket.name}/{name}")

# 2. pretend to be Cloud Storage: send the function the same event data it will get in the cloud
fake_event = SimpleNamespace(data={"bucket": bucket.name, "name": name})
handle_upload(fake_event)

# 3. read back what the function wrote
result = json.loads(bucket.blob(f"processed/{sample.stem}.json").download_as_bytes())
print(f"\nVerdict: {result['verdict']}")
for check in result["checks"]:
    print(f"  {'OK  ' if check['status'] == 'pass' else 'FAIL'} {check['check']:34s} {check['detail']}")