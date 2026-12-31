import test from 'node:test';
import assert from 'node:assert/strict';
import { filterColleagues, defaultPeriodId } from '../src/teacherSelection.js';

const departments = [
  {_id:'s1',parentId:null}, {_id:'d1',parentId:'s1'},
  {_id:'s2',parentId:null}, {_id:'d2',parentId:'s2'},
];
const teachers = [
  {_id:'self',fullName:'Азамат Наблюдатель',departmentId:'d1'},
  {_id:'a',fullName:'Әлия Үлгі',departmentId:'d1'},
  {_id:'b',fullName:'Мұрат Мысал',departmentId:'s1'},
  {_id:'c',fullName:'Dana Example',departmentId:'d2'},
];

test('new observation selects the current period including its last day', () => {
  const periods = [
    {_id:'past',startDate:'2026-01-01',endDate:'2026-04-30'},
    {_id:'current',startDate:'2026-09-01',endDate:'2026-12-31'},
  ];
  assert.equal(defaultPeriodId(periods,new Date(2026,11,31,22,59)), 'current');
  assert.equal(defaultPeriodId(periods,new Date(2027,1,1)), 'past');
  assert.equal(defaultPeriodId([],new Date(2026,11,31)), '');
});

test('teacher search supports Kazakh, case differences and extra spaces, and excludes self', () => {
  assert.deepEqual(filterColleagues(teachers,departments,'self','  ҮЛГІ  әлия ','','').map(t=>t._id), ['a']);
  assert.deepEqual(filterColleagues(teachers,departments,'self','наблюдатель','',''), []);
});

test('school includes both its departments and teachers assigned directly to it', () => {
  assert.deepEqual(filterColleagues(teachers,departments,'self','','s1','').map(t=>t._id), ['a','b']);
});

test('name, school and department filters apply together', () => {
  assert.deepEqual(filterColleagues(teachers,departments,'self','Әлия','s1','d1').map(t=>t._id), ['a']);
  assert.deepEqual(filterColleagues(teachers,departments,'self','','s1','d2'), []);
});

test('resetting filters restores colleagues without modifying the source list', () => {
  filterColleagues(teachers,departments,'self','missing','s1','d1');
  assert.deepEqual(filterColleagues(teachers,departments,'self','','','').map(t=>t._id), ['a','b','c']);
  assert.equal(teachers.length,4);
});
