// Utility Bills | Lovelace views backed by the same admin-only ledger.
const money = v => new Intl.NumberFormat('it-IT',{style:'currency',currency:'EUR'}).format(v/100);
const fmt = (v,n=1) => Number(v).toLocaleString('it-IT',{maximumFractionDigits:n});
const date = v => v ? new Date(v).toLocaleDateString('it-IT') : '—';
const escape = s => String(s??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
const labels = {electricity:'Luce',gas:'Gas',water:'Acqua',internet:'Internet'};
const title = s => (labels[s.utility]||s.utility)+' · '+s.provider.toUpperCase();
const colors = ['#368baf','#dc8848','#199789','#8774c8','#cf6079','#86a244'];
const sum = (rows,fn) => rows.reduce((v,r)=>v+fn(r),0);
const valid = r => r.consumption!=null && r.consumption!=='' && Number.isFinite(+r.consumption) && !!r.consumption_unit;
const cache = new WeakMap();
function ledger(h,property_id='',force=false){
  const key=h.connection||h.callWS;
  if(!cache.has(key))cache.set(key,new Map());
  const m=cache.get(key), last=m.get(property_id);
  if(!force && last && Date.now()-last.time<15000)return last.data;
  const data=(async()=>{
    const page=offset=>h.callWS({type:'utility_bills/list',property_id,status:'approved',limit:100,offset});
    const d=await page(0);
    while(d.items.length<d.total){
      const next=await page(d.items.length);
      if(!next.items.length || next.total!==d.total)throw Error('Registro modificato');
      d.items.push(...next.items);
    }
    return d;
  })();
  m.set(property_id,{time:Date.now(),data});
  return data;
}
const adjustment = "Conguaglio con consumi già fatturati. Il volume indica l’intero periodo ed è escluso dal prezzo medio.";
const css=`
:host{display:block;min-width:0;--accent:var(--primary-color,#168ba3)}
*{box-sizing:border-box}
ha-card{display:block;padding:18px;overflow:hidden;font-size:14px;line-height:1.45;color:var(--primary-text-color);overflow-wrap:anywhere}
header,.row,.tools,.legend{display:flex;align-items:center;gap:9px;flex-wrap:wrap}
header ha-icon{padding:9px;border-radius:13px;background:color-mix(in srgb,var(--accent) 12%,transparent)}
header{margin-bottom:14px;font-weight:600;font-size:16px}
ha-icon{color:var(--accent);--mdc-icon-size:22px}
.row{justify-content:space-between;padding:9px 0;border-top:1px solid var(--divider-color,#8883)}
strong{font-size:clamp(24px,6vw,32px);line-height:1.35;display:block;font-weight:600;letter-spacing:-.7px;font-variant-numeric:tabular-nums}
small,footer{display:block;font-size:12px;color:var(--secondary-text-color);margin:4px 0 10px}
footer{margin:12px 0 0}
.tools{margin:12px 0 0}
button,select,a,input{font:inherit;font-size:13px;border:0;border-radius:12px;padding:9px 12px;color:var(--primary-text-color);background:var(--secondary-background-color,#8882);cursor:pointer;max-width:100%;text-decoration:none}
button:hover,a:hover,.on{background:var(--accent);color:var(--text-primary-color,white)}
select{border:1px solid var(--divider-color,#8883);border-radius:11px}
.tools button:first-child{background:var(--accent);color:white}
strong{font-variant-numeric:tabular-nums}
footer:empty{display:none}
dialog{background:var(--card-background-color,#fff);color:var(--primary-text-color,#202124);border:none;border-radius:18px;padding:16px;width:min(760px,94vw);max-width:94vw;max-height:88dvh;overflow:auto;overscroll-behavior:contain}
dialog::backdrop{background:rgba(0,0,0,.52)}
dialog header{justify-content:space-between}
dialog iframe{border:0;display:block;width:100%;height:62dvh;margin-top:12px}
dialog .row{padding-block:14px}
dialog a[download]{background:var(--accent);color:white}
dialog .tools{margin:0}
option{background:var(--card-background-color,white)}
button:disabled{opacity:.55}
.dot{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:5px}
.chart{display:flex;gap:3px;height:158px;align-items:end;margin:16px 0 8px}
.chart button{padding:0;flex:1;min-width:0;height:100%;display:flex;flex-direction:column;justify-content:end;align-items:center;font-size:11px;background:transparent;color:inherit}
.chart button i{width:72%;border-radius:5px;background:var(--accent);min-height:2px;margin-bottom:6px}
.chart button[aria-pressed=true]{background:var(--secondary-background-color,#8882);font-weight:bold}
svg{width:100%;height:auto;max-height:160px;display:block}
.legend{font-size:12px;margin:12px 0}.legend b{margin-left:auto}
.ring{height:140px;width:140px;border-radius:50%;margin:16px auto;mask:radial-gradient(circle,transparent 48%,black 49%)}
.warn{color:var(--warning-color,#bf7500)}
`;
const row=(k,v)=>`<div class="row"><span>${escape(k)}</span><b>${escape(v)}</b></div>`;
const button=(k,v,active=false)=>`<button data-action="${escape(k)}" class="${active?'on':''}">${escape(v)}</button>`;
const select=(k,options,value)=>`<select aria-label="${escape(k)}" data-field="${k}">${options.map(([id,n])=>`<option value="${escape(id)}" ${id===value?'selected':''}>${escape(n)}</option>`).join('')}</select>`;
const day=86400000;
function portions(r,period){
  const fallback=[[r.issued.slice(0,7),1]];
  if(!period)return fallback;
  const start=Date.parse(r.period_start),end=Date.parse(r.period_end)+day;
  if(!(end>start) || end-start>day*3660)return fallback;
  const parts=[];
  for(let t=start;t<end;){
    const d=new Date(t), next=Math.min(end,Date.UTC(d.getUTCFullYear(),d.getUTCMonth()+1,1));
    parts.push([d.toISOString().slice(0,7),(next-t)/(end-start)]);
    t=next;
  }
  return parts;
}
const types={
  supply:['Fornitura','file-document-outline'],property:['Immobile','home-outline'],
  statistics:['Statistiche','chart-bar'],estimate:['Stima della spesa','calculator-variant-outline'],
  deadlines:['Prossime scadenze','calendar-clock'],connections:['Collegamenti','connection']
};
class View extends HTMLElement{
  constructor(){
    super();this.attachShadow({mode:'open'});this.seq=0;
    this.shadowRoot.addEventListener('change',e=>{
      const k=e.target.dataset?.field;
      if(!k)return;
      this.opts[k]=e.target.value;
      if(k!=='mese')this.opts.mese='';
      this.draw();
    });
    this.shadowRoot.addEventListener('click',e=>{
      const b=e.target.closest?.('button[data-action]');
      if(b){e.stopPropagation();this.act(b);}
    });
  }
  setConfig(c){
    this.dismiss();this.c={...c};this.opts={anno:c.year?String(c.year):'',criterio:c.basis||'issued',grafico:c.chart||'bars',misura:'EUR',gruppo:'provider',mese:''};
    this.d=null;this.error='';this.open=false;this.load();
  }
  getCardSize(){return 4;}
  set hass(h){
    const changed=h.connection!==this.h?.connection||h.user?.id!==this.h?.user?.id||h.user?.is_admin!==this.h?.user?.is_admin;
    const state=h.states?.[this.c?.meter];
    this.h=h;
    if(changed){this.dismiss();this.d=null;this.load();}
    else if(this.kind==='estimate' && state!==this.state)this.draw();
    this.state=state;
    if(this.child)this.child.hass=h;
  }
  connectedCallback(){
    this.load();
    clearInterval(this.timer);
    this.timer=setInterval(()=>{if(!document.hidden&&!this.open&&!this.dialog)this.load();},60000);
  }
  disconnectedCallback(){clearInterval(this.timer);this.seq++;this.dismiss();}
  async load(force=false){
    if(!this.isConnected||!this.h||!this.c)return;
    const n=++this.seq;
    if(!this.h.user?.is_admin){this.error='Richiesto accesso amministratore';this.draw();return;}
    try{
      const data=await ledger(this.h,this.c.property_id,force);
      if(n!==this.seq)return;
      this.d=data;this.error='';
    }catch{if(n!==this.seq)return;this.error='Registro non disponibile';}
    this.draw();
  }
  get rows(){return this.d.items.filter(r=>!this.c.supply_id||r.supply_id===this.c.supply_id);}
  cost(r){return this.c.property_id?r.view_cost_cents:r.amount_cents;}
  draw(){
    if(!this.c||!this.h)return;
    const [label,defaultIcon]=types[this.kind];
    const utility=this.d?.supplies?.find(s=>s.id===this.c.supply_id)?.utility;
    const [icon,color]=({electricity:['lightning-bolt','#b16815'],gas:['fire','#c65139'],water:['water','#167db0']})[utility]||[defaultIcon,''];
    if(color)this.style.setProperty('--accent',color);
    else this.style.removeProperty('--accent');
    this.caption=this.c.title||label;
    const body=this.error?escape(this.error)+button('retry','Riprova'):!this.d?'Caricamento…':this[this.kind]();
    const root=this.shadowRoot;
    root.innerHTML=`<style>${css}</style><ha-card><header><ha-icon icon="mdi:${icon}"></ha-icon>${escape(this.caption)}</header>${body}<footer role="status">${escape(this.note)}</footer></ha-card>`;
    this.child=null;
    if(this.open&&this.d&&!this.error){
      const child=this.child=document.createElement('utility-bills-card');
      child.setConfig({property_id:this.c.property_id,supply_id:this.c.supply_id,initial_status:this.kind==='property'?'outstanding':'approved',compact:true,show_metrics:false,show_providers:false,notify_service:this.c.notify_service});
      child.hass=this.h;root.querySelector('ha-card').append(child);
    }
  }
  dismiss(){
    const dialog=this.dialog;
    this.dialog=null;
    if(dialog){dialog.close();dialog.remove();}
    if(this.pdfUrl){URL.revokeObjectURL(this.pdfUrl);this.pdfUrl=null;}
  }
  panel(title){
    this.dismiss();
    const d=this.dialog=document.createElement('dialog');
    d.setAttribute('aria-label',title);
    d.innerHTML='<header><span>'+escape(title)+'</span>'+button('close','Chiudi')+'</header><section></section>';
    d.addEventListener('close',()=>{if(this.dialog===d)this.dismiss();},{once:true});
    this.shadowRoot.append(d);
    d.showModal();
    return d;
  }
  history(){
    const d=this.panel('Storico · '+this.caption);
    d.querySelector('section').innerHTML='<small>Fatture approvate · '+this.rows.length+'</small>'+
      this.rows.map((r,i)=>'<div class="row"><div><b>'+date(r.issued)+' · '+money(this.cost(r))+
        '</b><small>'+date(r.period_start)+' – '+date(r.period_end)+'</small></div>'+
        (r.has_pdf?button('invoice:'+i,'Apri PDF'):'PDF non disponibile')+'</div>').join('');
  }
  async #openInvoicePdf(index,fromHistory){
    const r=this.rows[index];
    if(!r?.has_pdf)return;
    const d=this.panel('Bolletta · '+date(r.issued));
    const section=d.querySelector('section');
    section.innerHTML='<div class="tools">'+(fromHistory?button('history','Torna allo storico'):'')+
      '</div><p role="status">Caricamento PDF…</p>';
    const status=section.querySelector('p');
    try{
      const data=await this.h.callWS({type:'utility_bills/pdf',invoice:r.key});
      if(this.dialog!==d||!d.open)return;
      const raw=atob(data.base64);
      if(!raw.slice(0,1024).includes('%PDF-'))throw Error('Invalid PDF');
      const blob=new Blob([Uint8Array.from(raw,c=>c.charCodeAt(0))],{type:'application/pdf'});
      const url=this.pdfUrl=URL.createObjectURL(blob);
      const download=document.createElement('a'),tab=document.createElement('a');
      download.href=tab.href=url;
      download.download='bolletta-'+r.issued+'.pdf';download.textContent='Scarica PDF';
      tab.target='_blank';tab.rel='noopener noreferrer';tab.textContent='Apri in una scheda';
      section.querySelector('.tools').append(download,tab);
      status.remove();
      const frame=document.createElement('iframe');
      frame.title='Anteprima PDF';frame.src=url;section.append(frame);
    }catch{
      status.textContent='Impossibile aprire il PDF. Riprova.';
      status.insertAdjacentHTML('afterend',button(fromHistory?'invoice:'+index:'pdf','Riprova'));
    }
  }
  async act(b){
    const a=b.dataset.action;
    if(a==='close')return this.dismiss();
    if(a==='history'&&this.kind==='supply')return this.history();
    if(a==='pdf')return this.#openInvoicePdf(0,false);
    if(a.startsWith('invoice:'))return this.#openInvoicePdf(Number(a.slice(8)),true);
    if(a==='retry')return this.load(true);
    if(a==='history'){this.open=!this.open;if(!this.open)return this.load(true);this.draw();return;}
    if(a.startsWith('month')){this.opts.mese=a.slice(5);this.draw();return;}
    b.disabled=true;
    try{
      if(a.startsWith('sync:')){
        await this.h.callService('utility_bills','sync',{source_id:a.slice(5)});
        this.note='Controllo completato. Verifica lo stato del collegamento.';await this.load(true);
      }
    }catch{this.shadowRoot.querySelector('footer').textContent='Operazione non riuscita. Riprova.';}
    finally{b.disabled=false;}
  }
  supply(){
    const s=this.d.supplies.find(x=>x.id===this.c.supply_id);
    if(!s)return 'Seleziona una fornitura nell’editor.';
    if(!this.c.title)this.caption=title(s);
    const [r,p]=this.rows;
    if(!r)return 'Nessuna bolletta approvata.';
    const delta=p?this.cost(r)-this.cost(p):null;
    return `<strong>${money(this.cost(r))}</strong><small>${date(r.period_start)} – ${date(r.period_end)}</small>
    ${row('Emissione',date(r.issued))}${row('Scadenza',date(r.due))}
    ${row('Consumo fornitura',valid(r)?fmt(r.consumption,3)+' '+r.consumption_unit:'Non disponibile')}
    ${valid(r)&&+r.consumption>0&&!r.usage_adjustment?row('Costo medio lordo',fmt(r.amount_cents/100/r.consumption,4)+' €/'+r.consumption_unit):''}
    ${r.usage_estimated?'<small>Il volume comprende una lettura stimata.</small>':''}
    ${r.usage_adjustment?'<small>'+adjustment+'</small>':''}
    ${this.c.property_id?row('Totale fattura',money(r.amount_cents)):(r.share_cents!==r.amount_cents?row('Quota rimborsabile',money(r.share_cents)):'')}
    ${p&&valid(r)&&valid(p)&&r.consumption_unit===p.consumption_unit&&!r.usage_adjustment&&!p.usage_adjustment?
       row('Variazione consumo',(+r.consumption>+p.consumption?'+':'')+fmt(+r.consumption- +p.consumption,3)+' '+r.consumption_unit):''}
    ${p?row('Rispetto alla precedente',(delta>0?'+':'')+money(delta)):''}
    <div class="tools">${r.has_pdf?button('pdf','PDF ultima bolletta'):''}${button('history',this.open?'Chiudi':'Storico',this.open)}</div>`;
  }
  property(){
    const t=this.d.totals,p=this.d.properties.find(x=>x.id===this.c.property_id);
    if(this.c.property_id&&!p)return 'Immobile non disponibile';
    if(!this.c.title)this.caption=p?.name||'Tutte le utenze';
    return `<strong>${money(t.cost_cents)}</strong><small>Spesa registrata · ${t.count} bollette</small>
    ${row('Anno corrente',money(t.year_cost))}${row('Mese corrente',money(t.month_cost))}
    ${t.outstanding||t.reimbursed?row('Da rimborsare',money(t.outstanding))+row('Rimborsato',money(t.reimbursed)):''}
    ${t.review_count?row('Da verificare',t.review_count):''}
    ${this.c.details===false?'':button('history',this.open?'Chiudi':'Bollette e resoconto',this.open)}`;
  }
  deadlines(){
    const today=new Date().toLocaleDateString('sv-SE',{timeZone:this.h.config?.time_zone});
    const pending=this.rows.filter(r=>r.due&&r.supplier_state!=='paid'&&!r.archived);
    const upcoming=pending.filter(r=>r.due>=today).sort((a,b)=>a.due.localeCompare(b.due));
    const previous=pending.length-upcoming.length;
    return (upcoming.slice(0,5).map(r=>row(date(r.due)+' · '+title(r),money(r.amount_cents))).join('')||
      '<small>Nessuna scadenza futura registrata.</small>')+
      (previous?row('Scadenze passate da verificare',previous):'')+
      '<small>Importi originali. Se manca la conferma di pagamento, verifica sul portale.</small>';
  }
  connections(){
    const sources=this.d.sources.filter(s=>['portal','imap','aqp_http'].includes(s.kind||'imap'));
    const deferred=s=>s.active&&s.provider==='windtre'&&s.health?.state==='error'&&
      (s.health.sync_reason==='portal_protected'||s.health.last_scan?.gateway?.some(
        step=>step?.redirect==='other_host'&&step.dns_suffix==='perfdrive.com'));
    if(this.c.compact){
      const it=this.h.language?.startsWith('it');
      const labels=it?{ok:'Sincronizzato',auth_required:'Accesso richiesto',error:'Errore'}:
        {ok:'Synced',auth_required:'Sign in again',error:'Error'};
      return '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(min(134px,100%),1fr));gap:8px">'+
        sources.filter(s=>s.active||s.provider==='windtre').map(s=>{
          const state=!s.active?'paused':s.health?.session_state==='error'?'error':s.health?.state;
          const name=s.name==='Primary mailbox'?'Email':s.name==='WINDTRE Luce e Gas'?'WINDTRE':s.name==='MyAQP HTTP'?'MyAQP':s.name;
          const color=state==='paused'?'#999':state==='ok'?'#208570':'#c27112';
          const summary=state==='paused'?(it?'Portale in pausa':'Portal paused'):
            deferred(s)?(it?'Riprova in automatico':'Automatic retry'):
            labels[state]||(it?'Da verificare':'Check status');
          return `<a href="${escape(this.c.details_path?.match(/^\/[a-z0-9_-]+\/[a-z0-9_-]+$/i)?.[0]||'/config/integrations/integration/utility_bills')}" style="color:inherit;text-decoration:none;padding:9px;border:1px solid var(--divider-color,#aaa);border-radius:12px"><b>${escape(name)}</b><small><i class="dot" style="background:${color}"></i>${escape(summary)}</small></a>`;
        }).join('')+'</div>';
    }
    const status={ok:'Sincronizzato',auth_required:'Accesso richiesto',error:'Errore',not_checked:'Da verificare',paused:'In pausa'};
    return sources.map(s=>{
      const state=s.active?s.health?.state:'paused';
      const last=s.active&&s.health?.last_success;
      const checked=last?new Date(last).toLocaleString('it-IT',{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'}):'';
      const limited=s.provider==='windtre'&&state==='error'&&s.health?.sync_reason==='rate_limited';
      const waiting=deferred(s);
      const summary=!s.active?status.paused:waiting?'Verifica del portale · Riprova in automatico':limited?'Limite richieste':
        s.health?.session_state==='error'?'Controllo sessione fallito':status[state]||'Da verificare';
      const name=s.name==='Primary mailbox'?'Email · Principale':s.name==='MyAQP HTTP'?'Acquedotto Pugliese':s.name;
      return `<div class="row"><div><b>${escape(name)}</b><small><i class="dot" style="background:${state==='ok'?'#259882':state==='paused'?'#999':'#d18a30'}"></i>${escape(summary)}${checked?' · '+(state==='ok'?'':'Ultimo successo ')+escape(checked):''}</small>${s.health?.last_scan?.pdf_missing?'<small>PDF in attesa · '+escape(s.health.last_scan.pdf_missing)+'</small>':''}</div>
      ${s.active&&!waiting&&!limited&&state!=='auth_required'?button('sync:'+s.id,'Aggiorna'):''}</div>`;
    }).join('')+'<div class="tools"><a href="/config/integrations/integration/utility_bills">Gestisci accessi</a></div>';
  }
  estimate(){
    const s=this.d.supplies.find(x=>x.id===this.c.supply_id);
    if(!s)return 'Seleziona una fornitura nell’editor.';
    const meter=this.h.states?.[this.c.meter],unit=meter?.attributes?.unit_of_measurement;
    const f=this.d.forecasts?.[s.id];
    if(f&&f.meter===this.c.meter&&f.unit===unit){
      const last=f.checks.at(-1),checks=f.checks;
      return (f.cents==null?'<small>Previsione dopo sette giorni completi</small>':
        `<strong>${money(f.cents)}</strong><small>Fine mese · ${f.partial?'copertura parziale, stima provvisoria':'proiezione lineare'}</small>`)+
        row('Prelievo del mese',fmt(f.volume,2)+' '+unit)+
        (f.projected==null?'':row('Proiezione',fmt(f.projected)+' '+unit))+
        row('Costo medio · '+f.count+' mesi',fmt(f.average/100,4)+' €/'+unit)+
        (f.rate==null?'<small>Quote comprese nella media</small>':row('Fisso mensile stimato',money(f.fixed))+
          row('Variabile stimata',fmt(f.rate/100,4)+' €/'+unit)+'<small>Quote stimate dai consumi storici, tariffe effettive da verificare.</small>')+
        (last?row(last.month+' · previsione / effettivo',money(last.forecast)+' / '+money(last.actual))+
          row('Errore medio assoluto · '+checks.length+' mesi',money(sum(checks,t=>Math.abs(t.actual-t.forecast))/checks.length)):
          '<small>Confronto disponibile dopo la prima bolletta con previsione salvata dal 15 del mese.</small>');
    }
    const rows=this.rows.filter(r=>!r.usage_adjustment).slice(0,12);
    if(!rows.length||!rows.every(r=>valid(r)&&r.consumption_unit===unit)||!(+meter?.state>=0)||!Number.isFinite(+meter?.state))
      return 'Servono un contatore mensile e consumi fatturati nella stessa unità.';
    const volume=sum(rows,r=>+r.consumption);
    if(!volume)return 'Consumo storico insufficiente.';
    const rate=sum(rows,r=>this.cost(r))/volume;
    return `<strong>${money(Math.round(rate*+meter.state))}</strong><small>Stima sul consumo rilevato · ${escape(title(s))}</small>
    ${row('Consumo mensile',fmt(meter.state,2)+' '+unit)}
    ${row('Costo medio storico',fmt(rate/100,4)+' €/'+unit)}
    ${row('Fatture considerate',rows.length)}
    <footer>${this.c.partial!==false?'Copertura del mese da verificare. ':''}Stima indicativa con quote fisse e imposte incluse nella media. Non è una previsione a fine mese.</footer>`;
  }
  statistics(){
    const o=this.opts,units=[...new Set(this.rows.filter(valid).map(r=>r.consumption_unit))];
    const priceUnits=units.filter(u=>this.rows.some(r=>valid(r)&&!r.usage_adjustment&&r.consumption_unit===u));
    if(o.misura!=='EUR'&&!units.includes(o.misura)&&!priceUnits.some(u=>'price:'+u===o.misura))o.misura='EUR';
    const monthly=new Map(),prices=o.misura.startsWith('price:'),unit=prices?o.misura.slice(6):o.misura;
    const currency=o.misura==='EUR', missing=this.rows.filter(r=>!valid(r)).length;
    const render=v=>currency?money(v):prices?(v==null?'—':fmt(v/100,4)+' €/'+escape(unit)):fmt(v,2)+' '+escape(unit);
    for(const r of this.rows){
      if(prices&&r.usage_adjustment)continue;
      if(!currency&&(!valid(r)||r.consumption_unit!==unit))continue;
      let fraction=0,allocated=0;
      for(const [m,w] of portions(r,o.criterio==='period')){
        fraction+=w;
        const cents=Math.round(fraction*this.cost(r));
        if(!monthly.has(m))monthly.set(m,[]);
        monthly.get(m).push({r,cost:cents-allocated,volume:+r.consumption*w});
        allocated=cents;
      }
    }
    const years=[...new Set([...monthly.keys()].map(m=>m.slice(0,4)))].sort().reverse();
    if(!years.includes(o.anno))o.anno=years[0];
    const months=Array.from({length:12},(_,i)=>monthly.get(o.anno+'-'+String(i+1).padStart(2,'0'))||[]);
    const aggregate=xs=>{
      const cost=sum(xs,x=>x.cost),volume=sum(xs,x=>x.volume);
      return currency?cost:prices?(volume>0?cost/volume:null):volume;
    };
    const values=months.map(aggregate),max=Math.max(1,...values.map(Math.abs));
    const data=o.mese===''?months.flat():months[+o.mese];
    const groups=new Map();
    for(const x of data){
      const k=o.gruppo==='provider'?x.r.provider:x.r.supply_id;
      if(!groups.has(k))groups.set(k,[]);
      groups.get(k).push(x);
    }
    const series=[...groups.values()].map(xs=>[o.gruppo==='provider'?xs[0].r.provider.toUpperCase():title(xs[0].r),aggregate(xs)]);
    const controls=`<div class="tools">${select('anno',years.map(y=>[y,y]),o.anno)}
    ${select('criterio',[['issued','Emissione'],['period','Competenza']],o.criterio)}
    ${select('misura',[['EUR','Spesa'],...units.map(u=>[u,u]),...priceUnits.map(u=>['price:'+u,'€/'+u])],o.misura)}
    ${select('grafico',[['bars','Barre'],['line','Linea'],...(!prices?[['ring','Anello']]:[])],prices&&o.grafico==='ring'?'bars':o.grafico)}
    ${select('gruppo',[['provider','Fornitore'],['supply','Fornitura']],o.gruppo)}</div>`;
    const names='Gen Feb Mar Apr Mag Giu Lug Ago Set Ott Nov Dic'.split(' ');
    const bars=`<div class="chart">${values.map((v,i)=>`<button aria-label="${names[i]} ${months[i].length?render(v):'—'}" data-action="month${String(i)===o.mese?'':i}" aria-pressed="${String(i)===o.mese}"><i style="height:${Math.abs(v)/max*82}%;opacity:${months[i].length?1:.15};background:${v<0?'#d18a30':'var(--accent)'}"></i>${names[i][0]}</button>`).join('')}</div>`;
    let chart=bars;
    if(o.grafico==='line'){
      const y=v=>75-v/max*65;
      chart=`<svg viewBox="0 0 300 150"><path stroke="currentColor" opacity=".3" d="M0 75H300"/>${values.map((v,i)=>months[i].length&&v!=null?`<g fill="var(--accent)">${i&&months[i-1].length&&values[i-1]!=null?`<path stroke="var(--accent)" stroke-width="2" d="M${i*25-12} ${y(values[i-1])}L${i*25+13} ${y(v)}"/>`:''}<circle cx="${13+i*25}" cy="${y(v)}" r="4"><title>${names[i]} ${render(v)}</title></circle></g>`:'').join('')}</svg>`;
    }else if(o.grafico==='ring'&&!prices&&series.every(([,v])=>v>=0)&&aggregate(data)>0){
      let a=0;
      chart=`<div class="ring" style="background:conic-gradient(${series.map(([,v],i)=>{const start=a;a+=v/aggregate(data)*100;return colors[i%colors.length]+' '+start+'% '+a+'%';}).join(',')})"></div>`;
    }
    return `<strong>${data.length?render(aggregate(data)):'—'}</strong>
    <small>${o.mese===''?'Anno':names[+o.mese]} ${escape(o.anno)} · ${o.criterio==='period'?'Ripartizione giornaliera stimata':'Data di emissione'}</small>
    ${controls}${chart}${select('mese',[['','Tutto l’anno'],...names.map((n,i)=>[String(i),n])],o.mese)}
    ${series.map(([k,v],i)=>`<div class="legend"><span><i class="dot" style="background:${colors[i%colors.length]}"></i>${escape(k)}</span><b>${render(v)}</b></div>`).join('')}
    ${!currency&&this.rows.some(r=>r.usage_adjustment&&r.consumption_unit===unit)?'<footer>'+adjustment+'</footer>':''}
    <footer>${currency?'Solo fatture approvate.':(missing?missing+' fatture senza consumi escluse. ':'')+'Consumi dell’intera fornitura.'}</footer>`;
  }
}
class Editor extends HTMLElement{
  constructor(){super();this.attachShadow({mode:'open'});}
  setConfig(c){this.c={...c};this.draw();}
  set hass(h){
    this.h=h;
    if(!this.request&&h.user?.is_admin)this.request=ledger(h).then(d=>{this.d=d;this.draw();}).catch(()=>{this.request=null;});
    this.draw();
  }
  draw(){
    if(!this.c||!this.h||this.shadowRoot.activeElement)return;
    const c=this.c,kind=this.kind;
    const field=(k,label,options)=>`<label>${label} ${options?select(k,options,c[k]||''):`<input data-field="${k}" value="${escape(c[k])}">`}</label>`;
    let form=field('title','Titolo');
    if(kind!=='connections'){
      form+=field('property_id','Immobile',[['','Tutti'],...(this.d?.properties||[]).map(p=>[p.id,p.name])]);
      if(kind!=='property')form+=field('supply_id','Fornitura',[['',kind==='statistics'?'Tutte':'Seleziona'],...(this.d?.supplies||[]).filter(s=>s.active).map(s=>[s.id,title(s)+' · '+s.name])]);
    }
    if(kind==='estimate')form+=field('meter','Consumo del mese',[['','Seleziona'],...Object.entries(this.h.states||{}).filter(([,s])=>['kWh','Smc','m³'].includes(s.attributes.unit_of_measurement)).map(([k,s])=>[k,s.attributes.friendly_name||k])]);
    if(kind==='statistics')form+=field('basis','Riferimento',[['issued','Emissione'],['period','Competenza']])+field('chart','Grafico',[['bars','Barre'],['line','Linea'],['ring','Anello']])+field('year','Anno');
    if(kind==='property')form+=field('notify_service','Azione notify');
    this.shadowRoot.innerHTML=`<style>${css}label{display:grid;gap:4px;margin:10px 0;min-width:0}</style>${form}`;
    this.shadowRoot.querySelectorAll('[data-field]').forEach(field=>field.onchange=e=>{
      const k=e.target.dataset.field;
      if(e.target.value)this.c[k]=e.target.value;else delete this.c[k];
      this.dispatchEvent(new CustomEvent('config-changed',{detail:{config:{...this.c}},bubbles:true,composed:true}));
    });
  }
}
window.customCards=window.customCards||[];
for(const [kind,[name]] of Object.entries(types)){
  const tag='utility-'+kind+'-card';
  if(customElements.get(tag))continue;
  customElements.define(tag+'-editor',class extends Editor{get kind(){return kind;}});
  customElements.define(tag,class extends View{
    get kind(){return kind;}
    static getConfigElement(){return document.createElement(tag+'-editor');}
    static getStubConfig(){return {};}
  });
  window.customCards.push({type:tag,name:'Utility Bills · '+name,preview:true,description:name+' · Utility Bills'});
}

// Only mount one property at a time. Never reuse an open invoice or report across homes.
if(!customElements.get('utility-homes-card')){
  customElements.define('utility-homes-card',class extends HTMLElement{
    constructor(){super();this.attachShadow({mode:'open'});this.childrenCards=[];}
    setConfig(config){
      if(!config.homes?.length)throw Error('Indica gli immobili');
      this.homes=config.homes;
      this.select(0);
    }
    getCardSize(){return 15;}
    set hass(h){this.h=h;for(const child of this.childrenCards)child.hass=h;}
    select(index){
      const home=this.homes[index];
      const root=this.shadowRoot;
      root.innerHTML='<style>'+css+' .layout{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,340px),1fr));gap:12px}nav,utility-bills-card{grid-column:1/-1}nav{display:flex;flex-wrap:wrap;gap:8px}button[aria-pressed=true]{color:var(--text-primary-color,#fff);background:var(--primary-color)}</style><div class="layout"><nav></nav></div>';
      this.homes.forEach((v,i)=>{
        const btn=document.createElement('button');
        btn.textContent=v.name;btn.setAttribute('aria-pressed',String(index===i));
        btn.onclick=()=>{if(index!==i)this.select(i);};
        root.querySelector('nav').append(btn);
      });
      this.childrenCards=home.cards.map(c=>{
        const el=document.createElement(c.type.replace('custom:',''));
        el.setConfig({...c,property_id:home.id});
        if(this.h)el.hass=this.h;
        root.querySelector('.layout').append(el);
        return el;
      });
    }
  });
}
