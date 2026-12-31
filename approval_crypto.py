import base64
import binascii
import hashlib
import re
from datetime import datetime, timezone

from asn1crypto import cms, core, tsp
from fastapi import HTTPException

from nca_sdk import verify_production_cms

TIMESTAMP_OID = "1.2.840.113549.1.9.16.2.14"


def parse_cms(raw: bytes, expected_pdf: bytes):
    try:
        info = cms.ContentInfo.load(raw, strict=True)
        if info["content_type"].native != "signed_data":
            raise ValueError()
        data = info["content"]
        pdf = data["encap_content_info"]["content"].native
        if pdf != expected_pdf:
            raise HTTPException(422, "Подписанный PDF не совпадает с подготовленным документом.")
        certificates = [item.chosen for item in data["certificates"] if item.name == "certificate"]
        signers = []
        for signer in data["signer_infos"]:
            sid = signer["sid"]
            if sid.name == "issuer_and_serial_number":
                matching = [cert for cert in certificates
                            if cert.issuer == sid.chosen["issuer"]
                            and cert.serial_number == sid.chosen["serial_number"].native]
            else:
                matching = [cert for cert in certificates if cert.key_identifier == sid.chosen.native]
            if len(matching) != 1:
                raise ValueError()
            cert = matching[0]
            subject = cert.subject.native
            iin_match = re.fullmatch(r"IIN([0-9]{12})", str(subject.get("serial_number", "")))
            if not iin_match:
                raise HTTPException(422, "В сертификате отсутствует ИИН физического лица.")
            iin = iin_match.group(1)
            timestamps = [attr["values"][0] for attr in signer["unsigned_attrs"]
                          if attr["type"].dotted == TIMESTAMP_OID and len(attr["values"]) == 1]
            if len(timestamps) != 1:
                raise HTTPException(422, "В подписи отсутствует однозначная метка времени TSP.")
            stamp = tsp.TSTInfo.load(timestamps[0]["content"]["encap_content_info"]["content"].contents)["gen_time"].native
            if not isinstance(stamp, datetime):
                raise ValueError()
            # SignerInfo includes the signature, signed attributes and timestamp token.
            fingerprint = hashlib.sha256(signer.dump()).hexdigest()
            signers.append({
                "iin": iin,
                "iinMasked": iin[:4] + "******" + iin[-2:],
                "certificateSerial": format(cert.serial_number, "X"),
                "certificateSubject": cert.subject.human_friendly.replace(iin, iin[:4] + "******" + iin[-2:]),
                "certificateFingerprint": hashlib.sha256(cert.dump()).hexdigest(),
                "signerFingerprint": fingerprint,
                "timestamp": stamp.astimezone(timezone.utc),
            })
        return signers
    except HTTPException:
        raise
    except (ValueError, TypeError, KeyError, IndexError, AttributeError) as error:
        raise HTTPException(422, "Некорректный CMS-контейнер.") from error


def combine_signatures(first_raw: bytes, second_raw: bytes, pdf: bytes) -> bytes:
    """Combine signatures on the identical attached PDF without rewriting either SignerInfo."""
    first_signers = parse_cms(first_raw, pdf)
    second_signers = parse_cms(second_raw, pdf)
    if len(first_signers) != 1 or len(second_signers) != 1:
        raise HTTPException(422, "Ожидается по одной подписи участника.")
    first = cms.ContentInfo.load(first_raw, strict=True)
    second = cms.ContentInfo.load(second_raw, strict=True)
    a, b = first["content"], second["content"]

    def unique(field):
        items = []
        seen = set()
        for source in (a[field], b[field]):
            if isinstance(source, core.Void):
                continue
            for item in source:
                encoded = item.dump()
                if encoded not in seen:
                    seen.add(encoded)
                    items.append(item)
        return items

    a["digest_algorithms"] = unique("digest_algorithms")
    a["certificates"] = unique("certificates")
    crls = unique("crls")
    if crls:
        a["crls"] = crls
    a["version"] = max((a["version"].native, b["version"].native), key=lambda value: int(value[1:]))
    a["signer_infos"] = [*a["signer_infos"], *b["signer_infos"]]
    return first.dump()


def verify_signature(encoded: str, pdf: bytes, actor_iin: str, previous: list[dict], previous_cms: bytes | None = None):
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as error:
        raise HTTPException(422, "Некорректная кодировка CMS.") from error
    if len(raw) > 6_000_000:
        raise HTTPException(413, "CMS превышает допустимый размер.")
    if previous:
        if not previous_cms:
            raise HTTPException(409, "Первый CMS отсутствует.")
        raw = combine_signatures(previous_cms, raw, pdf)
        if len(raw) > 6_000_000:
            raise HTTPException(413, "CMS превышает допустимый размер.")
    parsed = parse_cms(raw, pdf)
    if len(parsed) != len(previous) + 1:
        raise HTTPException(422, "Неожиданное количество подписей в CMS.")
    prior = {entry["signerFingerprint"] for entry in previous}
    actual = {entry["signerFingerprint"] for entry in parsed}
    if not prior.issubset(actual) or len(actual) != len(parsed):
        raise HTTPException(422, "Первоначальная подпись изменена или продублирована.")
    new = [entry for entry in parsed if entry["signerFingerprint"] not in prior]
    if len(new) != 1 or new[0]["iin"] != actor_iin:
        raise HTTPException(422, "ИИН сертификата не совпадает с ИИН вашего профиля.")
    if any(entry["certificateFingerprint"] == new[0]["certificateFingerprint"] for entry in previous):
        raise HTTPException(422, "Требуется подпись другого участника.")
    if len({entry["iin"] for entry in parsed}) != len(parsed):
        raise HTTPException(422, "Для подтверждения нужны два разных подписанта.")
    checks = verify_production_cms(raw)
    if checks["verificationStatus"] == "sdk_required":
        raise HTTPException(503, "Серверная проверка НУЦ РК недоступна.")
    if not all(checks.get(name) for name in ("cryptographicallyVerified", "certificateChainVerified", "ocspVerified", "timestampVerified")):
        failed = [label for name, label in (
            ("cryptographicallyVerified", "криптографическая подпись"), ("certificateChainVerified", "цепочка НУЦ РК"),
            ("ocspVerified", "OCSP"), ("timestampVerified", "TSP")) if not checks.get(name)]
        raise HTTPException(422, "ЭЦП не прошла проверку: " + ", ".join(failed))
    result = dict(new[0])
    result.pop("iin")
    result["ocspVerified"] = True
    return raw, result
