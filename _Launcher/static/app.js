const state={status:null,unlocked:false,databaseAccess:false,pinMode:"undecided",credentials:[],assignments:{},opcuaEndpoints:{},opcuaDefault:"",currentPath:"",parentPath:"",selectedPath:"",previewToken:"",rootSignature:""};
const $=id=>document.getElementById(id);

async function api(url,options={}){
  const response=await fetch(url,{credentials:"same-origin",headers:{"Content-Type":"application/json",...(options.headers||{})},...options});
  const text=await response.text();
  let data={}; try{data=text?JSON.parse(text):{};}catch{data={detail:text};}
  if(!response.ok){const error=new Error(data.detail||SdI18n.t('launcher.error.requestFailed',{status:response.status}));error.status=response.status;throw error;}
  return data;
}
function toast(message){const node=$("toast");node.textContent=message;node.classList.add("show");clearTimeout(node.timer);node.timer=setTimeout(()=>node.classList.remove("show"),3500);}
function formatSeconds(value){
  const seconds=Math.max(0,Number(value)||0);
  if(seconds<60)return SdI18n.t('launcher.time.seconds',{value:Math.floor(seconds)});
  if(seconds<3600)return SdI18n.t('launcher.time.minutes',{value:Math.floor(seconds/60)});
  return SdI18n.t('launcher.time.hoursMinutes',{hours:Math.floor(seconds/3600),minutes:Math.floor(seconds%3600/60)});
}
const stateLabelKeys={
  running:'launcher.service.state.running',
  starting:'launcher.service.state.starting',
  stopping:'launcher.service.state.stopping',
  stopped:'launcher.service.state.stopped',
  restarting:'launcher.service.state.restarting',
  failed:'launcher.service.state.failed',
};

function renderClock(){
  if(state.status){
    $("clock").textContent=`${SdI18n.t('launcher.header.subtitle')} · ${SdI18n.formatDateTime(new Date())}`;
  }
}

async function refreshStatus(){
  try{
    state.status=await api("/api/launcher/status");
    state.pinMode=state.status.security?.pin_mode||"undecided";
    renderServices();
    renderSecurityState();
    renderNetworkState();
    renderClock();
  }catch(error){
    $("clock").textContent=SdI18n.t('launcher.header.connectFailed',{message:error.message});
  }
}
function metric(label,value){const node=document.createElement("div");node.className="metric";const strong=document.createElement("strong");strong.textContent=value;node.append(strong,document.createTextNode(label));return node;}
function actionButton(label,action,service,kind="secondary"){
  const button=document.createElement("button");button.textContent=label;button.className=kind;button.onclick=()=>runServiceAction(service,action,label);return button;
}
function renderServices(){
  const grid=$("serviceGrid");grid.replaceChildren();
  for(const service of state.status?.services||[]){
    const card=document.createElement("article");card.className="service-card";
    const title=document.createElement("div");title.className="service-title";
    const heading=document.createElement("h2");heading.textContent=service.title;
    const badge=document.createElement("span");badge.className=`state ${service.state}`;
    badge.textContent=stateLabelKeys[service.state]?SdI18n.t(stateLabelKeys[service.state]):service.state;
    title.append(heading,badge);
    const metrics=document.createElement("div");metrics.className="metrics";
    metrics.append(
      metric(SdI18n.t('launcher.service.metric.port'),String(service.port)),
      metric(SdI18n.t('launcher.service.metric.pid'),service.pid?String(service.pid):"—"),
      metric(SdI18n.t('launcher.service.metric.uptime'),formatSeconds(service.uptime_seconds)),
      metric(SdI18n.t('launcher.service.metric.restarts'),String(service.restart_count)),
      metric(SdI18n.t('launcher.service.metric.cpu'),service.cpu_percent==null?"—":`${service.cpu_percent}%`),
      metric(SdI18n.t('launcher.service.metric.memory'),service.memory_mb==null?"—":`${service.memory_mb} MB`),
    );
    const error=document.createElement("p");error.className="error-summary";error.textContent=service.last_error||"";
    const actions=document.createElement("div");actions.className="card-actions";
    actions.append(
      actionButton(SdI18n.t('launcher.service.action.start'),"start",service,"primary"),
      actionButton(SdI18n.t('launcher.service.action.stop'),"stop",service,"danger"),
      actionButton(SdI18n.t('launcher.service.action.restart'),"restart",service),
    );
    actions.children[0].disabled=["running","starting","restarting"].includes(service.state);
    actions.children[1].disabled=["stopped","stopping","failed"].includes(service.state);
    actions.children[2].disabled=service.state==="stopped";
    card.append(title,metrics,error,actions);
    if(service.url_path){
      const link=document.createElement("a");
      link.className="open-link";
      link.href=`${window.location.protocol}//${window.location.hostname}:${service.port}${service.url_path}`;
      link.target="_blank";link.rel="noopener";
      link.textContent=SdI18n.t('launcher.service.openPage');
      card.append(link);
    }
    grid.append(card);
  }
}

function confirmAction(title,text){return new Promise(resolve=>{const dialog=$("confirmDialog");$("confirmTitle").textContent=title;$("confirmText").textContent=text;dialog.onclose=()=>resolve(dialog.returnValue==="ok");dialog.showModal();});}
async function runServiceAction(service,action,label){
  if(!await ensureAdmin())return;
  if(!await confirmAction(SdI18n.t('launcher.service.confirmTitle',{action:label,title:service.title}),SdI18n.t('launcher.service.confirmText',{action:label,title:service.title})))return;
  try{await api(`/api/launcher/services/${encodeURIComponent(service.name)}/${action}`,{method:"POST"});toast(SdI18n.t('launcher.service.submitted',{action:label,title:service.title}));await refreshStatus();}catch(error){toast(error.message);}
}

function buildPinPad(){
  const pad=$("pinPad");
  pad.replaceChildren();
  const keys=[1,2,3,4,5,6,7,8,9,"clear",0,"backspace"];
  for(const key of keys){
    const button=document.createElement("button");
    button.type="button";
    if(key==="clear"){
      button.textContent=SdI18n.t('launcher.pin.clear');
      button.onclick=()=>{$("pinInput").value="";};
    }else if(key==="backspace"){
      button.textContent=SdI18n.t('launcher.pin.backspace');
      button.onclick=()=>{$("pinInput").value=$("pinInput").value.slice(0,-1);};
    }else{
      button.textContent=String(key);
      button.onclick=()=>{if($("pinInput").value.length<12)$("pinInput").value+=String(key);};
    }
    pad.append(button);
  }
}
async function ensureAdmin(){
  try{const session=await api("/api/launcher/auth/session");state.pinMode=session.pin_mode;state.databaseAccess=Boolean(session.database_access);if(session.unlocked){state.unlocked=true;updateLockButton();renderSecurityState();return true;}state.unlocked=false;clearManagedCredentials();return await showPinDialog(session.pin_mode==="undecided");}catch(error){toast(error.message);return false;}
}
function showPinDialog(setup){
  return new Promise(resolve=>{
    const dialog=$("pinDialog");let settled=false;
    const finish=value=>{if(settled)return;settled=true;resolve(value);};
    $("pinTitle").textContent=setup?SdI18n.t('launcher.pin.setupTitle'):SdI18n.t('launcher.pin.unlockTitle');
    $("pinHelp").textContent=setup?SdI18n.t('launcher.pin.setupHelp'):SdI18n.t('launcher.pin.unlockHelp');
    $("pinInput").value="";$("pinError").textContent="";
    $("pinSkip").classList.toggle("hidden",!setup);
    dialog.dataset.setup=setup?"1":"0";
    dialog.onclose=()=>finish(dialog.returnValue==="success");
    dialog._finish=finish;
    dialog.showModal();
  });
}
function closePinDialog(result=false){const dialog=$("pinDialog");dialog.returnValue=result?"success":"cancel";if(dialog.open)dialog.close();dialog._finish?.(result);}
$("pinCancel").onclick=()=>closePinDialog(false);
$("pinDialog").addEventListener("click",event=>{if(event.target===$("pinDialog"))closePinDialog(false);});
$("pinSkip").onclick=async()=>{
  const dialog=$("pinDialog");dialog.onclose=null;dialog.close();
  if(!await confirmAction(SdI18n.t('launcher.pin.skipConfirmTitle'),SdI18n.t('launcher.pin.skipConfirmText'))){dialog._finish?.(false);return;}
  try{
    await api("/api/launcher/auth/disable",{method:"POST"});
    state.pinMode="disabled";state.unlocked=true;dialog._finish?.(true);
    updateLockButton();renderSecurityState();toast(SdI18n.t('launcher.pin.disabledToast'));
  }catch(error){dialog._finish?.(false);toast(error.message);}
};
$("pinForm").addEventListener("submit",async event=>{
  event.preventDefault();
  const dialog=$("pinDialog");
  try{
    const endpoint=dialog.dataset.setup==="1"?"setup":"unlock";
    const result=await api(`/api/launcher/auth/${endpoint}`,{method:"POST",body:JSON.stringify({pin:$("pinInput").value})});
    $("pinInput").value="";
    state.pinMode=result.pin_mode||"enabled";state.unlocked=true;state.databaseAccess=Boolean(result.database_access);
    updateLockButton();renderSecurityState();closePinDialog(true);
    toast(SdI18n.t('launcher.auth.unlockedToast'));
    if(state.databaseAccess)await showPage("credentials");
  }catch(error){$("pinError").textContent=error.message;}
});
function updateLockButton(){
  if(state.pinMode==="disabled")$("lockButton").textContent=SdI18n.t('launcher.auth.pinDisabled');
  else $("lockButton").textContent=state.unlocked?SdI18n.t('launcher.auth.lock'):SdI18n.t('launcher.auth.manage');
}
$("lockButton").onclick=async()=>{
  if(state.pinMode==="disabled"&&!state.databaseAccess){await showPinDialog(false);return;}
  if(state.unlocked){
    await api("/api/launcher/auth/lock",{method:"POST"});
    state.unlocked=false;state.databaseAccess=false;clearManagedCredentials();
    updateLockButton();toast(SdI18n.t('launcher.auth.lockedToast'));
  }else await ensureAdmin();
};

async function showPage(name){
  clearManagedCredentials();
  document.querySelectorAll(".nav").forEach(item=>item.classList.toggle("active",item.dataset.page===name));
  document.querySelectorAll(".page").forEach(page=>page.classList.remove("active"));
  $(`${name}Page`).classList.add("active");
  if(name==="credentials"&&await ensureAdmin())await loadCredentials();
  if(name==="opcua"&&await ensureAdmin())await loadOpcuaEndpoints();
  if(name==="language"&&await ensureAdmin()&&typeof window.loadLanguageSettings==="function")await window.loadLanguageSettings();
  if(name==="import"&&await ensureAdmin())await loadRoots();
  if(name==="settings")await refreshStatus();
}
document.querySelectorAll(".nav").forEach(button=>button.onclick=()=>showPage(button.dataset.page));

async function loadCredentials(){await loadDatabaseManagement();}

async function loadOpcuaEndpoints(){
  try{
    const data=await api("/api/launcher/opcua/endpoints");
    state.opcuaDefault=data.default_endpoint||"";
    state.opcuaEndpoints=data.endpoints||{};
    renderOpcuaEndpoints();
  }catch(error){
    if(error.status===401)state.unlocked=false;
    toast(error.message);
  }
}
function renderOpcuaEndpoints(){
  const list=$("opcuaEndpointList");
  list.replaceChildren();
  const entries=Object.values(state.opcuaEndpoints||{});
  if(!entries.length){
    const empty=document.createElement("p");
    empty.className="hint";
    empty.textContent=SdI18n.t('launcher.opcua.empty');
    list.append(empty);
    return;
  }
  for(const row of entries){
    const isDefault=row.name===state.opcuaDefault;
    const item=document.createElement("div");
    item.className="credential";
    const info=document.createElement("div");
    const heading=document.createElement("div");
    heading.className="opcua-heading";
    const name=document.createElement("strong");
    name.textContent=row.name;
    heading.append(name);
    if(isDefault){
      const badge=document.createElement("span");
      badge.className="opcua-default-badge";
      badge.textContent=SdI18n.t('launcher.opcua.defaultBadge');
      heading.append(badge);
    }
    const detail=document.createElement("div");
    detail.textContent=SdI18n.t('launcher.opcua.detailLine',{
      url:row.endpoint_url||"-",
      user:row.username||SdI18n.t('launcher.opcua.anonymous'),
      pwd:row.password_configured?SdI18n.t('launcher.opcua.pwdConfigured'):SdI18n.t('launcher.opcua.pwdEmpty'),
      ns:row.namespace??6,
      timeout:row.timeout_s??5,
    });
    info.append(heading,detail);
    const actions=document.createElement("div");
    actions.className="credential-actions";
    const edit=document.createElement("button");
    edit.textContent=SdI18n.t('launcher.opcua.edit');
    edit.onclick=()=>openOpcuaEndpoint(row);
    const test=document.createElement("button");
    test.textContent=SdI18n.t('launcher.opcua.test');
    test.onclick=()=>testOpcuaEndpoint(row.name);
    const setDef=document.createElement("button");
    setDef.textContent=SdI18n.t('launcher.opcua.setDefault');
    setDef.disabled=isDefault;
    setDef.onclick=()=>setDefaultOpcuaEndpoint(row.name);
    const remove=document.createElement("button");
    remove.textContent=SdI18n.t('launcher.opcua.delete');
    remove.className="danger";
    remove.onclick=()=>deleteOpcuaEndpoint(row.name);
    actions.append(edit,test,setDef,remove);
    item.append(info,actions);
    list.append(item);
  }
}
function openOpcuaEndpoint(row={}){
  const editing=Boolean(row.name);
  $("opcuaOriginalName").value=row.name||"";
  $("opcuaName").value=row.name||"";
  $("opcuaName").readOnly=editing;
  $("opcuaUrl").value=row.endpoint_url||"opc.tcp://127.0.0.1:4840/";
  $("opcuaNamespace").value=row.namespace??6;
  $("opcuaTimeout").value=row.timeout_s??5;
  $("opcuaUsername").value=row.username||"";
  $("opcuaPassword").value="";
  $("opcuaClearPassword").checked=false;
  $("opcuaSetDefault").checked=editing?row.name===state.opcuaDefault:!Object.keys(state.opcuaEndpoints||{}).length;
  $("opcuaError").textContent="";
  $("opcuaDialog").showModal();
}
$("newOpcuaEndpoint").onclick=async()=>{if(await ensureAdmin())openOpcuaEndpoint();};
$("opcuaCancel").onclick=()=>$("opcuaDialog").close("cancel");
$("opcuaForm").addEventListener("submit",async event=>{
  event.preventDefault();
  if(event.submitter&&event.submitter.id!=="opcuaSave"){$("opcuaDialog").close("cancel");return;}
  const body={
    name:$("opcuaName").value.trim(),
    endpoint_url:$("opcuaUrl").value.trim(),
    namespace:Number($("opcuaNamespace").value||6),
    timeout_s:Number($("opcuaTimeout").value||5),
    username:$("opcuaUsername").value.trim(),
    password:$("opcuaPassword").value,
    clear_password:$("opcuaClearPassword").checked,
    set_default:$("opcuaSetDefault").checked,
  };
  try{
    await api("/api/launcher/opcua/endpoints",{method:"POST",body:JSON.stringify(body)});
    $("opcuaDialog").close();
    toast(SdI18n.t('launcher.opcua.saved'));
    await loadOpcuaEndpoints();
  }catch(error){
    $("opcuaError").textContent=error.message;
  }
});
async function testOpcuaEndpoint(name){
  toast(SdI18n.t('launcher.opcua.testing'));
  try{
    const result=await api(`/api/launcher/opcua/endpoints/${encodeURIComponent(name)}/test`,{method:"POST"});
    const message=result.product_name
      ?SdI18n.t('launcher.opcua.testOk',{product:result.product_name,state:result.server_state||"-",count:result.namespace_count??0})
      :SdI18n.t('launcher.opcua.testOkSimple',{count:result.namespace_count??0});
    toast(message);
  }catch(error){
    toast(error.message);
  }
}
async function setDefaultOpcuaEndpoint(name){
  try{
    await api("/api/launcher/opcua/default",{method:"PUT",body:JSON.stringify({name})});
    toast(SdI18n.t('launcher.opcua.defaultSaved'));
    await loadOpcuaEndpoints();
  }catch(error){
    toast(error.message);
  }
}
async function deleteOpcuaEndpoint(name){
  if(!await confirmAction(SdI18n.t('launcher.opcua.deleteTitle'),SdI18n.t('launcher.opcua.deleteConfirm',{name})))return;
  try{
    await api(`/api/launcher/opcua/endpoints/${encodeURIComponent(name)}`,{method:"DELETE"});
    toast(SdI18n.t('launcher.opcua.deleted'));
    await loadOpcuaEndpoints();
  }catch(error){
    toast(error.message);
  }
}

function renderRoots(roots,preserveBrowser=false){
  const signature=JSON.stringify(roots.map(row=>[row.path,row.exists]));
  if(preserveBrowser&&signature===state.rootSignature)return;
  state.rootSignature=signature;
  const grid=$("rootGrid");grid.replaceChildren();
  for(const row of roots){
    const button=document.createElement("button");button.className="root";
    button.textContent=`${row.name}\n${row.path}`;button.disabled=!row.exists;
    button.onclick=()=>browse(row.path);grid.append(button);
  }
  if(!preserveBrowser){$("entryGrid").replaceChildren();$("browserPath").textContent=SdI18n.t('launcher.import.chooseSource');}
}
async function refreshImportRoots(preserveBrowser=true,silent=false){try{const data=await api("/api/launcher/filesystem/roots");renderRoots(data.roots||[],preserveBrowser);}catch(error){if(!silent)toast(error.message);}}
async function loadRoots(){try{const [data,settings]=await Promise.all([api("/api/launcher/filesystem/roots"),api("/api/launcher/import/settings")]);$("allowedImportRoots").value=(settings.allowed_import_roots||[]).join("\n");renderRoots(data.roots||[],false);}catch(error){toast(error.message);}}
$("refreshImportRoots").onclick=()=>refreshImportRoots(true,false);
$("saveImportRoots").onclick=async()=>{
  const roots=$("allowedImportRoots").value.split(/\r?\n/).map(value=>value.trim()).filter(Boolean);
  try{
    await api("/api/launcher/import/settings",{method:"PUT",body:JSON.stringify({allowed_import_roots:roots})});
    toast(SdI18n.t('launcher.import.rootsSaved'));
    await loadRoots();
  }catch(error){toast(error.message);}
};
async function browse(path){
  try{
    const data=await api(`/api/launcher/filesystem/entries?path=${encodeURIComponent(path)}`);
    state.currentPath=data.current;state.parentPath=data.parent;state.selectedPath="";
    $("browserPath").textContent=data.current;$("browserUp").disabled=!data.parent;
    $("selectedPath").textContent=SdI18n.t('launcher.import.none');
    $("inspectImport").disabled=true;$("importPreview").classList.add("hidden");
    const grid=$("entryGrid");grid.replaceChildren();
    const current=document.createElement("button");current.className="entry";
    current.textContent=SdI18n.t('launcher.import.selectCurrentDir');
    current.onclick=()=>selectEntry(current,data.current);grid.append(current);
    for(const row of data.entries){
      const button=document.createElement("button");button.className="entry";
      button.textContent=`${row.type==="directory"?"📁":"📄"} ${row.name}`;
      if(row.type==="directory")button.onclick=()=>browse(row.path);
      else button.onclick=()=>selectEntry(button,row.path);
      grid.append(button);
    }
  }catch(error){toast(error.message);}
}
function selectEntry(button,path){document.querySelectorAll(".entry.selected").forEach(node=>node.classList.remove("selected"));button.classList.add("selected");state.selectedPath=path;$("selectedPath").textContent=path;$("inspectImport").disabled=false;}
$("browserUp").onclick=()=>state.parentPath&&browse(state.parentPath);
$("inspectImport").onclick=async()=>{
  try{
    const result=await api("/api/launcher/import/inspect",{method:"POST",body:JSON.stringify({service:$("importService").value,paths:[state.selectedPath]})});
    state.previewToken=result.preview_token;
    const preview=$("importPreview");preview.replaceChildren();
    const heading=document.createElement("h3");
    heading.textContent=SdI18n.t('launcher.import.inspectPassed',{services:result.services.length,files:result.files.length});
    preview.append(heading);
    for(const file of result.files){
      const row=document.createElement("p");
      const suffix=file.will_overwrite?SdI18n.t('launcher.import.overwriteTag'):SdI18n.t('launcher.import.newTag');
      row.textContent=`[${file.service}] ${file.target_name}${suffix}`;
      preview.append(row);
    }
    for(const warning of result.warnings){const row=document.createElement("p");row.className="error";row.textContent=warning;preview.append(row);}
    const apply=document.createElement("button");apply.className="danger";
    apply.textContent=SdI18n.t('launcher.import.confirmApply');apply.onclick=applyImport;
    preview.append(apply);preview.classList.remove("hidden");
  }catch(error){toast(error.message);}
};
async function applyImport(){
  if(!await confirmAction(SdI18n.t('launcher.import.applyTitle'),SdI18n.t('launcher.import.applyConfirm')))return;
  try{
    const result=await api("/api/launcher/import/apply",{method:"POST",body:JSON.stringify({preview_token:state.previewToken})});
    toast(SdI18n.t('launcher.import.appliedToast',{backupDir:result.backup_dir}));
    $("importPreview").classList.add("hidden");
    await refreshStatus();
  }catch(error){toast(error.message);}
}

function renderSecurityState(){
  const mode=state.pinMode;
  $("databaseConfigurationRequired").classList.toggle("hidden",!state.status?.security?.database_configuration_required);
  const error=state.status?.security?.database_error||'';$("databaseConfigError").textContent=error;$("databaseConfigError").classList.toggle("hidden",!error);
  $("securityWarning").classList.toggle("hidden",mode!=="disabled");
  $("pinStatusText").textContent=mode==="enabled"?SdI18n.t('launcher.pin.statusEnabled'):mode==="disabled"?SdI18n.t('launcher.pin.statusDisabled'):SdI18n.t('launcher.pin.statusUndecided');
  $("configurePin").classList.toggle("hidden",mode==="enabled");
  $("disablePin").classList.toggle("hidden",mode!=="enabled");
  updateLockButton();
}
function renderNetworkState(){
  const network=state.status?.network;if(!network)return;
  const radio=document.querySelector(`input[name="networkMode"][value="${network.mode}"]`);if(radio)radio.checked=true;
  $("saveNetworkMode").disabled=Boolean(network.applying);
  $("networkMessage").textContent=network.last_error||network.warning||(network.applying?SdI18n.t('launcher.network.applying'):network.mode==="global"?SdI18n.t('launcher.network.statusGlobal'):SdI18n.t('launcher.network.statusLocal'));
}
$("configurePin").onclick=async()=>{if(await showPinDialog(true))await refreshStatus();};
$("disablePin").onclick=async()=>{
  if(!await ensureAdmin())return;
  if(!await confirmAction(SdI18n.t('launcher.pin.disableConfirmTitle'),SdI18n.t('launcher.pin.disableConfirmText')))return;
  try{
    await api("/api/launcher/auth/disable",{method:"POST"});
    state.pinMode="disabled";state.unlocked=true;state.databaseAccess=false;clearManagedCredentials();
    toast(SdI18n.t('launcher.pin.disabledToast'));await refreshStatus();
  }catch(error){toast(error.message);}
};
$("saveNetworkMode").onclick=async()=>{
  const selected=document.querySelector('input[name="networkMode"]:checked');
  if(!selected||!await ensureAdmin())return;
  const mode=selected.value;
  const remote=!['127.0.0.1','localhost','::1'].includes(window.location.hostname);
  const warning=mode==="local"&&remote?SdI18n.t('launcher.network.confirmLocalRemote'):SdI18n.t('launcher.network.confirmApply');
  if(!await confirmAction(SdI18n.t('launcher.network.apply'),warning))return;
  try{
    const result=await api("/api/launcher/settings/network",{method:"PUT",body:JSON.stringify({mode})});
    toast(result.warning||SdI18n.t('launcher.network.switchingToast'));
    if(mode==="local"&&remote){$("networkMessage").textContent=SdI18n.t('launcher.network.remoteDisconnectHint');}
    else setTimeout(refreshStatus,1500);
  }catch(error){toast(error.message);}
};

$("configureDatabase").onclick=()=>showPage("credentials");
SdI18n.onChange(()=>{
  buildPinPad();
  renderServices();
  renderSecurityState();
  renderNetworkState();
  renderClock();
  if($("opcuaPage").classList.contains("active"))renderOpcuaEndpoints();
});
buildPinPad();refreshStatus();setInterval(refreshStatus,2000);setInterval(()=>{if($("importPage").classList.contains("active"))refreshImportRoots(true,true);},1000);
