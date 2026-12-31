import hashlib
import io
from datetime import datetime, timezone

from fastapi import HTTPException
from pypdf import PdfReader, PdfWriter
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Spacer

from approval_crypto import parse_cms
from auth_api import BASE_URL
from observation_pdf import information_table, paragraph, render_pdf
from object_storage import read_file, read_object, store_object

STAMP_LABELS = {
    "RU": {"copy": "Визуальная копия подписанного листа", "translation": "Подписи оригинала",
           "description": "Подлинник и ЭЦП проверяются по исходному PDF и CMS.", "observer": "Наблюдатель",
           "teacher": "Посещённый преподаватель", "name": "ФИО", "iin": "ИИН", "serial": "Серийный номер сертификата",
           "time": "Метка времени TSP (UTC)", "ocsp": "Проверка OCSP", "verified": "Проверен",
           "hash": "SHA-256 исходного PDF", "verify": "Страница проверки оригинала"},
    "KZ": {"copy": "Қол қойылған парақтың көрнекі көшірмесі", "translation": "Түпнұсқаның қолтаңбалары",
           "description": "Түпнұсқа мен ЭЦҚ бастапқы PDF және CMS арқылы тексеріледі.", "observer": "Бақылаушы",
           "teacher": "Сабағына қатысқан оқытушы", "name": "Аты-жөні", "iin": "ЖСН", "serial": "Сертификаттың сериялық нөмірі",
           "time": "TSP уақыт белгісі (UTC)", "ocsp": "OCSP тексеруі", "verified": "Тексерілген",
           "hash": "Бастапқы PDF SHA-256", "verify": "Түпнұсқаны тексеру парағы"},
    "EN": {"copy": "Visual copy of signed observation", "translation": "Original document signatures",
           "description": "Verify the original and electronic signatures using the original PDF and CMS.", "observer": "Observer",
           "teacher": "Observed instructor", "name": "Full name", "iin": "IIN", "serial": "Certificate serial number",
           "time": "TSP timestamp (UTC)", "ocsp": "OCSP validation", "verified": "Verified",
           "hash": "Original PDF SHA-256", "verify": "Original document verification page"},
}


def exportable(document):
    if document["status"] != "confirmed":
        return False
    if document.get("isDemo"):
        return True
    signatures = document.get("signatures", [])
    return (document.get("approvalMode") == "corporate" and len(signatures) == 2
            and {entry.get("role") for entry in signatures} == {"observer", "teacher"})


def verified_artifacts(database, document):
    if not document.get("signedFiles") and (not document.get("signedPdf") or not document.get("signedCms")):
        raise HTTPException(409, "Подписанные файлы отсутствуют.")
    pdf = read_file(document, "signedFiles", "pdf", "signedPdf")
    cms = read_file(document, "signedFiles", "cms", "signedCms")
    pdf_hash = hashlib.sha256(pdf).hexdigest()
    cms_hash = hashlib.sha256(cms).hexdigest()
    if pdf_hash != document.get("signedSha256"):
        raise HTTPException(409, "Нарушена целостность исходного PDF.")
    expected_cms = document.get("signedCmsSha256")
    if expected_cms is None:
        # Legacy files predate the separate CMS hash. Match their immutable
        # signer and certificate fingerprints before establishing the checksum.
        parsed = parse_cms(cms, pdf)
        stored = {(entry.get("signerFingerprint"), entry.get("certificateFingerprint"))
                  for entry in document.get("signatures", [])}
        actual = {(entry["signerFingerprint"], entry["certificateFingerprint"]) for entry in parsed}
        if not stored or actual != stored or len(parsed) != len(document.get("signatures", [])):
            raise HTTPException(409, "Невозможно подтвердить целостность старого CMS.")
        database.observations.update_one({"_id": document["_id"], "revision": document.get("revision"),
                                          "signedCmsSha256": {"$exists": False}},
                                         {"$set": {"signedCmsSha256": cms_hash}})
    elif cms_hash != expected_cms:
        raise HTTPException(409, "Нарушена целостность CMS.")
    return pdf, cms, pdf_hash, cms_hash


def archive_signed_version(database, document):
    pdf, cms, pdf_hash, cms_hash = verified_artifacts(database, document)
    key = str(document["_id"]) + ":" + str(document.get("revision", 0))
    if database.signed_document_versions.find_one({"_id": key}, {"_id": 1}):
        return key
    existing_files = document.get("signedFiles", {})
    files = {kind: existing_files.get(kind) or store_object(database, document, "signed", kind, content, immutable=True)
             for kind, content in (("pdf", pdf), ("cms", cms))}
    database.signed_document_versions.update_one({"_id": key}, {"$setOnInsert": {
        "observationId": document["_id"], "revision": document.get("revision", 0),
        "files": files, "pdfSha256": pdf_hash, "cmsSha256": cms_hash,
        "status": document["status"], "language": document["language"], "signatures": document["signatures"],
        "archivedAt": datetime.now(timezone.utc), "isDemo": False,
    }}, upsert=True)
    return key


def add_signature_stamps(document, source_pdf, language):
    labels = STAMP_LABELS[language]
    buffer = io.BytesIO()
    page = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=16*mm, rightMargin=16*mm,
                             topMargin=18*mm, bottomMargin=16*mm,
                             title=labels["translation"] if language != document["language"] else labels["copy"])
    width = page.width
    story = [paragraph(labels["translation"] if language != document["language"] else labels["copy"], "title"),
             paragraph(document["number"], "meta"), paragraph(labels["description"]), Spacer(1, 10)]
    for signature in document["signatures"]:
        story.append(paragraph(labels[signature["role"]], "section"))
        timestamp = signature["timestamp"].astimezone(timezone.utc)
        story.append(information_table([
            (labels["name"], signature["fullName"]),
            (labels["iin"], signature["iinMasked"]),
            (labels["serial"], signature["certificateSerial"]),
            (labels["time"], timestamp.strftime("%Y-%m-%d %H:%M:%S")),
            (labels["ocsp"], labels["verified"] if signature.get("ocspVerified") else "—"),
        ], width))
    story.append(paragraph(labels["verify"], "section"))
    link = f"{BASE_URL}/verify/{document['verificationToken']}?uiLanguage={language}"
    qr = QrCodeWidget(link)
    x1, y1, x2, y2 = qr.getBounds()
    size = 95
    drawing = Drawing(size, size, transform=[size/(x2-x1), 0, 0, size/(y2-y1), 0, 0])
    drawing.add(qr)
    drawing.hAlign = "LEFT"
    story.extend([drawing, paragraph(link), paragraph(labels["hash"]), paragraph(document["signedSha256"])])
    page.build(story)
    writer = PdfWriter()
    for part in (source_pdf, buffer.getvalue()):
        for pdf_page in PdfReader(io.BytesIO(part)).pages:
            writer.add_page(pdf_page)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def render_document(database, document, language):
    template = database.templates.find_one({"_id": document["templateId"]})
    if not template or language not in template["languages"]:
        raise HTTPException(404, "Версия шаблона на этом языке недоступна.")
    signatures = {entry["role"]: entry["fullName"] for entry in document.get("signatures", [])}
    if signatures:
        observer_name, teacher_name = signatures["observer"], signatures.get("teacher")
    else:
        observer_name, teacher_name = None, None
    if not observer_name:
        observer = database.users.find_one({"_id": document["observerId"], "isDemo": document["isDemo"]}, {"fullName": 1})
        observer_name = observer["fullName"] if observer else "—"
    if not teacher_name:
        teacher = database.users.find_one({"_id": document["observedTeacherId"], "isDemo": document["isDemo"]}, {"fullName": 1})
        teacher_name = teacher["fullName"] if teacher else "—"
    return render_pdf(document, template, observer_name, teacher_name, language)


def stored_pdf_variant(database, document, language, variant, render):
    key = f"{document['_id']}:{document.get('revision', 0)}:{language}:{variant}"
    existing = database.document_files.find_one({"_id": key})
    if existing:
        return read_object(existing["file"], existing["sha256"])
    content = render()
    reference = store_object(database, document, "derived", "pdf", content)
    entry = {"_id": key, "observationId": document["_id"], "isDemo": document["isDemo"],
             "language": language, "type": variant, "revision": document.get("revision", 0),
             "file": reference, "sha256": reference["sha256"], "createdAt": datetime.now(timezone.utc)}
    database.document_files.update_one({"_id": key}, {"$setOnInsert": entry}, upsert=True)
    stored = database.document_files.find_one({"_id": key})
    return content if stored["file"] == reference else read_object(stored["file"], stored["sha256"])
