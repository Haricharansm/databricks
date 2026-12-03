"""Real engine smoke test for an immutable release container. No cloud credentials."""
from pathlib import Path
import sys
sys.path.insert(0,'/app')
from core import convert,engine_status

state=engine_status()
if not state['available'] or not state['ssis']['available']:raise RuntimeError('Both conversion engines must be installed.')
result=convert([{'name':'smoke.sql','sql':'SELECT TOP (2) 1 AS ExampleValue;'}])
if not any(f['name'].endswith('.sql') for f in result.get('files',[])):raise RuntimeError('SQL conversion emitted no SQL artifact.')
source=Path('/app/samples/lakeflow/ProductPackage/ProductPackage.dtsx').read_text()
result=convert([{'name':'ProductPackage.dtsx','sql':source}])
if not result.get('coverage') or any(c['status']!='generated_review_required' for c in result['coverage']):raise RuntimeError('SSIS conversion failed in the hardened release runtime.')
if not any(f['name'].endswith('.py') for f in result['files']):raise RuntimeError('SSIS conversion emitted no notebook.')
print('SQL and SSIS conversion passed in the immutable release image.')
