import ast
from copy import deepcopy
import json
import unittest
from types import SimpleNamespace
from fabric import FabricService, notebook
from lakeflow_results import output_code
from monitoring import Conflict
import test_lakeflow_results as fixtures

class FabricTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixtures.BindingTests();self.fixture.setUp();self.runs=self.fixture.runs;self.rid=self.fixture.rid;self.service=FabricService(self.runs)
        with self.runs.db() as db:db.execute("UPDATE sources SET status='converted',review='approved' WHERE run_id=?",(self.rid,))
    def tearDown(self):self.fixture.tearDown()
    def save(self,**changes):
        p=self.service.get(self.rid);p['profile'].update(workspace_id='11111111-1111-1111-1111-111111111111',lakehouse_id='22222222-2222-2222-2222-222222222222',lakehouse_name='MigrationSandbox',schema_enabled=True,fabric_reviewed=True);p['profile'].update(changes);return self.service.save(self.rid,p)
    def test_importable_notebooks_pipeline_and_no_databricks_runtime(self):
        self.save();b=self.service.generate(self.rid);self.assertEqual(b['report']['status'],'mapping_required');notebooks=[f for f in b['files'] if f['name'].endswith('.ipynb')];self.assertEqual(len(notebooks),3)
        for f in notebooks:
            n=json.loads(f['sql']);self.assertEqual(n['cells'][0]['metadata']['tags'],['parameters']);self.assertEqual(n['metadata']['dependencies']['lakehouse']['default_lakehouse_workspace_id'],'11111111-1111-1111-1111-111111111111')
            for c in n['cells']:ast.parse(''.join(c['source']))
            self.assertNotIn('dbutils',f['sql']);self.assertNotIn('USE CATALOG',f['sql'])
        self.assertTrue(any(f['name']=='pipeline-template.json' for f in b['files']))
        mappings={t['key']:str(i+1)*8+'-aaaa-aaaa-aaaa-aaaaaaaaaaaa' for i,t in enumerate(b['report']['tasks'])};self.save(notebook_ids=mappings);b=self.service.generate(self.rid);self.assertEqual(b['report']['status'],'review_required')
        acts=json.loads(next(f['sql'] for f in b['files'] if f['name']=='pipeline-content.json'))['properties']['activities'];self.assertEqual(len(acts),3);self.assertEqual(acts[1]['dependsOn'][0]['activity'],acts[0]['name']);self.assertEqual(acts[2]['dependsOn'][0]['dependencyConditions'],['Succeeded']);self.assertTrue(all(a['typeProperties']['parameters']['migration_reviewed']['value']=='false' for a in acts));self.assertFalse(b['report']['validated_on_fabric'])
    def test_review_gate_prevents_sql_execution(self):
        self.save();code=json.loads(next(f['sql'] for f in self.service.generate(self.rid)['files'] if f['name'].endswith('.ipynb')))['cells'];env={}
        exec(''.join(code[0]['source']),env)
        with self.assertRaises(RuntimeError):exec(''.join(code[1]['source']),env)
    def test_output_evidence_uses_fabric_exit_and_checks_range(self):
        code,_=output_code(['SELECT COUNT(*) AS N'],[{'variable':'User::Count','result_name':'N','data_type':'3'}],'count',target='fabric');calls=[]
        class Frame:
            columns=['N']
            def take(self,n):return [(4,)]
        env={'spark':SimpleNamespace(sql=lambda q:Frame()),'notebookutils':SimpleNamespace(notebook=SimpleNamespace(exit=calls.append))};exec(code,env);self.assertEqual(json.loads(calls[0])['crosslake_task_values']['ssis_User_Count'],4)
        Frame.take=lambda self,n:[(None,)]
        with self.assertRaises(RuntimeError):exec(code,env)
        self.assertEqual(len(calls),1)
    def test_stale_conversion_or_review_invalidates_profile(self):
        self.save();old=self.service.get(self.rid)
        with self.runs.db() as db:db.execute("UPDATE sources SET review='pending' WHERE run_id=?",(self.rid,))
        self.assertTrue(self.service.get(self.rid)['stale'])
        with self.assertRaises(Conflict):self.service.generate(self.rid)
        with self.assertRaises(Conflict):self.service.save(self.rid,old)
    def test_invalid_profile_and_duplicate_ids(self):
        for changes in [{'workspace_id':'https://evil.test'},{'schema_enabled':'true'},{'notebook_ids':[]},{'notebook_ids':{'a':'bad'}},{'notebook_ids':{'a':'33333333-3333-3333-3333-333333333333','b':'33333333-3333-3333-3333-333333333333'}}]:
            with self.subTest(changes=changes),self.assertRaises(ValueError):self.save(**changes)
    def test_unsupported_source_blocks_entire_bundle(self):
        self.save()
        with self.runs.db() as db:
            row=db.execute('SELECT source_json FROM runs WHERE id=?',(self.rid,)).fetchone();files=json.loads(row['source_json']);files[0]['sql']=files[0]['sql'].replace('Microsoft.ExecuteSQLTask','Microsoft.ScriptTask');db.execute('UPDATE runs SET source_json=? WHERE id=?',(json.dumps(files),self.rid))
        self.save();b=self.service.generate(self.rid);self.assertEqual(b['report']['status'],'blocked');self.assertFalse(any(f['name'].endswith('.ipynb') or f['name'].startswith('pipeline-') for f in b['files']))
    def test_schema_and_fabric_review_required(self):
        self.save(fabric_reviewed=False,schema_enabled=False);b=self.service.generate(self.rid);self.assertEqual(b['report']['status'],'blocked');self.assertEqual(len(b['report']['blockers']),2)
    def test_http_profile_bundle_and_origin_guards(self):
        from server import AppServer,Handler,ROOT
        from functools import partial
        import threading
        from urllib.request import Request,urlopen
        from urllib.error import HTTPError
        server=AppServer(('127.0.0.1',0),partial(Handler,directory=str(ROOT/'static')),self.runs);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start();base='http://127.0.0.1:'+str(server.server_port)
        def post(path,payload,origin=None):
            h={'Content-Type':'application/json','X-Accelerator-Request':'1'}
            if origin:h['Origin']=origin
            return urlopen(Request(base+path,data=json.dumps(payload).encode(),headers=h))
        try:
            self.save();p=json.load(urlopen(base+'/api/runs/'+self.rid+'/fabric'));self.assertEqual(p['profile']['lakehouse_name'],'MigrationSandbox');json.load(post('/api/runs/'+self.rid+'/fabric',p));b=json.load(urlopen(base+'/api/runs/'+self.rid+'/fabric/bundle'));self.assertEqual(b['report']['target'],'microsoft_fabric')
            with self.assertRaises(HTTPError) as e:post('/api/runs/'+self.rid+'/fabric',p,'https://untrusted.test')
            self.assertEqual(e.exception.code,403);self.assertEqual(urlopen(base+'/fabric.js').status,200)
        finally:server.shutdown();server.server_close();thread.join()
