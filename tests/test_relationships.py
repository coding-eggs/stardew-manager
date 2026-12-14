import json
import tempfile
import unittest
from pathlib import Path

from manager import APP, CONFLICTS, Library, NO_INSTALL, Problem, read, token
from relationships import CATEGORIES, Relationships


class RelationshipTests(unittest.TestCase):
    def setUp(self):
        self.lib=Library()
        self.r=self.lib.relations

    def test_all_visible_items_have_one_place(self):
        r=self.r
        roots=set(self.lib.items)-r.hidden-set(r.parent)
        self.assertEqual((len(roots),len(r.parent),len(r.hidden)),(66,15,39))
        self.assertTrue({'5098','55734','-42080','1915','f153588'}<=r.hidden)
        self.assertFalse(r.hidden.intersection(r.parent))
        self.assertTrue(set(r.groups)<=roots)
        self.assertEqual(set(r.category.values()),set(CATEGORIES))
        self.assertEqual(r.category['5969'],'外观美化')
        self.assertEqual(r.category['12369'],'剧情人物')
        self.assertEqual(r.risky,{'f135999','f136000','f136001'})
        for group in CONFLICTS:self.assertIn(group,r.conflicts)
        for parent,count in [('3753',7),('5787',6),('520',1),('999',1)]:
            self.assertEqual(list(r.parent.values()).count(parent),count)

    def test_child_automatically_installs_parent(self):
        for child,parent in self.r.parent.items():
            if child in NO_INSTALL:continue
            with self.subTest(child=child):
                plan=self.lib.plan([child])
                ids=[token(e) for e in plan.packages]
                self.assertLess(ids.index(parent),ids.index(child))
                self.assertEqual(len(set(ids)),len(ids))
        self.assertNotIn('f153588',[token(e) for e in self.lib.plan(['5787']).packages])
        self.assertIn('-42080',[token(e) for e in self.lib.plan(['9372']).packages])
        for zh in (False,True):
            ids={token(e) for e in self.lib.plan(['963'],chinese=zh).packages}
            self.assertEqual({'5098','55734'} & ids,{'5098','55734'} if zh else set())

    def test_nora_conditional_patch(self):
        fix='f153588'
        for zh in (False,True):
            plan=self.lib.plan(['18176'],zh)
            ids=[token(e) for e in plan.packages]
            self.assertEqual(ids.count(fix),1)
            self.assertLess(ids.index(fix),ids.index('18176'))
            self.assertNotIn(fix,plan.roots)
            for preset in ('scarp','frontier','triple'):
                ids=[token(e) for e in self.lib.preset_plan(preset,zh).packages]
                self.assertEqual(fix in ids,preset=='scarp')
        roots=self.r.change(['5787','18176','12369'],'18176')
        self.assertNotIn(fix,[token(e) for e in self.lib.plan(roots).packages])
        self.r.extra['12369']=[fix]
        self.assertIn(fix,[token(e) for e in self.lib.plan(roots).packages])

    def test_change_keeps_parent_and_other_addons(self):
        change=self.r.change
        before=['2736','f136000','f127365','5787','10770']
        after=change(before,'f136001')
        self.assertEqual(after,['2736','f127365','5787','10770','3753','f136001'])
        self.assertEqual(before,['2736','f136000','f127365','5787','10770'])
        self.assertEqual(change(after,'3753'),['2736','5787','10770'])
        self.assertEqual(change(before,'3753'),['2736','5787','10770'])
        self.assertEqual(change(['f135999'],'f135999'),['3753'])
        self.assertEqual(change([], '10770'),['5787','10770'])
        self.assertEqual(change(['5787','10770'],'10770'),['5787'])

    def test_cross_group_conflicts_are_never_implicitly_removed(self):
        for old,new in [('20599','10021'),('8265','7000')]:
            roots=self.r.change([old],new)
            self.assertIn(old,roots)
            with self.assertRaises(Problem):self.lib.plan(roots)

    def test_invalid_relationships(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'relationships.json'
            def invalid(edit):
                data=read(APP/'relationships.json')
                edit(data)
                p.write_text(json.dumps(data),encoding='utf-8')
                with self.assertRaises(Problem):Relationships(self.lib,p)
            invalid(lambda d:d['hidden'].append('not-found'))
            invalid(lambda d:d['extra'].update({'3753':['f136000']}))
            invalid(lambda d:d['extra'].update({'3213':['2736']}))
            invalid(lambda d:d['groups']['5787'][0]['items'].append('f127365'))
            invalid(lambda d:d['groups']['3753'][0]['items'].append('3753'))
            invalid(lambda d:d['groups']['3753'][0].update(single='false'))
            invalid(lambda d:d['conflicts'].append(['2736','2736']))
            invalid(lambda d:d['categories'].update({'typo':['2736']}))
            p.write_text('{"groups":{},"groups":{}}',encoding='utf-8')
            with self.assertRaisesRegex(Problem,'重复字段'):Relationships(self.lib,p)


if __name__=='__main__':unittest.main()
