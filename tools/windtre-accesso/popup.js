const el=id=>document.getElementById(id);
async function update(action){
 const state=await chrome.runtime.sendMessage(action);
 if(state.error){el('status').textContent='Errore durante la prova';return;}
 el('status').textContent=(state.active?'In registrazione':'Ferma')+' · '+state.rows.length+' eventi';
 el('log').value=state.rows.join('\n');
}
for(const action of ['start','stop','clear'])el(action).onclick=()=>update(action);
el('copy').onclick=async()=>{el('log').select();try{await navigator.clipboard.writeText(el('log').value)}catch{el('status').textContent='Premi Ctrl+C per copiare';}};
update('state');
