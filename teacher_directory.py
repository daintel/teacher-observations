"""Teacher directory and aggregate visit counts without exposing lesson contents."""
import re

from bson import ObjectId
from fastapi import HTTPException


def directory(database, is_demo, *, search="", school_id=None, department_id=None, period_id=None):
    match = {"isDemo": is_demo, "isActive": True, "roles": "teacher"}
    if not is_demo:
        match["profileComplete"] = True
    if search.strip():
        match["fullName"] = {"$regex": re.escape(search.strip()), "$options": "i"}
    if period_id:
        period_id = ObjectId(period_id)
        if not database.academic_periods.find_one({"_id": period_id, "isDemo": is_demo}, {"_id": 1}):
            raise HTTPException(404, "Academic period was not found")
    if school_id:
        school_id = ObjectId(school_id)
        if not database.departments.find_one({"_id": school_id, "isDemo": is_demo, "type": "school"}, {"_id": 1}):
            raise HTTPException(404, "School was not found")
        units = [school_id, *[item["_id"] for item in database.departments.find(
            {"parentId": school_id, "isDemo": is_demo, "type": "department"}, {"_id": 1})]]
        match["departmentId"] = {"$in": units}
    if department_id:
        department_id = ObjectId(department_id)
        unit = database.departments.find_one({"_id": department_id, "isDemo": is_demo, "type": "department"})
        if not unit:
            raise HTTPException(404, "Department was not found")
        if school_id and unit.get("parentId") != school_id:
            return []
        match["departmentId"] = department_id

    teachers = list(database.users.find(match, {"fullName": 1, "position": 1, "departmentId": 1}).sort("fullName", 1))
    if period_id:
        visits = {"isDemo": is_demo, "academicPeriodId": period_id, "status": "confirmed",
                  "observedTeacherId": {"$in": [teacher["_id"] for teacher in teachers]}}
        if not is_demo:
            visits.update({"approvalMode": "corporate", "signatures": {"$size": 2}})
        counts = {row["_id"]: row["count"] for row in database.observations.aggregate([
            {"$match": visits}, {"$group": {"_id": "$observedTeacherId", "count": {"$sum": 1}}}
        ])} if teachers else {}
        for teacher in teachers:
            teacher["receivedVisits"] = counts.get(teacher["_id"], 0)
    return teachers
