const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = name => fs.readFileSync(path.join(__dirname, '../tools/windtre-accesso', name), 'utf8');
const pod = 'POD:IT001E12345678';
const pdr = 'PDR:12345678901234';
const header = `${pod.replace(':', ': ')} and ${pdr.replace(':', ': ')}`;
const body = {innerText: header};
const group = (point, number) => ({
  innerText: 'Scarica', getClientRects: () => [1],
  click() { this.clicked = true; },
  parentElement: {
    innerText: `FATTURA N° ${number} Scadenza 01/01/2027`,
    parentElement: {innerText: point, parentElement: body},
  },
});
const light = group(pod, '00001234');
const gas = group(pdr, '00001234');
const ambiguous = group(header, '00009999');
const event = {addListener() {}};
let respond;
const tab = vm.createContext({
  document: {
    body,
    querySelectorAll: selector => selector.startsWith('[aria-expanded') ? [] : [light, gas, ambiguous],
  },
  chrome: {runtime: {id: 'extension', onMessage: {addListener: listener => respond = listener}}},
  location: {pathname: '/ac/bollette'},
  setTimeout: callback => callback(),
});
body.innerText += ' Le tue bollette';
vm.runInContext(source('bollette.js'), tab);
let list;
respond({action: 'list'}, {id: 'extension'}, value => list = value);
assert.deepEqual([...list.supplies], [pod, pdr]);
assert.deepEqual([...list.bills].map(bill => bill.supply), [pod, pdr]);
respond({action: 'download', key: pdr+':00001234'}, {id: 'extension'}, result => assert.equal(result, true));
assert.equal(gas.clicked, true);
assert.equal(light.clicked, undefined);
assert.equal(ambiguous.clicked, undefined);

const data = {suppliesSelected: [pdr]};
const tabId = 8;
const page = 'https://my.windtrelucegas.it/ac/bollette';
const session = {tabId, page};
const accessed = [];
const store = data => ({
  get: async keys => Object.fromEntries((keys == null ? Object.keys(data) :
    Array.isArray(keys) ? keys : [keys]).map(key => [key, data[key]])),
  set: async fields => Object.assign(data, fields),
});
const worker = vm.createContext({
  URL, Date,
  chrome: {
    webRequest: {onCompleted: event, onBeforeRedirect: event, onSendHeaders: event,
      onBeforeRequest: event, onErrorOccurred: event},
    runtime: {onMessage: event, onStartup: event},
    alarms: {onAlarm: event, create() {}},
    tabs: {onUpdated: event, get: async () => ({url: page}), sendMessage: async (_, msg) => {
      if(msg.action === 'list')return list;
      accessed.push(msg.key);
      return true;
    }},
    downloads: {onDeterminingFilename: event, onChanged: event},
    storage: {local: store(data), session: store(session)},
  },
  request: {
    url: 'https://my.windtrelucegas.it/example-secret/api/v1/customer/contract/private-id/bill?sensitive=secret',
    method: 'POST',
    requestHeaders: [{name: 'Authorization', value: 'Bearer private-value'}, {name: 'Cookie', value: 'secret'}],
  },
});
vm.runInContext(source('worker.js'), worker);
const report = vm.runInContext('energyAuthLine(request)', worker);
assert.match(report, /customer\/contract\/\*\/bill.*bearer.*presente/);
assert.doesNotMatch(report, /secret|sensitive|private/);
vm.runInContext('request.requestHeaders = [{name: "Authorization", value: "Basic synthetic-secret"}, {name: "Client_id", value: "private-app"}, {name: "X-API-Key", value: "private-key"}]', worker);
const basic = vm.runInContext('energyAuthLine(request)', worker);
assert.match(basic, /Authorization: basic.*Cookie: assente.*x-api-key, client_id/);
assert.doesNotMatch(basic, /secret|private/);
vm.runInContext('request.requestHeaders = [{name: "Authorization", value: "dummyHeader.dummyPayload.dummySignature"}]', worker);
const raw = vm.runInContext('energyAuthLine(request)', worker);
assert.match(raw, /forma JWT senza prefisso/);
assert.doesNotMatch(raw, /dummy/);
vm.runInContext('request.url = "https://my.windtrelucegas.it/prefix/api/v1/document/download/doc-123"', worker);
assert.match(vm.runInContext('energyAuthLine(request)', worker), /\/document\/download\/\*/);
const redirect = {
  type: 'main_frame', statusCode: 302,
  url: page+'.sso?token=private-token&uuid=private-id',
  redirectUrl: page+'.html?token=private-next#private-fragment',
  responseHeaders: [{name: 'Set-Cookie', value: 'session=private-cookie'}],
};
worker.redirect = redirect;
const sso = vm.runInContext('ssoRedirectLine(redirect)', worker);
assert.equal(sso, 'Energia SSO HTTP 302 → my.windtrelucegas.it/ac/bollette.html · Set-Cookie: presente');
assert.doesNotMatch(sso, /private|token=|uuid=/);
redirect.redirectUrl = 'https://private-host.example/hidden-path?secret=value';
redirect.responseHeaders = [];
assert.equal(vm.runInContext('ssoRedirectLine(redirect)', worker),
  'Energia SSO HTTP 302 → altra destinazione · Set-Cookie: assente');
delete redirect.responseHeaders;
assert.match(vm.runInContext('ssoRedirectLine(redirect)', worker), /Set-Cookie: non osservabile/);
vm.runInContext('scan()', worker).then(()=>{
  assert.deepEqual(accessed, [pdr+':00001234']);
  assert.equal(session.pending.supply, pdr);
  console.log('WINDTRE supply filtering, duplicate bill numbers and diagnostics passed.');
}).catch(error=>{console.error(error);process.exitCode=1;});
