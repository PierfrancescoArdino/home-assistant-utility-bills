chrome.runtime.onMessage.addListener((message,sender,reply)=>{
  if(sender.id!==chrome.runtime.id || message.action!=='rientro')return;
  function find(label){
    const hits=[...document.querySelectorAll('button,a,[role=button],span,div')].filter(el=>
      el.childElementCount<3 && el.getClientRects().length && el.textContent.trim().toLowerCase()===label);
    return hits.find(el=>!hits.some(other=>other!==el && el.contains(other)));
  }
  async function navigate(){
    let energyClicked=false;
    for(let i=0;i<16;i++){
      if(!location.pathname.startsWith('/dashboard'))return 'attesa';
      const bills=find('visualizza bollette');
      if(bills){bills.click();return 'aperto';}
      const energy=find('energia');
      if(energy&&!energyClicked){energyClicked=true;energy.click();}
      await new Promise(resolve=>setTimeout(resolve,500));
    }
    return 'attesa';
  }
  navigate().then(reply);
  return true;
});
