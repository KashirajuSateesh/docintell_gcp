""" Unit tests: pure python, no GCP calls, so they also run in CI."""
from services.docai import to_number

def test_to_number():
    # "$1,230.50" from an invoice should become 1230.50
    assert to_number("$1,230.50") == 1230.50

def test_to_number_takes_first_number():
    # Document AI sometimes returns "32 32"; we must read 32, not 3232 (the Stage 1 bug)
    assert to_number("32 32") == 32