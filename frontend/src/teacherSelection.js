export function defaultPeriodId(periods, now = new Date()) {
  const today = [now.getFullYear(), String(now.getMonth() + 1).padStart(2, '0'), String(now.getDate()).padStart(2, '0')].join('-');
  return (periods.find(period => period.startDate.slice(0, 10) <= today && today <= period.endDate.slice(0, 10))
    ?? periods[0])?._id ?? '';
}

export function filterColleagues(teachers, departments, observerId, search, schoolId, departmentId) {
  const words = search.normalize('NFKC').trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
  const units = new Map(departments.map(unit => [unit._id, unit]));
  return teachers.filter(teacher => {
    if (teacher._id === observerId) return false;
    const unit = units.get(teacher.departmentId);
    const teacherSchool = unit?.parentId || unit?._id;
    return (!schoolId || teacherSchool === schoolId)
      && (!departmentId || teacher.departmentId === departmentId)
      && words.every(word => teacher.fullName.normalize('NFKC').toLocaleLowerCase().includes(word));
  });
}
