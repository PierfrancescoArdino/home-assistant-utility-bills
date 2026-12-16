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
    if(number)found.set(number,button);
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
      const numbers=[...originals().keys()];
      const unavailable=/bolletta non è ancora disponibile/i.test(text);
      const isList=location.pathname.replace(/\/$/,'')==='/ac/bollette' && /le tue bollette/i.test(text);
      reply({numbers,unavailable,isList});
    },1000);
    return true;
  }
  if(message.action==='download'){
    const button=originals().get(message.number);
    if(button)button.click();
    reply(Boolean(button));
  }
});
