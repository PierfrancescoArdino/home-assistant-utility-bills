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
