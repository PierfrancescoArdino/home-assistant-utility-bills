const words = new Set(('ac oa auth authentication authorize authorization login welcome fw passwordless email mail verification verify validate confirm confirmation challenge otp otps request send check code callback redirect sso s SAML2 saml saml2 oidc oauth oauth2 connect protocol openid-connect realms token refresh exchange session sessions dashboard energy energia lucegas gateway api v1 customer contract bill document download start init identity public private access sign-in signin signon authenticate accesso').toLowerCase().split(' '));
function describe(event) {
  const url = new URL(event.url);
  const energy = /(^|\.)windtrelucegas\.it$/.test(url.hostname);
  if (!energy && !/(^|\.)windtre\.it$/.test(url.hostname)) return;
  if (!['main_frame','xmlhttprequest'].includes(event.type)) return;
  const path = url.pathname.split('/').filter(Boolean).slice(0,12)
    .map(s => words.has(s.toLowerCase()) ? s.toLowerCase() : '*');
  const phase = energy ? 'Energia' : 'WINDTRE';
  const method = ['GET','POST','OPTIONS'].includes(event.method) ? event.method : 'altro';
  return [phase,event.type==='main_frame'?'pagina':'richiesta',method,'/'+path.join('/'),event.statusCode].join(' ');
}
let queue=Promise.resolve();
function enqueue(fn){queue=queue.catch(()=>{}).then(fn);return queue;}
function ssoRedirectLine(event) {
  const origin=new URL(event.url);
  if(event.type!=='main_frame' || origin.origin!=='https://my.windtrelucegas.it'
      || origin.pathname!=='/ac/bollette.sso' || !event.redirectUrl)return null;
  const target=new URL(event.redirectUrl);
  const known=['https://my.windtrelucegas.it','https://ac.windtre.it'].includes(target.origin);
  const path=/^\/ac\/bollette(?:\.html|\.sso)?\/?$/.test(target.pathname)?target.pathname:'/*';
  const destination=known ? target.hostname+path : 'altra destinazione';
  const cookie=Array.isArray(event.responseHeaders)
    ? (event.responseHeaders.some(header=>header.name.toLowerCase()==='set-cookie') ? 'presente' : 'assente')
    : 'non osservabile';
  return 'Energia SSO HTTP '+event.statusCode+' → '+destination+' · Set-Cookie: '+cookie;
}
function record(e){
  const line=ssoRedirectLine(e)||describe(e);
  if(!line)return;
  enqueue(async()=>{
    const s=await chrome.storage.session.get(['active','rows']);
    if(!s.active)return;
    const rows=s.rows||[];
    if(rows.length<300 && rows.at(-1)!==line)await chrome.storage.session.set({rows:[...rows,line]});
  });
}
const filter={urls:['https://*.windtre.it/*','https://*.windtrelucegas.it/*'],types:['main_frame','xmlhttprequest']};
chrome.webRequest.onCompleted.addListener(record,filter);
const ssoFilter={urls:['https://my.windtrelucegas.it/ac/bollette.sso*'],types:['main_frame']};
chrome.webRequest.onBeforeRedirect.addListener(record,ssoFilter,['responseHeaders','extraHeaders']);
chrome.webRequest.onBeforeRedirect.addListener(event=>{
  if(!ssoRedirectLine(event))record(event);
},filter);
chrome.runtime.onMessage.addListener((msg,sender,reply)=>{
  if(sender.id!==chrome.runtime.id || sender.url!==chrome.runtime.getURL('popup.html'))return;
  enqueue(async()=>{
    if(msg?.action==='supplies'){
      const list=await activeBills();
      const {suppliesSelected}=await chrome.storage.local.get('suppliesSelected');
      reply({supplies:list?.supplies||[],selected:suppliesSelected||[]});
      return;
    }
    if(msg?.action==='sync-on')await configureSync(true,msg.selected);
    if(msg==='sync-off')await configureSync(false);
    if(msg==='start')await chrome.storage.session.set({active:true,rows:[]});
    if(msg==='stop')await chrome.storage.session.set({active:false});
    if(msg==='clear')await chrome.storage.session.remove(['active','rows']);
    const s=await chrome.storage.session.get(['active','rows']);
    reply({active:!!s.active,rows:s.rows||[],...await chrome.storage.local.get(["syncStatus","refresh","lastExchange","lastBillCheck"])});
  }).catch(()=>reply({error:true}));
  return true;
});

function authorizationScheme(header) {
  if(!header)return 'assente';
  const value=header.value?.trim()||'';
  const standard=/^(bearer|basic|digest|dpop|jwt|token|negotiate|hmac)[ \t]+\S/i.exec(value);
  if(standard)return standard[1].toLowerCase();
  if(/^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/.test(value))return 'forma JWT senza prefisso';
  return value?'altro':'presente, valore non disponibile';
}

// Retain the credential type and allowlisted header names for Energy bill paths.
function energyAuthLine(event) {
  const url=new URL(event.url);
  const api=/^\/(?:[^/]+\/)*api\/v1\/(customer(?:\/contract(?:\/[^/]+\/bill)?)?|document\/(?:download\/[^/]+|[^/]+\/bill))\/?$/i;
  const match=api.exec(url.pathname);
  if(!match || !['GET','POST'].includes(event.method))return null;
  const route=match[1].replace(/^(customer\/contract\/)[^/]+(\/bill)$/i,'$1*$2')
    .replace(/^(document\/download\/)[^/]+$/i,'$1*')
    .replace(/^(document\/)[^/]+(\/bill)$/i,'$1*$2');
  const headers=event.requestHeaders||[];
  const names=new Set(headers.map(header=>header.name.toLowerCase()));
  const authorization=headers.find(header=>header.name.toLowerCase()==='authorization');
  const scheme=authorizationScheme(authorization);
  const related=['dpop','x-api-key','client_id','client_secret','x-client-id','x-client-secret',
    'x-auth-token','x-access-token','x-authorization','x-session-id','x-csrf-token','x-xsrf-token'];
  const present=related.filter(name=>names.has(name));
  return 'Energia '+event.method+' '+url.hostname+' /…/api/v1/'+route
    +' · Authorization: '+scheme+' · Cookie: '+(names.has('cookie')?'presente':'assente')
    +' · Header aggiuntivi: '+(present.join(', ')||'nessuno tra quelli verificati');
}
chrome.webRequest.onSendHeaders.addListener(event=>{
  const line=energyAuthLine(event);
  if(!line)return;
  enqueue(async()=>{
    const {active,rows=[]}=await chrome.storage.session.get(['active','rows']);
    if(active && rows.length<300 && !rows.includes(line))await chrome.storage.session.set({rows:[...rows,line]});
  });
},{urls:['https://*.windtrelucegas.it/*'],types:['xmlhttprequest']},['requestHeaders','extraHeaders']);

// Observe the grant label and HTTP outcome. Only the timestamp and outcome persist.
const tokenFilter={urls:['https://apigw.windtre.it/oauth2/token'],types:['xmlhttprequest']};
chrome.webRequest.onBeforeRequest.addListener(e=>{
  if(e.method!=='POST')return;
  const grant=e.requestBody?.formData?.grant_type?.[0];
  const kind=grant==='refresh_token'?'refresh':
    grant==='urn:ietf:params:oauth:grant-type:code:email'?'email':'unknown';
  enqueue(()=>chrome.storage.session.set({['refresh-'+e.requestId]:kind}));
},tokenFilter,['requestBody']);
async function finishRefresh(e){
  const key='refresh-'+e.requestId;
  if(e.method!=='POST')return;
  const kind=(await chrome.storage.session.get(key))[key]||'unknown';
  await chrome.storage.session.remove(key);
  const lastExchange={at:Date.now(),status:e.statusCode||0,kind};
  await chrome.storage.local.set(kind==='refresh'?{lastExchange,refresh:lastExchange}:{lastExchange});
}
chrome.webRequest.onCompleted.addListener(e=>enqueue(()=>finishRefresh(e)),tokenFilter);
chrome.webRequest.onErrorOccurred.addListener(e=>enqueue(()=>finishRefresh(e)),tokenFilter);

async function status(text){await chrome.storage.local.set({syncStatus:text});}
async function scan(){
  const {tabId,page,pending}=await chrome.storage.session.get(['tabId','page','pending']);
  if(!tabId)return;
  if(pending && Date.now()-pending.at<120000)return;
  if(pending){
    await chrome.storage.session.remove(['pending','tabId']);
    return status('Download senza conferma. Controlla Chrome, poi riattiva la sincronizzazione.');
  }
  const tab=await chrome.tabs.get(tabId).catch(()=>null);
  const url=tab?.url ? new URL(tab.url) : null;
  const expired=url?.origin==='https://my.windtrelucegas.it' && url.pathname.replace(/\/$/,'')==='/sessione-scaduta';
  const {reentry}=await chrome.storage.session.get('reentry');
  if(reentry || expired){
    if(!reentry){
      await chrome.storage.session.set({reentry:{since:Date.now(),clicked:false}});
      await chrome.alarms.create('reentry-check',{periodInMinutes:1});
      await status('Sessione Energia scaduta. Rientro tramite Area Clienti.');
      await chrome.tabs.update(tabId,{url:'https://ac.windtre.it/dashboard'});
      return;
    }
    if(Date.now()-reentry.since>180000 || !tab || (url?.hostname==='ac.windtre.it' && url.pathname.includes('/auth/login'))){
      await chrome.storage.session.remove(['reentry','tabId']);
      await chrome.alarms.clear('reentry-check');
      return status('Rientro da completare. Accedi e riattiva dalla pagina Bollette.');
    }
    if(url?.hostname==='ac.windtre.it' && url.pathname.startsWith('/dashboard') && !reentry.clicked){
      // Mark before clicking because navigation can disconnect the message channel.
      await chrome.storage.session.set({reentry:{...reentry,clicked:true}});
      const outcome=await chrome.tabs.sendMessage(tabId,{action:'rientro'}).catch(()=>null);
      if(outcome==='attesa')await chrome.storage.session.set({reentry:{...reentry,clicked:false}});
      return;
    }
    if(url?.hostname!=='my.windtrelucegas.it' || expired)return;
    const visible=await chrome.tabs.sendMessage(tabId,{action:'list'}).catch(()=>null);
    if(!visible?.isList && !visible?.bills?.length)return;
    await chrome.storage.session.remove('reentry');
    await chrome.alarms.clear('reentry-check');
    await chrome.storage.session.set({page:tab.url});
    return scan();
  }
  if(!tab||tab.url!==page){
    await chrome.storage.session.remove('tabId');
    return status('Scheda chiusa o accesso scaduto. Accedi e riattiva dalla pagina Bollette.');
  }
  const list=await chrome.tabs.sendMessage(tabId,{action:'list'}).catch(()=>null);
  const bills=list?.bills||[];
  if(list?.isList||bills.length)await chrome.storage.local.set({lastBillCheck:Date.now()});
  const done=await chrome.storage.local.get(null);
  const selected=done.suppliesSelected;
  if(!selected?.length)return status('Seleziona le forniture nel popup WINDTRE e riattiva i download.');
  const wanted=bills.filter(bill=>selected.includes(bill.supply));
  const numbers=new Map();
  for(const bill of bills)numbers.set(bill.number,(numbers.get(bill.number)||0)+1);
  const next=wanted.find(bill=>!done['saved-'+bill.key] &&
    !(numbers.get(bill.number)===1 && done['saved-'+bill.number]));
  if(!next){
    if(wanted.length)return status('Bollette delle forniture selezionate già scaricate.');
    if(list?.unavailable)return status('WINDTRE indica PDF temporaneamente indisponibili.');
    return status('Nessun PDF associato alle forniture selezionate. Espandi le forniture e controlla la pagina.');
  }
  await chrome.storage.session.set({pending:{...next,at:Date.now()}});
  await chrome.alarms.create('bill-timeout',{delayInMinutes:2.1});
  const clicked=await chrome.tabs.sendMessage(tabId,{action:'download',key:next.key}).catch(()=>false);
  if(!clicked)await chrome.storage.session.remove('pending');
  await status(clicked?'In attesa del PDF da WINDTRE.':'La pagina è cambiata. Riprovare.');
}
async function activeBills(){
  const [tab]=await chrome.tabs.query({active:true,currentWindow:true});
  if(!tab?.url)return null;
  const url=new URL(tab.url);
  if(url.origin!=='https://my.windtrelucegas.it' || url.pathname.replace(/\/$/,'')!=='/ac/bollette')return null;
  const list=await chrome.tabs.sendMessage(tab.id,{action:'list'}).catch(()=>null);
  return list?.isList ? {...list,tab} : null;
}
async function configureSync(start,selected){
  await chrome.storage.session.remove('reentry');
  await chrome.alarms.clear('reentry-check');
  if(!start){
    await chrome.storage.local.remove('pollEnabled');
    await chrome.storage.session.remove(['tabId','pending']);
    await chrome.alarms.clear('bills');
    return status('Sincronizzazione ferma.');
  }
  const list=await activeBills();
  if(!list)return status('Apri Visualizza bollette nel portale Energia. Dopo l’aggiornamento ricarica la pagina.');
  if(!Array.isArray(selected)||!selected.length||selected.some(point=>!list.supplies.includes(point))){
    return status('Seleziona le forniture da scaricare prima di attivare.');
  }
  const {tab}=list;
  await chrome.storage.local.set({pollEnabled:true,suppliesSelected:[...new Set(selected)]});
  await chrome.storage.session.set({tabId:tab.id,page:tab.url});
  await chrome.alarms.create('bills',{periodInMinutes:360});
  await scan();
}
const billingPage='https://my.windtrelucegas.it/ac/bollette?source=web';
async function restorePolling(){
  const {pollEnabled}=await chrome.storage.local.get('pollEnabled');
  if(!pollEnabled)return;
  const {suppliesSelected}=await chrome.storage.local.get('suppliesSelected');
  if(!suppliesSelected?.length)return status('Seleziona le forniture per riprendere i download.');
  const {tabId}=await chrome.storage.session.get('tabId');
  if(tabId && await chrome.tabs.get(tabId).catch(()=>null))return;
  await chrome.alarms.create('bills',{periodInMinutes:360});
  const restored=await chrome.tabs.query({url:'https://my.windtrelucegas.it/ac/bollette*'});
  const tab=restored.find(t=>t.url===billingPage) ||
    await chrome.tabs.create({url:'https://ac.windtre.it/dashboard',active:false});
  await chrome.storage.session.set({tabId:tab.id,page:billingPage});
  if(tab.url!==billingPage){
    await chrome.storage.session.set({reentry:{since:Date.now(),clicked:false}});
    await chrome.alarms.create('reentry-check',{periodInMinutes:1});
  }
  await status('Ripresa del controllo dopo il riavvio di Chrome.');
  if(tab.status==='complete')await scan();
}
chrome.runtime.onStartup.addListener(()=>enqueue(restorePolling));
chrome.alarms.onAlarm.addListener(a=>{
  if(a.name==='reentry-check'){enqueue(async()=>{if((await chrome.storage.session.get('reentry')).reentry)await scan();else await chrome.alarms.clear('reentry-check');});return;}
  if(a.name==='bill-timeout'){enqueue(async()=>{if((await chrome.storage.session.get('pending')).pending)await scan();});return;}
  if(a.name!=='bills')return;
  enqueue(async()=>{
    const s=await chrome.storage.session.get(['tabId','page','pending']);
    if(!s.tabId)return;
    const tab=await chrome.tabs.get(s.tabId).catch(()=>null);
    if(!s.pending && tab?.url===s.page)await chrome.tabs.reload(s.tabId);
    else await scan();
  });
});
chrome.tabs.onUpdated.addListener((id,change)=>{
  if(change.status==='complete')enqueue(async()=>{
    const {tabId,reentry}=await chrome.storage.session.get(['tabId','reentry']);
    if(tabId===id)return scan();
    if(reentry?.clicked && tabId){
      const child=await chrome.tabs.get(id).catch(()=>null);
      if(child?.openerTabId===tabId && child.url?.startsWith('https://my.windtrelucegas.it/')){
        await chrome.storage.session.set({tabId:id});
        await scan();
      }
    }
  });
});
function portalPDF(item){
  if(!/\.pdf$/i.test(item.filename))return false;
  try{return [item.url,item.finalUrl].some(s=>s && new URL(s).origin==='https://my.windtrelucegas.it');}
  catch{return false;}
}
chrome.downloads.onDeterminingFilename.addListener((item,suggest)=>{
  if(!portalPDF(item))return;
  enqueue(async()=>{
    const {pending}=await chrome.storage.session.get('pending');
    if(!pending||pending.downloadId!=null||Date.now()-pending.at>120000){suggest();return;}
    await chrome.storage.session.set({pending:{...pending,downloadId:item.id}});
    suggest({filename:'windtre-'+pending.number+'.pdf',conflictAction:'uniquify'});
  }).catch(()=>suggest());
  return true;
});
chrome.downloads.onChanged.addListener(delta=>{
  if(!['complete','interrupted'].includes(delta.state?.current))return;
  enqueue(async()=>{
    const {pending}=await chrome.storage.session.get('pending');
    if(pending?.downloadId!==delta.id)return;
    await chrome.storage.session.remove('pending');
    if(delta.state.current==='interrupted'){
      await chrome.storage.session.remove('tabId');
      return status('Download interrotto. Verifica la cartella e riattiva.');
    }
    await chrome.storage.local.set({['saved-'+(pending.key||pending.number)]:true});
    await scan();
  });
});
