from collections import Counter, defaultdict
from datetime import datetime, timezone
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Spacer

from admin_api import build_filtered_pipeline
from observation_pdf import GRAY, INK, PALE, paragraph

CODES = [f"{prefix}{number}" for prefix, count in (("P", 5), ("M", 8), ("E", 3)) for number in range(1, count + 1)]

LABELS = {
    "RU": {
        "title": "Общий отчёт по взаимопосещениям", "period": "Учебный период", "department": "Подразделение",
        "all": "Весь университет", "generated": "Сформирован", "author": "Автор", "summary": "Сводка",
        "confirmed": "Подтверждённые посещения", "total": "Всего листов (все статусы)", "pending": "На согласовании",
        "overdue": "Просроченные согласования", "teachers": "Преподаватели", "plan": "Выполнение нормы посещений",
        "teacher": "Преподаватель", "conducted": "Провёл", "received": "Получил", "norm": "Норма",
        "criterion": "Критерий", "average": "Средний балл", "count": "Количество", "sections": "Средние баллы по разделам",
        "criteria": "Оценки по критериям", "conclusions": "Итоговые заключения", "followup": "Повторное посещение / рассмотрение",
        "divisions": "Посещения по подразделениям", "observations": "Подтверждённые листы", "number": "Номер листа",
        "date": "Дата занятия", "observer": "Наблюдатель", "topic": "Тема занятия", "conclusion": "Заключение",
        "deadline": "Срок ответа", "no_data": "Нет данных", "trimester": "триместр", "semester": "семестр",
        "P": "Планирование и результаты обучения", "M": "Методы и управление занятием", "E": "Учебная среда",
        "demo": "Учебный отчёт по демонстрационным данным",
    },
    "KZ": {
        "title": "Өзара сабаққа қатысу бойынша жалпы есеп", "period": "Оқу кезеңі", "department": "Бөлімше",
        "all": "Бүкіл университет", "generated": "Қалыптастырылған", "author": "Автор", "summary": "Жиынтық",
        "confirmed": "Расталған қатысулар", "total": "Барлық парақтар", "pending": "Келісуде",
        "overdue": "Мерзімі өткен келісулер", "teachers": "Оқытушылар", "plan": "Қатысу нормасының орындалуы",
        "teacher": "Оқытушы", "conducted": "Қатысты", "received": "Қатысуды қабылдады", "norm": "Норма",
        "criterion": "Критерий", "average": "Орташа балл", "count": "Саны", "sections": "Бөлімдер бойынша орташа балл",
        "criteria": "Критерийлер бойынша бағалар", "conclusions": "Қорытындылар", "followup": "Қайта қатысу / қарау",
        "divisions": "Бөлімшелер бойынша қатысу", "observations": "Расталған парақтар", "number": "Парақ нөмірі",
        "date": "Сабақ күні", "observer": "Бақылаушы", "topic": "Сабақ тақырыбы", "conclusion": "Қорытынды",
        "deadline": "Жауап беру мерзімі", "no_data": "Деректер жоқ", "trimester": "триместр", "semester": "семестр",
        "P": "Жоспарлау және оқу нәтижелері", "M": "Әдістер және сабақты басқару", "E": "Оқу ортасы",
        "demo": "Демонстрациялық деректер бойынша оқу есебі",
    },
    "EN": {
        "title": "Classroom observation report", "period": "Academic period", "department": "Department",
        "all": "All university", "generated": "Generated", "author": "Author", "summary": "Summary",
        "confirmed": "Confirmed observations", "total": "All observation forms", "pending": "Awaiting approval",
        "overdue": "Overdue approvals", "teachers": "Instructors", "plan": "Observation target completion",
        "teacher": "Instructor", "conducted": "Conducted", "received": "Received", "norm": "Target",
        "criterion": "Criterion", "average": "Average score", "count": "Count", "sections": "Section averages",
        "criteria": "Criterion scores", "conclusions": "Conclusions", "followup": "Follow-up / review",
        "divisions": "Observations by department", "observations": "Confirmed forms", "number": "Form number",
        "date": "Lesson date", "observer": "Observer", "topic": "Lesson topic", "conclusion": "Conclusion",
        "deadline": "Approval deadline", "no_data": "No data", "trimester": "trimester", "semester": "semester",
        "P": "Planning and learning outcomes", "M": "Teaching methods and classroom management", "E": "Learning environment",
        "demo": "Educational report based on demonstration data",
    },
}


def date_text(value):
    if value is None:
        return ""
    return value.date().isoformat() if isinstance(value, datetime) else str(value)


def report_data(database, job):
    parameters = job["parameters"]
    language = parameters["language"]
    labels = LABELS[language]
    query = {"academicPeriodId": str(parameters["academicPeriodId"])}
    if parameters.get("departmentId"):
        query["departmentId"] = str(parameters["departmentId"])
    projected = {
        "number": 1, "observerId": 1, "observedTeacherId": 1, "lessonTopic": 1,
        "observationDate": 1, "status": 1, "conclusion": 1, "scores": 1, "deadline": 1,
        "observerName": "$observer.fullName", "teacherName": "$teacher.fullName",
        "departmentName": f"$department.name.{language}", "approvalMode": 1,
        "signatureCount": {"$size": {"$ifNull": ["$signatures", []]}},
    }
    rows = list(database.observations.aggregate(build_filtered_pipeline(query, {}, job["isDemo"]) +
                                                 [{"$project": projected}, {"$sort": {"number": 1}}]))
    confirmed = [row for row in rows if row["status"] == "confirmed" and
                 (job["isDemo"] or row.get("approvalMode") == "corporate" and row.get("signatureCount") == 2)]
    now = datetime.now(timezone.utc)
    overdue = [row for row in rows if row["status"] == "pending" and row.get("deadline") and row["deadline"] < now]
    followup = [row for row in confirmed if row.get("conclusion") in ("C3", "C4")]
    teachers_filter = {"isDemo": job["isDemo"], "isActive": True, "roles": "teacher"}
    if not job["isDemo"]:
        teachers_filter["profileComplete"] = True
    if parameters.get("departmentId"):
        department_id = parameters["departmentId"]
        units = database.departments.find({"isDemo": job["isDemo"],
                                            "$or": [{"_id": department_id}, {"parentId": department_id}]}, {"_id": 1})
        teachers_filter["departmentId"] = {"$in": [unit["_id"] for unit in units]}
    users = database.users.find(teachers_filter, {"fullName": 1}).sort("fullName", 1)
    conducted = Counter(row["observerId"] for row in confirmed)
    received = Counter(row["observedTeacherId"] for row in confirmed)
    teachers = [{"name": user["fullName"], "conducted": conducted[user["_id"]], "received": received[user["_id"]],
                 "norm": parameters["visitsRequired"]} for user in users]
    score_values = defaultdict(list)
    for row in confirmed:
        for code, score in row.get("scores", {}).items():
            if code in CODES and isinstance(score, int) and score in range(4):
                score_values[code].append(score)
    def metric(values):
        return round(sum(values) / len(values), 2) if values else None
    from settings_data import current_template
    template = current_template(database, job.get("isDemo", False)) or {}
    field_labels = {}
    conclusion_labels = {}
    for section in template.get("sections", []):
        for field in section["fields"]:
            field_labels[field["code"]] = field["label"][language]
            if field["code"] == "conclusion":
                conclusion_labels = {choice["code"]: choice["label"][language] for choice in field.get("options", [])}
    criteria = [(code + " " + field_labels.get(code, ""), metric(score_values[code]), len(score_values[code])) for code in CODES]
    sections = [(labels[prefix], metric([value for code in CODES if code.startswith(prefix) for value in score_values[code]]))
                for prefix in ("P", "M", "E")]
    counts = Counter(row.get("conclusion") for row in confirmed)
    conclusions = [(code + " " + conclusion_labels.get(code, ""), counts[code]) for code in ("C1", "C2", "C3", "C4")]
    divisions = sorted(Counter(row.get("departmentName") or "—" for row in confirmed).items())
    summary = [(labels["confirmed"], len(confirmed)), (labels["total"], len(rows)),
               (labels["pending"], sum(row["status"] == "pending" for row in rows)),
               (labels["overdue"], len(overdue)), (labels["teachers"], len(teachers))]
    period_label = f"{parameters['academicYear']} · {parameters['periodNumber']} {labels[parameters['periodType']]}"
    unit_name = parameters.get("departmentName") or labels["all"]
    return {"language": language, "labels": labels, "period": period_label, "department": unit_name,
            "summary": summary, "teachers": teachers, "criteria": criteria, "sections": sections, "conclusions": conclusions,
            "divisions": divisions, "confirmed": confirmed, "followup": followup, "overdue": overdue,
            "generatedAt": now, "author": job["authorName"], "isDemo": job["isDemo"]}


def make_table(headers, rows, widths, no_data):
    rows = list(rows)
    if not rows:
        return paragraph(no_data)
    cells = [[paragraph(value, "header") for value in headers]]
    cells.extend([[paragraph("—" if value is None else value) for value in row] for row in rows])
    table = Table(cells, colWidths=widths, repeatRows=1, hAlign="LEFT")
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), INK), ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PALE]),
        ("GRID", (0, 0), (-1, -1), 0.35, GRAY), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
    ]))
    return table


def pdf_report(data):
    labels = data["labels"]
    out = BytesIO()
    doc = SimpleDocTemplate(out, pagesize=A4, leftMargin=16*mm, rightMargin=16*mm,
                            topMargin=15*mm, bottomMargin=15*mm, title=labels["title"], author="Teacher Observations")
    width = doc.width
    story = [paragraph(labels["title"], "title")]
    if data["isDemo"]:
        story.append(paragraph(labels["demo"], "notice"))
    story.extend([paragraph(f"{labels['period']}: {data['period']}", "meta"),
                  paragraph(f"{labels['department']}: {data['department']}", "meta"),
                  paragraph(f"{labels['generated']}: {data['generatedAt'].strftime('%Y-%m-%d %H:%M UTC')} · {labels['author']}: {data['author']}", "meta")])
    def section(title, headers, rows, fractions):
        story.append(paragraph(title, "section"))
        story.append(make_table(headers, rows, [width * fraction for fraction in fractions], labels["no_data"]))
        story.append(Spacer(1, 5))
    section(labels["summary"], [labels["summary"], labels["count"]], data["summary"], [.75,.25])
    section(labels["divisions"], [labels["department"], labels["count"]], data["divisions"], [.75,.25])
    section(labels["plan"], [labels["teacher"],labels["conducted"],labels["received"],labels["norm"]],
            [(u["name"],u["conducted"],u["received"],u["norm"]) for u in data["teachers"]], [.52,.16,.18,.14])
    section(labels["sections"], [labels["criterion"],labels["average"]], data["sections"], [.77,.23])
    section(labels["criteria"], [labels["criterion"],labels["average"],labels["count"]], data["criteria"], [.68,.17,.15])
    section(labels["conclusions"], [labels["conclusion"],labels["count"]], data["conclusions"], [.77,.23])
    section(labels["followup"], [labels["number"],labels["teacher"],labels["conclusion"]],
            [(row["number"],row.get("teacherName"),row.get("conclusion")) for row in data["followup"]], [.35,.49,.16])
    section(labels["overdue"], [labels["number"],labels["teacher"],labels["deadline"]],
            [(row["number"],row.get("teacherName"),date_text(row.get("deadline"))) for row in data["overdue"]], [.35,.43,.22])
    def footer(canvas, page_doc):
        canvas.setFont("Observation", 8)
        canvas.drawRightString(A4[0]-16*mm, 9*mm, str(page_doc.page))
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return out.getvalue()


def xlsx_report(data):
    labels = data["labels"]
    workbook = Workbook()
    workbook.remove(workbook.active)
    def sheet(title, headers, rows, widths):
        safe_title = title.replace("/", " ").replace(":", " ")[:31]
        tab = workbook.create_sheet(safe_title)
        tab.append(headers)
        for row in rows:
            tab.append(list(row))
        for cell in tab[1]:
            cell.fill = PatternFill("solid", fgColor="183C3B")
            cell.font = Font(bold=True, color="FFFFFF")
            cell.alignment = Alignment(vertical="center", wrap_text=True)
        for row in tab.iter_rows(min_row=2):
            for cell in row:
                if isinstance(cell.value, str):
                    cell.data_type = "s"
                cell.alignment = Alignment(vertical="top", wrap_text=True)
        for index, width in enumerate(widths, 1):
            tab.column_dimensions[tab.cell(1, index).column_letter].width = width
        tab.freeze_panes = "A2"
        tab.auto_filter.ref = tab.dimensions
        return tab
    sheet(labels["summary"], [labels["summary"], labels["count"]],
          [(labels["period"],data["period"]),(labels["department"],data["department"]),
           (labels["author"],data["author"]),(labels["generated"],data["generatedAt"].strftime("%Y-%m-%d %H:%M UTC")),*data["summary"]], [42,45])
    sheet(labels["divisions"], [labels["department"],labels["count"]], data["divisions"], [60,15])
    sheet(labels["plan"], [labels["teacher"],labels["conducted"],labels["received"],labels["norm"]],
          [(u["name"],u["conducted"],u["received"],u["norm"]) for u in data["teachers"]], [42,16,20,14])
    sheet(labels["sections"], [labels["criterion"],labels["average"]], data["sections"], [66,17])
    sheet(labels["criteria"], [labels["criterion"],labels["average"],labels["count"]], data["criteria"], [80,17,15])
    sheet(labels["conclusions"], [labels["conclusion"],labels["count"]], data["conclusions"], [75,16])
    sheet(labels["observations"], [labels["number"],labels["date"],labels["observer"],labels["teacher"],labels["department"],labels["topic"],labels["conclusion"],*CODES],
          [(row["number"],date_text(row.get("observationDate")),row.get("observerName"),row.get("teacherName"),row.get("departmentName"),row.get("lessonTopic"),row.get("conclusion"),
            *[row.get("scores",{}).get(code) for code in CODES]) for row in data["confirmed"]], [32,15,32,32,40,45,15]+[8]*len(CODES))
    sheet(labels["followup"], [labels["number"],labels["teacher"],labels["conclusion"]],
          [(r["number"],r.get("teacherName"),r.get("conclusion")) for r in data["followup"]], [32,42,18])
    sheet(labels["overdue"], [labels["number"],labels["teacher"],labels["deadline"]],
          [(r["number"],r.get("teacherName"),date_text(r.get("deadline"))) for r in data["overdue"]], [32,42,18])
    out = BytesIO()
    workbook.save(out)
    return out.getvalue()
