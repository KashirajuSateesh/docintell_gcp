import os

from dotenv import load_dotenv
from google.api_core.client_options import ClientOptions
from google.cloud import documentai

load_dotenv()
project = os.environ["PROJECT_ID"]
location = os.environ["DOCAI_LOCATION"]
processor_id = os.environ["INVOICE_PROCESSOR_ID"]
print("1. Settings:", project, "|", location, "|", processor_id)

client = documentai.DocumentProcessorServiceClient(
    client_options=ClientOptions(api_endpoint=f"{location}-documentai.googleapis.com")
)
processor = client.get_processor(name=client.processor_path(project, location, processor_id))
print("2. Processor:", processor.display_name, "|", processor.type_, "|", processor.state.name)
