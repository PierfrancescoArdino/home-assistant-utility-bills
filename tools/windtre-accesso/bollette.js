function supplyPoints(text) {
  const pattern = /\b(POD|PDR)\s*:\s*(IT\d{3}E[A-Z0-9]{8,9}|\d{14})(?![A-Z0-9])/gi;
  const unique = new Set();
  for (const match of text.matchAll(pattern)) {
    const kind = match[1].toUpperCase();
    const point = match[2].toUpperCase();
    if ((kind === 'POD') === point.startsWith('IT')) unique.add(kind + ':' + point);
  }
  return [...unique];
}

function billSupply(button) {
  for (let node = button.parentElement, depth = 0;
       node && node !== document.body && depth < 16; node = node.parentElement, depth++) {
    const points = supplyPoints(node.innerText || '');
    if (points.length) return points.length === 1 ? points[0] : null;
  }
  return null;
}

function billNumber(button) {
  let node=button.parentElement;
  for(let depth=0; node && depth<8; depth++,node=node.parentElement){
    const text=node.innerText||'';
    const numbers=[...text.matchAll(/(?:fattura|bolletta)\s*(?:n[.°º]?|numero)?\s*([0-9]{5,24})\b/gi)];
    if(numbers.length===1 && /scadenza/i.test(text))return numbers[0][1];
  }
}
function originals(){
  const found=new Map();
  for(const button of document.querySelectorAll('button,a,[role=button]')){
    if(!/^scarica$/i.test(button.innerText?.trim())||!button.getClientRects().length)continue;
    const number=billNumber(button);
    const supply=billSupply(button);
    if(number && supply){
      const key=supply+':'+number;
      found.set(key,found.has(key)?null:{key,number,supply,button});
    }
  }
  return found;
}
chrome.runtime.onMessage.addListener((message,sender,reply)=>{
  if(sender.id!==chrome.runtime.id)return;
  if(message.action==='list'){
    for(const node of document.querySelectorAll('[aria-expanded=false]')){
      if(/\b(POD|PDR)\s*:/i.test(node.innerText||'')&&node.getClientRects().length)node.click();
    }
    setTimeout(()=>{
      const text=document.body.innerText||'';
      const bills=[...originals().values()].filter(Boolean).map(({key,number,supply})=>({key,number,supply}));
      const supplies=supplyPoints(text);
      const unavailable=/bolletta non è ancora disponibile/i.test(text);
      const isList=location.pathname.replace(/\/$/,'')==='/ac/bollette' && /le tue bollette/i.test(text);
      reply({bills,supplies,unavailable,isList});
    },1000);
    return true;
  }
  if(message.action==='download'){
    const button=originals().get(message.key)?.button;
    if(button)button.click();
    reply(Boolean(button));
  }
});
