from base64 import b64decode
from binascii import Error as Base64Error
from hashlib import sha256

from asn1crypto import cms, core
from fastapi import HTTPException
from nca_sdk import verify_test_cms


TIMESTAMP_TOKEN_OID = "1.2.840.113549.1.9.16.2.14"


def inspect_cms(encoded: str, expected_pdf: bytes | None = None, expected_sha256: str | None = None) -> dict:
    """Compare the attached content, then validate the demonstration signature with the test SDK."""
    try:
        raw = b64decode(encoded, validate=True)
        container = cms.ContentInfo.load(raw, strict=True)
        if container["content_type"].native != "signed_data":
            raise ValueError("Expected CMS SignedData")
        signed_data = container["content"]
        content = signed_data["encap_content_info"]["content"].native
        signers = signed_data["signer_infos"]
        if not isinstance(content, bytes) or not content.startswith(b"%PDF-") or not len(signers):
            raise ValueError("Expected attached content and at least one signer")
        signer_ids = {signer["sid"].dump() for signer in signers}
        timestamps = sum(
            1
            for signer in signers
            if not isinstance(signer["unsigned_attrs"], core.Void)
            for attribute in signer["unsigned_attrs"]
            if attribute["type"].dotted == TIMESTAMP_TOKEN_OID and len(attribute["values"])
        )
    except (ValueError, TypeError, KeyError, Base64Error, IndexError) as error:
        raise HTTPException(status_code=422, detail="Expected a valid attached CMS SignedData container") from error

    digest = sha256(content).hexdigest()
    checked_content = expected_pdf is not None or expected_sha256 is not None
    if (expected_pdf is not None and content != expected_pdf) or (expected_sha256 is not None and digest != expected_sha256.lower()):
        raise HTTPException(status_code=422, detail="CMS content does not match the prepared PDF")

    verification = verify_test_cms(raw)
    return {
        "contentMatches": True if checked_content else None,
        "sha256": digest,
        "signerCount": len(signers),
        "distinctSignerCount": len(signer_ids),
        "timestampTokenCount": timestamps,
        "acceptedForApproval": False,
        **verification,
    }
