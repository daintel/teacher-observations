const projectDb = db.getSiblingDB(process.env.MONGO_DATABASE || 'teacher_observations');
const fs = require('fs');

const objectId = { bsonType: 'objectId' };
const text = { bsonType: 'string' };
const date = { bsonType: 'date' };
const integer = { bsonType: ['int', 'long'] };
const flag = { bsonType: 'bool' };
const nullableObjectId = { bsonType: ['objectId', 'null'] };
const translatedText = {
    bsonType: 'object',
    required: ['RU', 'KZ', 'EN'],
    properties: { RU: text, KZ: text, EN: text },
};
const textList = { bsonType: 'array', items: text, maxItems: 3 };
const dates = { createdAt: date, updatedAt: date };

const scoreCodes = ['P1', 'P2', 'P3', 'P4', 'P5', 'M1', 'M2', 'M3', 'M4', 'M5', 'M6', 'M7', 'M8', 'E1', 'E2', 'E3'];
const scoreProperties = Object.fromEntries(scoreCodes.map(code => [code, {
    ...integer, minimum: 0, maximum: 3,
}]));

const schemas = {
    departments: {
        required: ['code', 'type', 'name', 'parentId'],
        properties: {
            code: text,
            type: { enum: ['school', 'department'] },
            name: translatedText,
            parentId: nullableObjectId,
            isDemo: flag,
            ...dates,
        },
    },
    academic_periods: {
        required: ['academicYear', 'periodType', 'periodNumber', 'startDate', 'endDate', 'visitsRequired'],
        properties: {
            academicYear: { ...text, pattern: '^[0-9]{4}-[0-9]{4}$' },
            periodType: { enum: ['semester', 'trimester'] },
            periodNumber: { ...integer, minimum: 1, maximum: 3 },
            semester: { ...integer, minimum: 1, maximum: 2 },
            startDate: date,
            endDate: date,
            visitsRequired: { ...integer, minimum: 0 },
            isDemo: flag,
            ...dates,
        },
    },
    templates: {
        required: ['key', 'version', 'status', 'languages', 'title', 'ratingScale', 'sections'],
        properties: {
            key: text,
            version: { ...integer, minimum: 1 },
            status: { enum: ['draft', 'published', 'archived'] },
            languages: { bsonType: 'array', minItems: 3, maxItems: 3, uniqueItems: true, items: { enum: ['RU', 'KZ', 'EN'] } },
            title: translatedText,
            ratingScale: { bsonType: 'array', minItems: 4, maxItems: 4 },
            sections: { bsonType: 'array', minItems: 9, maxItems: 9 },
            ...dates,
        },
    },
    users: {
        required: ['oidcSub', 'email', 'fullName', 'roles', 'isActive'],
        properties: {
            oidcSub: text,
            email: text,
            fullName: text,
            departmentId: nullableObjectId,
            position: text,
            iinEncrypted: { bsonType: ['binData', 'null'] },
            roles: {
                bsonType: 'array', minItems: 1, uniqueItems: true,
                items: { enum: ['teacher', 'head_of_school', 'head_of_department', 'admin'] },
            },
            isActive: flag,
            profileComplete: flag,
            lastLoginAt: { bsonType: ['date', 'null'] },
            isDemo: flag,
            ...dates,
        },
    },
    observations: {
        required: ['number', 'observerId', 'observedTeacherId', 'academicPeriodId', 'templateId', 'language', 'status', 'createdAt', 'updatedAt'],
        properties: {
            number: text,
            observerId: objectId,
            observedTeacherId: objectId,
            academicPeriodId: objectId,
            templateId: objectId,
            language: { enum: ['RU', 'KZ', 'EN'] },
            status: { enum: ['draft', 'pending', 'returned', 'recalled', 'confirmed'] },
            observationDate: date,
            discipline: text,
            group: text,
            lessonTopic: text,
            students: {
                bsonType: 'object',
                properties: {
                    enrolled: { ...integer, minimum: 0 },
                    present: { ...integer, minimum: 0 },
                },
            },
            lessonType: { enum: ['lecture', 'practical', 'laboratory'] },
            room: text,
            lessonTime: { bsonType: 'object', properties: { start: text, end: text } },
            purpose: text,
            visitType: { enum: ['scheduled', 'follow_up', 'after_comments', 'other'] },
            visitTypeOther: text,
            scores: { bsonType: 'object', additionalProperties: false, properties: scoreProperties },
            engagement: { enum: ['low', 'moderate', 'active', 'high'] },
            activities: { bsonType: 'array', uniqueItems: true, items: { enum: ['individual', 'pair', 'group', 'discussion', 'case', 'practical_lab', 'presentation', 'research', 'reflection', 'other'] } },
            activitiesOther: text,
            practiceElements: { bsonType: 'array', uniqueItems: true, items: { enum: ['real_cases', 'prof_tools', 'practical_tasks', 'industry_standards', 'research_question', 'data_analysis', 'evidence_reasoning'] } },
            strengths: textList,
            recommendations: textList,
            conclusion: { enum: ['C1', 'C2', 'C3', 'C4'] },
            observedTeacherComment: text,
            returnReason: text,
            deadline: { bsonType: ['date', 'null'] },
            isDemo: flag,
            ...dates,
        },
    },
};

if (projectDb.getCollectionNames().includes('academic_periods')) {
    projectDb.academic_periods.updateMany({ periodNumber: { $exists: false }, semester: { $exists: true } }, [{ $set: { periodType: { $ifNull: ['$periodType', 'semester'] }, periodNumber: '$semester' } }]);
}

for (const [name, schema] of Object.entries(schemas)) {
    const schemaValidator = { $jsonSchema: { bsonType: 'object', ...schema } };
    let validator = schemaValidator;
    if (name === 'observations') {
        validator = { $and: [schemaValidator, { $expr: { $ne: ['$observerId', '$observedTeacherId'] } }] };
    }
    if (name === 'academic_periods') {
        validator = { $and: [schemaValidator, { $expr: { $and: [{ $lte: ['$startDate', '$endDate'] }, { $or: [{ $eq: ['$periodType', 'trimester'] }, { $lte: ['$periodNumber', 2] }] }] } }] };
    }
    if (projectDb.getCollectionNames().includes(name)) {
        const result = projectDb.runCommand({ collMod: name, validator, validationLevel: 'strict', validationAction: 'error' });
        if (result.ok !== 1) {
            throw new Error(`Unable to configure ${name}: ${EJSON.stringify(result)}`);
        }
    } else {
        projectDb.createCollection(name, { validator });
    }
}

projectDb.departments.createIndex({ code: 1 }, { unique: true });
projectDb.departments.createIndex({ parentId: 1 });
projectDb.academic_periods.createIndex({ isDemo: 1, academicYear: 1, periodType: 1, periodNumber: 1 }, { unique: true, name: 'academic_period_by_type' });
for (const idx of projectDb.academic_periods.getIndexes()) {
    if (idx.unique && idx.key.semester === 1 && !idx.key.periodNumber) projectDb.academic_periods.dropIndex(idx.name);
}
projectDb.templates.createIndex({ key: 1, version: 1 }, { unique: true });
projectDb.users.createIndex({ oidcSub: 1 }, { unique: true });
projectDb.users.createIndex({ email: 1 }, { unique: true });
projectDb.users.createIndex({ departmentId: 1 });
projectDb.observations.createIndex({ number: 1 }, { unique: true });
projectDb.observations.createIndex({ observerId: 1, status: 1, createdAt: -1 });
projectDb.observations.createIndex({ observedTeacherId: 1, status: 1, createdAt: -1 });
projectDb.observations.createIndex({ academicPeriodId: 1, status: 1, observationDate: 1 });

const now = new Date();

function seedOne(collection, filter, document) {
    collection.updateOne(filter, { $setOnInsert: { ...document, createdAt: now, updatedAt: now } }, { upsert: true });
    return collection.findOne(filter)._id;
}

const template = JSON.parse(fs.readFileSync(process.env.TEMPLATE_FILE || 'scripts/template-v1.json', 'utf8'));
template.version = NumberInt(template.version);
for (const entry of template.ratingScale) {
    entry.value = NumberInt(entry.value);
}
const templateId = seedOne(projectDb.templates, { key: template.key, version: template.version }, template);

const schoolId = seedOne(projectDb.departments, { code: 'DEMO-SCHOOL' }, {
    code: 'DEMO-SCHOOL', type: 'school', parentId: null, isDemo: true,
    name: { RU: 'Демонстрационная школа ИТ', KZ: 'Демонстрациялық АТ мектебі', EN: 'Demo IT School' },
});

const departmentId = seedOne(projectDb.departments, { code: 'DEMO-DEPARTMENT' }, {
    code: 'DEMO-DEPARTMENT', type: 'department', parentId: schoolId, isDemo: true,
    name: { RU: 'Демонстрационная кафедра', KZ: 'Демонстрациялық кафедра', EN: 'Demo Department' },
});

const academicPeriodId = seedOne(projectDb.academic_periods, { academicYear: '2026-2027', periodType: 'semester', periodNumber: NumberInt(1), isDemo: true }, {
    academicYear: '2026-2027', periodType: 'semester', periodNumber: NumberInt(1), semester: NumberInt(1), isDemo: true,
    startDate: ISODate('2026-09-01T00:00:00Z'), endDate: ISODate('2026-12-31T00:00:00Z'), visitsRequired: NumberInt(2),
});

const commonTeacher = {
    departmentId, position: 'Преподаватель', roles: ['teacher'], isActive: true,
    iinEncrypted: null, profileComplete: false, lastLoginAt: null, isDemo: true,
};

const observerId = seedOne(projectDb.users, { oidcSub: 'demo-observer' }, {
    ...commonTeacher, oidcSub: 'demo-observer', email: 'observer@example.test', fullName: 'Демо Наблюдатель',
});

const observedTeacherId = seedOne(projectDb.users, { oidcSub: 'demo-teacher' }, {
    ...commonTeacher, oidcSub: 'demo-teacher', email: 'teacher@example.test', fullName: 'Демо Преподаватель',
});

for (const account of [
    { oidcSub: 'demo-admin', email: 'admin@example.test', fullName: 'Демо Администратор', role: 'admin', unit: null },
    { oidcSub: 'demo-head-department', email: 'head-department@example.test', fullName: 'Демо Заведующий кафедрой', role: 'head_of_department', unit: departmentId },
    { oidcSub: 'demo-head-school', email: 'head-school@example.test', fullName: 'Демо Руководитель школы', role: 'head_of_school', unit: schoolId },
]) {
    seedOne(projectDb.users, { oidcSub: account.oidcSub }, {
        ...commonTeacher, oidcSub: account.oidcSub, email: account.email, fullName: account.fullName,
        position: account.fullName, roles: [account.role], departmentId: account.unit,
    });
}

seedOne(projectDb.observations, { number: 'OBS-DEMO-0001' }, {
    number: 'OBS-DEMO-0001', observerId, observedTeacherId, academicPeriodId, templateId,
    language: 'RU', status: 'draft', isDemo: true,
    observationDate: ISODate('2026-12-10T00:00:00Z'), discipline: 'NoSQL Databases', group: 'DEMO-01',
    lessonTopic: 'Документная модель данных MongoDB', students: { enrolled: NumberInt(20), present: NumberInt(18) },
    lessonType: 'practical', room: 'Демо-аудитория', lessonTime: { start: '10:00', end: '10:50' },
    purpose: 'Демонстрация заполнения формы для взаимопосещения', visitType: 'scheduled',
    scores: Object.fromEntries(scoreCodes.map((code, index) => [code, NumberInt(index % 4 === 0 ? 2 : 3)])),
    engagement: 'high', activities: ['individual', 'practical_lab'], practiceElements: ['prof_tools', 'practical_tasks'],
    strengths: ['Понятное объяснение структуры документов.'],
    recommendations: ['Добавить больше практических примеров запросов.'], conclusion: 'C1', deadline: null,
});

printjson(Object.keys(schemas).map(name => ({ collection: name, documents: projectDb[name].countDocuments(), indexes: projectDb[name].getIndexes().length })));
