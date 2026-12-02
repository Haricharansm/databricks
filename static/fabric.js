'use strict';
(()=>{
let current=null,bundle=null,dirty=false,busy=false;
const fields=['fb-workspace','fb-lakehouse','fb-name','fb-schema','fb-review','fb-ids'];
function message(text,error=false){$('fb-message').textContent=text;$('fb-message').className=error?'monitor-error':'section-description';}
function sync(){$('fb-fields').disabled=!current||busy;$('fb-load').disabled=busy;$('fb-preview').disabled=!current||!current.version||dirty||busy;$('fb-download').disabled=!bundle||dirty||busy;}
function change(){dirty=true;bundle=null;$('fb-results').replaceChildren();sync();}
async function get(url){const r=await fetch(url),v=await r.json();if(!r.ok)throw Error(v.error||'Fabric request failed');return v;}
function base(){return '/api/runs/'+current.run_id+'/fabric';}
function populate(v){current=v;const p=v.profile;$('fb-workspace').value=p.workspace_id;$('fb-lakehouse').value=p.lakehouse_id;$('fb-name').value=p.lakehouse_name;$('fb-schema').checked=p.schema_enabled;$('fb-review').checked=p.fabric_reviewed;$('fb-ids').value=JSON.stringify(p.notebook_ids,null,2);$('fb-context').textContent='Run '+v.run_id.slice(0,8)+' · Fabric profile '+v.version+(v.stale?' · source or review changed; save again':'');dirty=v.stale;bundle=null;$('fb-results').replaceChildren();}
async function work(fn){if(busy)return;busy=true;sync();try{await fn();}catch(e){message(e.message,true);}finally{busy=false;sync();}}
$('fb-load').onclick=()=>work(async()=>{const r=window.monitor?.selectedRun();if(!r)throw Error('Select a converted SSIS run in Runs & reviews.');populate(await get('/api/runs/'+r.id+'/fabric'));message('Set your Fabric Lakehouse mapping, save, then preview.');});
$('fb-form').onsubmit=e=>{e.preventDefault();work(async()=>{const profile={workspace_id:$('fb-workspace').value.trim(),lakehouse_id:$('fb-lakehouse').value.trim(),lakehouse_name:$('fb-name').value.trim(),schema_enabled:$('fb-schema').checked,fabric_reviewed:$('fb-review').checked,notebook_ids:JSON.parse($('fb-ids').value)};populate(await api(base(),{version:current.version,fingerprint:current.fingerprint,profile}));message('Fabric mappings saved. Preview to see compatibility blockers and notebook mapping keys.');});};
$('fb-preview').onclick=()=>work(async()=>{bundle=await get(base()+'/bundle');const r=bundle.report,root=$('fb-results');root.replaceChildren();root.append(el('h3','Fabric · '+r.status));for(const b of r.blockers)root.append(el('p',b,'monitor-error'));for(const t of r.tasks)root.append(el('p',t.source+' · '+t.task+' → '+t.key+' · '+(t.notebook_id||'import notebook and map its ID'),'section-description'));const d=el('details');d.append(el('summary','Fabric report and artifact hashes'),el('pre',JSON.stringify(r,null,2)));root.append(d);message('Preview only. No Fabric resources were created or executed.');});
$('fb-download').onclick=()=>work(async()=>{const fresh=await get(base()+'/bundle');if(fresh.report.fingerprint!==bundle.report.fingerprint||fresh.report.profile_version!==bundle.report.profile_version){bundle=null;throw Error('Source or Fabric profile changed; preview again.');}download('crosslake-fabric-bundle.zip',await api('/api/export',fresh,true),'application/zip');message('Fabric bundle downloaded. Follow its README for import, mapping and sandbox validation.');});
for(const id of fields)$(id).addEventListener('input',change);sync();
})();
