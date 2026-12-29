// Utility Bills | data-driven collections and configuration summary.
// Read-only admin WebSocket; never write credentials or ledger data.
const allowed = new Set(['utility-supply-card','utility-property-card','utility-bills-card','utility-overview-card','utility-statistics-card','utility-deadlines-card','utility-estimate-card','utility-bands-card']);
const isObject=x=>x!==null&&typeof x==='object'&&!Array.isArray(x);
const safePath=x=>typeof x==='string'&&/^\/[a-z0-9_-]+(?:\/[a-z0-9_-]+)*$/i.test(x)?x:'/config/integrations/integration/utility_bills';
const integrationPath='/config/integrations/integration/utility_bills';
const el=(tag,text,cls)=>{const n=document.createElement(tag);if(text!=null)n.textContent=String(text);if(cls)n.className=cls;return n;};
const theme=`
:host{display:block;min-width:0;--accent:var(--primary-color,#168ba3)}
*{box-sizing:border-box}
ha-card{padding:16px;display:block;border-radius:var(--ha-card-border-radius,18px)}
h3{margin:0 0 12px;font-size:16px;display:flex;gap:8px;align-items:center}
h3 ha-icon{color:var(--accent)}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,var(--min-width,320px)),1fr));gap:12px;align-items:start}
ha-card+.grid{margin-top:12px}.grid>*{min-width:0}.grid>utility-bills-card{grid-column:1/-1}.tabs{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px}
button,a{font:inherit;padding:10px 12px;border:0;border-radius:12px;background:var(--secondary-background-color,#8882);color:var(--primary-text-color);text-decoration:none;cursor:pointer}
button[aria-pressed=true]{background:var(--accent);color:var(--text-primary-color,#fff)}
button:focus-visible,a:focus-visible{outline:2px solid var(--accent);outline-offset:3px}
.tile{border:1px solid var(--divider-color,#8884);border-radius:14px;padding:12px;min-width:0;overflow-wrap:anywhere}
.tile strong{font-size:24px;display:block;line-height:1.5;font-variant-numeric:tabular-nums}
small,p{color:var(--secondary-text-color);font-size:13px;margin:6px 0}
.actions{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}
label{display:grid;gap:6px;margin:12px 0}textarea,select,input{font:inherit;color:var(--primary-text-color);background:var(--card-background-color);border:1px solid var(--divider-color);border-radius:8px;padding:8px;width:100%}
`;
const metadata=async h=>h.callWS({type:'utility_bills/list',status:'approved',limit:1});
function members(d,c){
  const source=c.collection==='supplies'?d.supplies:d.properties;
  const include=Array.isArray(c.include_ids)?new Set(c.include_ids):null;
  const exclude=new Set(Array.isArray(c.exclude_ids)?c.exclude_ids:[]);
  let result=(source||[]).filter(x=>(c.include_inactive===true||x.active!==false)&&(!include||include.has(x.id))&&!exclude.has(x.id));
  if(include)result.sort((a,b)=>c.include_ids.indexOf(a.id)-c.include_ids.indexOf(b.id));
  return result;
}
function templates(c,id){
  const defaults=c.collection==='supplies'?[{type:'custom:utility-supply-card',compact:true,show_trend:true}]:[{type:'custom:utility-property-card',details:false}];
  const base=Array.isArray(c.card_templates)?c.card_templates:defaults;
  const perItem=isObject(c.overrides?.[id])?c.overrides[id]:{};
  return base.map(item=>{
    if(!isObject(item)||typeof item.type!=='string'||!item.type.startsWith('custom:')||!allowed.has(item.type.slice(7)))throw Error('Tipo di card non supportato: '+String(item?.type));
    const override=isObject(perItem[item.type])?perItem[item.type]:{};
    return {...item,...override,type:item.type,[c.collection==='supplies'?'supply_id':'property_id']:id};
  });
}
class Base extends HTMLElement{
  constructor(){super();this.attachShadow({mode:'open'});this.seq=0;this.childrenCards=[];}
  setConfig(config){this.c={...config};this.signature=null;this.data=null;this.load();}
  set hass(h){const changed=h.connection!==this.h?.connection||h.user?.id!==this.h?.user?.id||h.user?.is_admin!==this.h?.user?.is_admin;this.h=h;if(changed){this.data=null;this.signature=null;this.load();}else for(const child of this.childrenCards)child.hass=h;}
  connectedCallback(){this.load();clearInterval(this.timer);this.timer=setInterval(()=>{if(!document.hidden)this.load();},60000);}
  disconnectedCallback(){clearInterval(this.timer);this.seq++;}
  getCardSize(){return 4;}
  async load(){
    if(!this.isConnected||!this.h||!this.c)return;
    const seq=++this.seq;
    if(!this.h.user?.is_admin){this.data=null;this.message('Accesso riservato agli amministratori');return;}
    if(!this.data)this.message('Caricamento…');
    try{const data=await metadata(this.h);if(seq!==this.seq||!this.isConnected)return;this.data=data;this.draw();}
    catch{if(seq===this.seq){this.data=null;this.message('Configurazione non disponibile. Riprova.',true);}}
  }
  root(){this.childrenCards=[];this.shadowRoot.replaceChildren(el('style',theme));return this.shadowRoot;}
  message(text,retry=false){this.signature=null;const root=this.root(),card=el('ha-card');card.append(el('p',text));if(retry){const b=el('button','Riprova');b.onclick=()=>this.load();card.append(b);}root.append(card);}
  heading(card,title,icon){const h=el('h3'),i=el('ha-icon');i.setAttribute('icon',icon);h.append(i,document.createTextNode(title));card.append(h);}
}
class Collection extends Base{
  static getConfigElement(){return document.createElement('utility-collection-editor');}
  static getStubConfig(){return {collection:'supplies',layout:'grid'};}
  draw(){
    const c=this.c,items=members(this.data,c),tabs=c.layout==='tabs',field=c.collection==='supplies'?'supply_id':'property_id';
    const name=x=>c.labels?.[x.id]||x.name||x.id;
    const selected=items.find(x=>x.id===this.selected)||items.find(x=>x.id===c.initial_id)||items[0];
    this.selected=selected?.id;
    const signature=JSON.stringify([items.map(x=>[x.id,name(x)]),this.selected]);
    if(this.signature===signature){for(const child of this.childrenCards)child.hass=this.h;return;}
    this.signature=signature;
    const root=this.root(),grid=el('div',null,'grid');
    const width=Number(c.min_width);grid.style.setProperty('--min-width',(Number.isFinite(width)&&width>=200&&width<=900?width:320)+'px');
    if(c.title||tabs||!items.length){const card=el('ha-card');this.heading(card,c.title||(field==='supply_id'?'Forniture':'Immobili'),c.icon||'mdi:format-list-bulleted');
      if(!items.length){card.append(el('p','Nessun elemento corrispondente.'));root.append(card);return;}
      if(tabs){const nav=el('nav',null,'tabs');nav.setAttribute('aria-label','Selezione elemento');for(const item of items){const b=el('button',name(item));b.setAttribute('aria-pressed',String(item.id===this.selected));b.onclick=()=>{this.selected=item.id;this.signature=null;this.draw();this.shadowRoot.querySelector('button[aria-pressed=true]')?.focus();};nav.append(b);}card.append(nav);}
      root.append(card);
    }
    for(const item of (tabs?[selected]:items)){
      try{for(const cfg of templates(c,item.id)){
        const tag=cfg.type.slice(7);if(!customElements.get(tag))throw Error('Card non disponibile: '+tag);
        const child=el(tag);child.setConfig(cfg);this.childrenCards.push(child);grid.append(child);child.hass=this.h;
      }}catch(error){grid.append(el('p',error.message));}
    }
    root.append(grid);
  }
}
class Configuration extends Base{
  static getConfigElement(){return document.createElement('utility-configuration-editor');}
  static getStubConfig(){return {};}
  draw(){
    const d=this.data,c=this.c,root=this.root(),card=el('ha-card');
    this.heading(card,c.title||'Configurazione',c.icon||'mdi:cog-outline');
    const properties=d.properties||[],supplies=d.supplies||[],sources=d.sources||[];
    const active=x=>x.active!==false;
    const visibleSources=sources.filter(x=>(c.show_paused!==false||active(x))&&!(c.show_windtre_http===false&&x.kind==='portal'&&x.provider==='windtre'));
    const stats={properties:['Immobili',properties.filter(active).length,properties.length+' configurati'],
      supplies:['Forniture',supplies.filter(active).length,supplies.length+' configurate'],
      sources:['Sorgenti attive',visibleSources.filter(active).length,visibleSources.length+' visibili'],
      drive:['Google Drive',d.drive_connected?'Collegato':'Non collegato','Destinazione PDF facoltativa']};
    const keys=Array.isArray(c.metrics)?c.metrics:['properties','supplies','sources','drive'];
    const grid=el('section',null,'grid');grid.style.setProperty('--min-width','150px');
    for(const key of new Set(keys)){if(!Object.hasOwn(stats,key))continue;const [label,value,detail]=stats[key],tile=el('div',null,'tile');tile.append(el('span',label),el('strong',value),el('small',detail));grid.append(tile);}
    card.append(grid);
    if(c.show_actions!==false){const actions=el('div',null,'actions'),a=el('a','Gestisci Utility Bills');a.href=safePath(c.settings_path||integrationPath);actions.append(a);card.append(actions);}
    root.append(card);
  }
}
class ConfigEditor extends HTMLElement{
  constructor(){super();this.attachShadow({mode:'open'});}
  setConfig(config){this.c={...config};this.draw();}
  draw(){
    const c=this.c,root=this.shadowRoot;root.replaceChildren(el('style',theme));
    const field=(key,label,type='text',options=[])=>{
      const wrap=el('label',label),input=el(type==='json'?'textarea':type==='select'?'select':'input');
      if(type==='select'){for(const [v,n] of options){const opt=el('option',n);opt.value=v;input.append(opt);}input.value=String(c[key]??options[0][0]);}
      else if(type==='json'){input.rows=5;input.value=c[key]==null?'':JSON.stringify(c[key],null,2);}
      else{input.type=type;input.value=c[key]??'';}
      input.onchange=()=>{let value=input.value;try{if(type==='json'&&value)value=JSON.parse(value);else if(type==='number'&&value)value=Number(value);else if(type==='select'&&['true','false'].includes(value))value=value==='true';input.setCustomValidity('');}
        catch{input.setCustomValidity('JSON non valido');input.reportValidity();return;}
        const config={...this.c};if(value==='')delete config[key];else config[key]=value;this.c=config;this.dispatchEvent(new CustomEvent('config-changed',{detail:{config},bubbles:true,composed:true}));};
      wrap.append(input);root.append(wrap);
    };
    field('title','Titolo');field('icon','Icona MDI');
    const bool=[['true','Sì'],['false','No']];
    if(this.kind==='collection'){
      field('collection','Elementi','select',[['supplies','Forniture'],['properties','Immobili']]);field('layout','Disposizione','select',[['grid','Griglia'],['tabs','Schede']]);field('min_width','Larghezza minima (px)','number');field('initial_id','ID iniziale');field('include_inactive','Includi elementi disattivati','select',[...bool].reverse());
      for(const [key,label] of [['include_ids','Ordine / ID inclusi'],['exclude_ids','ID esclusi'],['labels','Etichette per ID'],['card_templates','Modelli card'],['overrides','Personalizzazioni per ID e tipo card']])field(key,label+' (JSON)','json');
    }else{field('metrics','Indicatori (JSON)','json');field('show_windtre_http','Mostra WINDTRE HTTP','select',bool);field('show_paused','Conta anche sorgenti sospese','select',bool);field('show_actions','Mostra collegamento impostazioni','select',bool);field('settings_path','Percorso impostazioni');}
  }
}
window.customCards=window.customCards||[];
for(const [kind,Card,name] of [['collection',Collection,'Collezione dinamica'],['configuration',Configuration,'Stato configurazione']]){
  const tag='utility-'+kind+'-card';
  if(!customElements.get(tag+'-editor'))customElements.define(tag+'-editor',class extends ConfigEditor{get kind(){return kind;}});
  if(!customElements.get(tag))customElements.define(tag,Card);
  if(!window.customCards.some(x=>x.type===tag))window.customCards.push({type:tag,name:'Utility Bills · '+name,description:name});
}
