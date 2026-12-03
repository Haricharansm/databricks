"""Dependency-free local web server. Run behind authenticated hosting for team use."""
import argparse
import csv
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
import zipfile
from cloud_hosting import authorized, validate_hosting
from core import MAX_BYTES, assess, convert, engine_status, validate_files

from monitoring import RunService, Conflict
from databricks_settings import DatabricksSettings
from deploy import DeployService
from accelerator import Toolkit
from lakeflow import LakeflowService
from fabric import FabricService
from insights import InsightsService
from automation import AutomationService
from lakeflow_live import LakeflowLive
from applications import ApplicationService

ROOT = Path(__file__).parent

class AppServer(ThreadingHTTPServer):
    def __init__(self,address,handler,run_service=None):
        validate_hosting(address[0])
        super().__init__(address,handler)
        self.runs=run_service or RunService(os.environ.get("MIGRATION_DB_PATH",str(ROOT/".data"/"migration.sqlite3")))
        self.databricks=DatabricksSettings(self.runs)
        self.deploy=DeployService(self.databricks,self.runs)
        self.toolkit=Toolkit(self.runs,self.databricks)
        self.lakeflow=LakeflowService(self.runs)
        self.fabric=FabricService(self.runs)
        self.insights=InsightsService(self.runs)
        self.applications=ApplicationService(self.runs,self.lakeflow)
        self.automation=AutomationService(self.runs,self.databricks,packager=self.toolkit.package)
        self.lakeflow_live=LakeflowLive(self.runs,self.databricks,self.lakeflow,self.automation)
    def server_close(self):
        super().server_close()
        if hasattr(self,'lakeflow_live'):self.lakeflow_live.close()
        if hasattr(self,'automation'):self.automation.close()
        if hasattr(self,'databricks'):
            with self.databricks.lock:self.databricks.session_token=None
        if hasattr(self,'runs'):self.runs.close()

class Handler(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'")
        super().end_headers()

    def respond(self, status, data):
        body = json.dumps(data).encode()
        self.send_response(status); self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)

    def trusted_api_host(self):
        port=self.server.server_address[1]
        allowed={f'127.0.0.1:{port}',f'localhost:{port}',f'[::1]:{port}'}
        if port==80:allowed.update(('127.0.0.1','localhost','[::1]'))
        allowed.update(value.strip().lower() for value in os.environ.get('ACCELERATOR_ALLOWED_HOSTS','').split(',') if value.strip())
        if os.environ.get('CROSSLAKE_HOSTING_MODE')=='azure-appliance':allowed.add(urlsplit(os.environ.get('CROSSLAKE_PUBLIC_ORIGIN','')).netloc.lower())
        return self.headers.get('Host','').lower() in allowed

    def do_HEAD(self):
        if not authorized(self.headers):return self.respond(403,{"error":"Authenticated proxy access required."})
        if urlsplit(self.path).path not in ("/", "/index.html", "/style.css"):return self.respond(404,{"error":"Not found"})
        super().do_HEAD()

    def do_GET(self):
        if not authorized(self.headers):return self.respond(403,{"error":"Authenticated proxy access required."})
        path=urlsplit(self.path).path
        if path.startswith('/api/') and not self.trusted_api_host():return self.respond(403,{'error':'Untrusted API Host header.'})
        try:
            application=re.fullmatch(r'/api/applications(?:/([a-f0-9]{32}))?',path)
            if application:return self.respond(200,self.server.applications.get(application.group(1)) if application.group(1) else self.server.applications.listing())
            automation=re.fullmatch(r'/api/runs/([a-f0-9]{32})/automation(?:/suites/([a-f0-9]{32}))?',path)
            if automation:
                run_id,suite_id=automation.groups()
                return self.respond(200,self.server.automation.status(run_id,suite_id) if suite_id else self.server.automation.get(run_id))
            insights=re.fullmatch(r'/api/runs/([a-f0-9]{32})/insights(/export)?',path)
            if insights:return self.respond(200,self.server.insights.export(insights.group(1)) if insights.group(2) else self.server.insights.get(insights.group(1)))
            live=re.fullmatch(r'/api/runs/([a-f0-9]{32})/lakeflow/live(?:/([a-f0-9]{32}))?',path)
            if live:return self.respond(200,self.server.lakeflow_live.status(*live.groups()) if live.group(2) else self.server.lakeflow_live.history(live.group(1)))
            fabric=re.fullmatch(r'/api/runs/([a-f0-9]{32})/fabric(/bundle)?',path)
            if fabric:return self.respond(200,self.server.fabric.generate(fabric.group(1)) if fabric.group(2) else self.server.fabric.get(fabric.group(1)))
            lakeflow=re.fullmatch(r'/api/runs/([a-f0-9]{32})/lakeflow(/bundle)?',path)
            if lakeflow:return self.respond(200,self.server.lakeflow.generate(lakeflow.group(1)) if lakeflow.group(2) else self.server.lakeflow.get(lakeflow.group(1)))
            if path=='/api/toolkit/checks':return self.respond(200,self.server.toolkit.checks())
            if path=='/api/toolkit/suite':return self.respond(200,self.server.toolkit.suite())
            toolkit=re.fullmatch(r'/api/runs/([a-f0-9]{32})/toolkit/(dependencies|operations|package)',path)
            if toolkit:
                run_id,action=toolkit.groups()
                return self.respond(200,self.server.toolkit.package(run_id,parse_qs(urlsplit(self.path).query).get('environment_version',[None])[0]) if action=='package' else getattr(self.server.toolkit,action)(run_id))
            if path=='/api/databricks/settings':return self.respond(200,self.server.databricks.public())
            if path=='/api/databricks/deploy/latest':return self.respond(200,{'deployment':self.server.deploy.latest()})
            deployment=re.fullmatch(r'/api/databricks/deploy/([a-f0-9]{32})',path)
            if deployment:return self.respond(200,self.server.deploy.status(deployment.group(1)))
            if path=='/api/runs':
                q=parse_qs(urlsplit(self.path).query)
                return self.respond(200,self.server.runs.listing(limit=q.get('limit',[25])[0],offset=q.get('offset',[0])[0],status=q.get('status',[''])[0],query=q.get('q',[''])[0]))
            validation=re.fullmatch(r'/api/runs/([a-f0-9]{32})/validation(?:/(cases|attempts)/([a-f0-9]{32}))?',path)
            if validation:
                run_id,kind,item_id=validation.groups()
                if kind=='cases':return self.respond(200,self.server.runs.validation_case(run_id,item_id))
                if kind=='attempts':
                    include=parse_qs(urlsplit(self.path).query).get('inputs',['0'])[0]=='1'
                    return self.respond(200,self.server.runs.validation_attempt(run_id,item_id,include))
                return self.respond(200,self.server.runs.validation_cases(run_id))
            match=re.fullmatch(r'/api/runs/([a-f0-9]{32})',path)
            if match:
                summary=parse_qs(urlsplit(self.path).query).get('summary',['0'])[0]=='1'
                return self.respond(200,self.server.runs.get(match.group(1),not summary))
        except Conflict as exc:return self.respond(409,{'error':str(exc)})
        except KeyError as exc:return self.respond(404,{'error':str(exc)})
        except ValueError as exc:return self.respond(400,{'error':str(exc)})
        if self.path == '/api/health':
            return self.respond(200, engine_status())
        if urlsplit(self.path).path not in ('/', '/index.html', '/app.js', '/monitor.js', '/validation.js', '/databricks.js', '/deploy.js', '/toolkit.js', '/lakeflow.js', '/insights.js', '/automation.js', '/navigation.js', '/lakeflow-live.js', '/applications.js', '/fabric.js', '/style.css'):
            return self.respond(404, {'error': 'Not found'})
        super().do_GET()

    def do_POST(self):
        if not authorized(self.headers):return self.respond(403,{"error":"Authenticated proxy access required."})
        if self.path.startswith('/api/') and not self.trusted_api_host():return self.respond(403,{'error':'Untrusted API Host header.'})
        # Fetch uses application/json and a custom header: reject cross-origin form submissions.
        if self.headers.get('Content-Type', '').split(';')[0] != 'application/json' or self.headers.get('X-Accelerator-Request') != '1':
            return self.respond(415, {'error': 'Use the application JSON API.'})
        origin = self.headers.get('Origin')
        if origin and urlsplit(origin).netloc != self.headers.get('Host'):
            return self.respond(403, {'error': 'Cross-origin requests are not allowed.'})
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= (24 * 1024 * 1024 if self.path == '/api/export' else MAX_BYTES * 2):
                return self.respond(413, {'error': 'Request exceeds the upload limit.'})
            payload = json.loads(self.rfile.read(length))
            if self.path=='/api/applications':return self.respond(201,self.server.applications.create(payload))
            application=re.fullmatch(r'/api/applications/([a-f0-9]{32})/(save|export)',self.path)
            if application:return self.respond(200,getattr(self.server.applications,application.group(2))(application.group(1),payload))
            automation=re.fullmatch(r'/api/runs/([a-f0-9]{32})/automation/(baseline|start|cancel|export)',self.path)
            if automation:
                run_id,action=automation.groups()
                return self.respond(202 if action=='start' else 200,getattr(self.server.automation,action)(run_id,payload))
            insights=re.fullmatch(r'/api/runs/([a-f0-9]{32})/insights/(scope|workload|clear-workload)',self.path)
            if insights:
                run_id,action=insights.groups()
                return self.respond(200,self.server.insights.clear_workload(run_id,payload) if action=='clear-workload' else self.server.insights.save(run_id,payload,action=='workload'))
            live=re.fullmatch(r'/api/runs/([a-f0-9]{32})/lakeflow/live/(preview|deploy|run|cancel|refresh_remote)',self.path)
            if live:
                run_id,action=live.groups();return self.respond(202 if action in ('deploy','run') else 200,self.server.lakeflow_live.preview(run_id) if action=='preview' else getattr(self.server.lakeflow_live,action)(run_id,payload))
            fabric=re.fullmatch(r'/api/runs/([a-f0-9]{32})/fabric',self.path)
            if fabric:return self.respond(200,self.server.fabric.save(fabric.group(1),payload))
            lakeflow=re.fullmatch(r'/api/runs/([a-f0-9]{32})/lakeflow',self.path)
            if lakeflow:return self.respond(200,self.server.lakeflow.save(lakeflow.group(1),payload))
            toolkit=re.fullmatch(r'/api/runs/([a-f0-9]{32})/toolkit/(dependencies|query|attach|refresh)',self.path)
            if toolkit:
                run_id,action=toolkit.groups()
                return self.respond(200,getattr(self.server.toolkit,action)(run_id,payload))
            if self.path.startswith('/api/databricks/'):
                actions={'/api/databricks/settings':self.server.databricks.save,
                         '/api/databricks/test-workspace':self.server.databricks.test_workspace,
                         '/api/databricks/warehouses':self.server.databricks.warehouses,
                         '/api/databricks/test-warehouse':self.server.databricks.test_warehouse,
                         '/api/databricks/forget-credential':self.server.databricks.forget,
                         '/api/databricks/deploy/preview':self.server.deploy.preview,
                         '/api/databricks/deploy/start':self.server.deploy.start,
                         '/api/databricks/deploy/cancel':self.server.deploy.cancel}
                if self.path not in actions:return self.respond(404,{'error':'Not found'})
                return self.respond(200,actions[self.path](payload))
            validation=re.fullmatch(r'/api/runs/([a-f0-9]{32})/validation/cases(?:/([a-f0-9]{32})(/compare)?)?',self.path)
            if validation:
                run_id,case_id,action=validation.groups()
                if action:return self.respond(201,self.server.runs.evaluate_case(run_id,case_id,payload))
                return self.respond(200 if case_id else 201,self.server.runs.save_case(run_id,payload,case_id))
            if self.path=='/api/runs':
                return self.respond(202,self.server.runs.create(payload))
            match=re.fullmatch(r'/api/runs/([a-f0-9]{32})/(convert|review|delete)',self.path)
            if match:
                run_id,action=match.groups()
                if action=='convert':return self.respond(202,self.server.runs.start_conversion(run_id))
                if action=='review':return self.respond(200,self.server.runs.review(run_id,payload))
                return self.respond(200,self.server.runs.delete(run_id))
            if self.path == '/api/assess':
                return self.respond(200, assess(validate_files(payload)))
            if self.path == '/api/convert':
                return self.respond(200, convert(validate_files(payload)))
            if self.path == '/api/export':
                if not isinstance(payload, dict) or not isinstance(payload.get('files'), list) or len(payload['files']) > 200:
                    raise ValueError('Invalid export request.')
                buffer = BytesIO()
                with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
                    seen={'report.json'}
                    for i, item in enumerate(payload['files']):
                        if not isinstance(item, dict) or not isinstance(item.get('sql'), str) or not isinstance(item.get('name'), str):
                            raise ValueError('Invalid export file.')
                        # Flat numbered names prevent archive path traversal and collisions.
                        name = Path(item['name'].replace('\\', '/')).name
                        relative = item['name'].replace('\\', '/')
                        from pathlib import PurePosixPath
                        path = PurePosixPath(relative)
                        ci_path=relative in ('.github/workflows/crosslake-suite.yml','.gitattributes')
                        if path.is_absolute() or '..' in path.parts or any(p.startswith('.') for p in path.parts) and not ci_path:
                            raise ValueError('Unsafe export path.')
                        if not ci_path and path.suffix.lower() not in ('.sql', '.py', '.json', '.ipynb', '.txt', '.md', '.yml', '.csv', '.html'):
                            raise ValueError('Unsupported export artifact type.')
                        if relative.casefold() in seen:
                            raise ValueError('Duplicate export path.')
                        seen.add(relative.casefold())
                        archive.writestr(relative, item['sql'])
                    archive.writestr('report.json', json.dumps(payload.get('report', {}), indent=2))
                body = buffer.getvalue()
                self.send_response(200); self.send_header('Content-Type', 'application/zip')
                self.send_header('Content-Disposition', 'attachment; filename="migration-bundle.zip"')
                self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
                return
            return self.respond(404, {'error': 'Not found'})
        except Conflict as exc:
            return self.respond(409, {'error': str(exc)})
        except KeyError as exc:
            return self.respond(404, {'error': str(exc)})
        except (ValueError, UnicodeError, csv.Error) as exc:
            return self.respond(400, {'error': str(exc)})
        except RuntimeError as exc:
            return self.respond(503, {'error': str(exc)})
        except Exception:
            return self.respond(500, {'error': 'Processing failed. Check the local server console.'})

if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('--host', default='127.0.0.1'); parser.add_argument('--port', type=int, default=8000)
    args = parser.parse_args()
    server = AppServer((args.host, args.port), partial(Handler, directory=str(ROOT / 'static')))
    print(f'SQL Migration Accelerator: http://{args.host}:{args.port}', flush=True)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()
