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
for(const action of ['start','stop','clear','sync-on','sync-off'])el(action).onclick=()=>update(action);
el('copy').onclick=async()=>{el('log').select();try{await navigator.clipboard.writeText(el('log').value)}catch{el('status').textContent='Premi Ctrl+C per copiare';}};
update('state');

chrome.storage.onChanged.addListener((changes,area)=>{
 if(area==='local'&&(changes.lastExchange||changes.refresh||changes.syncStatus||changes.lastBillCheck))update('state');
});
