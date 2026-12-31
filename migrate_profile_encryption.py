"""Convert Windows DPAPI IIN values to Fernet before moving MongoDB into Docker."""
import os
from datetime import datetime, timezone

from pymongo import MongoClient
from bson import Binary

from profile_crypto import decrypt_iin, encrypt_iin


def migrate(database):
    if os.name != "nt" or not os.getenv("PROFILE_ENCRYPTION_KEY"):
        raise RuntimeError("Run on the original Windows account with PROFILE_ENCRYPTION_KEY")
    changed = 0
    for user in database.users.find({"iinEncrypted": {"$type": "binData"}}):
        old = bytes(user["iinEncrypted"])
        if not old.startswith(b"dpapi:"):
            continue
        value = encrypt_iin(decrypt_iin(old))
        result = database.users.update_one({"_id": user["_id"], "iinEncrypted": old},
                                           {"$set": {"iinEncrypted": Binary(value), "updatedAt": datetime.now(timezone.utc)}})
        changed += result.modified_count
    return changed


if __name__ == "__main__":
    with MongoClient(os.getenv("MONGO_URI", "mongodb://127.0.0.1:27017")) as client:
        database = client[os.getenv("MONGO_DATABASE", "teacher_observations")]
        print("Migrated profiles:", migrate(database))
