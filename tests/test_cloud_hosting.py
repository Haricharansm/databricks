import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from cloud_hosting import authorized,validate_hosting

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'azure/marketplace'))
from generate import templates
from package import package

ENV={'CROSSLAKE_HOSTING_MODE':'azure-appliance','CROSSLAKE_PUBLIC_ORIGIN':'https://crosslake.centralus.cloudapp.azure.com','CROSSLAKE_PROXY_TOKEN':'x'*96,'MIGRATION_DB_PATH':'/data/migration.sqlite3'}
HEADERS={'Host':'crosslake.centralus.cloudapp.azure.com','X-Crosslake-Proxy':'x'*96,'X-Forwarded-Proto':'https'}

class HostingTests(unittest.TestCase):
    def test_hosted_mode_fails_closed(self):
        validate_hosting('0.0.0.0',ENV);self.assertTrue(authorized(HEADERS,ENV))
        for key in HEADERS:
            headers=dict(HEADERS);headers.pop(key);self.assertFalse(authorized(headers,ENV))
        for key,value in [('CROSSLAKE_PROXY_TOKEN','short'),('CROSSLAKE_PUBLIC_ORIGIN','http://insecure.test'),('MIGRATION_DB_PATH','/tmp/lost.db')]:
            with self.subTest(key=key),self.assertRaises(ValueError):validate_hosting('0.0.0.0',ENV|{key:value})
        self.assertFalse(authorized(HEADERS|{'X-Crosslake-Proxy':'☃'},ENV));self.assertFalse(authorized(HEADERS|{'Host':'attacker.test'},ENV));self.assertTrue(authorized({},{}))
    def test_appliance_http_cannot_bypass_proxy(self):
        from server import AppServer,Handler,ROOT
        from monitoring import RunService
        from functools import partial
        from tempfile import TemporaryDirectory
        from threading import Thread
        from urllib.request import Request,urlopen
        from urllib.error import HTTPError
        with TemporaryDirectory() as directory,patch.dict(os.environ,ENV):
            runs=RunService(Path(directory)/'migration.db');server=AppServer(('127.0.0.1',0),partial(Handler,directory=str(ROOT/'static')),runs);thread=Thread(target=server.serve_forever,daemon=True);thread.start();base='http://127.0.0.1:'+str(server.server_port)
            try:
                for method,path in [('GET','/'),('GET','/api/runs'),('HEAD','/'),('POST','/api/runs')]:
                    with self.subTest(method=method,path=path),self.assertRaises(HTTPError) as e:urlopen(Request(base+path,method=method))
                    self.assertEqual(e.exception.code,403)
                self.assertEqual(urlopen(Request(base+'/api/runs',headers=HEADERS)).status,200)
                headers=HEADERS|{'Content-Type':'application/json','X-Accelerator-Request':'1','Origin':'https://attacker.test'}
                with self.assertRaises(HTTPError) as e:urlopen(Request(base+'/api/runs',data=b'{}',headers=headers))
                self.assertEqual(e.exception.code,403)
            finally:server.shutdown();server.server_close();thread.join()
    def test_package_root_secure_parameters_and_release_digest(self):
        import json,tempfile,zipfile
        with tempfile.TemporaryDirectory() as directory:
            output=Path(directory)/'release.zip';image='ghcr.io/example/crosslake@sha256:'+'a'*64;report=package(output,image)
            with zipfile.ZipFile(output) as archive:
                self.assertEqual(archive.namelist(),['mainTemplate.json','createUiDefinition.json']);main=json.loads(archive.read('mainTemplate.json'));ui=json.loads(archive.read('createUiDefinition.json'))
            self.assertEqual(main['parameters']['clientSecret']['type'],'securestring');self.assertEqual(main['parameters']['appImage']['defaultValue'],image);self.assertEqual(ui['parameters']['outputs']['appImage'],image);self.assertFalse(report['azure_deployment_tested']);self.assertNotIn('clientSecret',json.dumps(main['variables']['config']));self.assertNotIn('clientSecret',json.dumps(main['outputs']))
            first=output.read_bytes();package(output,image);self.assertEqual(first,output.read_bytes())
            with self.assertRaises(ValueError):package(output,'ghcr.io/example/crosslake:latest')
    def test_template_ui_contract_and_data_retention(self):
        main,ui=templates();self.assertTrue(set(ui['parameters']['outputs'])<=set(main['parameters']));self.assertTrue(all('defaultValue' in value for key,value in main['parameters'].items() if key not in ui['parameters']['outputs']))
        rules=next(r for r in main['resources'] if r['type']=='Microsoft.Network/networkSecurityGroups')['properties']['securityRules'];self.assertEqual({r['properties']['destinationPortRange'] for r in rules},{'80','443'})
        vm=next(r for r in main['resources'] if r['type']=='Microsoft.Compute/virtualMachines');self.assertEqual(vm['properties']['storageProfile']['dataDisks'][0]['deleteOption'],'Detach');self.assertTrue(vm['properties']['osProfile']['linuxConfiguration']['disablePasswordAuthentication'])
        self.assertEqual(main['variables']['config']['tenantId'],'[subscription().tenantId]')
        account=next(r for r in main['resources'] if r['type']=='Microsoft.Storage/storageAccounts');self.assertFalse(account['properties']['allowSharedKeyAccess']);self.assertFalse(account['properties']['allowBlobPublicAccess'])
    def test_generated_files_match_sources(self):
        import json
        for name,value in zip(('mainTemplate.json','createUiDefinition.json'),templates()):self.assertEqual(json.loads((Path(__file__).resolve().parents[1]/'azure/marketplace'/name).read_text()),value)


class RecoveryTests(unittest.TestCase):
    def test_online_backup_and_atomic_restore(self):
        import json
        import sqlite3
        import tempfile
        import importlib.util
        from unittest.mock import patch,MagicMock
        root=Path(__file__).resolve().parents[1]
        def load(name):
            spec=importlib.util.spec_from_file_location('crosslake_'+name,root/'azure/runtime'/str(name+'.py'));module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module
        backup=load('backup');restore=load('restore')
        with tempfile.TemporaryDirectory() as directory:
            source=Path(directory)/'source.sqlite3'
            with sqlite3.connect(source) as db:
                for name in ('runs','sources','events'):db.execute('CREATE TABLE '+name+' (value TEXT)')
                db.execute("INSERT INTO runs VALUES ('saved migration')")
            original=source.read_bytes();captured={}
            def upload(request,timeout):
                captured['request']=request;response=MagicMock();response.__enter__.return_value.status=201;return response
            with patch.object(backup,'token',return_value='test-identity'),patch.object(backup.urllib.request,'urlopen',side_effect=upload):backup.backup({'storageAccount':'testbackups'},source)
            saved=Path(directory)/'download.sqlite3';saved.write_bytes(captured['request'].data)
            destination=Path(directory)/'migration.sqlite3'
            with sqlite3.connect(destination) as db:db.execute('CREATE TABLE old (value INT)')
            with patch.object(restore.subprocess,'run') as service,patch.object(restore.os,'chown'):
                restore.restore(saved,destination);self.assertEqual(service.call_args_list[0].args[0],['systemctl','stop','crosslake-app.service']);self.assertEqual(service.call_args_list[-1].args[0],['systemctl','start','crosslake-app.service'])
            with sqlite3.connect(destination) as db:self.assertEqual(db.execute('SELECT value FROM runs').fetchone()[0],'saved migration')
            self.assertTrue(destination.with_suffix('.before-restore.sqlite3').is_file())
            self.assertEqual(source.read_bytes(),original)
    def test_restore_rejects_unrelated_database_before_stopping_app(self):
        import tempfile,sqlite3,importlib.util
        spec=importlib.util.spec_from_file_location('crosslake_restore',Path(__file__).resolve().parents[1]/'azure/runtime/restore.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'wrong.sqlite3'
            with sqlite3.connect(path) as db:db.execute('CREATE TABLE unrelated (id INT)')
            with patch.object(module.subprocess,'run') as service,self.assertRaises(ValueError):module.restore(path)
            service.assert_not_called()
