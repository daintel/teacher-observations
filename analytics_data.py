from collections import Counter, defaultdict
import re
from datetime import datetime, timezone

from bson import ObjectId
from fastapi import HTTPException
from ui_localization import language_code, translate
from settings_data import current_template

CODES = [f"{prefix}{number}" for prefix, count in (("P", 5), ("M", 8), ("E", 3)) for number in range(1, count + 1)]
STATUS_LABELS = {"draft": "Черновик", "pending": "На согласовании", "returned": "Возвращён", "recalled": "Отозван", "confirmed": "Подтверждён"}
ENGAGEMENT_LABELS = {"low": "Низкий", "moderate": "Умеренный", "active": "Активный", "high": "Высокий"}
SECTION_LABELS = {"P": "Планирование", "M": "Методы преподавания", "E": "Учебная среда"}


def count_rows(rows):
    return {row["_id"]: row["count"] for row in rows}


def percent(value, total):
    return round(value / total * 100, 2) if total else None


def average(values):
    return round(sum(value * count for value, count in values.items()) / sum(values.values()), 2) if values else None


def chart(identifier, title, columns, rows, *, unit="", maximum=None, wide=False):
    return {"id": identifier, "title": title, "columns": columns, "rows": list(rows),
            "unit": unit, "maxValue": maximum, "wide": wide}


def distinct_names(people):
    counts = Counter(people.values())
    return {identifier: name if counts[name] == 1 else f"{name} · {str(identifier)[-6:]}"
            for identifier, name in people.items()}


def report_periods(database, query, is_demo):
    match = {"isDemo": is_demo}
    if query.get("academicPeriodId"):
        match["_id"] = ObjectId(query["academicPeriodId"])
    else:
        if query.get("fromDate"):
            match["endDate"] = {"$gte": datetime.fromisoformat(query["fromDate"]).replace(tzinfo=timezone.utc)}
        if query.get("toDate"):
            match["startDate"] = {"$lte": datetime.fromisoformat(query["toDate"]).replace(hour=23, minute=59, second=59, tzinfo=timezone.utc)}
    return list(database.academic_periods.find(match, {"visitsRequired": 1, "startDate": 1, "endDate": 1}))


def compute_analytics(database, match, query, unit_filter, is_demo):
    language = language_code(query.get("uiLanguage"))
    units_query = unit_filter
    if query.get("departmentId"):
        if not ObjectId.is_valid(query["departmentId"]):
            raise HTTPException(422, "Invalid departmentId")
        selected = ObjectId(query["departmentId"])
        units_query = {"$and": [unit_filter, {"$or": [{"_id": selected}, {"parentId": selected}]}]}
    units = list(database.departments.find(units_query, {"name": 1, "parentId": 1, "type": 1}))
    unit_by_id = {unit["_id"]: unit for unit in units}
    all_units = {unit["_id"]: unit for unit in database.departments.find({"isDemo": is_demo}, {"name": 1})}
    people = {user["_id"]: user for user in database.users.find({"isDemo": is_demo},
              {"fullName": 1, "departmentId": 1, "roles": 1, "isActive": 1, "profileComplete": 1})}
    scoped = bool(query.get("departmentId") or len(unit_filter) > 1)
    conditions = [match]
    if scoped:
        ids = [uid for uid, user in people.items() if user.get("departmentId") in unit_by_id]
        conditions.append({"observedTeacherId": {"$in": ids}})
    if query.get("search"):
        regex = re.escape(query["search"][:100])
        matching = [uid for uid,user in people.items() if re.search(regex, user.get("fullName", ""), re.IGNORECASE)]
        conditions.append({"$or": [{"number": {"$regex": regex, "$options": "i"}},
                                   {"lessonTopic": {"$regex": regex, "$options": "i"}},
                                   {"observerId": {"$in": matching}}, {"observedTeacherId": {"$in": matching}}]})
    pipeline = [{"$match": {"$and": conditions}}, {"$project": {
        "number": 1, "lessonTopic": 1, "status": 1, "approvalMode": 1, "signatureCount": {"$size": {"$ifNull": ["$signatures", []]}},
        "observationDate": 1, "conclusion": 1, "engagement": 1, "scores": 1, "activities": 1,
        "practiceElements": 1, "observerId": 1, "observedTeacherId": 1, "deadline": 1, "submittedAt": 1, "confirmedAt": 1}}]
    confirmed_match = {"status": "confirmed"}
    if not is_demo:
        confirmed_match.update({"approvalMode": "corporate", "signatureCount": 2})
    confirmed = {"$match": confirmed_match}
    now = datetime.now(timezone.utc)
    facets = {
        "statuses": [{"$group": {"_id": "$status", "count": {"$sum": 1}}}],
        "confirmedVerified": [confirmed, {"$count": "count"}],
        "months": [confirmed, {"$match": {"observationDate": {"$type": "date"}}},
                   {"$group": {"_id": {"$dateToString": {"format": "%Y-%m", "date": "$observationDate"}}, "count": {"$sum": 1}}},
                   {"$sort": {"_id": 1}}],
        "departments": [confirmed, {"$group": {"_id": "$observedTeacherId", "count": {"$sum": 1}}}],
        "scores": [confirmed, {"$project": {"scores": {"$objectToArray": {"$ifNull": ["$scores", {}]}}}},
                   {"$unwind": "$scores"}, {"$match": {"scores.k": {"$in": CODES}, "scores.v": {"$in": [0, 1, 2, 3]}}},
                   {"$group": {"_id": {"code": "$scores.k", "score": "$scores.v"}, "count": {"$sum": 1}}}],
        "conclusions": [confirmed, {"$group": {"_id": "$conclusion", "count": {"$sum": 1}}}],
        "engagement": [confirmed, {"$group": {"_id": "$engagement", "count": {"$sum": 1}}}],
        "activities": [confirmed, {"$unwind": "$activities"}, {"$group": {"_id": "$activities", "count": {"$sum": 1}}}],
        "practice": [confirmed, {"$unwind": "$practiceElements"}, {"$group": {"_id": "$practiceElements", "count": {"$sum": 1}}}],
        "visited": [confirmed, {"$group": {"_id": "$observedTeacherId", "count": {"$sum": 1}}}],
        "observers": [confirmed, {"$group": {"_id": "$observerId", "count": {"$sum": 1}}}],
        "matrix": [confirmed, {"$group": {"_id": {"observerId": "$observerId", "teacherId": "$observedTeacherId"},
                    "count": {"$sum": 1}}}],
        "followups": [confirmed, {"$match": {"conclusion": {"$in": ["C3", "C4"]}}},
                      {"$project": {"number": 1, "lessonTopic": 1, "conclusion": 1, "observationDate": 1,
                                    "observedTeacherId": 1, "observerId": 1}},
                      {"$sort": {"observationDate": -1}}],
        "overdue": [{"$match": {"status": "pending", "deadline": {"$type": "date", "$lt": now}}}, {"$count": "count"}],
        "durations": [confirmed, {"$match": {"submittedAt": {"$type": "date"}, "confirmedAt": {"$type": "date"}}},
                      {"$group": {"_id": None, "averageHours": {"$avg": {"$divide": [{"$subtract": ["$confirmedAt", "$submittedAt"]}, 3600000]}}}}],
    }
    result = next(database.observations.aggregate(pipeline + [{"$facet": facets}]))
    counts = count_rows(result["statuses"])
    confirmed_count = result["confirmedVerified"][0]["count"] if result["confirmedVerified"] else 0
    overdue_count = result["overdue"][0]["count"] if result["overdue"] else 0
    pending_count = counts.get("pending", 0)
    average_hours = round(result["durations"][0]["averageHours"], 2) if result["durations"] else None

    def name_for(identifier):
        return people.get(identifier, {}).get("fullName", "—")
    def department_for(identifier):
        return people.get(identifier, {}).get("departmentId")
    grouped_departments = Counter()
    for item in result["departments"]:
        grouped_departments[department_for(item["_id"])] += item["count"]
    result["departments"] = [{"_id": identifier, "name": all_units.get(identifier, {}).get("name", {}).get(language, translate("Не указано", language)),
                              "count": count} for identifier, count in grouped_departments.items()]
    for row in [*result["observers"], *result["visited"]]:
        row["name"] = name_for(row["_id"])
    for row in result["matrix"]:
        row["observer"] = name_for(row["_id"]["observerId"])
        row["teacher"] = name_for(row["_id"]["teacherId"])
    for row in result["followups"]:
        row["teacher"] = name_for(row["observedTeacherId"])
        row["observer"] = name_for(row["observerId"])
        row["department"] = all_units.get(department_for(row["observedTeacherId"]), {}).get("name", {}).get(language, translate("Не указано", language))
    teachers = sorted([user for user in people.values() if user.get("isActive") and "teacher" in user.get("roles", [])
                       and (is_demo or user.get("profileComplete")) and (not scoped or department_for(user["_id"]) in unit_by_id)],
                      key=lambda user:user["fullName"])
    teacher_names = distinct_names({user["_id"]: user["fullName"] for user in teachers})
    observed_counts = count_rows(result["visited"])
    observer_counts = count_rows(result["observers"])
    periods = report_periods(database, query, is_demo)
    norm = sum(period.get("visitsRequired", 0) for period in periods)
    month_counts = count_rows(result["months"])
    for period in periods:
        start = period.get("startDate")
        end = period.get("endDate")
        if not start or not end:
            continue
        if query.get("fromDate"):
            start = max(start, datetime.fromisoformat(query["fromDate"]).replace(tzinfo=timezone.utc))
        if query.get("toDate"):
            end = min(end, datetime.fromisoformat(query["toDate"]).replace(tzinfo=timezone.utc))
        for index in range(start.year * 12 + start.month - 1, end.year * 12 + end.month):
            year, month = divmod(index, 12)
            month_counts.setdefault(f"{year:04d}-{month+1:02d}", 0)
    department_counts = {row["_id"]: (row.get("name") or "Не указано", row["count"]) for row in result["departments"]}
    for unit in units:
        department_counts.setdefault(unit["_id"], (unit["name"][language], 0))
    plan = [(teacher_names[user["_id"]], observer_counts.get(user["_id"], 0),
             observed_counts.get(user["_id"], 0), norm) for user in teachers]
    selected_teacher = ObjectId(query["observedTeacherId"]) if query.get("observedTeacherId") else None
    coverage_teachers = [user for user in teachers if selected_teacher is None or user["_id"] == selected_teacher]
    covered_count = sum(observed_counts.get(user["_id"], 0) > 0 for user in coverage_teachers)
    coverage_percent = percent(covered_count, len(coverage_teachers))
    unit_coverage = defaultdict(lambda: [0, 0])
    for user in coverage_teachers:
        unit_id = user.get("departmentId")
        group_ids = [unit_id]
        unit = unit_by_id.get(unit_id)
        if unit and unit.get("parentId") in unit_by_id:
            group_ids.append(unit["parentId"])
        for identifier in group_ids:
            unit_coverage[identifier][0] += 1
            unit_coverage[identifier][1] += int(observed_counts.get(user["_id"], 0) > 0)
    for unit in units:
        unit_coverage.setdefault(unit["_id"], [0, 0])
    coverage = [(unit_by_id[identifier]["name"][language] if identifier in unit_by_id else "Подразделение не указано",
                 percent(covered, total)) for identifier, (total, covered) in unit_coverage.items()]
    coverage.sort(key=lambda row: row[0])

    distribution = defaultdict(Counter)
    overall_distribution = Counter()
    for group in result["scores"]:
        code, value = group["_id"]["code"], group["_id"]["score"]
        distribution[code][value] += group["count"]
        overall_distribution[value] += group["count"]
    criteria = [{"_id": code, "average": average(distribution[code]), "count": sum(distribution[code].values())} for code in CODES]
    sections = []
    for prefix, label in SECTION_LABELS.items():
        combined = Counter()
        for code in CODES:
            if code.startswith(prefix):
                combined.update(distribution[code])
        sections.append({"section": label, "average": average(combined)})
    weak = sorted([entry for entry in criteria if entry["average"] is not None], key=lambda entry: (entry["average"], entry["_id"]))[:5]

    template = current_template(database, is_demo) or {}
    option_labels = {}
    criterion_labels = {}
    for section in template.get("sections", []):
        for field in section["fields"]:
            if field["code"] in CODES:
                criterion_labels[field["code"]] = field["label"][language]
            if field.get("options"):
                option_labels[field["code"]] = {entry["code"]: entry["label"][language] for entry in field["options"]}
    conclusion_labels = option_labels.get("conclusion", {})
    conclusions = count_rows(result["conclusions"])
    engagement = count_rows(result["engagement"])
    def option_rows(field, result_key):
        values = count_rows(result[result_key])
        labels = option_labels.get(field, {})
        return [(labels.get(code, code), values.get(code, 0)) for code in dict.fromkeys([*labels, *values])]
    charts = [
        chart("months", "Посещения по месяцам", ["Месяц", "Посещения"], sorted(month_counts.items())),
        chart("departments", "Посещения по подразделениям", ["Подразделение", "Посещения"], sorted(department_counts.values())),
        chart("plan", "Выполнение нормы посещений", ["Преподаватель", "Провёл", "Получил", "Норма"], plan, wide=True),
        chart("planCompletion", "Выполнение нормы в процентах", ["Преподаватель", "Провёл, %", "Получил, %"],
              [(name, percent(conducted, required), percent(received, required)) for name, conducted, received, required in plan], unit="%", maximum=100, wide=True),
        chart("coverage", "Охват преподавателей по подразделениям", ["Подразделение", "Охват, %"], coverage, unit="%", maximum=100),
        chart("sections", "Средний балл по разделам", ["Раздел", "Средний балл"], [(row["section"], row["average"]) for row in sections], maximum=3),
        chart("criteria", "Средние оценки по 16 критериям", ["Критерий", "Средний балл"], [(row["_id"], row["average"]) for row in criteria], maximum=3, wide=True),
        chart("distribution", "Распределение оценок 0–3", ["Оценка", "Количество"], [(str(score), overall_distribution[score]) for score in range(4)]),
        chart("criterionDistribution", "Распределение оценок по критериям", ["Критерий", "0", "1", "2", "3"],
              [(code, *[distribution[code][score] for score in range(4)]) for code in CODES], wide=True),
        chart("weakCriteria", "Наиболее слабые критерии", ["Критерий", "Средний балл"], [(row["_id"] + " · " + criterion_labels.get(row["_id"], ""), row["average"]) for row in weak], maximum=3),
        chart("conclusions", "Итоговые заключения", ["Заключение", "Количество"], [(code + " · " + conclusion_labels.get(code, ""), conclusions.get(code, 0)) for code in ("C1", "C2", "C3", "C4")]),
        chart("engagement", "Вовлечённость студентов", ["Уровень", "Количество"], [(label, engagement.get(code, 0)) for code, label in ENGAGEMENT_LABELS.items()]),
        chart("activities", "Виды учебной деятельности", ["Вид деятельности", "Частота"], option_rows("activities", "activities")),
        chart("practice", "Элементы практики и исследований", ["Элемент", "Частота"], option_rows("practiceElements", "practice")),
        chart("statuses", "Статусы всех листов", ["Статус", "Количество"], [(label, counts.get(code, 0)) for code, label in STATUS_LABELS.items()]),
        chart("approvalStatus", "Сроки согласования", ["Состояние", "Количество"], [("В сроке", max(0, pending_count-overdue_count)), ("Просрочено", overdue_count)]),
        chart("approvalDuration", "Среднее время согласования", ["Показатель", "Часы"], [("От отправки до подтверждения", average_hours)], unit=" ч."),
    ]
    for item in charts:
        item["language"] = language
        item["title"] = translate(item["title"], language)
        item["columns"] = [translate(label, language) for label in item["columns"]]
        if item["unit"].strip() == "ч.":
            item["unit"] = " " + translate("ч.", language)
        if item["id"] in ("sections", "engagement", "statuses", "approvalStatus", "approvalDuration", "coverage", "departments"):
            item["rows"] = [[translate(row[0], language), *row[1:]] for row in item["rows"]]
    observer_people = {user["_id"]: user["fullName"] for user in teachers}
    teacher_people = dict(observer_people)
    for row in result["matrix"]:
        observer_people[row["_id"]["observerId"]] = row.get("observer") or "—"
        teacher_people[row["_id"]["teacherId"]] = row.get("teacher") or "—"
    observer_labels, teacher_labels = distinct_names(observer_people), distinct_names(teacher_people)
    matrix = {"language": language, "rows": [{"id": str(key), "label": label} for key, label in sorted(observer_labels.items(), key=lambda item: item[1])],
              "columns": [{"id": str(key), "label": label} for key, label in sorted(teacher_labels.items(), key=lambda item: item[1])],
              "cells": [{"rowId": str(row["_id"]["observerId"]), "columnId": str(row["_id"]["teacherId"]), "count": row["count"]}
                        for row in result["matrix"]]}
    # Keep existing summary fields available to callers of the earlier API.
    result.update({"confirmedCount": confirmed_count, "totalCount": sum(counts.values()), "pendingCount": pending_count,
                   "overdueCount": overdue_count, "averageHours": average_hours, "visitsRequired": norm,
                   "criteria": [entry for entry in criteria if entry["count"]], "sectionAverages": sections,
                   "coveragePercent": coverage_percent, "coveredTeachers": covered_count, "eligibleTeachers": len(coverage_teachers),
                   "planPercent": percent(sum(row[1] for row in plan), len(plan)*norm),
                   "charts": charts, "matrixView": matrix, "uiLanguage": language})
    return result
