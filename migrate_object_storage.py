"""Move legacy document binaries to versioned object storage after checksum verification."""
import argparse
import os

from pymongo import MongoClient

from object_storage import initialize_bucket, read_file, sha256, store_object
from signed_documents import verified_artifacts


def migrate(database, *, apply=False):
    counts = {"observations": 0, "signed_document_versions": 0, "reports": 0}
    errors = 0
    for name, filenames, reference_field in (
        ("observations", {"pdf": "signedPdf", "cms": "signedCms"}, "signedFiles"),
        ("signed_document_versions", {"pdf": "pdf", "cms": "cms"}, "files"),
        ("reports", {"pdf": "pdf", "xlsx": "xlsx"}, "files"),
    ):
        collection = database[name]
        query = {"$or": [{field: {"$exists": True}} for field in filenames.values()]}
        for document in collection.find(query):
            try:
                if not apply:
                    counts[name] += 1
                    continue
                if name == "observations":
                    pdf, cms, pdf_hash, cms_hash = verified_artifacts(database, document)
                    contents = {"pdf": pdf, "cms": cms}
                    hashes = {"pdf": pdf_hash, "cms": cms_hash}
                else:
                    hashes = (document["fileHashes"] if name == "reports" else
                              {"pdf": document["pdfSha256"], "cms": document["cmsSha256"]})
                    contents = {kind: read_file(document, reference_field, kind, legacy, hashes[kind])
                                for kind, legacy in filenames.items()}
                references = {}
                for kind, content in contents.items():
                    if sha256(content) != hashes[kind]:
                        raise ValueError("Checksum mismatch")
                    references[kind] = store_object(database, document, "reports" if name == "reports" else "signed",
                                                    kind, content, immutable=name != "reports")
                match = {"_id": document["_id"], **query}
                if name == "observations":
                    match["revision"] = document.get("revision")
                if name == "reports":
                    match["status"] = "ready"
                result = collection.update_one(match, {"$set": {reference_field: references},
                                                        "$unset": {field: "" for field in filenames.values()}})
                if result.modified_count:
                    counts[name] += 1
                else:
                    raise RuntimeError("Document changed during migration")
            except Exception as error:
                errors += 1
                print(f"{name}/{document['_id']}: {type(error).__name__}; source retained")
    return counts, errors


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Copy and verify files, then replace legacy binaries with references")
    args = parser.parse_args()
    if args.apply:
        initialize_bucket()
    with MongoClient(os.getenv("MONGO_URI", "mongodb://127.0.0.1:27017"), tz_aware=True) as client:
        database = client[os.getenv("MONGO_DATABASE", "teacher_observations")]
        counts, errors = migrate(database, apply=args.apply)
        print("Migrated" if args.apply else "Legacy documents", counts, "Errors", errors)
    raise SystemExit(1 if errors else 0)
