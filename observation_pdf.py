import io
import os
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


FONT_PAIRS = [
    (Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "arial.ttf",
     Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "arialbd.ttf"),
    (Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"), Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")),
]

for regular, bold in FONT_PAIRS:
    if regular.is_file() and bold.is_file():
        pdfmetrics.registerFont(TTFont("Observation", str(regular)))
        pdfmetrics.registerFont(TTFont("ObservationBold", str(bold)))
        break
else:
    raise RuntimeError("Install Arial or DejaVu Sans fonts to generate observation PDFs")


INK = colors.HexColor("#183c3b")
GRAY = colors.HexColor("#d9e3e2")
PALE = colors.HexColor("#f4f8f7")
GREEN = colors.HexColor("#e4f2ec")
TEXT = colors.HexColor("#253533")

STYLES = {
    "title": ParagraphStyle("title", fontName="ObservationBold", fontSize=15.5, leading=20, textColor=INK, alignment=TA_CENTER, spaceAfter=7),
    "notice": ParagraphStyle("notice", fontName="ObservationBold", fontSize=9, leading=12, textColor=INK, alignment=TA_CENTER, spaceAfter=5),
    "meta": ParagraphStyle("meta", fontName="Observation", fontSize=8.5, leading=12, textColor=TEXT, alignment=TA_CENTER, spaceAfter=5),
    "section": ParagraphStyle("section", fontName="ObservationBold", fontSize=11, leading=14, textColor=INK, spaceBefore=9, spaceAfter=5, keepWithNext=True),
    "body": ParagraphStyle("body", fontName="Observation", fontSize=9, leading=12.5, textColor=TEXT, alignment=TA_LEFT),
    "label": ParagraphStyle("label", fontName="ObservationBold", fontSize=9, leading=12.5, textColor=INK, alignment=TA_LEFT),
    "center": ParagraphStyle("center", fontName="Observation", fontSize=9, leading=12.5, textColor=TEXT, alignment=TA_CENTER),
    "header": ParagraphStyle("header", fontName="ObservationBold", fontSize=9, leading=12.5, textColor=colors.white),
    "header_center": ParagraphStyle("header_center", fontName="ObservationBold", fontSize=9, leading=12.5, textColor=colors.white, alignment=TA_CENTER),
}

LABELS = {
    "RU": {
        "demo": "ДЕМОНСТРАЦИОННЫЙ ДОКУМЕНТ • ЭЦП отсутствует",
        "number": "Лист", "version": "Версия шаблона", "status": "Статус", "translation": "Перевод. Исходный язык листа",
        "criterion": "Критерий", "scale": "Шкала оценки", "agreement": "Учебное согласование",
        "observer": "Наблюдатель", "teacher": "Посещённый преподаватель", "comment": "Комментарий преподавателя",
        "submitted": "Отправлен на согласование", "confirmed": "Подтверждён в учебном режиме", "waiting": "Ожидается подтверждение", "none": "—", "page": "Стр.",
        "statusLabels": {"draft": "Черновик", "pending": "На согласовании", "returned": "Возвращён", "recalled": "Отозван", "confirmed": "Подтверждён (демо)"},
    },
    "KZ": {
        "demo": "ДЕМОНСТРАЦИЯЛЫҚ ҚҰЖАТ • ЭЦҚ жоқ",
        "number": "Парақ", "version": "Үлгі нұсқасы", "status": "Мәртебесі", "translation": "Аударма. Парақтың бастапқы тілі",
        "criterion": "Критерий", "scale": "Бағалау шкаласы", "agreement": "Оқу мақсатындағы келісу",
        "observer": "Бақылаушы", "teacher": "Оқытушы", "comment": "Оқытушының түсініктемесі",
        "submitted": "Келісуге жіберілді", "confirmed": "Оқу режимінде расталды", "waiting": "Растауды күтуде", "none": "—", "page": "Бет",
        "statusLabels": {"draft": "Жоба", "pending": "Келісуде", "returned": "Қайтарылды", "recalled": "Кері қайтарылды", "confirmed": "Расталды (демо)"},
    },
    "EN": {
        "demo": "DEMONSTRATION DOCUMENT • No electronic signatures",
        "number": "Form", "version": "Template version", "status": "Status", "translation": "Translation. Original form language",
        "criterion": "Criterion", "scale": "Rating scale", "agreement": "Demonstration approval",
        "observer": "Observer", "teacher": "Observed instructor", "comment": "Instructor comment",
        "submitted": "Sent for approval", "confirmed": "Confirmed in demonstration mode", "waiting": "Awaiting confirmation", "none": "—", "page": "Page",
        "statusLabels": {"draft": "Draft", "pending": "Pending approval", "returned": "Returned", "recalled": "Recalled", "confirmed": "Confirmed (demo)"},
    },
}


def paragraph(value, style="body"):
    text = escape(str(value)).replace("\n", "<br/>")
    return Paragraph(text, STYLES[style])


def date_text(value):
    return value.strftime("%d.%m.%Y") if value else "—"


def time_text(value):
    return value.strftime("%d.%m.%Y %H:%M UTC") if value else "—"


def value_text(field, document, language, teacher_name):
    labels = LABELS[language]
    value = document.get(field["code"])
    kind = field["type"]
    if kind == "reference":
        return teacher_name
    if kind == "date":
        return date_text(value)
    if kind == "attendance":
        counts = value or {}
        return f"{counts.get('enrolled', '—')} / {counts.get('present', '—')}"
    if kind == "time_interval":
        interval = value or {}
        return f"{interval.get('start', '—')} – {interval.get('end', '—')}"
    if kind in {"single", "multiple"}:
        selected = value or []
        if isinstance(selected, str):
            selected = [selected]
        options = {option["code"]: option["label"][language] for option in field["options"]}
        result = []
        for code in selected:
            label = options.get(code, code)
            if code == "other" and field.get("otherTextField") and document.get(field["otherTextField"]):
                label += f": {document[field['otherTextField']]}"
            result.append(label)
        return "; ".join(result) or labels["none"]
    if kind == "text_list":
        entries = [entry.strip() for entry in value or [] if entry.strip()]
        return "\n".join(f"{index}. {entry}" for index, entry in enumerate(entries, 1)) or labels["none"]
    return value if value not in (None, "") else labels["none"]


def information_table(rows, width):
    table = Table([(paragraph(label, "label"), paragraph(value)) for label, value in rows],
                  colWidths=[width * 0.40, width * 0.60], hAlign="LEFT", splitByRow=True, splitInRow=1)
    table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("BACKGROUND", (0, 0), (0, -1), PALE),
        ("GRID", (0, 0), (-1, -1), 0.35, GRAY),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 7), ("RIGHTPADDING", (0, 0), (-1, -1), 7),
    ]))
    return table


def rating_table(fields, document, language, width):
    labels = LABELS[language]
    scores = document.get("scores", {})
    rows = [[paragraph(labels["criterion"], "header"), *[paragraph(i, "header_center") for i in range(4)]]]
    highlights = []
    for row_index, field in enumerate(fields, 1):
        score = scores.get(field["code"])
        rows.append([paragraph(f"{field['code']}  {field['label'][language]}"),
                     *[paragraph("X" if score == value else "", "center") for value in range(4)]])
        if isinstance(score, int) and 0 <= score <= 3:
            highlights.append(("BACKGROUND", (score + 1, row_index), (score + 1, row_index), GREEN))
    mark_width = 10.5 * mm
    table = Table(rows, colWidths=[width - 4 * mark_width] + [mark_width] * 4, repeatRows=1, hAlign="LEFT")
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), INK), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.35, GRAY),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        *highlights,
    ]))
    return table


def render_pdf(document, template, observer_name, teacher_name, language):
    labels = LABELS[language]
    buffer = io.BytesIO()
    margin = 16 * mm
    pdf = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=margin, rightMargin=margin,
                            topMargin=15 * mm, bottomMargin=16 * mm,
                            title=template["title"][language], author="Teacher Observations (demo)" if document.get("isDemo", True) else "Teacher Observations",
                            subject=f"{document['number']} revision {document.get('revision', 0)} signing {document.get('signingNonce', '')}")
    width = pdf.width
    demo = document.get("isDemo", True)
    story = [paragraph(template["title"][language], "title")]
    if demo:
        story.append(paragraph(labels["demo"], "notice"))
    metadata = f"{labels['number']}: {document['number']}  |  {labels['version']}: {template['version']}"
    if demo:
        metadata += f"  |  {labels['status']}: {labels['statusLabels'][document['status']]}"
    story.append(paragraph(metadata, "meta"))
    if language != document["language"]:
        story.append(paragraph(f"{labels['translation']}: {document['language']}", "meta"))

    for section in template["sections"]:
        story.append(paragraph(f"{section['code']}. {section['title'][language]}", "section"))
        fields = section["fields"]
        if all(field["type"] == "score" for field in fields):
            if section["code"] == "3":
                scale = "; ".join(f"{item['value']} – {item['label'][language]}" for item in template["ratingScale"])
                story.extend([paragraph(f"{labels['scale']}: {scale}"), Spacer(1, 5)])
            story.append(rating_table(fields, document, language, width))
        else:
            rows = [(field["label"][language], value_text(field, document, language, teacher_name)) for field in fields]
            story.append(information_table(rows, width))

    agreement = labels["agreement"] if demo else {"RU": "Участники подписания", "KZ": "Қол қоюға қатысушылар", "EN": "Signatories"}[language]
    story.append(paragraph(agreement, "section"))
    observer_text = observer_name
    teacher_text = teacher_name
    if demo and document["status"] in {"pending", "confirmed"}:
        observer_text += f"\n{labels['submitted']}: {time_text(document.get('submittedAt'))}"
        teacher_text += f"\n{labels['confirmed']}: {time_text(document.get('confirmedAt'))}" if document["status"] == "confirmed" else f"\n{labels['waiting']}"
    agreement_rows = [(labels["observer"], observer_text), (labels["teacher"], teacher_text)]
    if document.get("observedTeacherComment"):
        agreement_rows.append((labels["comment"], document["observedTeacherComment"]))
    story.append(information_table(agreement_rows, width))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(GRAY)
        canvas.line(margin, 13 * mm, A4[0] - margin, 13 * mm)
        canvas.setFont("Observation", 7.5)
        canvas.setFillColor(TEXT)
        canvas.drawString(margin, 9 * mm, document["number"])
        canvas.drawRightString(A4[0] - margin, 9 * mm, f"{labels['page']} {doc.page}")
        canvas.restoreState()

    pdf.build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()
