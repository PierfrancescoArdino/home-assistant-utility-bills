/* Utility Bills — only authenticated admin WebSocket calls handle bill data. */
const TAG = 'utility-bills-card';
const today = () => { const d=new Date(); return [d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-'); };
const cents = v => {const s=String(v).trim().replace(',','.'); if(!/^-?\d+(\.\d{1,2})?$/.test(s)) throw Error('Invalid amount'); const [a,b='']=s.replace('-','').split('.');const n=Number(a)*100+Number(b.padEnd(2,'0'));return s.startsWith('-')?-n:n;};
const IT={electricity:'Elettricità',gas:'Gas',water:'Acqua',phone:'Telefono',condominium:'Elettricità',cost:'Costo di competenza',costOnly:'Quota di costo, non da rimborsare',sharedEdit:'Per modificare lo stato della bolletta condivisa, usa la vista Tutti gli immobili o quella del rimborso.',shared:'Ripartizione tra immobili',allProperties:'Tutti gli immobili',noProperty:'Senza immobile',sourceErrors:'Errori caselle email',sources:'Sorgenti email',
title:'Gestione bollette',refresh:'Aggiorna',sync:'Sincronizza email',retry:'Riprova errori',manual:'Nuova bolletta',search:'Cerca bollette',year:'Anno',supply:'Tutte le forniture',active:'Non archiviate',all:'Tutte',review:'Da verificare',approved:'Approvate',excluded:'Escluse',archive:'Archiviate',removed:'Rimosse',outstanding:'Da rimborsare',pending:'Quote da verificare',reimbursed:'Rimborsato',errors:'Errori importazione',unassigned:'Quota da definire',empty:'Nessuna bolletta corrispondente',previous:'Precedente',next:'Successiva',amount:'Importo bolletta',share:'Quota inquilino',paid:'Già rimborsato',period:'Competenza',due:'Scadenza',pdf:'Scarica PDF',approve:'Approva',exclude:'Escludi',reopen:'Riapri verifica',archiveAction:'Archivia',unarchive:'Disarchivia',remove:'Rimuovi dal registro',restore:'Ripristina',save:'Salva',close:'Chiudi',totalPayment:'Totale rimborsato (€)',date:'Data pagamento',note:'Nota (obbligatoria per correzioni)',recordPayment:'Registra rimborso',fullPayment:'Rimborso completo',override:'Modifica quota (%)',applyShare:'Salva quota',choose:'Scegli fornitura',assign:'Associa',applyRule:'Applica regola',history:'Cronologia',noHistory:'Nessuna modifica registrata',provider:'Codice fornitore',utility:'Tipo utenza',number:'Numero bolletta',issued:'Emissione',contract:'Identificativo contratto (opzionale)',start:'Dal',end:'Al',optionalShare:'Quota % (facoltativa)',file:'PDF facoltativo, max 5 MB',manualHint:'Trascrivi i dati dalla bolletta. Il documento non viene interpretato automaticamente.',confirmRemove:'Rimuovere la bolletta dalla contabilità? Il PDF e lo storico restano recuperabili. La sincronizzazione non la reimporterà.',confirmArchive:'Archiviare la bolletta? Il saldo contabile non cambia.',confirmPayment:'Registrare il totale indicato come già ricevuto?',confirmApprove:'Confermare la quota di questa bolletta?',loading:'Caricamento…',denied:'Accesso riservato agli amministratori',noPdf:'PDF non disponibile',saved:'Operazione completata',property:'Immobile',allYears:'Tutti gli anni'
};
const EN={electricity:'Electricity',gas:'Gas',water:'Water',phone:'Phone',condominium:'Electricity',cost:'Allocated expense',costOnly:'Expense only, not recoverable',sharedEdit:'Use All properties or the reimbursement property to change this shared bill.',shared:'Property allocation',allProperties:'All properties',noProperty:'No property',sourceErrors:'Mailbox errors',sources:'Email sources',
title:'Bill management',refresh:'Refresh',sync:'Sync email',retry:'Retry failed imports',manual:'New bill',search:'Search bills',year:'Year',supply:'All supplies',active:'Not archived',all:'All',review:'Review',approved:'Approved',excluded:'Excluded',archive:'Archived',removed:'Removed',outstanding:'Outstanding',pending:'Pending review shares',reimbursed:'Reimbursed',errors:'Import errors',unassigned:'Allocation required',empty:'No matching bills',previous:'Previous',next:'Next',amount:'Bill amount',share:'Tenant share',paid:'Already reimbursed',period:'Billing period',due:'Due date',pdf:'Download PDF',approve:'Approve',exclude:'Exclude',reopen:'Reopen review',archiveAction:'Archive',unarchive:'Unarchive',remove:'Remove from ledger',restore:'Restore',save:'Save',close:'Close',totalPayment:'Total reimbursed (€)',date:'Payment date',note:'Note (required for corrections)',recordPayment:'Record reimbursement',fullPayment:'Fully reimbursed',override:'Override share (%)',applyShare:'Save share',choose:'Choose supply',assign:'Assign',applyRule:'Apply rule',history:'History',noHistory:'No recorded changes',provider:'Provider code',utility:'Utility type',number:'Bill number',issued:'Issue date',contract:'Contract identifier (optional)',start:'From',end:'To',optionalShare:'Share % (optional)',file:'Optional PDF, max 5 MB',manualHint:'Transcribe the bill fields. The PDF is not parsed automatically.',confirmRemove:'Remove this bill from the ledger? The PDF and history remain recoverable. Sync will not reimport it.',confirmArchive:'Archive this bill? The accounting balance remains unchanged.',confirmPayment:'Record this amount as the total already received?',confirmApprove:'Confirm the share for this bill?',loading:'Loading…',denied:'Administrators only',noPdf:'PDF unavailable',saved:'Operation completed',property:'Property',allYears:'All years'
};
Object.assign(IT, {auth_required:'Accesso richiesto',stale:'Ultimo controllo scaduto',check_layout:'Verifica la pagina delle bollette',waiting_worker:'In attesa del primo controllo',managedCost:'Quota degli appartamenti gestiti',sourceErrors:'Fonti da controllare',sources:'Fonti di importazione',settings:'Riparti e Google Drive',rules:'Regole di riparto',split:'Riparto della bolletta',equal:'Parti uguali',percent:'Percentuali',millesimi:'Millesimi',effective:'Valida dal',weight:'Quota',recover:'Recuperabile (%)',external:'Attribuisci il residuo a unità esterne',supplierPay:'Registrazione saldo fornitore (facoltativa)',supplierStatus:'Stato verso il fornitore',paidSupplier:'Saldata',partial:'Parziale',unknown:'Sconosciuto',unpaid:'Da pagare',paidAmount:'Totale versato al fornitore',settle:'Registra saldo',recipient:'Appartamento da rimborsare',driveNew:'Cartella nuove',drivePaid:'Cartella pagate',ledgerHistory:'Storico',preferences:'Impostazioni',contact:'Contatto WhatsApp',push:'Invia al mio dispositivo',inherited:'Destinazione ereditata dalle impostazioni generali o dell’appartamento.',globalRoute:'Predefinita per tutte le forniture',criterion:'Sposta in Pagate quando',supplier:'Fornitore saldato',tenantCriterion:'Tutte le quote rimborsate',historyExport:'Includi le bollette già presenti',driveHelp:'Aggiungi nuovamente Utility Bills in Dispositivi e servizi per collegare Google Drive.',inbox:'Documenti da verificare',complete:'Completa i dati',attach:'Allega originale',sync:'Controlla ora',pending:'Spesa da approvare',externalAmount:'Quota esterna',dueAmount:'Importo dovuto al fornitore',off:'Disattivato',waiting_pdf:'In attesa del PDF',synced:'Sincronizzato',error:'Errore',pendingExport:'In attesa',suspend:'Disattiva questa destinazione',chooseFolder:'Scegli cartella',drive:'Archivio Drive',ruleConflict:'Il periodo attraversa un cambio di riparto. Scegli la regola per questa bolletta.',manualHint:'Allega un PDF per precompilare i formati riconosciuti, oppure inserisci i dati.',readPdf:'Leggi PDF',customType:'Tipo di utenza (codice)',pdfUnknown:'Formato da trascrivere. Il PDF resta allegato.',previousRules:'Versioni della regola',saveRule:'Salva regola',viewReceipt:'Rimborsato',include:'Includi',managed:'Costo appartamenti gestiti'});
Object.assign(EN, {auth_required:'Sign in again',stale:'Last check is overdue',check_layout:'Check the bill page',waiting_worker:'Waiting for the first check',managedCost:'Managed properties’ share',sourceErrors:'Sources requiring attention',sources:'Import sources',settings:'Allocations and Google Drive',rules:'Allocation rules',split:'Bill allocation',equal:'Equal shares',percent:'Percentages',millesimi:'Thousandths',effective:'Effective from',weight:'Weight',recover:'Recoverable (%)',external:'Allocate remainder outside managed properties',supplierPay:'Record supplier payment (optional)',supplierStatus:'Supplier status',paidSupplier:'Paid',partial:'Partial',unknown:'Unknown',unpaid:'Unpaid',paidAmount:'Total paid to supplier',settle:'Record full payment',recipient:'Reimbursement property',driveNew:'New folder',drivePaid:'Paid folder',ledgerHistory:'History',preferences:'Settings',contact:'WhatsApp contact',push:'Send to my device',inherited:'Using the inherited archive destination.',globalRoute:'Default for all supplies',criterion:'Move to Paid when',supplier:'Supplier fully paid',tenantCriterion:'All recoverable shares reimbursed',historyExport:'Include existing bills',driveHelp:'Add Utility Bills again in Devices & services to connect Google Drive.',inbox:'Documents to review',complete:'Complete fields',attach:'Attach original',sync:'Check now',pending:'Cost pending approval',externalAmount:'External share',dueAmount:'Amount due to supplier',off:'Disabled',waiting_pdf:'Waiting for PDF',synced:'Synced',error:'Error',pendingExport:'Pending',suspend:'Disable destination',chooseFolder:'Choose folder',drive:'Drive archive',ruleConflict:'The billing period overlaps a rule change. Choose the allocation for this bill.',manualHint:'Attach a PDF to fill recognized layouts, or enter the fields manually.',readPdf:'Read PDF',customType:'Utility type (code)',pdfUnknown:'Enter the fields manually. The PDF remains attached.',previousRules:'Rule versions',saveRule:'Save rule',viewReceipt:'Reimbursed',include:'Include',managed:'Managed property cost'});
const css = ':host{display:block;color:var(--primary-text-color)}ha-card{overflow:hidden} .wrap{padding:16px;display:grid;gap:14px}h2,h3,p{margin:0}h2{font-size:20px;font-weight:600}h3{font-size:15px} .toolbar,.filters,.actions,.pager,.line{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.toolbar{justify-content:space-between}.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(115px,1fr));gap:8px}.metric,.invoice,.detail,.manual{border:1px solid var(--divider-color,#8885);border-radius:12px;padding:12px;min-width:0}.metric small,.muted{color:var(--secondary-text-color);font-size:12px}.metric strong{display:block;font-size:19px;margin-top:5px;font-weight:600}.invoice{display:grid;gap:8px}.invoice-head{display:flex;align-items:center;justify-content:space-between;gap:8px;cursor:pointer;text-align:left;background:none;border:0;padding:0;color:inherit;width:100%;font:inherit}.invoice-head strong{font-size:15px}.right{text-align:right}.pill{font-size:12px;color:var(--secondary-text-color)}.detail,.manual{display:grid;gap:10px;background:var(--secondary-background-color,transparent)}.fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:10px}.field{display:grid;gap:4px;min-width:0}.field label{font-size:12px;color:var(--secondary-text-color)}input,select,button{box-sizing:border-box;font:inherit;min-height:38px;border-radius:8px;border:1px solid var(--divider-color,#8885);background:var(--card-background-color,#fff);color:var(--primary-text-color,#222);padding:7px 10px;max-width:100%}input,select{width:100%;min-width:0}button{cursor:pointer;white-space:normal}button.primary{background:var(--primary-color);color:var(--text-primary-color,#fff);border-color:transparent}button.danger{color:var(--error-color,#b00020)}button:disabled{opacity:.55;cursor:default}.filters>*{flex:1 1 115px}.list{display:grid;gap:8px}.pager{justify-content:space-between}.message{font-size:13px;overflow-wrap:anywhere}.error{color:var(--error-color,#b00020)}.history{display:grid;gap:6px;max-height:220px;overflow:auto}.history div{padding:6px 0;border-bottom:1px solid var(--divider-color,#8885)}.amount{font-weight:600;font-size:17px}.badge{color:var(--primary-color)}input[type=checkbox]{width:auto;min-width:0;margin-inline-start:8px}@media(max-width:420px){.wrap{padding:12px}.actions button{flex:1 1 120px}.metric strong{font-size:17px}}';
Object.assign(IT,{report:'Resoconto bollette',chooseProperty:'Seleziona un appartamento per il resoconto.',nothingDue:'Nessuna quota da rimborsare.',totalDue:'Totale da rimborsare:',openWhatsApp:'Apri in WhatsApp',invalidPhone:'Controlla il numero WhatsApp nelle impostazioni della card.'});
Object.assign(EN,{report:'Bills statement',chooseProperty:'Choose a property for the statement.',nothingDue:'No outstanding shares.',totalDue:'Total outstanding:',openWhatsApp:'Open in WhatsApp',invalidPhone:'Check the WhatsApp number in the card settings.'});
const billsStyle = `
.filter-panel{border:1px solid var(--ub-line);border-radius:12px;padding:0 12px}
.filter-panel summary{cursor:pointer;padding:9px 0;font-weight:600;min-height:40px}
.filter-panel .filters{padding-bottom:12px}
.filter-panel summary:focus-visible{outline:2px solid var(--ub-accent);outline-offset:3px}
.wrap > :empty{display:none}.filters [hidden]{display:none}
.toolbar h2{font-size:clamp(21px,3vw,30px);letter-spacing:-.025em}
.metrics{grid-template-columns:repeat(auto-fit,minmax(125px,1fr))}
.metric{background:var(--secondary-background-color);border:0}
.metric.balance{order:-1;background:var(--primary-color);color:var(--text-primary-color,#fff)}
.metric.balance small{color:inherit}.metric strong,.amount{font-variant-numeric:tabular-nums}
.invoice{border-width:0 0 1px;border-radius:0;padding:14px 4px}
.compact .invoice,.compact .metric{padding:7px}.compact .wrap{gap:8px}
.report{white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.55}.report-actions{display:flex;gap:12px;align-items:center}
ha-card{container-type:inline-size;--ub-bg:var(--card-background-color,#fff);--ub-fg:var(--primary-text-color,#202936);--ub-panel:color-mix(in srgb,var(--ub-fg) 5%,var(--ub-bg));--ub-line:color-mix(in srgb,var(--ub-fg) 15%,var(--ub-bg));--ub-accent:color-mix(in srgb,#0b9483 70%,var(--ub-fg));--ub-tint:color-mix(in srgb,var(--ub-accent) 9%,var(--ub-bg));--ub-orange:color-mix(in srgb,#ed8800 65%,var(--ub-fg));--ub-blue:color-mix(in srgb,#2b98df 70%,var(--ub-fg))}
.wrap{padding:20px;gap:16px;grid-template-columns:minmax(0,1fr);line-height:1.45;overflow-wrap:anywhere}
.wrap *{box-sizing:border-box;min-width:0}
.wrap [hidden]{display:none}
.toolbar h2{font-size:23px;font-weight:650;line-height:1.25}
.eyebrow{font-size:13px;font-weight:500;color:var(--secondary-text-color);display:block;letter-spacing:normal;margin-top:3px}
button,input,select{border-color:var(--ub-line);font-size:14px;min-height:40px;padding:8px 11px}
input,select,option{background:var(--ub-bg);color:var(--ub-fg)}
button{font-weight:500;line-height:1.3}
button.primary{background:#087567;color:white}
button:hover:not(:disabled,.primary),button:focus-visible:not(.primary){background:var(--ub-tint)}
button.primary:hover{background:#056156}
button:focus-visible,input:focus-visible,select:focus-visible,a:focus-visible{outline:2px solid var(--ub-accent);outline-offset:2px}
ha-icon{--mdc-icon-size:20px;display:inline-flex;align-items:center;justify-content:center;flex:none;width:var(--mdc-icon-size);height:var(--mdc-icon-size);vertical-align:middle}
.head-actions button,.manage{display:flex;align-items:center;justify-content:center;gap:6px}
.head-actions ha-icon,.manage ha-icon{--mdc-icon-size:17px}
.head-actions .options{width:40px;flex:none}
.metrics{grid-template-columns:repeat(auto-fit,minmax(134px,1fr));gap:10px}
.metric{display:flex;flex-direction:column;justify-content:space-between;background:var(--ub-panel);padding:13px 15px}
.metric.balance{background:#08665d;color:#fff}
.metric small{font-weight:500;font-size:13px}
.metric strong{font-size:21px;letter-spacing:-.025em;margin-top:4px;line-height:1.2}
.provider-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(150px,100%),1fr));gap:10px}
.provider-tile{padding:12px;display:flex;align-items:center;gap:10px;border-radius:12px;text-align:left;background:transparent}
.provider-tile[aria-expanded=true]{border-color:var(--ub-accent);background:var(--ub-tint)}
.provider-tile>ha-icon,.invoice-head>ha-icon{color:var(--secondary-text-color);--mdc-icon-size:18px}
.provider-label{display:grid;gap:3px;flex:1}
.provider-label strong{font-size:16px}
.provider-label span{font-size:13px}
.mark{display:inline-grid;place-items:center;flex:none;width:37px;height:37px;border-radius:12px;color:var(--mark,var(--ub-accent));background:color-mix(in srgb,currentColor 12%,var(--ub-bg))}
.windtre{--mark:color-mix(in srgb,#f17422 82%,var(--ub-fg))}.edison,.electricity{--mark:var(--ub-orange)}.aqp,.water{--mark:var(--ub-blue)}.gas{--mark:color-mix(in srgb,#df6150 68%,var(--ub-fg))}
.good{color:var(--ub-accent)}.warn,.attention{color:var(--ub-orange)}
.attention{font-weight:600}
.provider-panel,.report-box:not(:empty){border-radius:12px;border:1px solid var(--ub-line);display:grid;gap:12px;padding:16px;margin-top:8px}
.provider-panel>p{font-size:13px}.manage,.report-actions a{font-weight:600;color:var(--ub-accent);text-decoration:none}
.supply-row,.account{display:flex;gap:10px;justify-content:space-between;align-items:center;flex-wrap:wrap}
.supply-row>div:first-child,.account>div:first-child{flex:1 1 190px}
.supply-row{border-top:1px solid var(--ub-line);padding-top:12px}
.check-result{flex-basis:100%;padding:10px;background:var(--ub-panel);border-radius:8px}
.settings{display:grid;gap:10px}.report-actions{flex-wrap:wrap}
.tabs{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:4px;padding:4px;background:var(--ub-panel);border-radius:12px;align-items:stretch}
.tabs button{background:transparent;border:none;color:var(--secondary-text-color);font-size:14px;padding:7px;min-height:36px}
.tabs button.primary,.tabs button.primary:hover{background:var(--ub-bg);color:var(--ub-accent);box-shadow:0 1px 3px #0002;font-weight:650}
.filters{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(130px,100%),1fr));gap:8px}
.invoice{padding:13px 0;border-color:var(--ub-line)}
.list{gap:0}.list .invoice:last-child{border:0}.invoice-head{gap:11px;border-radius:6px}
.invoice-head .label{flex:1}.right{flex:none;max-width:41%}
.invoice-head strong{font-size:15px;line-height:1.45}
.amount{font-size:18px}
.pill{display:inline-block;font-size:12px;font-weight:500;margin-top:5px;border-radius:8px;padding:3px 7px;background:var(--ub-panel)}
.pill.approved{color:var(--ub-accent);background:var(--ub-tint)}
.pill.review{background:color-mix(in srgb,var(--ub-orange) 12%,var(--ub-bg));color:var(--ub-orange)}
.field label,.fields>label{display:grid;gap:5px;font-size:13px}
.field input,.field select{font-size:14px}
.manual,.detail{background:var(--ub-panel);grid-template-columns:minmax(0,1fr);border-color:var(--ub-line)}
.invoice-finance{display:grid;grid-template-columns:minmax(0,1fr);gap:10px}
.finance-status{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(180px,100%),1fr));gap:8px;align-items:start}
.finance-status>div{background:var(--ub-bg);border-radius:8px;padding:10px}
.finance-destination{display:grid;gap:4px;overflow-wrap:anywhere}
.finance-destination button{justify-self:start}
.invoice-section{border:1px solid var(--ub-line);border-radius:10px;padding:0 12px;background:var(--ub-bg)}
.invoice-section>summary{cursor:pointer;font-weight:600;padding:11px 0}
.invoice-section[open]>summary{border-bottom:1px solid var(--ub-line);margin-bottom:12px}
.invoice-section[open]{padding-bottom:12px}
.drive-editor{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(240px,100%),1fr));gap:12px;align-items:start;background:transparent;border:0;padding:0}
.drive-editor>.wide,.drive-editor>.actions{grid-column:1/-1}
.drive-editor .field{font-size:13px}
.drive-editor a{color:var(--ub-accent);font-size:13px;text-decoration:none}
.checkbox-row{display:flex!important;align-items:center;gap:9px;min-height:32px;font-size:13px}
.checkbox-row input[type=checkbox]{width:18px!important;height:18px;min-height:18px;padding:0;margin:0;accent-color:var(--ub-accent);flex:none}
.payment-fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(180px,100%),1fr));gap:10px;align-items:end}
.payment-fields>.actions,.payment-fields>.wide{grid-column:1/-1}
@container(max-width:620px){.drive-editor,.payment-fields{grid-template-columns:minmax(0,1fr)}.invoice-section{padding-inline:10px}}
.pdf-state{font-size:13px}.manual .fields{grid-template-columns:repeat(auto-fit,minmax(min(180px,100%),1fr))}
.pdf-input{padding:12px;border:1px dashed var(--ub-line);background:var(--ub-bg);border-radius:10px}
.pdf-input input{border:none;padding-inline:0}
@container(max-width:620px){
 .wrap{padding:14px;gap:13px}.toolbar h2{font-size:21px}.head-actions{width:100%;gap:6px}.head-actions button{flex:1 1 100px;padding:7px 5px}
 .metrics{grid-template-columns:1fr 1fr;gap:7px}.metric{padding:11px}.metric strong{font-size:19px}.metric small{font-size:12px}
 .provider-grid{gap:7px}.provider-tile{padding:10px 8px;gap:6px;align-items:flex-start}.provider-label strong{font-size:15px}.provider-label span{font-size:12px}
 .provider-tile>ha-icon{--mdc-icon-size:15px;margin-top:2px}
 .mark{width:29px;height:29px;border-radius:9px}.mark ha-icon{--mdc-icon-size:18px}
 .provider-panel{padding:12px}.supply-row .actions{width:100%}.supply-row button{flex:1 1 100px}
 .tabs button{font-size:13px;padding:6px 3px}.filters{grid-template-columns:minmax(0,1fr) 85px}
 .filters select:not([hidden]):has(~select){grid-column:1/-1}.filters input[type=search]{grid-column:1/-1}
 .invoice-head{gap:7px}.invoice-head strong{font-size:14px}.amount{font-size:16px}
 .manual .fields{grid-template-columns:1fr 1fr}.actions .options{flex:none}
 input,select,.field input,.field select{font-size:16px}
}
@container(max-width:380px){
 .wrap{padding:12px}.provider-tile .mark,.invoice-head .mark,.head-actions button:not(.options) ha-icon{display:none}
 .tabs button{font-size:12px}.manual .fields{grid-template-columns:1fr}
}
`;
// Templates are plain text; only explicit placeholders are substituted.
function formatStatement(report, rows, config, it=true){
  const money=n=>new Intl.NumberFormat(it?'it-IT':'en-GB',{minimumFractionDigits:2,maximumFractionDigits:2}).format(n/100);
  const groups=new Map(), byKey=new Map(rows.map(row=>[row.key,row]));
  const labels=it?{gas:'gas',electricity:'elettricità',water:'acqua',condominium:'condominio'}:{gas:'gas',electricity:'electricity',water:'water',condominium:'condominium'};
  for(const item of report.items){
    const row=byKey.get(item.key);
    if(!row||Math.max(0,row.share_cents-row.reimbursed_cents)!==item.outstanding_cents)throw Error(it?'Il saldo è cambiato. Riapri il resoconto.':'Balance changed. Reopen the statement.');
    const label=config.whatsapp_groups?.[row.supply_id]||labels[item.utility]||item.utility;
    if(!groups.has(label))groups.set(label,[]);
    groups.get(label).push({original:row.amount_cents,share:row.share_cents,received:row.reimbursed_cents,remaining:item.outstanding_cents});
  }
  const total=report.items.reduce((v,r)=>v+r.outstanding_cents,0);
  if(total!==report.total_cents)throw Error('Statement total mismatch');
  const order=Array.isArray(config.whatsapp_group_order)?config.whatsapp_group_order:[];
  const sorted=[...groups].sort(([a],[b])=>(order.includes(a)?order.indexOf(a):order.length)-(order.includes(b)?order.indexOf(b):order.length));
  const lines=sorted.map(([name,items])=>{
    const sum=items.reduce((v,r)=>v+r.remaining,0), original=items.reduce((v,r)=>v+r.original,0);
    // Recognize half allocations; use the stored cents even when rounding differs.
    const half=items.every(r=>r.received===0&&r.original>0&&Math.abs(r.original-2*r.share)<=1);
    const full=items.every(r=>r.received===0&&r.original===r.remaining);
    const originalParts=items.map(r=>money(r.original)).join(' + ');
    const remainingParts=items.map(r=>money(r.remaining)).join(' + ');
    let expression;
    if(half&&!full)expression=(items.length>1?'('+originalParts+')':originalParts)+' ÷ 2 '+(Math.round(original/2)===sum?'= ':'≈ ')+money(sum);
    else if(full)expression=remainingParts+(items.length>1?' = '+money(sum):'');
    else expression=items.map(r=>r.received>0?'('+money(r.share)+' − '+money(r.received)+')':money(r.remaining)).join(' + ')+(items.length>1||items.some(r=>r.received>0)?' = '+money(sum):'');
    return name+' '+expression;
  });
  const values={recipient:config.whatsapp_recipient||report.property_name,property:report.property_name,drive_url:config.whatsapp_drive_url||'',details:lines.join('\n\n'),total:money(total),month:report.month||'',default_message:report.message};
  return String(config.whatsapp_template).replace(/\{\{\s*([a-z_]+)\s*\}\}/g,(match,key)=>Object.hasOwn(values,key)?values[key]:match);
}

class UtilityBillsCard extends HTMLElement {
  constructor(){super();this.attachShadow({mode:'open'});this.offset=0;this.limit=20;this.status='outstanding';this.search='';this.year='';this.supply='';this.propertyId='';this.openKey=null;this.seq=0;}
  static getConfigElement(){return document.createElement('utility-bills-editor');}
  static getStubConfig(){return {show_metrics:true,compact:false};}
  setConfig(config){
    this.config=config||{};
    const size=Number(this.config.page_size);
    this.limit=Number.isInteger(size)&&size>=1&&size<=100?size:20;
    this.propertyId=this.config.property_id||'';
    this.status=this.config.initial_status||(this.mode==='supplier'?'all':'outstanding');this.supply=this.config.supply_id||'';
    if(this.root){
      ++this.seq;
      this.shadowRoot.replaceChildren();this.root=null;this.offset=0;this.openKey=null;this.expandedProvider=null;this.year=this.search='';this.result=null;
      this.init();if(this._hass.user.is_admin)this.load();
    }
  }
  set hass(hass){
    this._hass=hass;
    if(!this.root && hass?.user){this.init();if(hass.user.is_admin)this.load();}
  }
  get mode(){return ['supplier','property'].includes(this.config?.view_mode)?this.config.view_mode:'combined';}
  get it(){return (this.config?.language||this._hass?.language||'en').startsWith('it');}
  tr(it,en){return this.it?it:en;}
  money(value){return new Intl.NumberFormat(this.it?'it-IT':'en-GB',{style:'currency',currency:'EUR'}).format(value/100);}
  dateLabel(value,clock=false){
    if(!value)return '—';
    const date=new Date(clock?value:value+'T12:00:00Z');
    if(!Number.isFinite(date.getTime()))return '—';
    const format={day:'numeric',month:'short',year:'numeric',timeZone:'UTC'};
    if(clock)Object.assign(format,{hour:'2-digit',minute:'2-digit',timeZone:this._hass.config?.time_zone||'Europe/Rome'});
    return new Intl.DateTimeFormat(this.it?'it-IT':'en-GB',format).format(date);
  }
  icon(name){
    const node=this.el('ha-icon');node.setAttribute('icon','mdi:'+name);node.setAttribute('aria-hidden','true');return node;
  }
  visibleSupply(s){
    const id=this.propertyId;
    return !id||s.property_id===(id==='unassigned'?'':id)||Object.hasOwn(s.shared_properties||{},id)||
      (s.rules||[]).some(rule=>Object.hasOwn(rule.members||{},id))||s.bills?.total>0;
  }
  viewBills(supply,status){
    this.supply=supply.id;this.status=this.filter.value=status;
    this.search=this.searchInput.value=this.year=this.yearInput.value='';
    this.expandedProvider=null;this.reset();
    this.tabs.scrollIntoView({block:'nearest'});
  }
  windDeferred(source){
    return source.active && source.provider==='windtre' && source.health?.state==='error' &&
      (source.health.sync_reason==='portal_protected'||source.health.last_scan?.gateway?.some(
        step=>step?.redirect==='other_host'&&step.dns_suffix==='perfdrive.com'));
  }
  sourceState(source){
    if(this.windDeferred(source))return this.tr('Riprova in automatico','Automatic retry');
    const state=source.active?source.health?.state:'off';
    return ({ok:this.tr('Sincronizzato','Synced'),not_checked:this.tr('Primo controllo in attesa','First check pending'),
      waiting_selection:this.tr('Conferma le forniture','Confirm supplies'),waiting_worker:this.t('waiting_worker'),
      syncing:this.tr('Sincronizzazione in corso','Syncing'),paused:this.tr('Connettore in pausa','Connector paused'),
      off:this.tr('In pausa','Paused'),auth_required:this.tr('Accesso richiesto','Sign in again'),
      error:this.tr('Controllo non riuscito','Check failed'),stale:this.t('stale'),check_layout:this.t('check_layout')})[state]||this.tr('In attesa','Pending');
  }
  windReason(code){
    const labels={
      credentials_missing:['Credenziali energia assenti','Missing energy credentials'],
      authorization_missing:['Rinnovo OAuth non configurato o non disponibile','OAuth renewal missing or unavailable'],
      renewal_unconfirmed:['Rinnovo OAuth non confermato. Nessun riutilizzo automatico del token.','Unconfirmed OAuth renewal. Automatic token reuse stopped.'],
      renewal_rejected:['Rinnovo rifiutato dal servizio OAuth','OAuth renewal rejected'],
      unexpected_response:['Risposta OAuth non valida o rotazione non confermata','Invalid OAuth response or unconfirmed rotation'],
      account_denied:['Accesso al profilo negato','Account access denied'],
      account_mismatch:['Profilo energia non identificato in modo univoco','Energy profile missing or ambiguous'],
      handoff_denied:['Passaggio a Luce e Gas rifiutato','Energy handoff denied'],
      invalid_handoff:['Collegamento a Luce e Gas non valido','Invalid energy handoff'],
      unexpected_redirect:['Reindirizzamento energia inatteso','Unexpected energy redirect'],
      session_missing:['Sessione energia non ricevuta','Energy session missing'],
      energy_denied:['Accesso ai contratti energia rifiutato','Energy contracts access denied'],
      selection_changed:['Forniture diverse dalla selezione salvata','Supply selection changed'],
      post_renewal_denied:['Lettura negata dopo il rinnovo','Read denied after renewal'],
      gateway_failed:['Richiesta al gateway WINDTRE fallita','WINDTRE gateway request failed'],
      energy_unavailable:['Servizio energia non disponibile','Energy service unavailable'],
      connection_failed:['Connessione al servizio OAuth fallita','OAuth connection failed'],
      stage_unknown:['Fase del rifiuto non registrata','Failure stage not recorded']
    };
    return Object.hasOwn(labels,code)?this.tr(...labels[code]):'';
  }
  providerPanel(){
    const area=this.providers;
    area.replaceChildren();
    if(this.config.show_providers===false)return;
    const r=this.result, grid=this.el('div','','provider-grid');
    const mail=(r.sources||[]).filter(s=>s.active&&s.kind==='imap');
    let open;
    for(const id of ['windtre','edison','aqp','imap']){
      if(id==='windtre'&&this.config.show_windtre_http===false)continue;
      const rows=r.supplies.filter(s=>s.provider===id&&this.visibleSupply(s));
      const accounts=id==='imap'?mail:(r.sources||[]).filter(s=>['portal','aqp_http'].includes(s.kind)&&
        (s.provider===id||(!s.provider&&s.id?.startsWith(id+'_')))&&
        (!this.propertyId||!s.supply_ids?.length||s.supply_ids.some(k=>rows.some(row=>row.id===k))));
      if(!rows.length&&(!accounts.length||(this.propertyId&&id!=='imap')))continue;
      const isWater=id==='aqp', title=id==='windtre'?'WINDTRE':id==='imap'?'Email':isWater?'MyAQP':'Edison';
      const review=rows.reduce((n,s)=>n+(s.bills?.review||0),0);
      const failures=accounts.filter(s=>s.active&&['auth_required','error','stale','check_layout'].includes(s.health?.state));
      const state=failures[0]||accounts.find(s=>s.active)||accounts[0];
      const status=id==='windtre'&&!state?.active?
        (state?this.tr('Portale in pausa','Portal paused'):this.tr('Portale non collegato','Portal not linked')):
        state?this.sourceState(state):this.tr('Da collegare','Not linked');
      const expanded=this.expandedProvider===id;
      const tile=this.button('',()=>{
        this.expandedProvider=expanded?null:id;this.providerPanel();
        area.querySelector('[data-provider="'+id+'"]')?.focus({preventScroll:true});
      },'provider-tile '+id);
      tile.dataset.provider=id;tile.setAttribute('aria-expanded',String(expanded));
      const mark=this.el('span','','mark');mark.append(this.icon(id==='windtre'?'home-lightning-bolt-outline':id==='imap'?'email-outline':isWater?'water-outline':'lightning-bolt-outline'));
      const label=this.el('span','','provider-label');
      const caption=this.el('strong',title);
      const sub=this.el('span',status,failures.length?'warn':state?.active&&state.health?.state==='ok'?'good':'muted');
      label.append(caption,sub);
      if(review)label.append(this.el('span',String(review)+this.tr(' da verificare',' to review'),'attention'));
      tile.append(mark,label,this.icon(expanded?'chevron-up':'chevron-down'));grid.append(tile);
      if(expanded)open={id,title,rows,accounts,isWater};
    }
    if(!grid.children.length)return;
    area.append(grid);
    if(!open)return;
    const {id,title,rows,accounts,isWater}=open;
    const panel=this.el('section','','provider-panel '+id);area.append(panel);
    panel.setAttribute('aria-label',title);
    const heading=this.el('div','','toolbar');
    heading.append(this.el('h3',id==='windtre'?'WINDTRE Luce e Gas':id==='imap'?'Email · IMAP':isWater?'Acquedotto Pugliese':this.tr('Edison · Luce e gas','Edison · Electricity and gas')));
    const link=this.el('a',this.tr('Gestisci','Manage'),'manage');
    link.href='/config/integrations/integration/utility_bills';
    link.append(this.icon('arrow-top-right'));heading.append(link);panel.append(heading);
    if(id==='windtre'&&(!accounts.some(a=>a.active)||accounts.some(a=>this.windDeferred(a)))){
      if(mail.length){
        panel.append(this.el('p',this.tr('Le caselle email vengono controllate ogni 15 minuti per i PDF allegati.','Mailboxes are checked every 15 minutes for attached PDFs.')));
        for(const box of mail){
          const label=box.name==='Primary mailbox'?this.tr('Email principale','Primary email'):box.name;
          panel.append(this.el('div',label+' · '+this.sourceState(box),box.health?.state==='ok'?'good':'warn'));
        }
      }else panel.append(this.el('p',this.tr('Per ricevere le bollette via email, aggiungi una sorgente IMAP da Configura → Connessioni.','To receive bills by email, add an IMAP source under Configure → Connections.')));
    }else if(!accounts.length){
      panel.append(this.el('p',isWater?this.tr('Apri Gestisci → Configura → Connessioni → MyAQP.','Open Manage → Configure → Connections → MyAQP.'):
        this.tr('Portale non collegato. Apri Gestisci, scegli Configura → Connessioni → Edison · Luce e gas.','Portal not connected. Open Manage, choose Configure → Connections → Edison · Electricity and gas.')));
    }
    for(const account of accounts){
      const line=this.el('div','','account'),info=this.el('div');
      info.append(this.el('strong',account.name+' · '+this.sourceState(account)));
      if(!account.active){
        line.append(info);
        panel.append(line);
        continue;
      }
      const h=account.health||{};
      const deferred=this.windDeferred(account);
      if(deferred){
        const retry=Date.parse(h.last_attempt)+86400000;
        info.append(this.el('p',this.tr('Il portale ha interrotto l’accesso. Attendi il prossimo controllo automatico.','Portal access was interrupted. Wait for the next automatic check.'),'warn'));
        const help=this.el('a',this.tr('Assistenza WINDTRE Luce e Gas','WINDTRE energy support'),'manage');
        help.href='https://my.windtrelucegas.it/webform';
        help.target='_blank';help.rel='noopener noreferrer';
        info.append(help);
        if(Number.isFinite(retry))info.append(this.el('div',this.tr('Prossimo tentativo automatico dal ','Next automatic attempt from ')+new Date(retry).toLocaleString(undefined,{dateStyle:'short',timeStyle:'short'}),'muted'));
      }
      if(account.kind==='portal'&&account.active)info.append(this.el('div',this.tr('Controllo ogni 24 ore','Checks every 24 hours'),'muted'));
      if(id==='windtre'){
        const outcomes={
          ok:['OK','OK'],http_error:['Errore HTTP','HTTP error'],transport:['Connessione interrotta','Connection interrupted'],
          incomplete:['Risposta incompleta','Incomplete response'],too_large:['Risposta troppo grande','Response too large'],
          invalid_json:['JSON non valido','Invalid JSON'],unexpected_format:['Formato inatteso','Unexpected format'],
          error_codes:['Errore applicativo','Application error'],status_not_ok:['Esito diverso da OK','Status not OK'],
          missing_data:['Dati mancanti o inattesi','Missing or unexpected data']
        };
        for(const step of h.last_scan?.gateway||[]){
          if(step.stage==='oauth'){
            if(step.result==='cached'||step.result==='refreshed'){
              info.append(this.el('div',step.result==='cached'?
                this.tr('OAuth · usato il token salvato','OAuth · used saved token'):
                this.tr('OAuth · token rinnovato e salvato','OAuth · token refreshed and saved'),'muted'));
            }
            continue;
          }
          if(!Object.hasOwn(outcomes,step.result))continue;
          const status=step.http?' · HTTP '+step.http:'';
          const redirects={
            missing:['Destinazione assente','Missing destination'],invalid:['Destinazione non valida','Invalid destination'],
            non_https:['Destinazione senza HTTPS','Non-HTTPS destination'],other_host:['Altro dominio','Other host'],
            same_path:['Stesso percorso','Same path'],sign_in:['Autenticazione','Sign-in'],
            gateway:['Altro percorso del gateway','Other gateway path'],energy:['Luce e Gas','Energy portal'],
            customer_area:['Area clienti','Customer area'],website:['Sito WINDTRE','WINDTRE website']
          };
          let detail=Object.hasOwn(redirects,step.redirect)?
            this.tr('Reindirizzamento bloccato','Redirect blocked')+' · '+this.tr(...redirects[step.redirect]):
            this.tr(...outcomes[step.result]);
          if(step.redirect==='other_host'){
            if(/^[a-z][a-z0-9-]{0,22}\.[a-z]{2,12}$/.test(step.dns_suffix||''))detail+=' · …'+step.dns_suffix;
            if(step.purpose==='sign_in')detail+=this.tr(' · Accesso',' · Sign-in');
            if(step.purpose==='challenge')detail+=this.tr(' · Verifica o blocco',' · Verification or block');
          }
          const stage=step.stage==='energy_sso'?this.tr('Accesso Luce e Gas','Energy sign-in'):step.stage;
          info.append(this.el('div',stage+status+' · '+detail,step.result==='ok'?'muted':'warn'));
        }
        const reason=this.windReason(h.auth_reason||h.sync_reason);
        if(reason&&!deferred)info.append(this.el('p',reason,'warn'));
      }
      if(h.last_scan?.pdf_missing)info.append(this.el('div',this.tr('PDF in attesa · ','PDFs pending · ')+h.last_scan.pdf_missing,'muted'));
      if(h.last_success)info.append(this.el('div',this.tr('Ultimo controllo riuscito · ','Last successful check · ')+this.dateLabel(h.last_success,true),'muted'));
      if(h.last_renewal)info.append(this.el('div',(id==='windtre'?
        this.tr('Ultimo rinnovo Luce e Gas · ','Last energy session renewal · '):
        this.tr('Ultimo rinnovo · ','Last renewal · '))+this.dateLabel(h.last_renewal,true),'muted'));
      if(h.state==='error'&&/^pdf_http_[0-9]{3}$/.test(h.sync_reason||''))info.append(this.el('p',this.tr('PDF non disponibile · HTTP ','PDF unavailable · HTTP ')+h.sync_reason.slice(-3),'warn'));
      if(id==='windtre'&&h.state==='error'&&h.sync_reason==='rate_limited')info.append(this.el('p',this.tr('WINDTRE ha limitato le richieste. Attendi il prossimo controllo.','WINDTRE rate limit reached. Wait for the next check.'),'warn'));
      else if(h.state==='error'&&!deferred)info.append(this.el('p',this.tr('Riprova con Controlla ora. Le bollette salvate restano disponibili.','Try Check now again. Your saved bills are still available.'),'warn'));
      if(h.state==='auth_required')info.append(this.el('p',id==='windtre'?this.tr('Rinnova l’accesso da Gestisci → Configura → Connessioni → WINDTRE Luce e Gas.','Sign in via Manage → Configure → Connections → WINDTRE Luce e Gas.'):id==='imap'?this.tr('Configura → Connessioni → Modifica email','Configure → Connections → Edit email'):isWater?this.tr('Accesso scaduto. I PDF salvati restano disponibili.','Access expired. Saved PDFs are still available.'):
        this.tr('Apri Gestisci → Configura → Connessioni → Edison → account → Aggiorna le credenziali.','Open Manage → Configure → Connections → Edison → account → Update credentials.'),'warn'));
      line.append(info);
      if(account.active&&!deferred&&h.state!=='auth_required'&&!(id==='windtre'&&h.state==='error'&&h.sync_reason==='rate_limited')){
        const sync=this.button(this.t('sync'),async()=>{
          if(this.busy)return;
          this.busy=true;sync.disabled=true;sync.textContent=this.t('loading');
          try{
            await this._hass.callService('utility_bills','sync',{source_id:account.id});
            await this.load();
            if(account.kind==='aqp_http')this.message(this.tr('Controllo richiesto. Le nuove fatture appariranno al prossimo aggiornamento.','Check requested. New invoices will appear on the next update.'));
          }catch{this.message(this.tr('Controllo non riuscito. Riprova tra poco.','Check failed. Try again shortly.'),true);}
          finally{this.busy=false;sync.disabled=false;sync.textContent=this.t('sync');this.updatePager();}
        });
        line.append(sync);
      }
      panel.append(line);
    }
    for(const supply of rows){
      const row=this.el('div','','supply-row'),info=this.el('div');
      const label=this.supplyName(supply);
      const synced=accounts.some(a=>a.active&&a.supply_ids?.includes(supply.id));
      if(!isWater&&accounts.length&&supply.active&&!synced&&accounts.every(a=>a.supply_ids)){
        const paused=accounts.some(a=>!a.active&&a.supply_ids.includes(supply.id));
        if(!paused)info.append(this.el('div',this.tr('Non selezionata sul portale','Not selected on the portal'),'warn'));
      }
      info.append(this.el('strong',label+(supply.active?'':' · '+this.tr('Disattivata','Disabled'))));
      const stats=supply.bills;
      const pieces=[];
      if(supply.property)pieces.push(supply.property);
      if(!supply.rules?.length&&supply.percent!=null&&Number(supply.percent)>0)pieces.push(this.tr('Rimborso ','Reimbursement ')+Number(supply.percent).toLocaleString(this.it?'it-IT':'en-GB')+'%');
      if(stats)pieces.push(stats.total+this.tr(stats.total===1?' bolletta':' bollette',stats.total===1?' bill':' bills'),stats.pdf+' PDF');
      if(pieces.length)info.append(this.el('div',pieces.join(' · '),'muted'));
      const buttons=this.el('div','','actions');
      if(stats?.review)buttons.append(this.button(this.tr('Verifica','Review')+' ('+stats.review+')',()=>this.viewBills(supply,'review'),'primary'));
      buttons.append(this.button(this.t('ledgerHistory'),()=>this.viewBills(supply,'all')));
      if(isWater&&r.aqp_local_check&&stats?.pdf){
        const check=this.button(this.tr('Verifica ultimo PDF','Check latest PDF'),async()=>{
          const out=this.el('p',this.t('loading'),'check-result');out.setAttribute('role','status');
          row.querySelector('.check-result')?.remove();row.append(out);check.disabled=true;
          try{
            const checked=await this.ws('aqp_check',{supply_id:supply.id});
            out.textContent=Number(checked.matched)?this.tr('Il PDF più recente corrisponde al contratto e alla bolletta nel registro.','Latest PDF matches the contract and ledger entry.'):
              Number(checked.missing)?this.tr('Nessun PDF salvato.','No saved PDF.'):this.tr('Apri lo storico e controlla contratto e importo sul PDF.','Open history and check the contract and amount in the PDF.');
          }catch{out.textContent=this.tr('Impossibile verificare il PDF.','Could not check the PDF.');}
          finally{check.disabled=false;}
        });
        buttons.append(check);
      }
      if(this.mode!=='property'&&this.config.allow_manual===true&&isWater&&supply.active)buttons.append(this.button(this.tr('Aggiungi PDF','Add PDF'),()=>{
        if(this.manualBox.childNodes.length){this.manualBox.scrollIntoView({block:'nearest'});return;}
        this.showManual(null,supply);
      },'primary'));
      row.append(info,buttons);panel.append(row);
    }
    panel.append(this.el('p',this.tr('Le nuove bollette contano dopo l’approvazione. Il pagamento al fornitore e il rimborso sono separati.','New bills count once approved. Supplier payments and reimbursements are separate.'),'muted'));
  }
  getCardSize(){return 12;}
  getGridOptions(){return {columns:12,rows:'auto',min_columns:6,min_rows:3};}
  t(k){return this.it?(IT[k]||k):(EN[k]||k);}
  typeName(code){return this.t(code==='condominium'?'electricity':code);}
  supplyName(s){if(!s)return '';const generated=s.name===s.provider.toUpperCase()+' '+s.utility;const name=generated?s.provider.toUpperCase()+' · '+this.typeName(s.utility):s.name;
    return name.replace(/\b(IT\d{3}E\w{8,9}|\d{14})\b/gi,m=>'…'+m.slice(-4))+(s.comment?' · '+s.comment:'');}
  el(tag,text='',cls=''){const e=document.createElement(tag);if(text)e.textContent=text;if(cls)e.className=cls;return e;}
  button(label,fn,cls=''){const b=this.el('button',label,cls);b.type='button';b.addEventListener('click',fn);return b;}
  field(label,value='',type='text'){const root=this.el('div','','field'),lab=this.el('label',label),input=this.el('input');input.type=type;if(type!=='file')input.value=value;lab.append(input);root.append(lab);return {root,input};}
  select(options,value,fn){const s=this.el('select');for(const [v,label] of options){const o=this.el('option',label);o.value=v;s.append(o);}s.value=value;s.addEventListener('change',()=>fn(s.value));return s;}
  async ws(type,data={}){return this._hass.callWS({type:'utility_bills/'+type,...data});}
  message(text,error=false){this.msg.textContent=text||'';this.msg.className='message'+(error?' error':'');}
  async run(fn){if(this.busy)return;this.busy=true;const buttons=[...this.root.querySelectorAll('button:enabled')];buttons.forEach(b=>b.disabled=true);try{await fn();this.message(this.t('saved'));}catch(e){this.message(e?.message||String(e),true);}finally{this.busy=false;buttons.forEach(b=>b.disabled=false);this.updatePager();}}
  init(){
    this.root=this.el('ha-card');const style=this.el('style',css + billsStyle),wrap=this.el('div','','wrap');this.shadowRoot.append(style,this.root);this.root.append(wrap);this.root.classList.toggle('compact',Boolean(this.config.compact));
    const head=this.el('div','','toolbar'),title=this.config.title||this.t('title');
    const parts=title.split(' · '),heading=this.el('h2',parts.shift());
    if(parts.length)heading.append(this.el('span',parts.join(' · '),'eyebrow'));
    head.append(heading);this.reportBox=this.el('div','','report-box');wrap.append(head,this.reportBox);
    this.msg=this.el('div','','message');this.msg.setAttribute('role','status');
    if(!this._hass.user.is_admin){wrap.append(this.el('p',this.t('denied')));return;}
    const tools=this.el('div','','actions head-actions');head.append(tools);
    const add=this.button(this.t('manual'),()=>this.showManual(),'primary');
    add.prepend(this.icon('plus'));
    const report=this.button(this.tr('Resoconto','Statement'),()=>this.showReport());
    report.prepend(this.icon('whatsapp'));report.title=this.t('report');
    const settings=this.button('',()=>this.showSettings(),'options');settings.append(this.icon('cog-outline'));
    settings.title=this.t('preferences');settings.setAttribute('aria-label',settings.title);
    if(this.mode!=='property'&&this.config.allow_manual===true)tools.append(add);
    this.reportButton=report;
    if(this.mode!=='supplier'&&this.config.show_report!==false){report.disabled=true;tools.append(report);}
    if(this.config.show_settings!==false)tools.append(settings);
    this.providers=this.el('div','','providers');
    this.metrics=this.el('div','','metrics');const filters=this.el('div','','filters');
    this.tabs=this.el('div','','tabs');
    const middle=this.mode==='supplier'?['approved',this.t('approved')]:['outstanding',this.t('outstanding')];
    const entries=this.mode==='property'?[middle,['all',this.t('ledgerHistory')]]:[['review',this.t('review')],middle,['all',this.t('ledgerHistory')]];
    this.tabs.style.gridTemplateColumns='repeat('+entries.length+',minmax(0,1fr))';
    for(const [key,label] of entries){
      const tab=this.button(label,()=>{this.status=key;this.filter.value=key;this.reset();});
      tab.dataset.status=key;this.tabs.append(tab);
    }
    this.filter=this.select(['all','active','review','outstanding','approved','excluded','archive','removed'].filter(k=>this.mode!=='supplier'||k!=='outstanding').map(k=>[k,this.t(k)]),this.status,v=>{this.status=v;this.reset();});
    this.filter.setAttribute('aria-label',this.t('title'));
    this.propertySelect=this.select([['',this.t('allProperties')],['unassigned',this.t('noProperty')]],this.propertyId,v=>{this.propertyId=v;this.supply='';this.expandedProvider=null;this.reset();});
    this.propertySelect.setAttribute('aria-label',this.t('property'));
    this.propertySelect.disabled=Boolean(this.config?.property_id);
    this.supplySelect=this.select([['',this.t('supply')]],this.supply,v=>{this.supply=v;this.reset();});
    this.supplySelect.setAttribute('aria-label',this.t('supply'));
    this.yearInput=this.el('input');this.yearInput.placeholder=this.t('year');this.yearInput.inputMode='numeric';this.yearInput.maxLength=4;this.yearInput.setAttribute('aria-label',this.t('year'));this.yearInput.addEventListener('change',()=>{if(!/^(?:\d{4})?$/.test(this.yearInput.value)){this.message('YYYY',true);return;}this.year=this.yearInput.value;this.reset();});
    this.searchInput=this.el('input');this.searchInput.type='search';this.searchInput.setAttribute('aria-label',this.t('search'));this.searchInput.placeholder=this.t('search');this.searchInput.maxLength=150;this.searchInput.addEventListener('change',()=>{this.search=this.searchInput.value;this.reset();});
    if(!this.config.property_id)filters.append(this.propertySelect);
    filters.append(this.filter,this.supplySelect,this.yearInput,this.searchInput);this.manualBox=this.el('div');this.settingsBox=this.el('div','','settings');this.candidates=this.el('div');this.list=this.el('div','','list');const pager=this.el('div','','pager');
    this.prev=this.button(this.t('previous'),()=>{this.offset=Math.max(0,this.offset-this.limit);this.openKey=null;this.load();});this.pageLabel=this.el('span','','muted');this.next=this.button(this.t('next'),()=>{this.offset+=this.limit;this.openKey=null;this.load();});pager.append(this.prev,this.pageLabel,this.next);
    let filterArea=filters;
    if(this.config.collapsible_filters){
      filterArea=this.el('details','','filter-panel');
      filterArea.open=this.config.filters_open===true;
      this.filterSummary=this.el('summary',this.tr('Filtri bollette','Invoice filters'));
      filterArea.append(this.filterSummary,filters);
    }
    wrap.append(this.settingsBox,this.manualBox,...(this.config.show_metrics===false?[]:[this.metrics]),
      this.providers,this.tabs,filterArea,this.candidates,this.msg,this.list,pager);
  }
  async copyReportText(message,preview,status){
    let copied=false;
    try{
      if(navigator.clipboard?.writeText){await navigator.clipboard.writeText(message);copied=true;}
    }catch{}
    if(!copied){
      const input=document.createElement('textarea');
      input.value=message;input.readOnly=true;
      input.style.cssText='position:fixed;left:0;top:0;opacity:0;width:1px;height:1px;font-size:16px';
      const previous=this.shadowRoot?.activeElement||document.activeElement;
      document.body.append(input);
      try{input.focus({preventScroll:true});input.select();input.setSelectionRange(0,input.value.length);copied=Boolean(document.execCommand?.('copy'));}
      catch{}finally{input.remove();previous?.focus?.({preventScroll:true});}
    }
    if(!status.isConnected)return;
    if(copied){status.textContent=this.tr('Messaggio copiato','Message copied');return;}
    status.textContent=this.tr('Copia automatica non disponibile: seleziona e copia il testo.','Automatic copy unavailable: select and copy the text.');
    let input=preview.querySelector('textarea');
    if(!input){
      input=this.el('textarea');input.value=message;input.readOnly=true;input.rows=Math.min(16,Math.max(4,message.split('\n').length));
      input.style.cssText='width:100%;box-sizing:border-box;font:inherit;resize:vertical';
      input.setAttribute('aria-label',this.tr('Testo del resoconto','Statement text'));
      preview.replaceChildren(input);
    }
    input.focus();input.select();
  }
  async showReport(month=""){
    const pid=this.propertyId;
    const property=this.result?.properties.find(p=>p.id===pid);
    if(this.mode==='supplier'||this.config.show_report===false||!property)return;
    const box=this.reportBox;
    box.replaceChildren();
    try{
      const reply=await this._hass.callWS({type:'call_service',domain:'utility_bills',service:'get_statement',
        service_data:{property_id:pid,...(month?{month}:{})},return_response:true});
      const report=reply.response;
      if(pid!==this.propertyId||!box.isConnected)return;
      const controls=this.el('div','','report-actions');
      const picker=this.el('input');picker.type='month';picker.value=month;
      const label=this.el('label',this.tr('Mese di emissione ','Issue month '));label.append(picker);
      controls.append(label,this.button(this.tr('Filtra','Filter'),()=>this.showReport(picker.value)),
        this.button(this.tr('Tutti i mesi','All months'),()=>this.showReport()),
        this.button(this.t('close'),()=>box.replaceChildren()));
      if(!report.count){box.replaceChildren(controls,this.el('p',this.t('nothingDue')));return;}
      let message=report.message;
      if(typeof this.config.whatsapp_template==='string'&&this.config.whatsapp_template.trim()){
        const keys=new Set(report.items.map(r=>r.key)),rows=[];
        let offset=0;
        while(keys.size){
          const page=await this.ws('list',{status:'approved',property_id:pid,limit:100,offset});
          for(const row of page.items)if(keys.delete(row.key))rows.push(row);
          offset+=page.items.length;
          if(!page.items.length||offset>=page.total)break;
        }
        if(keys.size)throw Error(this.tr('Registro modificato. Riapri il resoconto.','Register changed. Reopen the statement.'));
        if(pid!==this.propertyId||!box.isConnected)return;
        message=formatStatement({...report,month},rows,this.config,this.it);
      }
      const preview=this.el('div',message,'report');
      const link=this.el('a',this.t('openWhatsApp'));
      const phone=String(this.result.contacts?.[pid]??this.config.whatsapp_number??'').replace(/[+ ()-]/g,'');
      if(phone&&!/^\d{7,15}$/.test(phone))throw Error(this.t('invalidPhone'));
      link.href='https://wa.me/'+phone+'?text='+encodeURIComponent(message);link.target='_blank';link.rel='noopener noreferrer';
      const actions=this.el('div','','report-actions');
      if(this.config.notify_service){
        actions.append(this.button(this.t('push'),()=>this.run(async()=>{
          await this._hass.callService('notify',this.config.notify_service,{title:this.t('report'),message});
        })));
      }
      const copyStatus=this.el('div','','muted');copyStatus.setAttribute('role','status');
      if(this.config.show_copy_report!==false){
        const copy=this.button(this.tr('Copia messaggio','Copy message'),()=>this.copyReportText(message,preview,copyStatus));
        copy.dataset.action='copy-report';actions.append(copy);
      }
      actions.append(link);
      const docs=(report.items||[]).filter(i=>i.has_pdf);
      for(const doc of docs)actions.append(this.button('PDF · '+doc.provider+' '+doc.number,()=>this.download(doc)));
      if(docs.length&&navigator.share&&navigator.canShare){
        const prepare=this.button(this.tr('Prepara PDF','Prepare PDFs'),()=>this.run(async()=>{
          const files=[];let size=0;
          for(const [index,doc] of docs.entries()){
            const reply=await this.ws('pdf',{invoice:doc.key});
            const bytes=Uint8Array.from(atob(reply.base64),c=>c.charCodeAt(0));
            size+=bytes.length;
            if(size>25000000)throw Error(this.tr('Seleziona un mese o scarica i singoli PDF.','Select a month or download individual PDFs.'));
            files.push(new File([bytes],'bolletta-'+(index+1)+'.pdf',{type:'application/pdf'}));
          }
          const data={text:message,files};
          if(!navigator.canShare(data))throw Error(this.tr('Usa i singoli PDF su questo dispositivo.','Download each file on this device.'));
          prepare.replaceWith(this.button(this.tr('Condividi con PDF','Share with PDFs'),async()=>{
            try{await navigator.share(data);}catch(e){if(e.name!=='AbortError')this.message(e.message,true);}
          }));
        }));
        actions.append(prepare);
      }
      box.replaceChildren(controls,preview,actions,copyStatus);
    }catch(error){this.message(error.message||String(error),true);}
  }
  reset(){this.reportBox?.replaceChildren();if(this.reportButton)this.reportButton.disabled=!this.result?.properties?.some(p=>p.id===this.propertyId);this.offset=0;this.openKey=null;this.load();}
  updatePager(){if(!this.prev)return;const total=this.result?.total||0;this.prev.parentNode.hidden=total<=this.limit;this.prev.disabled=this.busy||this.offset===0;this.next.disabled=this.busy||this.offset+this.limit>=total;this.pageLabel.textContent=total?String(this.offset+1)+'–'+Math.min(total,this.offset+this.limit)+' / '+total:'0';}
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
    if(this.reportButton)this.reportButton.disabled=!r.properties?.some(p=>p.id===this.propertyId);
    for(const [label,value] of [['cost',this.money(r.totals.cost_cents??0)],...(!this.propertyId&&r.totals.managed_cost!==r.totals.cost_cents?[['managedCost',this.money(r.totals.managed_cost??0)]]:[]),['outstanding',this.money(r.totals.outstanding)],['pending',this.money(r.totals.pending_cost??r.totals.review)],['reimbursed',this.money(r.totals.reimbursed)],['errors',String(r.errors)],['sourceErrors',String((r.sources||[]).filter(s=>s.active&&['auth_required','error','stale','check_layout'].includes(s.health.state)).length)]]){
      if((label==='errors'||label==='sourceErrors')&&Number(value)===0)continue;
      const m=this.el('div','','metric');m.classList.toggle('balance',label==='outstanding');m.append(this.el('small',this.t(label)),this.el('strong',value));this.metrics.append(m);
    }
    if(this.filterSummary){
      const activeFilters=[this.supply,this.year,this.search,this.propertyId&&!this.config.property_id,
        !['all','review',this.mode==='supplier'?'approved':'outstanding'].includes(this.status)].filter(Boolean).length;
      this.filterSummary.textContent=this.tr('Filtri bollette','Invoice filters')+(activeFilters?' · '+activeFilters:'');
    }
    this.filter.hidden=['review',this.mode==='supplier'?'approved':'outstanding'].includes(this.status);
    for(const tab of this.tabs.children){
      const selected=tab.dataset.status===this.status;
      tab.classList.toggle('primary',selected);tab.setAttribute('aria-pressed',String(selected));
    }
    this.providerPanel();this.renderCandidates();
    this.propertySelect.replaceChildren();
    for(const [v,label] of [['',this.t('allProperties')],['unassigned',this.t('noProperty')],...(r.properties||[]).map(p=>[p.id,p.name+(p.active?'':' (inactive)')])]){const o=this.el('option',label);o.value=v;this.propertySelect.append(o);}
    this.propertySelect.value=this.propertyId;
    this.propertySelect.disabled=Boolean(this.config?.property_id);
    const selected=this.supply;this.supplySelect.replaceChildren();
    for(const [v,label] of [['',this.t('supply')],...r.supplies.filter(s=>this.visibleSupply(s)).map(s=>[s.id,this.supplyName(s)+(s.property?' · '+s.property:'')])]){const o=this.el('option',label);o.value=v;this.supplySelect.append(o);}this.supplySelect.value=selected;
    this.list.replaceChildren();if(!r.items.length)this.list.append(this.el('p',this.t('empty'),'muted'));
    for(const invoice of r.items)this.list.append(this.invoice(invoice));
    this.updatePager();
  }
  invoice(inv){
    const box=this.el('article','','invoice'),head=this.el('button','','invoice-head'),left=this.el('div'),right=this.el('div','','right');
    const supply=this.result.supplies.find(s=>s.id===inv.supply_id);const property=this.result.properties?.find(p=>p.id===(inv.view_cost_only?this.propertyId:inv.property_id));
    const tag=inv.archived?'archive':this.status==='removed'?'removed':inv.status;
    const label=({approved:this.tr('Approvata','Approved'),excluded:this.tr('Esclusa','Excluded'),archive:this.tr('Archiviata','Archived'),removed:this.tr('Rimossa','Removed')})[tag]||this.t(tag);
    const mark=this.el('span','','mark '+inv.utility);
    mark.append(this.icon(({water:'water-outline',gas:'fire',electricity:'lightning-bolt-outline',phone:'phone-outline'})[inv.utility]||'file-document-outline'));
    left.className='label';left.append(this.el('strong',(supply?this.supplyName(supply):inv.provider.toUpperCase()+' · '+this.typeName(inv.utility))),this.el('div',this.dateLabel(inv.issued)+' · '+inv.number+(property&&!this.propertyId?' · '+property.name:''),'muted'),this.el('div',label,'pill '+tag));
    if(inv.export_state==='synced')left.append(this.el('div','Drive · '+this.t('synced'),'muted'));
    else if(inv.export_state==='pending'||inv.export_state==='error'||inv.export_state==='waiting_pdf')left.append(this.el('div','Drive · '+this.t(inv.export_state==='pending'?'pendingExport':inv.export_state),'muted'));
    if(this.mode==='supplier'){
      const state=inv.supplier_state==='paid'?'paidSupplier':inv.supplier_state||'unknown';
      right.append(this.el('div',this.money(inv.amount_cents),'amount'));
      if(this.config.show_supplier_payment!==false)right.append(this.el('div',state==='unknown'?this.tr('Saldo fornitore da confermare','Supplier payment unconfirmed'):this.t(state),'muted'));
    }else if(this.mode==='property'){
      const cost=inv.view_cost_cents??inv.share_cents;
      const recoverable=inv.share_cents??0,received=inv.reimbursed_cents??0;
      const subtitle=recoverable>0?(inv.status==='approved'
        ?(recoverable>received?this.t('outstanding')+' · '+this.money(recoverable-received):this.t('reimbursed'))
        :this.t('share')+' · '+this.money(recoverable)):this.t('costOnly');
      right.append(this.el('div',this.money(cost),'amount'),this.el('div',subtitle,'muted'));
    }else right.append(this.el('div',inv.allocations?this.money(inv.view_cost_cents):inv.view_cost_only?this.money(inv.view_cost_cents):inv.percent==null?'—':this.money(inv.share_cents),'amount'),this.el('div',inv.allocations?this.t('split'):inv.view_cost_only?Number(inv.view_percent).toLocaleString(this.it?'it-IT':'en-GB')+'% · '+this.t('costOnly'):inv.percent==null?this.t('unassigned'):Number(inv.percent).toLocaleString(this.it?'it-IT':'en-GB')+'% · '+this.money(inv.amount_cents),'muted'));
    head.type='button';head.append(mark,left,right,this.icon(this.openKey===inv.key?'chevron-up':'chevron-down'));head.setAttribute('aria-expanded',String(this.openKey===inv.key));
    head.addEventListener('click',()=>{this.openKey=this.openKey===inv.key?null:inv.key;this.render();});box.append(head);
    if(this.openKey===inv.key)box.append(this.details(inv));return box;
  }
  async change(inv,operation,data={},confirmText=''){
    if(confirmText&&!window.confirm(confirmText))return;
    await this.run(async()=>{await this.ws('change',{invoice:inv.key,operation,revision:inv.revision||0,data});await this.load();});
  }
  details(inv){
    const box=this.el('div','','detail'),facts=this.el('div','','fields');
    for(const [label,value] of [['period',this.dateLabel(inv.period_start)+' – '+this.dateLabel(inv.period_end)],['due',this.dateLabel(inv.due)],['amount',this.money(inv.amount_cents)],['share',inv.allocations&&this.mode==='property'?this.money(inv.share_cents??0):inv.percent==null?'—':this.money(inv.share_cents)],['paid',this.money(inv.reimbursed_cents)]]){
      const f=this.el('div');f.append(this.el('div',this.t(label),'muted'),this.el('strong',value));facts.append(f);
    }box.append(facts);
    const a=this.el('div','','actions');if(inv.has_pdf)a.append(this.button(this.t('pdf'),()=>this.download(inv)));
    const shared=Object.entries(inv.shared_costs||{}).filter(([pid])=>this.mode!=='property'||pid===this.propertyId);if(shared.length){const breakdown=this.el('div','','fields');for(const [pid,c] of shared){const prop=this.result.properties.find(p=>p.id===pid);const x=this.el('div');x.append(this.el('div',prop?.name||pid,'muted'),this.el('strong',c.percent+'% · '+this.money(c.cost_cents)));breakdown.append(x);}box.append(this.el('h3',this.t('shared')),breakdown);}
    this.financialDetails(box,inv);
    if(inv.view_cost_only && !inv.allocations){box.append(a);if(this.mode!=='property')box.append(this.el('p',this.t('sharedEdit'),'muted'));this.history(box,inv);return box;}
    if(this.mode==='property'&&(this.status==='removed'||inv.archived||inv.status!=='approved')){
      if(inv.status==='review')box.append(this.el('p',this.tr('Verifica e approva la fattura nel registro generale Bollette.','Review and approve the invoice in the general register.'),'muted'));
      box.append(a);this.history(box,inv);return box;
    }
    if(this.status==='removed'){a.append(this.button(this.t('restore'),()=>this.change(inv,'restore'), 'primary'));box.append(a);this.history(box,inv);return box;}
    if(inv.archived){a.append(this.button(this.t('unarchive'),()=>this.change(inv,'unarchive')));}
    else if(inv.status==='review'){
      const fields=this.el('div','','fields'),share=this.field(this.t('override'),inv.percent??'');share.input.inputMode='decimal';if(!inv.allocations)fields.append(share.root);
      if(!inv.allocations)fields.append(this.button(this.t('applyShare'),()=>this.change(inv,'allocation',{percent:share.input.value.replace(',','.')})));
      const compatible=this.result.supplies.filter(s=>s.active&&s.provider===inv.provider&&this.typeName(s.utility)===this.typeName(inv.utility));
      if(compatible.length){const s=this.select([['',this.t('choose')],...compatible.map(x=>[x.id,this.supplyName(x)])],inv.supply_id||'',()=>{});fields.append(s,this.button(this.t('assign'),()=>{if(s.value)this.change(inv,'allocation',{supply_id:s.value,apply_rule:false});}),this.button(this.t('applyRule'),()=>{if(s.value)this.change(inv,'allocation',{supply_id:s.value,apply_rule:true});}));}
      box.append(fields);if(inv.percent!=null)a.append(this.button(this.t('approve'),()=>this.change(inv,'review',{decision:'approved'},this.t('confirmApprove')),'primary'));
      a.append(this.button(this.t('exclude'),()=>this.change(inv,'review',{decision:'excluded'})));
    }else if(inv.status==='approved'){
      if(this.mode!=='supplier' && !inv.allocations && inv.share_cents>0){const fields=this.el('div','','fields'),amt=this.field(this.t('totalPayment'),(inv.reimbursed_cents/100).toFixed(2)),day=this.field(this.t('date'),today(),'date'),note=this.field(this.t('note'));amt.input.inputMode='decimal';fields.append(amt.root,day.root,note.root);
        const pay=full=>{try{const amount_cents=full?inv.share_cents:cents(amt.input.value);this.change(inv,'payment',{amount_cents,date:day.input.value,note:note.input.value},this.t('confirmPayment'));}catch(e){this.message(e.message,true);}};
        fields.append(this.button(this.t('recordPayment'),()=>pay(false),'primary'),this.button(this.t('fullPayment'),()=>pay(true)));box.append(fields);}
      if(this.mode!=='property'&&!inv.reimbursed_cents)a.append(this.button(this.t('reopen'),()=>this.change(inv,'review',{decision:'review'})));
    }else{a.append(this.button(this.t('reopen'),()=>this.change(inv,'review',{decision:'review'})));}
    if(this.mode!=='property'&&!inv.archived&&inv.status!=='review')a.append(this.button(this.t('archiveAction'),()=>this.change(inv,'archive',{},this.t('confirmArchive'))));
    if(this.mode!=='property'&&!inv.reimbursed_cents&&!inv.supplier_paid_cents)a.append(this.button(this.t('remove'),()=>this.change(inv,'remove',{confirm:true},this.t('confirmRemove')),'danger'));
    box.append(a);this.history(box,inv);return box;
  }
  history(box,inv){const h=this.el('details');h.append(this.el('summary',this.t('history')));const out=this.el('div','','history');h.append(out);box.append(h);h.addEventListener('toggle',async()=>{if(!h.open)return;out.textContent=this.t('loading');try{const r=await this.ws('detail',{invoice:inv.key});out.replaceChildren();for(const p of [...(r.payments||[]),...(r.supplier_payments||[]).map(x=>({...x,note:this.t('supplierPay')+' '+(x.note||'')}))])out.append(this.el('div',(p.date||'—')+' · '+this.money(p.delta_cents)+' · '+(p.note||p.kind)));for(const e of (r.audit||[]).slice().reverse())out.append(this.el('div',e.at.slice(0,16).replace('T',' ')+' · '+e.operation));if(!out.childNodes.length)out.textContent=this.t('noHistory');}catch(e){out.textContent=e.message||String(e);}});}
  async download(inv){await this.run(async()=>{const r=await this.ws('pdf',{invoice:inv.key});const raw=atob(r.base64);const bytes=Uint8Array.from(raw,c=>c.charCodeAt(0));const url=URL.createObjectURL(new Blob([bytes],{type:'application/pdf'}));const a=this.el('a');a.href=url;a.download=(inv.provider+'_'+inv.number).replace(/[^a-zA-Z0-9._-]/g,'_')+'.pdf';document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),60000);});}
  async encodePdf(file) {
    if(file.size>5000000) throw Error('PDF max 5 MB');
    return await new Promise((resolve,reject)=>{
      const reader=new FileReader();
      reader.onerror=()=>reject(Error('PDF read failed'));
      reader.onload=()=>resolve(String(reader.result).split(',')[1]);
      reader.readAsDataURL(file);
    });
  }
  renderCandidates(){
    this.candidates.replaceChildren();
    const issues=(this.result.sources||[]).filter(s=>s.active && ['auth_required','error','stale','check_layout','waiting_worker'].includes(s.health.state));
    for(const source of issues)this.candidates.append(this.el('p',source.name+' · '+this.t(source.health.state),'muted'));
    const refs=this.result.candidates||[];
    if(!refs.length || !['review','all','active'].includes(this.status)) return;
    const group=this.el('details');group.append(this.el('summary',this.t('inbox')+' ('+refs.length+')'));
    for(const ref of refs){
      const source=this.result.sources.find(s=>s.id===ref.split(':')[0]);
      const line=this.el('div','','actions');
      line.append(this.el('span',(source?.name||'PDF')+' · '+ref.slice(-8)),
        this.button(this.t('pdf'),()=>this.downloadCandidate(ref)),
        this.button(this.t('complete'),()=>{this.manualBox.replaceChildren();this.showManual(ref);}));
      group.append(line);
    }
    this.candidates.append(group);
  }
  async downloadCandidate(ref){
    await this.run(async()=>{
      const r=await this.ws('candidate_pdf',{candidate:ref});
      const bytes=Uint8Array.from(atob(r.base64),c=>c.charCodeAt(0));
      const url=URL.createObjectURL(new Blob([bytes],{type:'application/pdf'}));
      const link=this.el('a');link.href=url;link.download='invoice.pdf';link.click();
      setTimeout(()=>URL.revokeObjectURL(url),60000);
    });
  }
  showSettings(){
    const panel=this.settingsBox;
    if(panel.childNodes.length){panel.replaceChildren();return;}
    const tabs=this.el('div','','actions'),body=this.el('div','','detail');
    const supplies=(this.result?.supplies||[]).map(s=>[s.id,this.supplyName(s)]);
    const rules=()=>{
      body.replaceChildren();
      if(!supplies.length){body.append(this.el('p',this.t('choose')));return;}
      const editor=this.el('div');
      const render=sid=>{editor.replaceChildren();const supply=this.result.supplies.find(s=>s.id===sid);
        this.splitEditor(editor,supply,null);};
      const selector=this.select(supplies,supplies[0][0],render);
      body.append(selector,editor);render(selector.value);
    };
    tabs.append(this.button(this.t('rules'),rules),this.button('Google Drive',()=>this.driveSettings(body,supplies)));
    tabs.append(this.button(this.tr('Controlla tutte le fonti','Check all sources'),()=>this.run(async()=>{await this._hass.callService('utility_bills','sync',{});await this.load();})),
      this.button(this.t('retry'),()=>this.run(async()=>{await this._hass.callService('utility_bills','retry_failed',{});await this.load();})));
    const contact=()=>{
      body.replaceChildren();
      const properties=this.result.properties.filter(p=>this.mode!=='property'||p.id===this.propertyId);
      if(!properties.length)return;
      const draw=pid=>{
        const phone=this.field(this.t('contact'),this.result.contacts?.[pid]||'','tel');
        editor.replaceChildren(phone.root,this.button(this.t('save'),()=>this.run(async()=>{
          await this.ws('property_contact',{property_id:pid,phone:phone.input.value});await this.load();
        })));
      };
      const editor=this.el('div','','fields');
      const selector=this.select(properties.map(p=>[p.id,p.name]),properties.some(p=>p.id===this.propertyId)?this.propertyId:properties[0].id,draw);
      body.append(selector,editor);draw(selector.value);
    };
    if(this.mode==='property')tabs.replaceChildren();
    tabs.prepend(this.button(this.t('contact'),contact));
    panel.append(tabs,body,this.button(this.t('close'),()=>panel.replaceChildren()));contact();
  }
  splitEditor(box,supply,invoice){
    const rules=supply?.rules||[];
    const properties=this.result.properties||[];
    if(!properties.length){box.append(this.el('p',this.t('noProperty')));return;}
    const editor=this.el('div','','detail');
    const draw=rule=>{
      editor.replaceChildren();
      const mode=this.select(['equal','percent','millesimi'].map(x=>[x,this.t(x)]),rule?.mode||'percent',()=>refresh());
      const effective=this.field(this.t('effective'),invoice?.period_start||today(),'date');
      const external=this.field(this.t('external'),'','checkbox');
      const rows=[];
      editor.append(this.el('p',this.tr('Il peso determina la quota di costo. Il rimborso è la percentuale di quella quota da recuperare. Per casa propria indica 0% di rimborso.','Weight sets the cost share. Reimbursement is the percentage of that share to recover. Enter 0% for your own home.'),'muted'));
      editor.append(mode);if(!invoice)editor.append(effective.root);
      for(const prop of properties){
        const member=rule?.members?.[prop.id];
        const primary=supply?.property_id===prop.id;
        const old=primary?supply.percent:supply?.shared_properties?.[prop.id];
        const include=this.field(prop.name,'','checkbox');
        include.input.checked=rule?Boolean(member):old!=null;
        const weight=this.field(this.t('weight'),member?.weight??old??'0');
        const recover=this.field(this.t('recover'),member?.recover??(primary?'100':'0'));
        const line=this.el('div','','fields');
        line.append(include.root,weight.root,recover.root);editor.append(line);
        rows.push({prop,include,weight,recover});include.input.onchange=()=>refresh();
      }
      const summary=this.el('p','','muted');
      summary.setAttribute('aria-live','polite');editor.append(summary);
      const refresh=()=>{
        let total=0;
        for(const r of rows){
          r.weight.input.disabled=!r.include.input.checked||mode.value==='equal';
          r.recover.input.disabled=!r.include.input.checked;
          if(r.include.input.checked)total+=Number(r.weight.input.value.replace(',','.'));
        }
        const target=mode.value==='percent'?100:1000;
        summary.textContent=mode.value==='equal'?this.tr('Il costo è diviso in parti uguali.','Cost is split equally.'):
          this.tr('Costo assegnato · ','Allocated cost · ')+Number(total.toFixed(5))+' / '+target;
        summary.className=mode.value!=='equal'&&total>target?'warn':'muted';
      };
      for(const row of rows)row.weight.input.oninput=refresh;
      refresh();
      if(rule)external.input.checked=Object.values(rule.members).reduce((a,r)=>a+Number(r.weight),0)<rule.denominator;
      editor.append(external.root,this.button(this.t('saveRule'),async()=>{
        const members=rows.filter(r=>r.include.input.checked).map(r=>({property_id:r.prop.id,weight:r.weight.input.value,recover:r.recover.input.value}));
        const data={members,mode:mode.value,effective:effective.input.value,external:external.input.checked};
        if(invoice){await this.change(invoice,'split',data);return;}
        await this.run(async()=>{await this.ws('rule',{supply_id:supply.id,revision:rules.length,data});
          await this.load();this.settingsBox.replaceChildren();this.showSettings();});
      },'primary'));
    };
    if(rules.length){
      const opts=[['',this.t('choose')],...rules.map((r,i)=>[String(i),r.effective+' · '+this.t(r.mode)+' · '+(r.revision||i+1)])];
      box.append(this.el('div',this.t('previousRules'),'muted'),this.select(opts,'',i=>draw(i===''?null:rules[Number(i)])));
    }
    box.append(editor);
    draw(invoice?.applied_rule||rules[rules.length-1]);
  }
  financialDetails(box,inv){
    const removed=this.status==='removed';
    const canEdit=!removed && !inv.archived;
    const supply=this.result.supplies.find(s=>s.id===inv.supply_id);
    const status=inv.supplier_state==='paid'?'paidSupplier':inv.supplier_state||'unknown';
    const summary=this.el('div','','invoice-finance'),states=this.el('div','','finance-status');
    if(this.config.show_supplier_payment!==false&&this.mode!=='property'){
      const supplierState=this.el('div');supplierState.append(this.el('div',this.tr('Saldo fornitore','Supplier balance'),'muted'),this.el('strong',status==='unknown'?this.tr('Da confermare','Unconfirmed'):this.t(status)));states.append(supplierState);
    }
    const driveState=this.el('div');driveState.append(this.el('div',this.t('drive'),'muted'),this.el('strong',(inv.export_state==='off'||!inv.export_state?(inv.export_available===false?this.tr('Nessuna destinazione applicabile','No applicable destination'):this.tr('Non inclusa nell’esportazione','Not included in export')):this.t(inv.export_state==='pending'?'pendingExport':inv.export_state))));states.append(driveState);summary.append(states);
    if(inv.export_state==='off'&&inv.export_available===true&&inv.has_pdf&&this.result.drive_connected&&this.status!=='removed'&&this.config.show_drive_export!==false){
      summary.append(this.button(this.tr('Esporta su Drive','Export to Drive'),()=>this.run(async()=>{
        if(!window.confirm(this.tr('Esportare questa fattura nella cartella configurata?','Export this invoice to the configured folder?')))return;
        await this.ws('drive_export_invoice',{invoice:inv.key});
        await this.load();
      })));
    }
    const routes=this.result.drive_routes||{};
    const selectedScope=inv.export_route_scope||(routes['invoice:'+inv.key]?'invoice:'+inv.key:routes[inv.supply_id]?inv.supply_id:routes['property:'+inv.property_id]?'property:'+inv.property_id:'*');
    const route=routes[selectedScope];
    if(route){
      const path=inv.export_target;
      const destination=this.el('div','','finance-destination');
      destination.append(this.el('p',this.tr('Destinazione Drive','Drive destination')+' · '+(selectedScope.startsWith('invoice:')?this.tr('Fattura','Invoice'):selectedScope.startsWith('property:')?this.tr('Immobile','Property'):selectedScope==='*'?this.tr('Generale','Default'):this.tr('Fornitura','Supply'))));
      if(inv.export_filename)destination.append(this.el('div',this.tr('Nome PDF su Drive: ','Drive PDF name: ')+inv.export_filename,'muted'));
      if(inv.original_filename)destination.append(this.el('div',this.tr('Nome originale: ','Original filename: ')+inv.original_filename,'muted'));
      const link=this.button(this.tr('Mostra percorso','Show path'),async()=>{
        try{
          const folders=await this.ws('drive_folders');
          if(!destination.isConnected)return;
          const name=id=>folders.find(f=>f.id===id)?.name||id;
          if(path){const [root,...parts]=path.split('/');destination.append(this.el('p',[name(root),...parts].join(' / ')));}
          else{
            const category=({electricity:'elettricità',water:'acqua',gas:'gas',condominium:'condominio'})[inv.utility]||inv.utility;
            const relative=route.path_template??(route.criterion?.startsWith('property:')?'{category}/{year}':'');
            const tail=relative.replaceAll('{category}',category).replaceAll('{year}',(inv.period_end||'').slice(0,4)).replaceAll('{utility}',inv.utility).replaceAll('{provider}',inv.provider);
            destination.append(this.el('p',this.tr('Nuove: ','New: ')+[name(route.new),tail].filter(Boolean).join(' / ')),this.el('p',this.tr('Pagate: ','Paid: ')+[name(route.paid),tail].filter(Boolean).join(' / ')));
          }
          link.remove();
        }catch(e){this.message(e.message||String(e),true);}
      });destination.append(link);summary.append(destination);
    }
    if(this.result.drive_path_configurable&&this.result.drive_connected&&this.mode!=='property'&&this.status!=='removed'){
      const edit=this.el('details','','invoice-section');edit.append(this.el('summary',this.tr('Destinazione personalizzata','Custom destination')));
      const body=this.el('div');edit.append(body);
      edit.addEventListener('toggle',()=>{if(edit.open&&!body.childNodes.length)this.driveSettings(body,[],inv);});
      summary.append(edit);
    }
    if(inv.export_error)summary.append(this.el('p',inv.export_error,'error'));
    box.append(summary);
    if(inv.rule_conflict)box.append(this.el('p',this.t('ruleConflict'),'error'));
    if(inv.allocations){
      const breakdown=this.el('div','','fields');
      for(const [pid,line] of Object.entries(inv.allocations)){
        if(this.mode==='property'&&pid!==this.propertyId)continue;
        const prop=this.result.properties.find(p=>p.id===pid);
        breakdown.append(this.el('div',(prop?.name||pid)+' · '+this.money(line.cost_cents)+' · '+this.t('share')+' '+this.money(line.recoverable_cents)+' · '+this.t('viewReceipt')+' '+this.money(line.received_cents)));
      }
      if(inv.external_cents)breakdown.append(this.el('div',this.t('externalAmount')+' · '+this.money(inv.external_cents)));
      box.append(breakdown);
    }
    if(this.mode!=='property'&&this.config.allow_manual===true && canEdit && !inv.has_pdf){
      const attachment=this.field(this.t('attach'),'','file');attachment.input.accept='.pdf,application/pdf';
      attachment.input.onchange=()=>this.run(async()=>{const f=attachment.input.files[0];if(!f)return;
        await this.ws('attach',{invoice:inv.key,revision:inv.revision||0,pdf:await this.encodePdf(f),...(this.result.drive_filename_configurable?{original_name:f.name}:{})});await this.load();});
      box.append(attachment.root);
    }
    if(this.mode!=='property'&&canEdit && inv.status==='review'){
      const split=this.el('details');split.append(this.el('summary',this.t('split')));
      this.splitEditor(split,supply,inv);box.append(split);
    }
    if(this.mode!=='property'&&inv.status==='review')box.append(this.el('p',this.tr('Verifica importo e quota. Approva per includere la bolletta nei totali. Il pagamento al fornitore resta separato dal rimborso.','Review the amount and share. Approve to include this bill in totals. Supplier payment is separate from reimbursement.'),'muted'));
    if(!canEdit || inv.status==='excluded')return;
    const makePayment=(label,operation,maximum,received,pid)=>{
      const section=this.el('details','','invoice-section');section.append(this.el('summary',label));
      const fields=this.el('div','','payment-fields');
      if(operation==='supplier_payment')fields.append(this.el('p',this.tr('Registra quanto hai versato al fornitore. Non è il rimborso dell’inquilino.','Record what you paid to the supplier. This is separate from tenant reimbursement.'),'muted wide'));
      const amount=this.field(operation==='supplier_payment'?this.t('paidAmount'):this.t('totalPayment'),(received/100).toFixed(2));
      const day=this.field(this.t('date'),today(),'date'),note=this.field(this.t('note'));
      const save=full=>{try{
        const data={date:day.input.value,note:note.input.value,amount_cents:full?maximum:cents(amount.input.value)};
        if(pid!==undefined)data.property_id=pid;
        this.change(inv,operation,data);
      }catch(e){this.message(e.message,true);}};
      const actions=this.el('div','','actions');actions.append(this.button(this.t('save'),()=>save(false)),this.button(this.t(operation==='supplier_payment'?'settle':'fullPayment')+' · '+this.money(maximum),()=>save(true),'primary'));
      fields.append(amount.root,day.root,note.root,actions);
      section.append(fields);box.append(section);
    };
    const due=inv.due_cents??inv.amount_cents;
    if(this.mode!=='property'&&this.config.show_supplier_payment!==false&&due>=0)makePayment(this.t('supplierPay'),'supplier_payment',due,inv.supplier_paid_cents??0);
    if(this.mode!=='supplier'&&inv.status==='approved' && inv.allocations){
      for(const [pid,line] of Object.entries(inv.allocations)){
        if(line.recoverable_cents<=0||(this.mode==='property'&&pid!==this.propertyId))continue;
        const prop=this.result.properties.find(p=>p.id===pid);
        makePayment(this.t('recordPayment')+' · '+(prop?.name||pid),'payment',line.recoverable_cents,line.received_cents,pid);
      }
    }
  }
  async driveSettings(body,supplies,invoice=null){
    body.replaceChildren();
    if(!this.result.drive_connected){
      const link=this.el('a',this.tr('Collega Google Drive','Connect Google Drive'),'manage');
      link.href='https://my.home-assistant.io/redirect/config_flow_start/?domain=utility_bills';
      link.target='_blank';link.rel='noopener noreferrer';
      body.append(link,this.el('p',this.t('driveHelp')));return;
    }
    const it = this.it;
    const loading = this.el('p', it ? 'Caricamento delle cartelle…' : 'Loading folders…');
    body.append(loading);
    let choices;
    try {
      choices = await this.ws('drive_folders');
    } catch (error) {
      loading.textContent = error.message || String(error);
      return;
    }
    if (!loading.isConnected) return;
    loading.remove();
    const editor=this.el('div','','drive-editor');
    const draw=scope=>{
      editor.replaceChildren();
      const routes=this.result.drive_routes||{};
      const selectedRoute=routes[scope];
      const inherited=invoice?(routes[invoice.supply_id]||routes['property:'+invoice.property_id]||routes['*']):scope!=='*'?(routes['property:'+(this.result.supplies.find(s=>s.id===scope)?.property_id||'')]||routes['*']):null;
      const route=selectedRoute||inherited||{};
      if(!selectedRoute)editor.append(this.el('p',this.tr('Usa la destinazione ereditata. Salva solo per creare una personalizzazione.','Uses the inherited destination. Save only to create an override.'),'muted wide'));
      const instructions = this.el('a', it ? 'Autorizza altre cartelle in Google Drive' : 'Authorize more Google Drive folders');
      instructions.href = '/config/integrations/integration/utility_bills';
      const folders={};
      for(const [k,title] of [['new','driveNew'],['paid','drivePaid']]){
        const options = [['', it ? 'Seleziona una cartella' : 'Choose a folder'], ...choices.map(f => [f.id, f.name])];
        if (route[k] && !choices.some(f => f.id === route[k])) {
          options.push([route[k], it ? 'Cartella salvata · verifica accesso' : 'Saved folder · check access']);
        }
        const label = this.el('label', this.t(title), 'field');
        folders[k] = this.select(options, route[k] || '', () => {});
        label.append(folders[k]);
        editor.append(label);
      }
      instructions.className='wide';editor.append(instructions);
      const criteria = [['supplier',this.t('supplier')], ['reimbursed',this.t('tenantCriterion')]];
      if (scope !== '*') {
        for (const property of this.result.properties) {
          criteria.push(['property:' + property.id, (it ? 'Quota rimborsata · ' : 'Share reimbursed · ') + property.name]);
        }
      }
      const pathHint = this.el('p', '', 'muted');
      const pathField=this.field(this.tr('Sottocartella relativa','Relative subfolder'),route.path_template??(route.criterion?.startsWith('property:')?'{category}/{year}':''));
      pathField.input.placeholder='condominio/{year}';
      pathField.root.classList.add('wide');
      const filenameField=this.field(this.tr('Nome del PDF su Drive','Drive PDF filename'),route.filename_template||'');
      filenameField.root.classList.add('wide');filenameField.input.placeholder='elettricità_{mese}_{anno}.pdf';
      if(this.result.drive_path_configurable)editor.append(pathField.root,this.el('p',this.tr('Segnaposto: {year}, {category}, {utility}, {provider}. Lascia vuoto per usare direttamente la cartella selezionata.','Placeholders: {year}, {category}, {utility}, {provider}. Leave empty to use the selected folder directly.'),'muted wide'));
      if(this.result.drive_filename_configurable){
        editor.append(filenameField.root,this.el('p',this.tr('Vuoto = nome originale se disponibile, altrimenti nome generato. Segnaposto: {mese}, {anno}, {mm}, {category}, {provider}, {number}, {period_start}, {period_end}, {issued}. Il mese e l’anno si riferiscono alla fine del periodo di competenza. L’estensione .pdf è aggiunta automaticamente.','Empty = original filename when available, otherwise generated. Placeholders: {mese}, {anno}, {mm}, {category}, {provider}, {number}, {period_start}, {period_end}, {issued}. Month and year use the end of the billing period. The .pdf extension is added automatically.'),'muted wide'));
        if(invoice){
          const preview=this.el('p','','muted wide');
          const refreshName=()=>{
            const end=invoice.period_end||'',month=Number(end.slice(5,7));
            const months=['gennaio','febbraio','marzo','aprile','maggio','giugno','luglio','agosto','settembre','ottobre','novembre','dicembre'];
            const values={mese:months[month-1]||'',anno:end.slice(0,4),mm:end.slice(5,7),month:end.slice(5,7),year:end.slice(0,4),category:({electricity:'elettricità',water:'acqua',gas:'gas',condominium:'condominio'})[invoice.utility]||invoice.utility,utility:invoice.utility,provider:invoice.provider,number:invoice.number,period_start:invoice.period_start,period_end:end,issued:invoice.issued};
            let name=filenameField.input.value.trim().replace(/\{([a-z_]+)\}/g,(m,k)=>values[k]??m)||invoice.original_filename||[invoice.issued,invoice.provider,invoice.number].join(' ').replaceAll('/','-');
            if(name&&!/\.pdf$/i.test(name))name+='.pdf';
            preview.textContent=this.tr('Anteprima: ','Preview: ')+name;
          };filenameField.input.addEventListener('input',refreshName);refreshName();editor.append(preview);
        }
      }
      const updateHint = value => {
        pathHint.textContent = !this.result.drive_path_configurable && value.startsWith('property:') ? (it ? 'Percorso: stato / tipo di utenza / anno di fine competenza / PDF' : 'Path: status / utility type / billing period end year / PDF') : '';
      };
      const criterion=this.select(criteria,route.criterion||'supplier',updateHint);
      updateHint(criterion.value);
      const history=this.field(this.t('historyExport'),'','checkbox');
      const save=disable=>this.run(async()=>{
        if(history.input.checked && !disable){
          const q=await this.ws('drive_preview',{scope});
          const preview=this.t('historyExport')+' ('+q.count+') · '+this.t('waiting_pdf')+' ('+q.waiting_pdf+')';
          if(!window.confirm(preview+'\n'+folders.new.selectedOptions[0].textContent+' → '+folders.paid.selectedOptions[0].textContent))return;
        }
        if(!disable && (!folders.new.value||!folders.paid.value))throw Error(this.tr('Seleziona entrambe le cartelle.','Select both folders.'));
        if(!disable && !window.confirm(this.tr('Salvare la destinazione? Le fatture già sincronizzate verranno spostate se necessario.','Save destination? Already synced invoices will be moved if needed.')))return;
        await this.ws('drive_route',{scope,new:disable?'':folders.new.value,paid:disable?'':folders.paid.value,
          criterion:criterion.value,history:history.input.checked,...(this.result.drive_path_configurable?{path_template:pathField.input.value.trim()}:{}),...(this.result.drive_filename_configurable?{filename_template:filenameField.input.value.trim()}:{})});
        await this.load();if(body.isConnected)this.driveSettings(body,supplies,invoice);
      });
      const criterionField=this.el('label',this.t('criterion'),'field wide');criterionField.append(criterion);editor.append(criterionField);
      pathHint.classList.add('wide');if(pathHint.textContent)editor.append(pathHint);
      const historyLabel=this.el('label','','checkbox-row wide');historyLabel.append(history.input,this.el('span',invoice?this.tr('Includi questa fattura nell’esportazione','Include this invoice in export'):this.t('historyExport')));
      if(!invoice||invoice.export_state==='off')editor.append(historyLabel);
      const actions=this.el('div','','actions');actions.append(this.button(this.tr('Salva destinazione','Save destination'),()=>save(false),'primary'));
      if(selectedRoute?.new)actions.append(this.button(this.tr('Rimuovi personalizzazione','Remove override'),()=>save(true)));editor.append(actions);
    };
    const propertyScopes=this.result.properties.map(p=>['property:'+p.id,this.t('property')+' · '+p.name]);
    const initial=propertyScopes.some(([key])=>key==='property:'+this.propertyId)?'property:'+this.propertyId:'*';
    const scope=this.select([['*',this.t('globalRoute')],...propertyScopes,...supplies],initial,draw);
    if(invoice&&this.result.drive_path_configurable){body.append(editor);draw('invoice:'+invoice.key);}
    else{body.append(scope,editor);draw(initial);}
  }
  showManual(candidate=null,target=null){
    if(this.manualBox.childNodes.length){this.manualBox.replaceChildren();return;}
    const form=this.el('form','','manual');form.append(this.el('h3',target?'MyAQP · '+this.t('manual'):this.t('manual')),
      this.el('p',target?this.tr('Scegli il PDF dell’acqua. Controlla numero, periodo e importi prima di salvare. La quota segue le regole della fornitura.','Choose the water bill PDF. Check its number, period and amounts before saving. Supply rules determine the share.'):this.t('manualHint'),'muted'));const fields=this.el('div','','fields'),inputs={};
    for(const [name,label,type,value] of [['provider','provider','text',''],['utility','customType','text','electricity'],['number','number','text',''],['contract_id','contract','text',''],['issued','issued','date',today()],['due','due','date',''],['period_start','start','date',''],['period_end','end','date',''],['amount','amount','text',''],['due_amount','dueAmount','text',''],['percent','optionalShare','text','']]){
      const f=this.field(this.t(label),value,type);if(!['contract_id','percent','due_amount'].includes(name))f.input.required=true;fields.append(f.root);inputs[name]=f.input;
    }
    const supplies=(this.result?.supplies||[]).filter(s=>s.active);
    const supplyField=this.el('label',this.t('choose'));
    const supplyInput=this.select([['','—'],...supplies.map(s=>[s.id,this.supplyName(s)])],'',sid=>{
      const supply=supplies.find(s=>s.id===sid);
      if(supply){inputs.provider.value=supply.provider;inputs.utility.value=supply.utility;}
      for(const field of ['provider','utility'])inputs[field].closest('.field').hidden=Boolean(supply);
      inputs.provider.readOnly=inputs.utility.readOnly=Boolean(supply);
    });
    supplyField.append(supplyInput);fields.prepend(supplyField);inputs.supply_id=supplyInput;
    const propertyField=this.el('div','','field');propertyField.append(this.el('label',this.t('property')));const propertyInput=this.select([['',this.t('noProperty')],...(this.result?.properties||[]).filter(p=>p.active).map(p=>[p.id,p.name])],this.propertyId==='unassigned'?'':this.propertyId,()=>{});propertyField.append(propertyInput);fields.append(propertyField);inputs.property_id=propertyInput;
    if(target){supplyInput.value=target.id;supplyInput.dispatchEvent(new Event('change'));}
    const file=this.field(this.t('file'),'','file');file.input.accept='application/pdf,.pdf';file.root.classList.add('pdf-input');
    const note=this.el('div','','pdf-state');note.setAttribute('role','status');
    if(!candidate)form.append(file.root,note);
    let version=0;
    if(candidate){file.input.disabled=true;fields.append(this.button(this.t('pdf'),()=>this.downloadCandidate(candidate)));}
    else file.input.addEventListener('change',async()=>{
      const attempt=++version,f=file.input.files[0];
      if(attempt>1){
        for(const key of ['contract_id','number','issued','due','period_start','period_end','amount','due_amount'])inputs[key].value='';
      }
      note.textContent='';save.disabled=false;
      if(!f)return;
      if(f.size>5000000){note.textContent='PDF max 5 MB';save.disabled=true;return;}
      save.disabled=true;note.textContent=this.t('loading');
      try {
        const pdf=await this.encodePdf(f);
        const row=await this.ws('preview_pdf',{pdf});
        if(attempt!==version)return;
        const mismatch=supplyInput.value&&(row.provider!==inputs.provider.value||row.utility!==inputs.utility.value||
          (row.contract_id&&'matched_supply' in row&&row.matched_supply!==supplyInput.value));
        if(mismatch){
          supplyInput.value='';supplyInput.dispatchEvent(new Event('change'));
        }
        if(!mismatch&&row.matched_supply&&supplies.some(s=>s.id===row.matched_supply)){
          supplyInput.value=row.matched_supply;supplyInput.dispatchEvent(new Event('change'));
        }
        for(const [k,v] of Object.entries(row))if(inputs[k] && v!=null)inputs[k].value=v;
        inputs.amount.value=(row.amount_cents/100).toFixed(2);
        if(row.due_cents!=null)inputs.due_amount.value=(row.due_cents/100).toFixed(2);
        note.textContent=mismatch?this.tr('Il contratto è diverso. Ho tolto la selezione. Controlla fornitura e appartamento prima di salvare.','Different contract. Supply cleared. Review the supply and property before saving.'):this.tr('PDF letto. Verifica i dati prima di salvare.','PDF read. Check the fields before saving.');
      }catch{if(attempt===version)note.textContent=this.t('pdfUnknown');}
      finally{if(attempt===version)save.disabled=false;}
    });
    const save=this.el('button',this.t('save'),'primary');save.type='submit';form.append(fields,save,this.button(this.t('close'),()=>this.manualBox.replaceChildren()));
    form.addEventListener('submit',e=>{e.preventDefault();if(save.disabled)return;this.run(async()=>{const data=Object.fromEntries(Object.entries(inputs).map(([k,v])=>[k,v.value]));const request={data};if(candidate)request.candidate=candidate;const f=file.input.files?.[0];if(f){if(f.size>5000000)throw Error('PDF max 5 MB');request.pdf=await this.encodePdf(f);if(this.result?.drive_filename_configurable)request.original_name=f.name;}
      await this.ws('manual',request);this.manualBox.replaceChildren();this.status='active';this.filter.value='active';this.supply='';this.year='';this.yearInput.value='';this.search='';this.searchInput.value='';this.offset=0;await this.load();});});
    this.settingsBox.replaceChildren();this.manualBox.append(form);this.manualBox.scrollIntoView({block:'start'});
  }
}
class UtilityBillsEditor extends HTMLElement {
  set hass(value){this._hass=value;if(!this.form)this.draw();}
  setConfig(config){this.config={...config};if(!this.form)this.draw();}
  draw(){
    if(!this.config||!this._hass)return;
    const it=(this._hass.language||'').startsWith('it');
    const form=document.createElement('div');this.form=form;
    form.style.cssText='display:grid;gap:12px;padding:12px';
    const field=(key,label,type,initial)=>{
      const wrapper=document.createElement('label');
      wrapper.style.cssText='display:flex;align-items:center;justify-content:space-between;gap:10px';
      wrapper.append(document.createTextNode(label));
      const control=document.createElement(type==='select'?'select':type==='textarea'?'textarea':'input');
      if(type==='textarea'){control.rows=7;control.style.width='100%';wrapper.style.display='grid';}
      else if(type!=='select')control.type=type;
      if(type==='checkbox')control.checked=this.config[key]??initial;
      else control.value=this.config[key]||'';
      control.onchange=()=>{
        this.config={...this.config,[key]:type==='checkbox'?control.checked:control.value};
        this.dispatchEvent(new CustomEvent('config-changed',{detail:{config:this.config},bubbles:true,composed:true}));
      };
      wrapper.append(control);form.append(wrapper);return control;
    };
    field('title',it?'Titolo':'Title','text');
    const mode=field('view_mode',it?'Modalità registro':'Register mode','select');
    for(const [v,label] of [['combined',it?'Completa':'Combined'],['supplier',it?'Bollette e fornitori':'Invoices and suppliers'],['property',it?'Immobili e rimborsi':'Properties and reimbursements']])mode.add(new Option(label,v));
    mode.value=this.config.view_mode||'combined';
    const property=field('property_id',it?'Appartamento':'Property','select');
    property.add(new Option(it?'Tutti gli appartamenti':'All properties',''));
    property.disabled=true;
    this._hass.callWS({type:'utility_bills/list',limit:1}).then(data=>{
      for(const p of data.properties)property.add(new Option(p.name,p.id));
      property.value=this.config.property_id||'';property.disabled=false;
    }).catch(()=>{property.title=it?'Accesso amministratore richiesto':'Administrator access required';});
    field('show_providers',it?'Mostra connessioni':'Show connections','checkbox',true);
    field('allow_manual',it?'Inserimento manuale e PDF':'Manual entry and PDF upload','checkbox',false);
    field('show_metrics',it?'Mostra riepilogo importi':'Show balance summary','checkbox',true);
    field('show_windtre_http',it?'Mostra portale WINDTRE':'Show WINDTRE portal','checkbox',true);
    field('collapsible_filters',it?'Filtri richiudibili':'Collapsible filters','checkbox',false);
    field('filters_open',it?'Apri i filtri all’avvio':'Open filters by default','checkbox',false);
    field('show_report',it?'Pulsante resoconto':'Statement button','checkbox',true);
    field('show_copy_report',it?'Copia messaggio del resoconto':'Copy statement text','checkbox',true);
    field('show_supplier_payment',it?'Mostra registrazione saldo fornitore':'Show supplier payment recording','checkbox',true);
    field('show_settings',it?'Pulsante impostazioni':'Settings button','checkbox',true);
    field('language',it?'Lingua (it, en o automatica)':'Language (it, en or automatic)','text');
    field('page_size',it?'Fatture per pagina (1–100)':'Invoices per page (1–100)','number');
    field('compact',it?'Vista compatta':'Compact layout','checkbox',false);
    field('initial_status',it?'Filtro iniziale (all, approved, outstanding, review)':'Initial filter (all, approved, outstanding, review)','text');
    field('supply_id',it?'ID fornitura (facoltativo)':'Supply ID (optional)','text');
    field('notify_service',it?'Azione notify (es. mobile_app_telefono)':'Notify action (e.g. mobile_app_phone)','text');
    field('whatsapp_number',it?'WhatsApp con prefisso internazionale (facoltativo)':'WhatsApp with country code (optional)','tel');
    field('whatsapp_recipient',it?'Nome destinatario':'Recipient name','text');
    field('whatsapp_drive_url',it?'Link cartella Drive':'Drive folder URL','url');
    field('whatsapp_template',it?'Template WhatsApp ({{recipient}}, {{property}}, {{drive_url}}, {{details}}, {{total}}, {{month}}, {{default_message}})':'WhatsApp template ({{recipient}}, {{property}}, {{drive_url}}, {{details}}, {{total}}, {{month}}, {{default_message}})','textarea');
    const jsonField=(key,label)=>{
      const wrapper=document.createElement('label');wrapper.style.cssText='display:grid;gap:6px';wrapper.textContent=label;
      const control=document.createElement('textarea');control.rows=4;control.value=this.config[key]==null?'':JSON.stringify(this.config[key],null,2);
      control.onchange=()=>{
        try{
          const value=control.value.trim()?JSON.parse(control.value):undefined;
          if(value!==undefined&&(key==='whatsapp_group_order'?(!Array.isArray(value)||!value.every(x=>typeof x==='string')):(!value||typeof value!=='object'||Array.isArray(value)||!Object.values(value).every(x=>typeof x==='string'))))throw Error();
          control.setCustomValidity('');const config={...this.config};if(value===undefined)delete config[key];else config[key]=value;
          this.config=config;this.dispatchEvent(new CustomEvent('config-changed',{detail:{config},bubbles:true,composed:true}));
        }catch{control.setCustomValidity(it?'JSON non valido':'Invalid JSON');control.reportValidity();}
      };wrapper.append(control);form.append(wrapper);
    };
    jsonField('whatsapp_groups',it?'Etichette per ID fornitura (JSON)':'Supply ID labels (JSON)');
    jsonField('whatsapp_group_order',it?'Ordine delle utenze (JSON)':'Group order (JSON)');
    this.replaceChildren(form);
  }
}
if(!customElements.get('utility-bills-editor'))customElements.define('utility-bills-editor',UtilityBillsEditor);
if(!customElements.get(TAG))customElements.define(TAG,UtilityBillsCard);
window.customCards=window.customCards||[];
if(!window.customCards.some(x=>x.type===TAG))window.customCards.push({type:TAG,name:'Utility Bills',description:'Utility bills and reimbursements'});

// One rolling snapshot per supply. Never sum histories across bills.
class UtilityBandsCard extends HTMLElement {
  constructor(){super();this.attachShadow({mode:'open'});}
  setConfig(config){
    this.cfg=config;this.selected=config.supply_id||'';this.last=0;this.version=(this.version||0)+1;
    if(this._hass)this.load();
  }
  set hass(value){
    this._hass=value;
    if(this.cfg && (!this.last || Date.now()-this.last>900000))this.load();
  }
  getCardSize(){return 5;}
  async load(){
    const version=this.version;
    this.last=Date.now();
    const root=this.shadowRoot;
    try{
      const data={type:'utility_bills/list',status:'approved',limit:100,
        property_id:this.cfg.property_id||'',supply:this.cfg.supply_id||''};
      const latest=new Map();
      let offset=0,reply;
      do{
        reply=await this._hass.callWS({...data,offset});
        if(version!==this.version)return;
        for(const row of reply.items){
          if(!row.supply_id || !row.monthly_bands_kwh || latest.has(row.supply_id))continue;
          latest.set(row.supply_id,row.monthly_bands_kwh);
        }
        offset+=reply.items.length;
      }while(reply.items.length && offset<reply.total);
      this.sources=reply.supplies.filter(s=>latest.has(s.id));
      this.latest=latest;this.render();
    }catch(e){if(version===this.version)root.textContent='Storico non disponibile. Verifica accesso e integrazione Bollette.';}
  }
  render(){
    const root=this.shadowRoot;
    root.innerHTML=`<style>
      ha-card{display:block;padding:18px;color:var(--primary-text-color)}
      header,.stats,footer{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
      header{font-size:18px;font-weight:500}select{max-width:100%;padding:5px;color:inherit;background:var(--card-background-color,white)}
      .stats{margin:20px 0 12px;color:var(--secondary-text-color);font-size:13px}
      strong{font-size:25px;color:var(--primary-text-color)}
      section{display:flex;gap:4px;overflow-x:auto;padding:6px 0 14px}
      button{flex:1;min-width:31px;background:none;border:0;padding:0;cursor:pointer;color:inherit;font:inherit;font-size:11px}
      button[aria-pressed=true]{font-weight:bold;text-decoration:underline;text-underline-offset:3px}
      .bar{margin:6px auto;height:126px;max-width:38px;display:flex;flex-direction:column-reverse;gap:0}
      i{display:block}footer{font-size:13px}footer i{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:5px}
      p{font-size:13px;color:var(--secondary-text-color);margin-bottom:0}
    </style><ha-card><header><span></span></header><div class="stats"></div><section></section><footer></footer><p aria-live="polite"></p></ha-card>`;
    const el=s=>root.querySelector(s);
    el('header span').textContent=this.cfg.title||'Consumi per fascia';
    if(!this.sources.length){el('p').textContent='Nessuna bolletta approvata con storico per fascia.';return;}
    if(!this.latest.has(this.selected))this.selected=this.sources[0].id;
    const select=document.createElement('select');select.setAttribute('aria-label','Fornitura');
    this.sources.forEach(s=>select.add(new Option(s.name||'Luce',s.id,false,s.id===this.selected)));
    select.onchange=()=>{this.selected=select.value;this.render();};el('header').append(select);
    const entries=Object.entries(this.latest.get(this.selected)).sort(([a],[b])=>a.localeCompare(b))
      .slice(-Math.max(1,Math.min(12,Number(this.cfg.months)||12)));
    const sum=a=>a.reduce((x,y)=>x+y,0);
    const total=entries.map(([,v])=>sum(v));
    const max=Math.max(1,...total);
    const label=m=>new Date(m+'-01T12:00:00').toLocaleDateString('it-IT',{month:'short',year:'2-digit'});
    const colors=['#48bca3','#167a94','#8358be'];
    const top=document.createElement('strong');top.textContent=sum(total).toLocaleString('it-IT')+' kWh';
    el('.stats').append(top,label(entries[0][0])+' – '+label(entries.at(-1)[0]));
    entries.forEach(([m,v],i)=>{
      const b=document.createElement('button'),bar=document.createElement('div');bar.className='bar';
      v.forEach((value,k)=>{const part=document.createElement('i');part.style.background=colors[k];part.style.height=(value/max*100)+'%';bar.append(part);});
      const detail=label(m)+' · '+v.map((x,k)=>'F'+(k+1)+' '+x+' kWh').join(' · ');
      b.title=detail;b.setAttribute('aria-label',detail);b.setAttribute('aria-pressed','false');
      b.append(String(total[i]),bar,label(m).split(' ')[0]);
      b.onclick=()=>{root.querySelectorAll('button').forEach(x=>x.setAttribute('aria-pressed',String(x===b)));el('p').textContent=detail;};
      el('section').append(b);
    });
    colors.forEach((color,k)=>{
      const chip=document.createElement('span'),dot=document.createElement('i');dot.style.background=color;
      chip.append(dot,'F'+(k+1)+' · '+sum(entries.map(([,v])=>v[k]))+' kWh');el('footer').append(chip);
    });
    el('section').lastElementChild.click();
  }
}
if(!customElements.get('utility-bands-card'))customElements.define('utility-bands-card',UtilityBandsCard);
if(!window.customCards.some(c=>c.type==='utility-bands-card'))window.customCards.push({type:'utility-bands-card',name:'Bollette · Consumi per fascia',description:'Storico F1, F2 e F3 dalle bollette approvate'});

if (typeof document !== 'undefined') import('./utility-cards.js?v=1.1.1').then(()=>import('./utility-collections.js?v=1.1.1')).catch(error=>console.error('Utility Bills: dashboard modules',error));
