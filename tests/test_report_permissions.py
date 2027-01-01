"""Real MongoDB permission checks in a disposable database; no production data used."""
from datetime import datetime, timedelta, timezone
import hashlib
from io import BytesIO
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bson import Binary, ObjectId
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from openpyxl import Workbook
from pymongo import MongoClient
from reportlab.pdfgen.canvas import Canvas
from starlette.middleware.sessions import SessionMiddleware
import auth_api
import report_api


@unittest.skipUnless(os.getenv('TEST_MONGO_URI'), 'Set TEST_MONGO_URI for report access integration checks')
class ReportPermissionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mongo = MongoClient(os.environ['TEST_MONGO_URI'], serverSelectionTimeoutMS=3000)
        cls.database = cls.mongo['report_access_test_' + uuid4().hex]

    @classmethod
    def tearDownClass(cls):
        cls.mongo.drop_database(cls.database.name)
        cls.mongo.close()

    def setUp(self):
        for name in self.database.list_collection_names():
            self.database[name].delete_many({})
        for module in (auth_api, report_api):
            environment = patch.object(module, 'LOCAL', False)
            environment.start()
            self.addCleanup(environment.stop)
        self.s1, self.s2, self.d1, self.d2, self.d3, self.period = [ObjectId() for _ in range(6)]
        self.database.departments.insert_many([
            {'_id': self.s1, 'type': 'school', 'isDemo': False, 'name': {'RU': 'School A'}},
            {'_id': self.s2, 'type': 'school', 'isDemo': False, 'name': {'RU': 'School B'}},
            {'_id': self.d1, 'parentId': self.s1, 'type': 'department', 'isDemo': False, 'name': {'RU': 'Department A'}},
            {'_id': self.d2, 'parentId': self.s1, 'type': 'department', 'isDemo': False, 'name': {'RU': 'Department B'}},
            {'_id': self.d3, 'parentId': self.s2, 'type': 'department', 'isDemo': False, 'name': {'RU': 'Department C'}},
        ])
        self.now = datetime.now(timezone.utc)
        self.database.academic_periods.insert_one({
            '_id': self.period, 'isDemo': False, 'academicYear': '2026-2027', 'periodType': 'trimester',
            'periodNumber': 2, 'visitsRequired': 2, 'startDate': self.now, 'endDate': self.now + timedelta(days=60),
        })
        self.people = {}
        for name, roles, unit in [
            ('admin', ['admin'], None), ('school', ['head_of_school'], self.s1),
            ('department', ['head_of_department'], self.d1), ('teacher', ['teacher'], self.d1),
            ('no_unit', ['head_of_school'], None), ('wrong_unit_type', ['head_of_school'], self.d1),
            ('incomplete', ['head_of_department'], self.d1), ('inactive', ['head_of_department'], self.d1),
            ('demo', ['head_of_school'], self.s1),
        ]:
            user = {'_id': ObjectId(), 'roles': roles, 'departmentId': unit, 'fullName': 'Test ' + name,
                    'isDemo': name == 'demo', 'isActive': name != 'inactive', 'profileComplete': name != 'incomplete'}
            self.database.users.insert_one(user)
            self.people[name] = user['_id']
        pdf = BytesIO()
        canvas = Canvas(pdf)
        canvas.drawString(20, 20, 'Synthetic unit report for permission tests')
        canvas.save()
        xlsx = BytesIO()
        workbook = Workbook()
        workbook.active.append(['Synthetic report'])
        workbook.save(xlsx)
        self.files = {'pdf': pdf.getvalue(), 'xlsx': xlsx.getvalue()}
        self.reports = {}
        for index, (name, unit) in enumerate([
            ('school', self.s1), ('department', self.d1), ('sibling', self.d2),
            ('other_school', self.s2), ('other_department', self.d3), ('university', None),
            ('missing_scope', None), ('demo', self.d1), ('queued', self.d1),
        ]):
            report = {'_id': ObjectId(), 'createdBy': self.people['admin'], 'authorName': 'Test administrator',
                      'createdAt': self.now + timedelta(seconds=index), 'isDemo': name == 'demo',
                      'status': 'queued' if name == 'queued' else 'ready', 'createdIP': 'private IP',
                      'runToken': 'private worker token', 'auditOutbox': [], 'notificationSent': False,
                      'parameters': {'academicYear': '2026-2027', 'academicPeriodId': self.period,
                                     'periodType': 'trimester', 'periodNumber': 2, 'language': 'RU',
                                     'departmentId': unit},
                      'fileHashes': {kind: hashlib.sha256(data).hexdigest() for kind, data in self.files.items()},
                      **{kind: Binary(data) for kind, data in self.files.items()}}
            if name == 'missing_scope':
                del report['parameters']['departmentId']
            self.database.reports.insert_one(report)
            self.reports[name] = report['_id']
        application = FastAPI()
        application.state.database = self.database
        application.add_middleware(SessionMiddleware, secret_key='test-only-session-cookie-secret')
        application.include_router(report_api.router)

        # This login route exists only in this test application, never in main.app.
        @application.post('/__test_session/{identity}')
        def login(request: Request, identity: str):
            request.session['user_id'] = identity
            return {'ok': True}

        self.api = TestClient(application)
        self.addCleanup(self.api.close)

    def login(self, name):
        self.assertEqual(self.api.post('/__test_session/' + str(self.people[name])).status_code, 200)

    def path(self, name, kind=None):
        base = '/api/admin/reports/' + str(self.reports[name])
        return base + '/files/' + kind if kind else base

    def assert_visible(self, expected):
        response = self.api.get('/api/admin/reports')
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data['total'], len(expected))
        self.assertEqual({row['_id'] for row in data['items']}, {str(self.reports[name]) for name in expected})
        return data

    def test_school_head_sees_own_school_and_child_departments_only(self):
        self.login('school')
        data = self.assert_visible(['school', 'department', 'sibling', 'queued'])
        for row in data['items']:
            self.assertFalse(set(row) & {'pdf', 'xlsx', 'files', 'createdIP', 'runToken', 'auditOutbox'})
        page = self.api.get('/api/admin/reports?limit=1&offset=1').json()
        self.assertEqual(page['total'], 4)
        self.assertEqual(len(page['items']), 1)
        for name in ('other_school', 'other_department', 'university', 'missing_scope', 'demo'):
            self.assertEqual(self.api.get(self.path(name)).status_code, 404)
            for kind in ('pdf', 'xlsx'):
                with patch.object(report_api, 'read_file', side_effect=AssertionError('Forbidden file must not be loaded')):
                    self.assertEqual(self.api.get(self.path(name, kind)).status_code, 404)

    def test_department_head_cannot_read_parent_school_or_sibling_reports(self):
        self.login('department')
        self.assert_visible(['department', 'queued'])
        for name in ('school', 'sibling', 'other_department', 'other_school', 'university', 'missing_scope', 'demo'):
            self.assertEqual(self.api.get(self.path(name)).status_code, 404)
            for kind in ('pdf', 'xlsx'):
                self.assertEqual(self.api.get(self.path(name, kind)).status_code, 404)
        result = self.api.get('/api/admin/reports?departmentId=' + str(self.s2) + '&isDemo=true').json()
        self.assertEqual(result['total'], 2)

    def test_authorized_files_have_original_bytes_and_download_audit(self):
        for role, name in [('school', 'school'), ('school', 'department'), ('department', 'department')]:
            self.login(role)
            for kind, expected in self.files.items():
                response = self.api.get(self.path(name, kind))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.content, expected)
                self.assertEqual(response.headers['cache-control'], 'no-store')
                self.assertTrue(self.database.audit_logs.find_one({
                    'actorId': self.people[role], 'objectId': self.reports[name],
                    'action': 'download_report', 'details.format': kind,
                }))
        self.assertEqual(self.api.get(self.path('queued', 'pdf')).status_code, 404)

    def test_leaders_cannot_create_reports_and_admin_can(self):
        payload = {'academicPeriodId': str(self.period), 'departmentId': str(self.d1), 'language': 'RU'}
        before = self.database.reports.count_documents({})
        for role in ('school', 'department'):
            self.login(role)
            self.assertEqual(self.api.post('/api/admin/reports', json=payload).status_code, 403)
        self.assertEqual(self.database.reports.count_documents({}), before)
        self.login('admin')
        self.assert_visible([name for name in self.reports if name != 'demo'])
        self.assertEqual(self.api.get(self.path('university', 'pdf')).status_code, 200)
        created = self.api.post('/api/admin/reports', json=payload)
        self.assertEqual(created.status_code, 202, created.text)
        self.assertEqual(created.json()['parameters']['departmentId'], str(self.d1))

    def test_missing_role_unit_incomplete_and_inactive_accounts_are_rejected(self):
        self.assertEqual(self.api.get('/api/admin/reports').status_code, 401)
        for name, status in [('teacher', 403), ('no_unit', 403), ('wrong_unit_type', 403), ('incomplete', 403), ('inactive', 401)]:
            self.login(name)
            self.assertEqual(self.api.get('/api/admin/reports').status_code, status, name)
            self.assertEqual(self.api.get(self.path('department', 'pdf')).status_code, status, name)

    def test_scope_updates_immediately_when_unit_role_or_hierarchy_changes(self):
        self.login('department')
        self.assertEqual(self.api.get(self.path('department', 'pdf')).status_code, 200)
        self.database.users.update_one({'_id': self.people['department']}, {'$set': {'departmentId': self.d2}})
        self.assertEqual(self.api.get(self.path('department', 'pdf')).status_code, 404)
        self.assertEqual(self.api.get(self.path('sibling', 'pdf')).status_code, 200)
        self.database.users.update_one({'_id': self.people['department']}, {'$set': {'roles': ['teacher']}})
        self.assertEqual(self.api.get(self.path('sibling', 'pdf')).status_code, 403)
        self.login('school')
        self.database.departments.update_one({'_id': self.d2}, {'$set': {'parentId': self.s2}})
        self.assertEqual(self.api.get(self.path('sibling', 'pdf')).status_code, 404)

    def test_demo_and_corporate_reports_remain_separate(self):
        with patch.object(auth_api, 'LOCAL', True), patch.object(report_api, 'LOCAL', True):
            self.login('demo')
            # Add a school in the same environment as this synthetic demo user.
            demo_school = ObjectId()
            self.database.departments.insert_one({'_id': demo_school, 'isDemo': True, 'type': 'school'})
            self.database.users.update_one({'_id': self.people['demo']}, {'$set': {'departmentId': demo_school}})
            self.database.reports.update_one({'_id': self.reports['demo']}, {'$set': {'parameters.departmentId': demo_school}})
            self.assert_visible(['demo'])
            self.assertEqual(self.api.get(self.path('department', 'pdf')).status_code, 404)

    def test_file_integrity_check_is_still_enforced(self):
        self.login('department')
        self.database.reports.update_one({'_id': self.reports['department']}, {'$set': {'pdf': Binary(b'tampered')}})
        self.assertEqual(self.api.get(self.path('department', 'pdf')).status_code, 409)


if __name__ == '__main__':
    unittest.main()
