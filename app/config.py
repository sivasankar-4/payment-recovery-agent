import os

CONTACT_WINDOW_DAYS = int(os.getenv("CONTACT_WINDOW_DAYS", "30"))
MAX_CONTACTS = int(os.getenv("MAX_CONTACTS", "2"))
MAX_SILENT_RETRIES = int(os.getenv("MAX_SILENT_RETRIES", "2"))
MIN_CONFIDENCE = float(os.getenv("MIN_CONFIDENCE", "0.80"))
