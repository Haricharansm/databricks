"""Fabric Lakehouse notebook and Data Factory handoff. Never deploys or executes."""
import hashlib
import json
import re
from uuid import UUID
from core import mask_sql
from lakeflow import package_graph, task_sql, key, digest
from lakeflow_results import result_bindings, output_code
from monitoring import ACTIVE, Conflict
from ssis import local, prop, parse_package


def guid(value, label):
    if not isinstance(value, str):raise ValueError(label+' must be a UUID.')
    try:return str(UUID(value))
    except ValueError:raise ValueError(label+' must be a UUID.') from None


def fingerprint(run):
    return hashlib.sha256(json.dumps({'content':digest(run),'reviews':[(s['name'],s['status'],s['review']) for s in run['sources']]},sort_keys=True).encode()).hexdigest()


def notebook(body, profile):
    def cell(code, parameters=False):
        return {'id':hashlib.sha256(code.encode()).hexdigest()[:12],'cell_type':'code','execution_count':None,'metadata':{'tags':['parameters']} if parameters else {},'outputs':[],'source':code.splitlines(True)}
    return json.dumps({'nbformat':4,'nbformat_minor':5,'metadata':{
        'kernelspec':{'display_name':'Synapse PySpark','language':'python','name':'synapse_pyspark'},
        'language_info':{'name':'python'},'dependencies':{'lakehouse':{
            'default_lakehouse':profile['lakehouse_id'],'default_lakehouse_name':profile['lakehouse_name'],
            'default_lakehouse_workspace_id':profile['workspace_id']}}},'cells':[
        cell('migration_reviewed = "false"\n', True),
        cell('if migration_reviewed != "true":\n    raise RuntimeError("Review Fabric SQL, Lakehouse attachment and source semantics before enabling migration_reviewed.")\n'),
        cell(body)]},indent=2)


README='''# Crosslake for Microsoft Fabric — reviewed handoff

This export creates no Fabric resources and runs no SQL. It targets Fabric Spark
in a schema-enabled Lakehouse, not Fabric Warehouse or the read-only Lakehouse SQL
analytics endpoint. Databricks conversion is an intermediate; Spark syntax and
semantics still require Fabric review and sandbox execution.

1. Convert the selected SSIS run in Conversion studio. Review source findings.
2. In Fabric, create/select a capacity-backed workspace and a schema-enabled
   Lakehouse. Create required schemas (for example dbo), and stage source data.
3. Import the notebooks/*.ipynb files into that workspace. Check their default
   Lakehouse attachment, identifiers, Spark runtime and permissions.
4. Review every notebook. The tagged parameter cell defaults migration_reviewed
   to false. For a sandbox test only, explicitly set it to the string "true".
5. Copy each imported notebook's item ID into Fabric studio's mapping JSON,
   approve the source reviews in Runs & reviews, save and preview again.
6. pipeline-content.json is a Data Factory pipeline definition only when all
   notebook IDs are mapped. Otherwise pipeline-template.json is an unresolved
   template: replace mappings before importing/authoring in Fabric. Use the
   Notebook activities and Succeeded dependencies shown in the report. All base
   parameters still default to false. Review and enable them in Fabric explicitly.
7. Run manually in a sandbox. Inspect notebook exit values and compare exported
   results to golden source snapshots in Validation workbench. That comparison
   is manual evidence, not automatic live Fabric validation. No schedule is emitted.

Blocked sources produce no notebooks or pipeline for the entire selected run.
Supported: flat AND/success Execute SQL DAGs, static converted Spark SQL, and
output-only Int32/Int64 single-row results (Fabric notebook exit JSON).
Unsupported: input parameters, output consumers, dynamic SQL/procedure calls,
SSIS data flows, scripts, loops, containers, transactions and project parameters.
Rewrite these explicitly. No connections, credentials or data are migrated.
Existing Databricks approvals do not establish Fabric compatibility. Application
master export, live deployment/monitoring, Warehouse T-SQL and Dataflow Gen2 are
not implemented for Fabric. Use Fabric UI for deployment and execution.

Microsoft references:
- https://learn.microsoft.com/en-us/fabric/data-factory/notebook-activity
- https://learn.microsoft.com/en-us/fabric/data-engineering/author-execute-notebook
- https://learn.microsoft.com/en-us/fabric/data-engineering/notebook-utilities
- https://learn.microsoft.com/en-us/fabric/data-factory/pipeline-rest-api
'''


class FabricService:
    def __init__(self,runs):
        self.runs=runs
        with runs.db() as db:db.execute('CREATE TABLE IF NOT EXISTS fabric_profiles (run_id TEXT PRIMARY KEY REFERENCES runs(id) ON DELETE CASCADE, version INTEGER NOT NULL, fingerprint TEXT NOT NULL, body TEXT NOT NULL)')

    def _run(self,rid):
        run=self.runs.get(rid)
        if run['status'] in ACTIVE:raise Conflict('Wait for the active migration to finish.')
        return run

    def get(self,rid):
        run=self._run(rid)
        with self.runs.db() as db:row=db.execute('SELECT * FROM fabric_profiles WHERE run_id=?',(rid,)).fetchone()
        profile=json.loads(row['body']) if row else {'workspace_id':'','lakehouse_id':'','lakehouse_name':'','schema_enabled':False,'fabric_reviewed':False,'notebook_ids':{}}
        return {'run_id':rid,'version':row['version'] if row else 0,'fingerprint':fingerprint(run),'stale':bool(row and row['fingerprint']!=fingerprint(run)),'profile':profile}

    def save(self,rid,payload):
        if not isinstance(payload,dict):raise ValueError('Invalid Fabric profile.')
        run=self._run(rid);p=payload.get('profile')
        if not isinstance(p,dict):raise ValueError('Supply a Fabric profile.')
        profile={k:guid(p.get(k),k) for k in ('workspace_id','lakehouse_id')}
        name=p.get('lakehouse_name','')
        if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,127}',name):raise ValueError('Lakehouse name must be a simple identifier.')
        mappings=p.get('notebook_ids',{})
        if not isinstance(mappings,dict) or len(mappings)>100:raise ValueError('Notebook IDs must be an object of at most 100 task keys to UUIDs.')
        if any(not isinstance(k,str) or not re.fullmatch(r'[A-Za-z0-9_]{1,100}',k) for k in mappings):raise ValueError('Invalid notebook mapping key.')
        mappings={k:guid(v,'Notebook ID') for k,v in mappings.items()}
        if len(set(mappings.values()))!=len(mappings):raise ValueError('Map each task to a distinct imported notebook.')
        for flag in ('schema_enabled','fabric_reviewed'):
            if type(p.get(flag)) is not bool:raise ValueError(flag+' must be a boolean.')
        profile.update(lakehouse_name=name,notebook_ids=mappings,schema_enabled=p['schema_enabled'],fabric_reviewed=p['fabric_reviewed'])
        with self.runs.db() as db:
            row=db.execute('SELECT version FROM fabric_profiles WHERE run_id=?',(rid,)).fetchone();version=row['version'] if row else 0
            if payload.get('version')!=version or payload.get('fingerprint')!=fingerprint(run):raise Conflict('Fabric profile or source changed; reload before saving.')
            db.execute('INSERT OR REPLACE INTO fabric_profiles VALUES (?,?,?,?)',(rid,version+1,fingerprint(run),json.dumps(profile)))
        return self.get(rid)

    def generate(self,rid):
        current=self.get(rid);run=self._run(rid);p=current['profile'];blockers=[];tasks=[];files=[];activities=[]
        if not current['version'] or current['stale']:raise Conflict('Load, review and save the current Fabric profile first.')
        if not p['schema_enabled']:blockers.append('Use a schema-enabled Fabric Lakehouse and create the required schemas.')
        if not p['fabric_reviewed']:blockers.append('Acknowledge the separate Fabric runtime and SQL review.')
        artifacts=(run.get('conversion') or {}).get('files',[])
        sources={s['name']:s for s in run['sources']}
        for item in run['files']:
            try:
                if not item['name'].lower().endswith('.dtsx'):raise ValueError('This Fabric handoff supports SSIS Execute SQL packages; standalone SQL/procedures need explicit Fabric translation.')
                if sources[item['name']]['status']!='converted':raise ValueError('Convert this source successfully before Fabric generation.')
                inv,nodes,edges,order=package_graph(item);root=parse_package(item['sql']);outputs=result_bindings(root)
                if any(local(n.tag)=='ParameterBinding' for n in root.iter()):raise ValueError('Fabric SQL input bindings require an explicit notebook rewrite in this release.')
                byid={t['id']:t for t in inv['tasks']}
                for tid in order:
                    t=byid[tid];node=nodes[tid];taskkey=key(item['name']+'_'+tid)
                    if 'ExecuteSQLTask' not in t['type']:raise ValueError('Only Execute SQL tasks are supported; data flows and custom tasks require a Fabric rewrite.')
                    data=[n for n in node.iter() if local(n.tag)=='SqlTaskData']
                    if len(data)!=1 or prop(data[0],'SqlStmtSourceType','0') not in ('','0') or prop(data[0],'IsStoredProc','false').lower() in ('true','1'):raise ValueError('SQL files, variable SQL and procedure calls are unsupported.')
                    if tid not in outputs and prop(data[0],'ResultType','') not in ('','0','ResultSetType_None'):raise ValueError('Unmapped result sets require rewrite.')
                    if re.search(r'\b(?:EXEC|EXECUTE|CALL)\b',mask_sql(prop(data[0],'SqlStatementSource')),re.I):raise ValueError('Procedure calls require manual migration.')
                    queries=task_sql(item['name'],t,artifacts)
                    for q in queries:
                        if re.search(r'(?i)\b(?:dbutils|read_files|cloud_files|LIVE|IDENTIFIER)\b|/Volumes/|\$\{',q) or re.search(r'(?i)\b(?:COPY\s+INTO|CREATE\s+(?:OR\s+REPLACE\s+)?(?:STREAMING\s+TABLE|MATERIALIZED\s+VIEW))\b',mask_sql(q)):raise ValueError('Databricks-specific SQL requires explicit Fabric translation.')
                    body=output_code(queries,outputs[tid],taskkey,target='fabric')[0] if tid in outputs else '\n'.join('display(spark.sql('+repr(q)+'))' for q in queries)+'\n'
                    path='notebooks/'+taskkey+'.ipynb';files.append({'name':path,'sql':notebook(body,p)})
                    tasks.append({'key':taskkey,'source':item['name'],'task':t['name'],'notebook':path,'notebook_id':p['notebook_ids'].get(taskkey),'outputs':outputs.get(tid,[])})
                    activities.append({'name':taskkey,'type':'TridentNotebook','dependsOn':[{'activity':key(item['name']+'_'+a),'dependencyConditions':['Succeeded']} for a,b in edges if b==tid],
                        'policy':{'timeout':'0.12:00:00','retry':0,'retryIntervalInSeconds':30,'secureInput':True,'secureOutput':True},
                        'typeProperties':{'notebookId':p['notebook_ids'].get(taskkey,'REPLACE_WITH_IMPORTED_NOTEBOOK_ID'),'workspaceId':p['workspace_id'],
                        'parameters':{'migration_reviewed':{'value':'false','type':'string'}}}})
            except (ValueError,SyntaxError) as exc:blockers.append(item['name']+': '+str(exc))
        if len(tasks)>100 or not tasks:blockers.append('Fabric handoff requires between 1 and 100 supported tasks.')
        unknown=set(p['notebook_ids'])-{t['key'] for t in tasks}
        if unknown:blockers.append('Notebook mappings reference tasks absent from this generation; reload and correct the mapping.')
        if blockers:files=[];activities=[]
        complete=bool(tasks) and all(t['notebook_id'] for t in tasks)
        approved=all(s['review']=='approved' for s in run['sources'])
        if activities:
            executable=complete and approved
            files.append({'name':'pipeline-content.json' if executable else 'pipeline-template.json','sql':json.dumps({'properties':{'activities':activities}},indent=2)})
        report={'target':'microsoft_fabric','runtime':'lakehouse_spark','run_id':rid,'fingerprint':current['fingerprint'],'profile_version':current['version'],
            'status':'blocked' if blockers else 'review_required' if complete and approved else 'mapping_required',
            'blockers':blockers,'source_reviews_approved':approved,'notebook_ids_complete':complete,'tasks':tasks,'validated_on_fabric':False,'deployed':False,
            'warning':'Export only. Import notebooks, verify Fabric compatibility, map their IDs and review pipeline parameters before execution.'}
        files.extend([{'name':'README.md','sql':README},{'name':'fabric-report.json','sql':json.dumps(report,indent=2)}])
        report['artifact_hashes']={f['name']:hashlib.sha256(f['sql'].encode()).hexdigest() for f in files}
        return {'files':files,'report':report}
