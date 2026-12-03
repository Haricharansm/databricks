"""Generate the reviewed ARM/UI source files. No Azure operations occur."""
import base64
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]


def param(typ,description,**kw):return {'type':typ,'metadata':{'description':description},**kw}
def resource(typ,name,api,properties,**kw):return {'type':typ,'apiVersion':api,'name':name,'properties':properties,**kw}
def expression(text):return '['+text+']'
def rid(typ,name):return expression("resourceId('"+typ+"', variables('"+name+"'))")


def templates():
    params={
        'adminUsername':param('string','Customer VM administrative account.',defaultValue='crosslakeadmin',minLength=3,maxLength=32),
        'location':param('string','Azure region for every resource.',defaultValue='[resourceGroup().location]'),
        'dnsLabel':param('string','Globally unique regional DNS label for the Crosslake HTTPS endpoint.',minLength=3,maxLength=45),
        'appImage':param('string','Publisher-approved public linux/amd64 container image pinned as registry/repository@sha256:digest. No floating tags.',minLength=75),
        'clientId':param('string','Single-tenant confidential Entra application client UUID.',minLength=36,maxLength=36),
        'clientSecret':param('securestring','Entra application client secret; placed in Key Vault, never in customData or template outputs.',minLength=10),
        'operatorGroupId':param('string','Entra security group UUID authorized to operate this shared customer workspace. Configure groups claims on the app registration.',minLength=36,maxLength=36),
        'sshPublicKey':param('string','Customer-controlled SSH public key. No public SSH network rule is created.',minLength=80),
        'vmSize':param('string','Single-node appliance size.',defaultValue='Standard_D2s_v5',allowedValues=['Standard_D2s_v5','Standard_D4s_v5']),
        'dataDiskSizeGB':param('int','Persistent ext4 managed data disk; retained on VM deletion.',defaultValue=128,minValue=128,maxValue=1024)}
    variables={'suffix':'[uniqueString(resourceGroup().id)]','vmName':"[concat('crosslake-',variables('suffix'))]",'vaultName':"[concat('clkv',variables('suffix'))]",'storageName':"[concat('clbackup',variables('suffix'))]",
        'vnetName':"[concat('cl-vnet-',variables('suffix'))]",'nsgName':"[concat('cl-nsg-',variables('suffix'))]",'pipName':"[concat('cl-ip-',variables('suffix'))]",'nicName':"[concat('cl-nic-',variables('suffix'))]",
        'dataDiskName':"[concat('cl-data-',variables('suffix'))]",'hostname':"[concat(parameters('dnsLabel'),'.',parameters('location'),'.cloudapp.azure.com')]"}
    variables['config']={'hostname':"[variables('hostname')]",'vaultName':"[variables('vaultName')]",'storageAccount':"[variables('storageName')]",'tenantId':"[subscription().tenantId]",'clientId':"[parameters('clientId')]",'operatorGroupId':"[parameters('operatorGroupId')]",'appImage':"[parameters('appImage')]",
        'proxyImage':'quay.io/oauth2-proxy/oauth2-proxy@sha256:c3415e8660af553f5e18f5d90db050614c02493c0ac6260ac59442f6d9b12048',
        'caddyImage':'docker.io/library/caddy@sha256:4851e54a46b206517c574821bb5cc67f170d2156041e9fbc4c9193b45e84a75b'}
    boot='''#cloud-config
package_update: true
package_upgrade: true
packages:
  - docker.io
  - python3
  - ca-certificates
  - unattended-upgrades
write_files:
'''
    for file in ('bootstrap.py','backup.py','restore.py'):
        content=base64.b64encode((ROOT/'azure/runtime'/file).read_bytes()).decode()
        boot+='  - path: /etc/crosslake/'+file+'\n    permissions: "0600"\n    owner: root:root\n    encoding: b64\n    content: '+content+'\n'
    boot+='  - path: /etc/crosslake/config.json\n    permissions: "0600"\n    owner: root:root\n    encoding: b64\n    content: '
    end='''
  - path: /etc/systemd/system/crosslake-bootstrap.service
    permissions: "0644"
    content: |
      [Unit]
      Description=Crosslake appliance bootstrap
      After=network-online.target docker.service
      Wants=network-online.target
      Requires=docker.service
      [Service]
      Type=oneshot
      RemainAfterExit=yes
      TimeoutStartSec=1800
      UMask=0077
      ExecStart=/usr/bin/python3 /etc/crosslake/bootstrap.py
runcmd:
  - [systemctl, enable, --now, docker]
  - [systemctl, daemon-reload]
'''
    def literal(s):return "'"+s.replace("'","''")+"'"
    variables['cloudInit']=expression('concat('+literal(boot)+", base64(string(variables('config'))), "+literal(end)+')')
    tags={'application':'Crosslake','publisher':'Saxon','deploymentVersion':'1.0.0'}
    resources=[]
    def add(typ,name,api,props,**kw):
        r=resource(typ,name,api,props,**kw)
        if typ not in ('Microsoft.Authorization/roleAssignments','Microsoft.Storage/storageAccounts/blobServices','Microsoft.Storage/storageAccounts/blobServices/containers','Microsoft.Storage/storageAccounts/managementPolicies','Microsoft.KeyVault/vaults/secrets','Microsoft.Compute/virtualMachines/extensions'):r.update(location="[parameters('location')]",tags=tags)
        resources.append(r)
    add('Microsoft.Network/networkSecurityGroups',"[variables('nsgName')]",'2025-05-01',{'securityRules':[
        {'name':'HTTPS','properties':{'priority':100,'direction':'Inbound','access':'Allow','protocol':'Tcp','sourcePortRange':'*','destinationPortRange':'443','sourceAddressPrefix':'Internet','destinationAddressPrefix':'*'}},
        {'name':'HTTP-Certificate-And-Redirect','properties':{'priority':110,'direction':'Inbound','access':'Allow','protocol':'Tcp','sourcePortRange':'*','destinationPortRange':'80','sourceAddressPrefix':'Internet','destinationAddressPrefix':'*'}}]})
    add('Microsoft.Network/virtualNetworks',"[variables('vnetName')]",'2025-05-01',{'addressSpace':{'addressPrefixes':['10.42.0.0/16']},'subnets':[{'name':'appliance','properties':{'addressPrefix':'10.42.0.0/24','networkSecurityGroup':{'id':rid('Microsoft.Network/networkSecurityGroups','nsgName')}}}]},dependsOn=[rid('Microsoft.Network/networkSecurityGroups','nsgName')])
    add('Microsoft.Network/publicIPAddresses',"[variables('pipName')]",'2025-05-01',{'publicIPAllocationMethod':'Static','publicIPAddressVersion':'IPv4','dnsSettings':{'domainNameLabel':"[parameters('dnsLabel')]"}},sku={'name':'Standard'})
    add('Microsoft.Network/networkInterfaces',"[variables('nicName')]",'2025-05-01',{'ipConfigurations':[{'name':'primary','properties':{'privateIPAllocationMethod':'Dynamic','subnet':{'id':expression("resourceId('Microsoft.Network/virtualNetworks/subnets',variables('vnetName'),'appliance')")},'publicIPAddress':{'id':rid('Microsoft.Network/publicIPAddresses','pipName')}}}]},dependsOn=[rid('Microsoft.Network/virtualNetworks','vnetName'),rid('Microsoft.Network/publicIPAddresses','pipName')])
    add('Microsoft.Compute/disks',"[variables('dataDiskName')]",'2025-01-02',{'creationData':{'createOption':'Empty'},'diskSizeGB':"[parameters('dataDiskSizeGB')]",'networkAccessPolicy':'DenyAll','publicNetworkAccess':'Disabled'},sku={'name':'Premium_LRS'})
    add('Microsoft.KeyVault/vaults',"[variables('vaultName')]",'2025-05-01',{'tenantId':'[subscription().tenantId]','sku':{'family':'A','name':'standard'},'enableRbacAuthorization':True,'enableSoftDelete':True,'softDeleteRetentionInDays':90,'enablePurgeProtection':True,'publicNetworkAccess':'Enabled','accessPolicies':[]})
    add('Microsoft.KeyVault/vaults/secrets',"[concat(variables('vaultName'),'/entra-client-secret')]",'2025-05-01',{'value':"[parameters('clientSecret')]"},dependsOn=[rid('Microsoft.KeyVault/vaults','vaultName')])
    add('Microsoft.Storage/storageAccounts',"[variables('storageName')]",'2025-06-01',{'minimumTlsVersion':'TLS1_2','supportsHttpsTrafficOnly':True,'allowBlobPublicAccess':False,'allowSharedKeyAccess':False,'publicNetworkAccess':'Enabled'},sku={'name':'Standard_LRS'},kind='StorageV2')
    add('Microsoft.Storage/storageAccounts/blobServices',"[concat(variables('storageName'),'/default')]",'2025-06-01',{'deleteRetentionPolicy':{'enabled':True,'days':14},'containerDeleteRetentionPolicy':{'enabled':True,'days':14}},dependsOn=[rid('Microsoft.Storage/storageAccounts','storageName')])
    container=expression("resourceId('Microsoft.Storage/storageAccounts/blobServices/containers',variables('storageName'),'default','backups')")
    add('Microsoft.Storage/storageAccounts/blobServices/containers',"[concat(variables('storageName'),'/default/backups')]",'2025-06-01',{'publicAccess':'None'},dependsOn=[expression("resourceId('Microsoft.Storage/storageAccounts/blobServices',variables('storageName'),'default')")])
    add('Microsoft.Storage/storageAccounts/managementPolicies',"[concat(variables('storageName'),'/default')]",'2025-06-01',{'policy':{'rules':[{'name':'Crosslake90DayRetention','enabled':True,'type':'Lifecycle','definition':{'filters':{'blobTypes':['blockBlob'],'prefixMatch':['backups/']},'actions':{'baseBlob':{'delete':{'daysAfterModificationGreaterThan':90}}}}}]}},dependsOn=[rid('Microsoft.Storage/storageAccounts','storageName')])
    vm={'hardwareProfile':{'vmSize':"[parameters('vmSize')]"},'securityProfile':{'securityType':'TrustedLaunch','uefiSettings':{'secureBootEnabled':True,'vTpmEnabled':True}},
        'osProfile':{'computerName':'crosslake','adminUsername':"[parameters('adminUsername')]",'customData':"[base64(variables('cloudInit'))]",'linuxConfiguration':{'disablePasswordAuthentication':True,'ssh':{'publicKeys':[{'path':"[concat('/home/',parameters('adminUsername'),'/.ssh/authorized_keys')]",'keyData':"[parameters('sshPublicKey')]"}]},'patchSettings':{'patchMode':'AutomaticByPlatform','assessmentMode':'AutomaticByPlatform'}}},
        'storageProfile':{'imageReference':{'publisher':'Canonical','offer':'ubuntu-24_04-lts','sku':'server','version':'latest'},'osDisk':{'createOption':'FromImage','managedDisk':{'storageAccountType':'Premium_LRS'},'deleteOption':'Delete'},'dataDisks':[{'lun':0,'name':"[variables('dataDiskName')]",'createOption':'Attach','managedDisk':{'id':rid('Microsoft.Compute/disks','dataDiskName')},'deleteOption':'Detach','caching':'None'}]},
        'networkProfile':{'networkInterfaces':[{'id':rid('Microsoft.Network/networkInterfaces','nicName')}]},'diagnosticsProfile':{'bootDiagnostics':{'enabled':True}}}
    add('Microsoft.Compute/virtualMachines',"[variables('vmName')]",'2025-04-01',vm,identity={'type':'SystemAssigned'},dependsOn=[rid('Microsoft.Network/networkInterfaces','nicName'),rid('Microsoft.Compute/disks','dataDiskName')])
    principal=expression("reference(resourceId('Microsoft.Compute/virtualMachines',variables('vmName')),'2025-04-01','Full').identity.principalId")
    roles=[]
    for scope,role,label in [(rid('Microsoft.KeyVault/vaults','vaultName'),'4633458b-17de-408a-b874-0445c86b69e6','vault'),(container,'ba92f5b4-2d11-453d-a403-e96b0029c9fe','backup')]:
        name=expression("guid(resourceGroup().id,'crosslake-"+label+"')");roles.append(expression("resourceId('Microsoft.Authorization/roleAssignments',guid(resourceGroup().id,'crosslake-"+label+"'))"))
        add('Microsoft.Authorization/roleAssignments',name,'2022-04-01',{'principalId':principal,'principalType':'ServicePrincipal','roleDefinitionId':expression("subscriptionResourceId('Microsoft.Authorization/roleDefinitions','"+role+"')")},scope=scope,dependsOn=[rid('Microsoft.Compute/virtualMachines','vmName'),scope])
    add('Microsoft.Compute/virtualMachines/extensions',"[concat(variables('vmName'),'/bootstrap')]",'2025-04-01',{'publisher':'Microsoft.Azure.Extensions','type':'CustomScript','typeHandlerVersion':'2.1','autoUpgradeMinorVersion':True,'settings':{'commandToExecute':'cloud-init status --wait && systemctl daemon-reload && systemctl start crosslake-bootstrap.service'}},location="[parameters('location')]",dependsOn=roles+[rid('Microsoft.Compute/virtualMachines','vmName'),expression("resourceId('Microsoft.KeyVault/vaults/secrets',variables('vaultName'),'entra-client-secret')")])
    main={'$schema':'https://schema.management.azure.com/schemas/2019-04-01/deploymentTemplate.json#','contentVersion':'1.0.0.0','parameters':params,'variables':variables,'resources':resources,'outputs':{
        'applicationUrl':{'type':'string','value':"[uri(concat('https://',variables('hostname')),'/')]"},'entraRedirectUri':{'type':'string','value':"[uri(concat('https://',variables('hostname')),'/oauth2/callback')]"},'vmName':{'type':'string','value':"[variables('vmName')]"},'backupStorageAccount':{'type':'string','value':"[variables('storageName')]"}}}
    elements=[]
    def text(name,label,description,regex=None):
        constraints={'required':True}
        if regex:constraints.update(regex=regex,validationMessage='Enter a valid '+label+'.')
        return {'name':name,'type':'Microsoft.Common.TextBox','label':label,'toolTip':description,'constraints':constraints,'visible':True}
    uuid='^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
    elements=[text('dnsLabel','Crosslake DNS label','Endpoint: https://<label>.<region>.cloudapp.azure.com. Configure this exact OAuth redirect URI before deployment.','^[a-z][a-z0-9-]{1,43}[a-z0-9]$'),
        text('appImage','Publisher-provided immutable image','Use only the Saxon-approved public linux/amd64 release image digest.','^[a-z0-9./_-]+@sha256:[a-f0-9]{64}$'),
        text('clientId','Entra application client ID','A customer-owned single-tenant confidential web app registration.',uuid),
        {'name':'clientSecret','type':'Microsoft.Common.PasswordBox','label':{'password':'Entra client secret','confirmPassword':'Confirm Entra client secret'},'toolTip':'Stored in Key Vault; never returned as a template output.','constraints':{'required':True},'options':{'hideConfirmation':False}},
        text('operatorGroupId','Crosslake operator group ID','Members can operate all migrations and shared workspace credentials. Configure security-group claims in ID tokens (up to 200 groups).',uuid),
        text('sshPublicKey','Customer SSH public key','No public SSH port is opened. Administrative recovery uses customer-controlled Azure VM Run Command.','^ssh-(rsa|ed25519) .+$')]
    ui={'$schema':'https://schema.management.azure.com/schemas/0.1.2-preview/CreateUIDefinition.MultiVm.json#','handler':'Microsoft.Azure.CreateUIDef','version':'0.1.2-preview','parameters':{
        'config':{'isWizard':True,'basics':{'location':{'resourceTypes':['Microsoft.Compute/virtualMachines','Microsoft.KeyVault/vaults','Microsoft.Storage/storageAccounts']}}},'basics':[],
        'steps':[{'name':'crosslake','label':'Crosslake deployment','elements':elements}],
        'outputs':{'location':'[location()]',**{k:"[steps('crosslake')."+k+']' for k in ('dnsLabel','appImage','clientId','clientSecret','operatorGroupId','sshPublicKey')}}}}
    return main,ui

if __name__=='__main__':
    for name,value in zip(('mainTemplate.json','createUiDefinition.json'),templates()):(HERE/name).write_text(json.dumps(value,indent=2)+'\n')
