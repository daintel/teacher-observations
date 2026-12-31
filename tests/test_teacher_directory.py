"""Integration checks: set TEST_MONGO_URI to use an isolated temporary database."""
import os
from pathlib import Path
import sys
import unittest
from uuid import uuid4
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bson import ObjectId
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pymongo import MongoClient
from teacher_directory import directory
import main


@unittest.skipUnless(os.getenv('TEST_MONGO_URI'), 'Set TEST_MONGO_URI for real MongoDB integration checks')
class TeacherDirectoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = MongoClient(os.environ['TEST_MONGO_URI'], serverSelectionTimeoutMS=3000)
        cls.database = cls.client['teacher_directory_test_' + uuid4().hex]

    @classmethod
    def tearDownClass(cls):
        cls.client.drop_database(cls.database.name)
        cls.client.close()

    def setUp(self):
        for name in self.database.list_collection_names():
            self.database[name].delete_many({})
        self.s1,self.s2,self.d1,self.d2,self.period,self.other_period,self.a,self.b = [ObjectId() for _ in range(8)]
        self.database.departments.insert_many([
            {'_id':self.s1,'type':'school','isDemo':False},
            {'_id':self.s2,'type':'school','isDemo':False},
            {'_id':self.d1,'type':'department','parentId':self.s1,'isDemo':False},
            {'_id':self.d2,'type':'department','parentId':self.s2,'isDemo':False},
        ])
        self.database.academic_periods.insert_many([{'_id':self.period,'isDemo':False},{'_id':self.other_period,'isDemo':False}])
        base = dict(isDemo=False,isActive=True,profileComplete=True,roles=['teacher'])
        self.database.users.insert_many([
            {**base,'_id':self.a,'fullName':'Әлия Үлгі','departmentId':self.d1,'email':'not-for-response@example.test','iinEncrypted':b'private'},
            {**base,'_id':self.b,'fullName':'Dana Example','departmentId':self.s2},
            {**base,'fullName':'Inactive','isActive':False},
            {**base,'fullName':'Incomplete','profileComplete':False},
            {**base,'fullName':'No teacher role','roles':['admin']},
            {**base,'fullName':'Demo account','isDemo':True},
        ])
        visit = dict(observedTeacherId=self.a,academicPeriodId=self.period,isDemo=False,
                     status='confirmed',approvalMode='corporate',signatures=[{},{}])
        self.database.observations.insert_many([
            visit, {**visit,'status':'draft'}, {**visit,'status':'pending'},
            {**visit,'status':'returned'}, {**visit,'status':'recalled'},
            {**visit,'academicPeriodId':self.other_period},
            {**visit,'signatures':[{}]}, {**visit,'isDemo':True},
            {**visit,'approvalMode':'demo'},
        ])

    def test_visit_counts_filter_period_status_signatures_and_environment(self):
        teachers = directory(self.database,False,period_id=str(self.period))
        self.assertEqual({item['_id']:item['receivedVisits'] for item in teachers},{self.a:1,self.b:0})
        self.assertEqual(set(teachers[0]) & {'email','iinEncrypted'},set())
        self.assertTrue(all('receivedVisits' not in item for item in directory(self.database,False)))

    def test_school_department_and_literal_name_search(self):
        self.assertEqual([item['_id'] for item in directory(self.database,False,school_id=str(self.s1))],[self.a])
        self.assertEqual([item['_id'] for item in directory(self.database,False,department_id=str(self.d1),search='ҮЛГІ')],[self.a])
        self.assertEqual(directory(self.database,False,school_id=str(self.s1),department_id=str(self.d2)),[])
        self.assertEqual(directory(self.database,False,search='.*'),[])

    def test_wrong_environment_period_and_missing_school_are_rejected(self):
        demo_period=ObjectId()
        self.database.academic_periods.insert_one({'_id':demo_period,'isDemo':True})
        with self.assertRaises(HTTPException) as caught:
            directory(self.database,False,period_id=str(demo_period))
        self.assertEqual(caught.exception.status_code,404)
        with self.assertRaises(HTTPException):
            directory(self.database,False,school_id=str(ObjectId()))

    def test_http_response_encodes_ids_and_validates_parameters(self):
        previous = getattr(main.app.state,'database',None)
        main.app.state.database=self.database
        try:
            with patch.object(main,'workspace_user',return_value={'roles':['teacher']}), patch.object(main,'LOCAL',False):
                client=TestClient(main.app)
                response=client.get('/api/teachers',params={'academicPeriodId':str(self.period),'schoolId':str(self.s1)})
                self.assertEqual(response.status_code,200,response.text)
                self.assertEqual(response.json()[0]['_id'],str(self.a))
                self.assertEqual(response.json()[0]['receivedVisits'],1)
                self.assertEqual(client.get('/api/teachers?academicPeriodId=invalid').status_code,422)
                self.assertEqual(client.get('/api/teachers',params={'search':'a'*121}).status_code,422)
            self.assertEqual(TestClient(main.app).get('/api/teachers').status_code,401)
        finally:
            main.app.state.database=previous


if __name__=='__main__':
    unittest.main()
