/* Utility Bills 0.3.2 — only authenticated admin WebSocket calls handle invoice data. */
const TAG = 'utility-bills-card';
const money = n => new Intl.NumberFormat(undefined,{style:'currency',currency:'EUR'}).format(n/100);
const today = () => { const d=new Date(); return [d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-'); };
const cents = v => {const s=String(v).trim().replace(',','.'); if(!/^-?\d+(\.\d{1,2})?$/.test(s)) throw Error('Invalid amount'); const [a,b='']=s.replace('-','').split('.');const n=Number(a)*100+Number(b.padEnd(2,'0'));return s.startsWith('-')?-n:n;};
const IT={electricity:'Elettricità',gas:'Gas',water:'Acqua',phone:'Telefono',condominium:'Elettricità',cost:'Costo di competenza',costOnly:'Quota di costo, non da rimborsare',sharedEdit:'Per modificare lo stato della fattura condivisa, usa la vista Tutti gli immobili o quella del rimborso.',shared:'Ripartizione tra immobili',allProperties:'Tutti gli immobili',noProperty:'Senza immobile',sourceErrors:'Errori caselle email',sources:'Sorgenti email',
title:'Gestione fatture',refresh:'Aggiorna',sync:'Sincronizza email',retry:'Riprova errori',manual:'Nuova fattura',search:'Cerca fatture',year:'Anno',supply:'Tutte le forniture',active:'Non archiviate',all:'Tutte',review:'Da verificare',approved:'Approvate',excluded:'Escluse',archive:'Archiviate',removed:'Rimosse',outstanding:'Da rimborsare',pending:'Quote da verificare',reimbursed:'Rimborsato',errors:'Errori importazione',unassigned:'Quota da definire',empty:'Nessuna fattura corrispondente',previous:'Precedente',next:'Successiva',amount:'Importo fattura',share:'Quota inquilino',paid:'Già rimborsato',period:'Competenza',due:'Scadenza',pdf:'Scarica PDF',approve:'Approva',exclude:'Escludi',reopen:'Riapri verifica',archiveAction:'Archivia',unarchive:'Disarchivia',remove:'Rimuovi dal registro',restore:'Ripristina',save:'Salva',close:'Chiudi',totalPayment:'Totale rimborsato (€)',date:'Data pagamento',note:'Nota (obbligatoria per correzioni)',recordPayment:'Registra rimborso',fullPayment:'Rimborso completo',override:'Modifica quota (%)',applyShare:'Salva quota',choose:'Scegli fornitura',assign:'Associa',applyRule:'Applica regola',history:'Cronologia',noHistory:'Nessuna modifica registrata',provider:'Codice fornitore',utility:'Tipo utenza',number:'Numero fattura',issued:'Emissione',contract:'Identificativo contratto (opzionale)',start:'Dal',end:'Al',optionalShare:'Quota % (facoltativa)',file:'PDF facoltativo, max 5 MB',manualHint:'Trascrivi i dati dalla fattura. Il documento non viene interpretato automaticamente.',confirmRemove:'Rimuovere la fattura dalla contabilità? Il PDF e lo storico restano recuperabili. La sincronizzazione non la reimporterà.',confirmArchive:'Archiviare la fattura? Il saldo contabile non cambia.',confirmPayment:'Registrare il totale indicato come già ricevuto?',confirmApprove:'Confermare la quota di questa fattura?',loading:'Caricamento…',denied:'Accesso riservato agli amministratori',noPdf:'PDF non disponibile',saved:'Operazione completata',property:'Immobile',allYears:'Tutti gli anni'
};
const EN={electricity:'Electricity',gas:'Gas',water:'Water',phone:'Phone',condominium:'Electricity',cost:'Allocated expense',costOnly:'Expense only, not recoverable',sharedEdit:'Use All properties or the reimbursement property to change this shared invoice.',shared:'Property allocation',allProperties:'All properties',noProperty:'No property',sourceErrors:'Mailbox errors',sources:'Email sources',
title:'Invoice management',refresh:'Refresh',sync:'Sync email',retry:'Retry failed imports',manual:'New invoice',search:'Search invoices',year:'Year',supply:'All supplies',active:'Not archived',all:'All',review:'Review',approved:'Approved',excluded:'Excluded',archive:'Archived',removed:'Removed',outstanding:'Outstanding',pending:'Pending review shares',reimbursed:'Reimbursed',errors:'Import errors',unassigned:'Allocation required',empty:'No matching invoices',previous:'Previous',next:'Next',amount:'Invoice amount',share:'Tenant share',paid:'Already reimbursed',period:'Billing period',due:'Due date',pdf:'Download PDF',approve:'Approve',exclude:'Exclude',reopen:'Reopen review',archiveAction:'Archive',unarchive:'Unarchive',remove:'Remove from ledger',restore:'Restore',save:'Save',close:'Close',totalPayment:'Total reimbursed (€)',date:'Payment date',note:'Note (required for corrections)',recordPayment:'Record reimbursement',fullPayment:'Fully reimbursed',override:'Override share (%)',applyShare:'Save share',choose:'Choose supply',assign:'Assign',applyRule:'Apply rule',history:'History',noHistory:'No recorded changes',provider:'Provider code',utility:'Utility type',number:'Invoice number',issued:'Issue date',contract:'Contract identifier (optional)',start:'From',end:'To',optionalShare:'Share % (optional)',file:'Optional PDF, max 5 MB',manualHint:'Transcribe the invoice fields. The PDF is not parsed automatically.',confirmRemove:'Remove this invoice from the ledger? The PDF and history remain recoverable. Sync will not reimport it.',confirmArchive:'Archive this invoice? The accounting balance remains unchanged.',confirmPayment:'Record this amount as the total already received?',confirmApprove:'Confirm the share for this invoice?',loading:'Loading…',denied:'Administrators only',noPdf:'PDF unavailable',saved:'Operation completed',property:'Property',allYears:'All years'
};
const css = ':host{display:block;color:var(--primary-text-color)}ha-card{overflow:hidden} .wrap{padding:16px;display:grid;gap:14px}h2,h3,p{margin:0}h2{font-size:20px;font-weight:600}h3{font-size:15px} .toolbar,.filters,.actions,.pager,.line{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.toolbar{justify-content:space-between}.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(115px,1fr));gap:8px}.metric,.invoice,.detail,.manual{border:1px solid var(--divider-color,#8885);border-radius:12px;padding:12px;min-width:0}.metric small,.muted{color:var(--secondary-text-color);font-size:12px}.metric strong{display:block;font-size:19px;margin-top:5px;font-weight:600}.invoice{display:grid;gap:8px}.invoice-head{display:flex;align-items:center;justify-content:space-between;gap:8px;cursor:pointer;text-align:left;background:none;border:0;padding:0;color:inherit;width:100%;font:inherit}.invoice-head strong{font-size:15px}.right{text-align:right}.pill{font-size:12px;color:var(--secondary-text-color)}.detail,.manual{display:grid;gap:10px;background:var(--secondary-background-color,transparent)}.fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:10px}.field{display:grid;gap:4px;min-width:0}.field label{font-size:12px;color:var(--secondary-text-color)}input,select,button{box-sizing:border-box;font:inherit;min-height:38px;border-radius:8px;border:1px solid var(--divider-color,#8885);background:var(--card-background-color,#fff);color:var(--primary-text-color,#222);padding:7px 10px;max-width:100%}input,select{width:100%;min-width:0}button{cursor:pointer;white-space:normal}button.primary{background:var(--primary-color);color:var(--text-primary-color,#fff);border-color:transparent}button.danger{color:var(--error-color,#b00020)}button:disabled{opacity:.55;cursor:default}.filters>*{flex:1 1 115px}.list{display:grid;gap:8px}.pager{justify-content:space-between}.message{font-size:13px;overflow-wrap:anywhere}.error{color:var(--error-color,#b00020)}.history{display:grid;gap:6px;max-height:220px;overflow:auto}.history div{padding:6px 0;border-bottom:1px solid var(--divider-color,#8885)}.amount{font-weight:600;font-size:17px}.badge{color:var(--primary-color)}@media(max-width:420px){.wrap{padding:12px}.actions button{flex:1 1 120px}.metric strong{font-size:17px}}';
class UtilityBillsCard extends HTMLElement {
  constructor(){super();this.attachShadow({mode:'open'});this.offset=0;this.limit=20;this.status='active';this.search='';this.year='';this.supply='';this.propertyId='';this.openKey=null;this.seq=0;}
  setConfig(config){this.config=config||{};this.propertyId=this.config.property_id||'';}
  set hass(hass){
    this._hass=hass;
    if(!this.root && hass?.user){this.init();if(hass.user.is_admin)this.load();}
  }
  getCardSize(){return 10;}
  getGridOptions(){return {columns:12,rows:'auto',min_columns:6,min_rows:3};}
  t(k){return (this._hass?.language||'en').startsWith('it')?(IT[k]||k):(EN[k]||k);}
  typeName(code){return this.t(code==='condominium'?'electricity':code);}
  supplyName(s){if(!s)return '';const generated=s.name===s.provider.toUpperCase()+' '+s.utility;return (generated?s.provider.toUpperCase()+' · '+this.typeName(s.utility):s.name)+(s.comment?' · '+s.comment:'');}
  el(tag,text='',cls=''){const e=document.createElement(tag);if(text)e.textContent=text;if(cls)e.className=cls;return e;}
  button(label,fn,cls=''){const b=this.el('button',label,cls);b.type='button';b.addEventListener('click',fn);return b;}
  field(label,value='',type='text'){const root=this.el('div','','field'),lab=this.el('label',label),input=this.el('input');input.type=type;if(type!=='file')input.value=value;lab.append(input);root.append(lab);return {root,input};}
  select(options,value,fn){const s=this.el('select');for(const [v,label] of options){const o=this.el('option',label);o.value=v;s.append(o);}s.value=value;s.addEventListener('change',()=>fn(s.value));return s;}
  async ws(type,data={}){return this._hass.callWS({type:'utility_bills/'+type,...data});}
  message(text,error=false){this.msg.textContent=text||'';this.msg.className='message'+(error?' error':'');}
  async run(fn){if(this.busy)return;this.busy=true;this.root.querySelectorAll('button').forEach(b=>b.disabled=true);try{await fn();this.message(this.t('saved'));}catch(e){this.message(e?.message||String(e),true);}finally{this.busy=false;this.root.querySelectorAll('button').forEach(b=>b.disabled=false);this.updatePager();}}
  init(){
    this.root=this.el('ha-card');const style=this.el('style',css),wrap=this.el('div','','wrap');this.shadowRoot.append(style,this.root);this.root.append(wrap);
    const head=this.el('div','','toolbar');head.append(this.el('h2',this.config?.title||this.t('title')));
    wrap.append(head);this.msg=this.el('div','','message');this.msg.setAttribute('role','status');
    if(!this._hass.user.is_admin){wrap.append(this.el('p',this.t('denied')));return;}
    const tools=this.el('div','','actions');
    tools.append(this.button(this.t('refresh'),()=>this.load()),this.button(this.t('sync'),()=>this.run(async()=>{await this._hass.callService('utility_bills','sync',{});await this.load();})),this.button(this.t('retry'),()=>this.run(async()=>{await this._hass.callService('utility_bills','retry_failed',{});await this.load();})),this.button(this.t('manual'),()=>this.showManual(),'primary'));
    this.metrics=this.el('div','','metrics');const filters=this.el('div','','filters');
    this.filter=this.select(['active','review','approved','excluded','archive','removed','all'].map(k=>[k,this.t(k)]),this.status,v=>{this.status=v;this.reset();});
    this.filter.setAttribute('aria-label',this.t('title'));
    this.propertySelect=this.select([['',this.t('allProperties')],['unassigned',this.t('noProperty')]],this.propertyId,v=>{this.propertyId=v;this.supply='';this.reset();});
    this.propertySelect.setAttribute('aria-label',this.t('property'));
    this.propertySelect.disabled=Boolean(this.config?.property_id);
    this.supplySelect=this.select([['',this.t('supply')]],this.supply,v=>{this.supply=v;this.reset();});
    this.supplySelect.setAttribute('aria-label',this.t('supply'));
    this.yearInput=this.el('input');this.yearInput.placeholder=this.t('year');this.yearInput.inputMode='numeric';this.yearInput.maxLength=4;this.yearInput.setAttribute('aria-label',this.t('year'));this.yearInput.addEventListener('change',()=>{if(!/^(?:\d{4})?$/.test(this.yearInput.value)){this.message('YYYY',true);return;}this.year=this.yearInput.value;this.reset();});
    this.searchInput=this.el('input');this.searchInput.type='search';this.searchInput.placeholder=this.t('search');this.searchInput.maxLength=150;this.searchInput.addEventListener('change',()=>{this.search=this.searchInput.value;this.reset();});
    filters.append(this.propertySelect,this.filter,this.supplySelect,this.yearInput,this.searchInput);this.manualBox=this.el('div');this.list=this.el('div','','list');const pager=this.el('div','','pager');
    this.prev=this.button(this.t('previous'),()=>{this.offset=Math.max(0,this.offset-this.limit);this.openKey=null;this.load();});this.pageLabel=this.el('span','','muted');this.next=this.button(this.t('next'),()=>{this.offset+=this.limit;this.openKey=null;this.load();});pager.append(this.prev,this.pageLabel,this.next);
    wrap.append(tools,this.metrics,filters,this.manualBox,this.msg,this.list,pager);
  }
  reset(){this.offset=0;this.openKey=null;this.load();}
  updatePager(){if(!this.prev)return;const total=this.result?.total||0;this.prev.disabled=this.busy||this.offset===0;this.next.disabled=this.busy||this.offset+this.limit>=total;this.pageLabel.textContent=total?String(this.offset+1)+'–'+Math.min(total,this.offset+this.limit)+' / '+total:'0';}
  async load(){
    if(!this.list)return;const seq=++this.seq;this.message(this.t('loading'));
    try{const result=await this.ws('list',{status:this.status,property_id:this.propertyId,supply:this.supply,year:this.year,search:this.search,offset:this.offset,limit:this.limit});
      if(seq!==this.seq)return;
      if(this.offset>0&&this.offset>=result.total){this.offset=Math.max(0,Math.floor((result.total-1)/this.limit)*this.limit);return this.load();}
      this.result=result;this.render();this.message('');
    }catch(e){if(seq===this.seq)this.message(e?.message||String(e),true);}
  }
  render(){
    const r=this.result;this.metrics.replaceChildren();
    for(const [label,value] of [['cost',money(r.totals.cost_cents??0)],['outstanding',money(r.totals.outstanding)],['pending',money(r.totals.review)],['reimbursed',money(r.totals.reimbursed)],['errors',String(r.errors)],['sourceErrors',String((r.sources||[]).filter(s=>s.active&&s.health.state==='error').length)]]){
      const m=this.el('div','','metric');m.append(this.el('small',this.t(label)),this.el('strong',value));this.metrics.append(m);
    }
    this.propertySelect.replaceChildren();
    for(const [v,label] of [['',this.t('allProperties')],['unassigned',this.t('noProperty')],...(r.properties||[]).map(p=>[p.id,p.name+(p.active?'':' (inactive)')])]){const o=this.el('option',label);o.value=v;this.propertySelect.append(o);}
    this.propertySelect.value=this.propertyId;
    this.propertySelect.disabled=Boolean(this.config?.property_id);
    const selected=this.supply;this.supplySelect.replaceChildren();
    for(const [v,label] of [['',this.t('supply')],...r.supplies.filter(s=>!this.propertyId||(s.property_id===(this.propertyId==='unassigned'?'':this.propertyId)||Object.hasOwn(s.shared_properties||{},this.propertyId))).map(s=>[s.id,this.supplyName(s)+(s.property?' · '+s.property:'')])]){const o=this.el('option',label);o.value=v;this.supplySelect.append(o);}this.supplySelect.value=selected;
    this.list.replaceChildren();if(!r.items.length)this.list.append(this.el('p',this.t('empty'),'muted'));
    for(const invoice of r.items)this.list.append(this.invoice(invoice));
    this.updatePager();
  }
  invoice(inv){
    const box=this.el('article','','invoice'),head=this.el('button','','invoice-head'),left=this.el('div'),right=this.el('div','','right');
    const supply=this.result.supplies.find(s=>s.id===inv.supply_id);const property=this.result.properties?.find(p=>p.id===(inv.view_cost_only?this.propertyId:inv.property_id));
    left.append(this.el('strong',(supply?this.supplyName(supply):inv.provider.toUpperCase()+' · '+this.typeName(inv.utility))),this.el('div',inv.issued+' · '+inv.number+(property?' · '+property.name:''),'muted'),this.el('div',this.t(this.status==='removed'?'removed':inv.archived?'archive':inv.status),'pill'));
    right.append(this.el('div',inv.view_cost_only?money(inv.view_cost_cents):inv.percent==null?'—':money(inv.share_cents),'amount'),this.el('div',inv.view_cost_only?inv.view_percent+'% · '+this.t('costOnly'):inv.percent==null?this.t('unassigned'):inv.percent+'% · '+money(inv.amount_cents),'muted'));
    head.type='button';head.append(left,right);head.setAttribute('aria-expanded',String(this.openKey===inv.key));
    head.addEventListener('click',()=>{this.openKey=this.openKey===inv.key?null:inv.key;this.render();});box.append(head);
    if(this.openKey===inv.key)box.append(this.details(inv));return box;
  }
  async change(inv,operation,data={},confirmText=''){
    if(confirmText&&!window.confirm(confirmText))return;
    await this.run(async()=>{await this.ws('change',{invoice:inv.key,operation,revision:inv.revision||0,data});await this.load();});
  }
  details(inv){
    const box=this.el('div','','detail'),facts=this.el('div','','fields');
    for(const [label,value] of [['period',inv.period_start+' – '+inv.period_end],['due',inv.due],['amount',money(inv.amount_cents)],['share',inv.percent==null?'—':money(inv.share_cents)],['paid',money(inv.reimbursed_cents)]]){
      const f=this.el('div');f.append(this.el('div',this.t(label),'muted'),this.el('strong',value));facts.append(f);
    }box.append(facts);
    const a=this.el('div','','actions');if(inv.has_pdf)a.append(this.button(this.t('pdf'),()=>this.download(inv)));
    const shared=Object.entries(inv.shared_costs||{});if(shared.length){const breakdown=this.el('div','','fields');for(const [pid,c] of shared){const prop=this.result.properties.find(p=>p.id===pid);const x=this.el('div');x.append(this.el('div',prop?.name||pid,'muted'),this.el('strong',c.percent+'% · '+money(c.cost_cents)));breakdown.append(x);}box.append(this.el('h3',this.t('shared')),breakdown);}
    if(inv.view_cost_only){box.append(a,this.el('p',this.t('sharedEdit'),'muted'));this.history(box,inv);return box;}
    if(this.status==='removed'){a.append(this.button(this.t('restore'),()=>this.change(inv,'restore'), 'primary'));box.append(a);this.history(box,inv);return box;}
    if(inv.archived){a.append(this.button(this.t('unarchive'),()=>this.change(inv,'unarchive')));}
    else if(inv.status==='review'){
      const fields=this.el('div','','fields'),share=this.field(this.t('override'),inv.percent??'');share.input.inputMode='decimal';fields.append(share.root);
      fields.append(this.button(this.t('applyShare'),()=>this.change(inv,'allocation',{percent:share.input.value.replace(',','.')})));
      const compatible=this.result.supplies.filter(s=>s.active&&s.provider===inv.provider&&this.typeName(s.utility)===this.typeName(inv.utility));
      if(compatible.length){const s=this.select([['',this.t('choose')],...compatible.map(x=>[x.id,this.supplyName(x)])],inv.supply_id||'',()=>{});fields.append(s,this.button(this.t('assign'),()=>{if(s.value)this.change(inv,'allocation',{supply_id:s.value,apply_rule:false});}),this.button(this.t('applyRule'),()=>{if(s.value)this.change(inv,'allocation',{supply_id:s.value,apply_rule:true});}));}
      box.append(fields);if(inv.percent!=null)a.append(this.button(this.t('approve'),()=>this.change(inv,'review',{decision:'approved'},this.t('confirmApprove')),'primary'));
      a.append(this.button(this.t('exclude'),()=>this.change(inv,'review',{decision:'excluded'})));
    }else if(inv.status==='approved'){
      if(inv.share_cents>=0){const fields=this.el('div','','fields'),amt=this.field(this.t('totalPayment'),(inv.reimbursed_cents/100).toFixed(2)),day=this.field(this.t('date'),today(),'date'),note=this.field(this.t('note'));amt.input.inputMode='decimal';fields.append(amt.root,day.root,note.root);
        const pay=full=>{try{const amount_cents=full?inv.share_cents:cents(amt.input.value);this.change(inv,'payment',{amount_cents,date:day.input.value,note:note.input.value},this.t('confirmPayment'));}catch(e){this.message(e.message,true);}};
        fields.append(this.button(this.t('recordPayment'),()=>pay(false),'primary'),this.button(this.t('fullPayment'),()=>pay(true)));box.append(fields);}
      if(!inv.reimbursed_cents)a.append(this.button(this.t('reopen'),()=>this.change(inv,'review',{decision:'review'})));
    }else{a.append(this.button(this.t('reopen'),()=>this.change(inv,'review',{decision:'review'})));}
    if(!inv.archived&&inv.status!=='review')a.append(this.button(this.t('archiveAction'),()=>this.change(inv,'archive',{},this.t('confirmArchive'))));
    if(!inv.reimbursed_cents)a.append(this.button(this.t('remove'),()=>this.change(inv,'remove',{confirm:true},this.t('confirmRemove')),'danger'));
    box.append(a);this.history(box,inv);return box;
  }
  history(box,inv){const h=this.el('details');h.append(this.el('summary',this.t('history')));const out=this.el('div','','history');h.append(out);box.append(h);h.addEventListener('toggle',async()=>{if(!h.open)return;out.textContent=this.t('loading');try{const r=await this.ws('detail',{invoice:inv.key});out.replaceChildren();for(const p of r.payments||[])out.append(this.el('div',(p.date||'—')+' · '+money(p.delta_cents)+' · '+(p.note||p.kind)));for(const e of (r.audit||[]).slice().reverse())out.append(this.el('div',e.at.slice(0,16).replace('T',' ')+' · '+e.operation));if(!out.childNodes.length)out.textContent=this.t('noHistory');}catch(e){out.textContent=e.message||String(e);}});}
  async download(inv){await this.run(async()=>{const r=await this.ws('pdf',{invoice:inv.key});const raw=atob(r.base64);const bytes=Uint8Array.from(raw,c=>c.charCodeAt(0));const url=URL.createObjectURL(new Blob([bytes],{type:'application/pdf'}));const a=this.el('a');a.href=url;a.download=(inv.provider+'_'+inv.number).replace(/[^a-zA-Z0-9._-]/g,'_')+'.pdf';document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),60000);});}
  showManual(){
    if(this.manualBox.childNodes.length){this.manualBox.replaceChildren();return;}
    const form=this.el('form','','manual');form.append(this.el('h3',this.t('manual')),this.el('p',this.t('manualHint'),'muted'));const fields=this.el('div','','fields'),inputs={};
    for(const [name,label,type,value] of [['provider','provider','text',''],['utility','utility','text',''],['number','number','text',''],['contract_id','contract','text',''],['issued','issued','date',today()],['due','due','date',''],['period_start','start','date',''],['period_end','end','date',''],['amount','amount','text',''],['percent','optionalShare','text','']]){
      if(name==='utility'){const root=this.el('div','','field');root.append(this.el('label',this.t('utility')));const input=this.select(['electricity','gas','water','phone'].map(k=>[k,this.typeName(k)]),'electricity',()=>{});root.append(input);fields.append(root);inputs[name]=input;continue;}const f=this.field(this.t(label),value,type);if(!['contract_id','percent'].includes(name))f.input.required=true;fields.append(f.root);inputs[name]=f.input;
    }
    const propertyField=this.el('div','','field');propertyField.append(this.el('label',this.t('property')));const propertyInput=this.select([['',this.t('noProperty')],...(this.result?.properties||[]).filter(p=>p.active).map(p=>[p.id,p.name])],this.propertyId==='unassigned'?'':this.propertyId,()=>{});propertyField.append(propertyInput);fields.append(propertyField);inputs.property_id=propertyInput;
    const file=this.field(this.t('file'),'','file');file.input.accept='application/pdf,.pdf';fields.append(file.root);
    const save=this.el('button',this.t('save'),'primary');save.type='submit';form.append(fields,save,this.button(this.t('close'),()=>this.manualBox.replaceChildren()));
    form.addEventListener('submit',e=>{e.preventDefault();this.run(async()=>{const data=Object.fromEntries(Object.entries(inputs).map(([k,v])=>[k,v.value]));const request={data};const f=file.input.files?.[0];if(f){if(f.size>5000000)throw Error('PDF max 5 MB');request.pdf=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onerror=()=>reject(Error('PDF read failed'));reader.onload=()=>resolve(String(reader.result).split(',')[1]);reader.readAsDataURL(f);});}
      await this.ws('manual',request);this.manualBox.replaceChildren();this.status='active';this.filter.value='active';this.supply='';this.year='';this.yearInput.value='';this.search='';this.searchInput.value='';this.offset=0;await this.load();});});
    this.manualBox.append(form);
  }
}
if(!customElements.get(TAG))customElements.define(TAG,UtilityBillsCard);
window.customCards=window.customCards||[];
if(!window.customCards.some(x=>x.type===TAG))window.customCards.push({type:TAG,name:'Utility Bills',description:'Admin invoice ledger and PDF management'});
