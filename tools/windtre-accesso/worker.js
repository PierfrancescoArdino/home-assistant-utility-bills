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
function record(e){
  const line=describe(e);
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
chrome.webRequest.onBeforeRedirect.addListener(record,filter);
chrome.runtime.onMessage.addListener((msg,sender,reply)=>{
  if(sender.id!==chrome.runtime.id)return;
  enqueue(async()=>{
    if(msg==='sync-on'||msg==='sync-off')await configureSync(msg==='sync-on');
    if(msg==='start')await chrome.storage.session.set({active:true,rows:[]});
    if(msg==='stop')await chrome.storage.session.set({active:false});
    if(msg==='clear')await chrome.storage.session.remove(['active','rows']);
    const s=await chrome.storage.session.get(['active','rows']);
    reply({active:!!s.active,rows:s.rows||[],...await chrome.storage.local.get(["syncStatus","refresh","lastExchange","lastBillCheck"])});
  }).catch(()=>reply({error:true}));
  return true;
});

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
    if(!visible?.isList && !visible?.numbers?.length)return;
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
  const numbers=list?.numbers||[];
  if(list?.isList||numbers.length)await chrome.storage.local.set({lastBillCheck:Date.now()});
  const done=await chrome.storage.local.get(null);
  const number=numbers.find(n=>!done['saved-'+n]);
  if(!number && list?.unavailable)return status('Sincronizzazione attiva. WINDTRE indica PDF temporaneamente indisponibili. Nuovo controllo tra 6 ore.');
  if(!number && list?.isList && !numbers.length)return status('Sincronizzazione attiva. Nessun PDF scaricabile visibile. Nuovo controllo tra 6 ore.');
  if(!number)return status(numbers.length?'Pagina controllata. Tutte le bollette visibili sono già scaricate.':'Apri il gruppo della fornitura per rendere visibili i pulsanti Scarica.');
  await chrome.storage.session.set({pending:{number,at:Date.now()}});
  await chrome.alarms.create('bill-timeout',{delayInMinutes:2.1});
  const clicked=await chrome.tabs.sendMessage(tabId,{action:'download',number}).catch(()=>false);
  if(!clicked)await chrome.storage.session.remove('pending');
  await status(clicked?'In attesa del PDF da WINDTRE.':'La pagina è cambiata. Riprovare.');
}
async function configureSync(start){
  await chrome.storage.session.remove('reentry');
  await chrome.alarms.clear('reentry-check');
  if(!start){
    await chrome.storage.local.remove('pollEnabled');
    await chrome.storage.session.remove(['tabId','pending']);
    await chrome.alarms.clear('bills');
    return status('Sincronizzazione ferma.');
  }
  const [tab]=await chrome.tabs.query({active:true,currentWindow:true});
  if(!tab?.url?.startsWith('https://my.windtrelucegas.it/'))return status('Apri Visualizza bollette nel portale Energia.');
  const list=await chrome.tabs.sendMessage(tab.id,{action:'list'}).catch(()=>null);
  if(!list?.isList && !list?.numbers?.length)return status('Apri Bollette ed espandi una fornitura. Se hai appena installato l’estensione, ricarica la pagina.');
  await chrome.storage.local.set({pollEnabled:true});
  await chrome.storage.session.set({tabId:tab.id,page:tab.url});
  await chrome.alarms.create('bills',{periodInMinutes:360});
  await scan();
}
const billingPage='https://my.windtrelucegas.it/ac/bollette?source=web';
async function restorePolling(){
  const {pollEnabled}=await chrome.storage.local.get('pollEnabled');
  if(!pollEnabled)return;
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
    await chrome.storage.local.set({['saved-'+pending.number]:true});
    await scan();
  });
});
