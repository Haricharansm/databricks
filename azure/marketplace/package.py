"""Build a deterministic Marketplace ZIP with the required files at its root."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import zipfile
from generate import templates


def package(output,image=None):
    main,ui=templates()
    if image:
        if not re.fullmatch(r'[a-z0-9./_-]+@sha256:[a-f0-9]{64}',image):raise ValueError('Use a published public image by immutable digest.')
        main['parameters']['appImage']['defaultValue']=image
        elements=ui['parameters']['steps'][0]['elements']
        # Release customers receive the publisher-fixed image, not an arbitrary image picker.
        ui['parameters']['steps'][0]['elements']=[e for e in elements if e['name']!='appImage']
        ui['parameters']['outputs']['appImage']=image
    content={'mainTemplate.json':json.dumps(main,indent=2)+'\n','createUiDefinition.json':json.dumps(ui,indent=2)+'\n'}
    path=Path(output);path.parent.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as archive:
        for name,text in content.items():
            entry=zipfile.ZipInfo(name,date_time=(2026,1,1,0,0,0));entry.compress_type=zipfile.ZIP_DEFLATED;archive.writestr(entry,text)
    with zipfile.ZipFile(path) as archive:
        if archive.namelist()!=['mainTemplate.json','createUiDefinition.json']:raise ValueError('Invalid archive root.')
        for name in archive.namelist():json.loads(archive.read(name))
    report={'version':'1.0.0','package':path.name,'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'image':image,'state':'preview_candidate' if image else 'draft_requires_published_image','azure_deployment_tested':False,'marketplace_certified':False,'commercial_model':'recurring_management_fee'}
    path.with_suffix('.manifest.json').write_text(json.dumps(report,indent=2)+'\n')
    return report

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',default='dist/crosslake-azure-managed-app-1.0.0-draft.zip');parser.add_argument('--image');args=parser.parse_args()
    print(json.dumps(package(args.output,args.image),indent=2))
