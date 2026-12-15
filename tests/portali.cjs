const assert = require('node:assert/strict');
const html = require('node:fs').readFileSync(__dirname+'/../tools/portali.html','utf8');
const code = html.split('<script>')[1].split('const el=id')[0];
const analyze = new Function(code+';return analyze')();
const entry=(url,text,mimeType='application/json',encoding='')=>({
 request:{url,method:'GET',headers:[{name:'Authorization',value:'PRIVATE'}]},
 response:{status:200,content:{mimeType,text,encoding}}
});
const pdf=Buffer.from('%PDF-1.6\nPRIVATE\n%%EOF').toString('base64');
const data=JSON.stringify({bollette:[{importo:123456,numeroFattura:'PRIVATE',pdfBase64:pdf,PRIVATE:'PRIVATE'}]});
const entries=[
 entry('https://my.windtrelucegas.it/api/contratto/PRIVATE/bollette?secret=PRIVATE',data),
 entry('https://my.aqp.it/api/documenti/123456',pdf,'application/pdf','base64'),
 entry('https://edisonenergia.it/consumi',Buffer.from('{"f1":123456}').toString('base64'),'application/json','base64'),
 entry('https://my.windtrelucegas.it.evil.example/download',data),
 entry('https://my.windtrelucegas.it/auth/token',data),null
];
const result=analyze({log:{entries}});
assert.equal(result.docs.size,1);
assert.equal(result.report.split('\n').length,3);
assert.match(result.report,/WINDTRE GET \/api\/contratto\/\*\/bollette JSON\+PDF/);
assert.match(result.report,/Edison GET \/consumi JSON f1/);
assert.match(result.report,/MyAQP GET \/api\/documenti\/\* PDF/);
assert.doesNotMatch(result.report,/123456|PRIVATE|secret|evil|token|JVBER/);
assert.throws(()=>analyze({}));
console.log('OK');
const wind=(path,body)=>{
 const e=entry('https://my.windtrelucegas.it/PRIVATE/api/v1/'+path+'?private=PRIVATE',JSON.stringify(body));
 e.request.method='POST';
 e.request.postData={text:JSON.stringify({page:1,contractId:'PRIVATE',token:'PRIVATE',customPrivateName:'PRIVATE'})};
 return e;
};
const base='customer/contract/PRIVATE';
const capture=[
 wind('customer',{result:{}}),
 wind('customer/contract',{result:{contracts:[{contractId:'ID123'}]}}),
 wind(base,{pod:'POD123',account:{email:'PRIVATE'}}),
 wind(base+'/bill',{result:[{issueDate:'2026-01-01',totalAmount:12.4,paymentStatus:'paid'}]}),
 wind(base+'/consumption',{result:[{f1:0,f2:4,f3:3}]}),
 wind(base+'/reading',{result:[{f1:213,f2:455,f3:876}]}),
 wind('customer/unpaid',{result:[]}),
 wind('document/PRIVATE/bill',{documents:[{documentId:'PRIVATE'}]}),
 wind('document/PRIVATE/bill',{status:'WAIT'}),
 entry('https://my.windtrelucegas.it/PRIVATE/api/v1/document/download/PRIVATE',JSON.stringify({status:'WAIT'})),
 entry('https://my.windtrelucegas.it/PRIVATE/api/v1/document/download/PRIVATE',JSON.stringify({unknown:pdf}))
];
const w=analyze({log:{entries:capture}});
assert.equal(w.report.split('\n').length,11);
assert.doesNotMatch(w.report,/PRIVATE|ID123|POD123|2026|12\.4|WAIT|JVBER|customPrivateName|token/);
assert.match(w.report,/result\[\]\.issueDate:iso-date/);
assert.match(w.report,/input .*contractId:string/);
assert.equal(w.docs.size,1);
assert.deepEqual(w.batches.map(x=>x.group),['contracts','supply','bill','consumption','reading']);
assert.equal(w.batches[3].rows[0].f1,0);
assert.equal(w.batches[4].rows[0].f1,213);
assert.equal(w.batches[1].supply,w.batches[4].supply);
assert.doesNotMatch(JSON.stringify(w.batches),/PRIVATE/);
console.log('WINDTRE OK');
const observed=analyze({log:{entries:[
 wind('customer/contract',{body:{contracts:[{contractNumber:'00031',commodity:'sample',status:'sample'}]}}),
 wind(base,{body:{detail:{contractNumber:'00031',pdr:'00001',documentNumber:'PERSONAL'}}}),
 wind(base+'/bill',{body:{result:[{issueDate:'2026-10-01',expiryDate:'2026-11-01',totalAmount:70,residualAmount:0,paymentStatus:'sample'}]}}),
 wind('customer/unpaid',{body:{result:[]}})
]}});
assert.equal(observed.batches[0].rows[0].contractNumber,'00031');
assert.equal(observed.batches[1].rows[0].pdr,'00001');
assert.equal(observed.batches[2].rows[0].residualAmount,0);
assert.deepEqual(observed.batches[3].rows,[]);
assert.doesNotMatch(JSON.stringify(observed.batches),/PERSONAL/);
const doc=wind('document/PRIVATE/bill',{body:{documents:[]}});
doc.request.postData.text=JSON.stringify({payload:{testIds:['00045','00099','01234']}});
const billList=wind(base+'/bill',{body:{result:[{number:'00045',other:'00099'},{number:'00046',other:'00099'}]}});
const joined=analyze({log:{entries:[doc,billList,billList]}});
assert.match(joined.report,/un solo riscontro 1 · più riscontri 1 · nessun riscontro 1/);
assert.doesNotMatch(joined.report,/00045|00099|01234/);
