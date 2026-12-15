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
    if(msg==='start')await chrome.storage.session.set({active:true,rows:[]});
    if(msg==='stop')await chrome.storage.session.set({active:false});
    if(msg==='clear')await chrome.storage.session.clear();
    const s=await chrome.storage.session.get(['active','rows']);
    reply({active:!!s.active,rows:s.rows||[]});
  }).catch(()=>reply({error:true}));
  return true;
});
