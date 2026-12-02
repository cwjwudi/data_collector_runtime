"""Offline PIN API and browser response parsing regression checks."""
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "_Prj/SD_SMA_COMMON"))
from fastapi.testclient import TestClient
from launcher_security import LauncherSecurityStore
from launcher_web import create_management_app

with TemporaryDirectory() as temp:
    path = Path(temp) / "security.json"
    store = LauncherSecurityStore(path)
    app = create_management_app(None, store, None, ROOT / "_Launcher/static")
    client = TestClient(app)
    assert client.post("/api/launcher/auth/setup", json={"pin": "123456"}).status_code == 200
    client.post("/api/launcher/auth/lock")
    assert not client.get("/api/launcher/auth/session").json()["unlocked"]
    # Reload the saved PIN to exercise the same path as an existing installation.
    store = LauncherSecurityStore(path)
    client = TestClient(create_management_app(None, store, None, ROOT / "_Launcher/static"))
    wrong = client.post("/api/launcher/auth/unlock", json={"pin": "654321"})
    assert wrong.status_code == 401 and wrong.json()["detail"]
    assert client.post("/api/launcher/auth/unlock", json={"pin": "123456"}).status_code == 200
    assert client.get("/api/launcher/auth/session").json()["unlocked"]
    client.post("/api/launcher/auth/lock")
    assert not client.get("/api/launcher/auth/session").json()["unlocked"]

# Compiled modules extract elsewhere; web assets must follow the installed static directory.
with TemporaryDirectory() as temp:
    package = Path(temp)
    static = package / "_Launcher/static"
    common = package / "_Prj/SD_SMA_COMMON/sd_sma_common/web"
    static.mkdir(parents=True)
    common.mkdir(parents=True)
    (common / "base.css").write_text("/* relocated package */", encoding="utf-8")
    client = TestClient(create_management_app(None, None, None, static))
    assert client.get("/common/base.css").text == "/* relocated package */"

# Execute the actual helper against native, single-use Fetch Response bodies.
source = (ROOT / "_Launcher/static/app.js").read_text(encoding="utf-8")
helper = source[source.index("async function api("):source.index("function toast(")]
script = "global.SdI18n={t:(key,v)=>key+(v?JSON.stringify(v):'')};\n" + helper + r"""
(async()=>{
  const assert=require('node:assert/strict');
  global.fetch=async()=>new Response(JSON.stringify({ok:true}),{status:200});
  assert.deepEqual(await api('/test'),{ok:true});
  for(const [body,status] of [['Internal Server Error',500],[JSON.stringify({detail:'Wrong PIN'}),401],['',502]]){
    global.fetch=async()=>new Response(body,{status});
    await assert.rejects(api('/test'),e=>e.status===status && !e.message.includes('already read'));
  }
  global.fetch=async()=>new Response(null,{status:204});
  assert.deepEqual(await api('/test'),{});
})().catch(e=>{console.error(e);process.exitCode=1;});
"""
subprocess.run(["node", "-e", script], check=True)

script = r"""
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync(process.argv[1],'utf8');
const html=fs.readFileSync(process.argv[2],'utf8');
const elements=Object.fromEntries([...html.matchAll(/id="([^"]+)"/g)].map(m=>[m[1],{
  value:'',disabled:false,hidden:false,textContent:'',required:false,
  classList:{contains:()=>true},
  listeners:{},reportValidity(){return true;},replaceChildren(){},append(){},addEventListener(event,fn){this.listeners[event]=fn;},
}]));
const requests=[];
let failure=false;
let authDatabaseAccess=false,openedPage='';
const profile={id:'saved',name:'saved',host:'example.invalid',port:3306,database:'test_only',username:'operator',password_configured:true};
const current={binding:{mode:'external',external_credential_id:'saved'},targets:{},legacy:false,managed_installed:false};
const context=vm.createContext({
  $:id=>{assert.ok(id in elements,id);return elements[id];},
  state:{credentials:[],status:{services:[]}},window:{location:{protocol:'http:',hostname:'localhost'}},
  document:{createElement:()=>({textContent:''}),querySelectorAll:()=>[elements.lockButton]},Option:class {constructor(text,value){this.text=text;this.value=value;}},
  SdI18n:{t:(key,values)=>key+(values?JSON.stringify(values):''),onChange(){}},toast(){},ensureAdmin:async()=>true,confirmAction:async()=>true,refreshStatus:async()=>{},
  updateLockButton(){},renderSecurityState(){},closePinDialog(){},
  showPage:async name=>{openedPage=name;await vm.runInContext('loadDatabaseManagement()',context);},
  api:async(url,options={})=>{
    requests.push({url,options});
    if(url.endsWith('/credentials'))return {credentials:[profile]};
    if(url.endsWith('/database'))return current;
    if(failure)throw Error('injected network failure');
    if(url.endsWith('/unlock'))return {pin_mode:'enabled',database_access:authDatabaseAccess};
    if(url.endsWith('/reveal'))return {credentials:{root:{host:'localhost',port:3307,database:'test_only',username:'root',password:'synthetic-only-root'}}};
    return {ok:true,services:{},...(url.endsWith('/apply')?{stage:'complete'}:{})};
  },
});
(async()=>{
  vm.runInContext(source,context);
  await vm.runInContext('loadDatabaseManagement()',context);
  // A real select retains a saved value once an option exists.
  elements.databaseProfile.value='saved';
  vm.runInContext('databaseProfileChanged()',context);
  assert.equal(elements.credentialPassword.value,'');
  assert.equal(elements.credentialUsername.value,'operator');
  assert.equal(elements.credentialPassword.required,false);
  elements.credentialPassword.value='synthetic-only';
  await vm.runInContext('runDatabaseAction(false)',context);
  assert.equal(requests.filter(r=>r.url.endsWith('/apply')).length,0);
  assert.equal(requests.at(-1).url,'/api/launcher/database/test');
  assert.equal(JSON.parse(requests.at(-1).options.body).credential.password,'synthetic-only');
  assert.equal(elements.databaseResult.textContent,'launcher.database.tested\nlauncher.database.grantsHint');
  failure=true;
  await vm.runInContext('runDatabaseAction(true)',context);
  assert.equal(elements.databaseResult.textContent,'injected network failure');
  for(const id of ['databaseTest','databaseApply','databaseRefresh'])assert.equal(elements[id].disabled,false);
  failure=false;
  await vm.runInContext('runDatabaseAction(true)',context);
  assert.equal(elements.credentialPassword.value,'');
  assert.equal(elements.databaseResult.textContent,'launcher.database.applied');
  for(const row of requests)assert.ok(!row.url.includes('synthetic-only'));
  assert.equal(elements.managedCredentialsPanel.hidden,true);
  assert.equal(elements.databaseAdminLink.hidden,true);
  assert.equal(requests.filter(r=>r.url.endsWith('/reveal')).length,0);
  context.state.databaseAccess=true;
  await vm.runInContext('loadDatabaseManagement()',context);
  assert.equal(requests.at(-1).url,'/api/launcher/database/credentials/reveal');
  assert.equal(requests.at(-1).options.body,undefined);
  assert.equal(elements.managedCredentialsPanel.hidden,false);
  assert.equal(elements.databaseAdminLink.hidden,false);
  assert.ok(elements.managedCredentialsResult.textContent.includes('synthetic-only-root'));
  elements.lockButton.listeners.click();
  assert.equal(elements.managedCredentialsResult.textContent,'');
  assert.equal(elements.managedCredentialsPanel.hidden,true);
  assert.equal(elements.databaseAdminLink.hidden,true);
  failure=true;
  await vm.runInContext('revealManagedCredentials()',context);
  assert.equal(elements.managedCredentialsResult.textContent,'injected network failure');
  elements.managedCredentialsHide.onclick();
  assert.equal(elements.managedCredentialsResult.textContent,'');
  failure=false;
  elements.credentialsPage.classList.contains=()=>false;
  await vm.runInContext('revealManagedCredentials()',context);
  assert.equal(elements.managedCredentialsResult.textContent,'');
  assert.equal(elements.managedCredentialsPanel.hidden,true);
  const appSource=fs.readFileSync(process.argv[3],'utf8');
  vm.runInContext(appSource.slice(appSource.indexOf('$("pinForm").addEventListener'),appSource.indexOf('function updateLockButton')),context);
  elements.pinDialog.dataset={setup:'0'};
  elements.pinInput.value='123456';
  await elements.pinForm.listeners.submit({preventDefault(){}});
  assert.equal(openedPage,'');
  assert.equal(context.state.databaseAccess,false);
  assert.equal(elements.pinInput.value,'');
  authDatabaseAccess=true;
  elements.credentialsPage.classList.contains=()=>true;
  elements.pinInput.value='961008';
  await elements.pinForm.listeners.submit({preventDefault(){}});
  assert.equal(openedPage,'credentials');
  assert.equal(context.state.databaseAccess,true);
  assert.equal(elements.pinInput.value,'');
  assert.ok(elements.managedCredentialsResult.textContent.includes('synthetic-only-root'));
  console.log('PASS database UI: saved password not filled, unsaved test, failed buttons restored, apply success');
  console.log('PASS credential UI: hidden by default, automatic reveal for backend session, lock/close clear, late response ignored');
  console.log('PASS real PIN submit handler: normal unlock stays hidden, backend unlock opens database and reveals automatically');
})().catch(error=>{console.error(error);process.exitCode=1;});
"""
subprocess.run(['node', '-e', script, str(ROOT / '_Launcher/static/database.js'),
                str(ROOT / '_Launcher/static/index.html'), str(ROOT / '_Launcher/static/app.js')], check=True)
print("launcher_auth_check: OK")
