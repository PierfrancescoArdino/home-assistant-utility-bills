const el=id=>document.getElementById(id);
async function update(action){
 const state=await chrome.runtime.sendMessage(action);
 if(state.error){el('status').textContent='Errore durante la prova';return;}
 el('status').textContent=(state.active?'In registrazione':'Ferma')+' · '+state.rows.length+' eventi';
 el('sync').textContent=(state.syncStatus||'Apri Bollette per attivare i download.')+(state.lastBillCheck?' · Ultima lettura elenco: '+new Date(state.lastBillCheck).toLocaleString('it-IT'):'');
 const when=x=>new Date(x.at).toLocaleString()+' · '+(x.status?'HTTP '+x.status:'errore di rete');
 const exchange=state.lastExchange;
 const labels={refresh:'rinnovo',email:'accesso con OTP',unknown:'tipo non identificato'};
 const last=exchange?'Ultimo scambio osservato: '+labels[exchange.kind]+' · '+when(exchange):'Nessuna nuova chiamata al servizio token osservata.';
 el('refresh').textContent=last+(state.refresh?' · Ultimo rinnovo riconosciuto: '+when(state.refresh):' · Nessun rinnovo riconosciuto.');
 el('log').value=state.rows.join('\n');
}
for(const action of ['start','stop','clear','sync-off'])el(action).onclick=()=>update(action);
el('copy').onclick=async()=>{el('log').select();try{await navigator.clipboard.writeText(el('log').value)}catch{el('status').textContent='Premi Ctrl+C per copiare';}};

el('find-supplies').onclick=async()=>{
  const result=await chrome.runtime.sendMessage({action:'supplies'});
  const choices=el('supplies');
  choices.replaceChildren();
  if(!result?.supplies?.length){
    choices.textContent='Apri la pagina Bollette del portale Energia e riprova.';
    return;
  }
  for(const point of result.supplies){
    const label=document.createElement('label');
    label.style.display='block';
    const input=document.createElement('input');
    input.type='checkbox';
    input.value=point;
    input.checked=result.selected.includes(point);
    label.append(input,point.replace('POD:','Luce · ').replace('PDR:','Gas · '));
    choices.append(label);
  }
};
el('sync-on').onclick=()=>{
  const selected=[...el('supplies').querySelectorAll('input:checked')].map(input=>input.value);
  return update({action:'sync-on',selected});
};

update('state');

chrome.storage.onChanged.addListener((changes,area)=>{
 if(area==='local'&&(changes.lastExchange||changes.refresh||changes.syncStatus||changes.lastBillCheck))update('state');
});
