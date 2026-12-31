import time

from object_storage import initialize_bucket


for attempt in range(30):
    try:
        initialize_bucket()
        break
    except Exception:
        if attempt == 29:
            raise
        time.sleep(2)
