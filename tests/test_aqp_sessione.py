"""No network or real customer data."""
import base64
from pathlib import Path
from tempfile import TemporaryDirectory
import json
from unittest import TestCase, IsolatedAsyncioTestCase
from unittest.mock import patch, Mock

from tools import aqp_sessione as session
from _aqp_local.aqp_schema import BillingSchema, SUPPLIES, HISTORY, PDF
from _aqp_local.portals import pull

CLASSES = {key: "@udd/test" for key in (SUPPLIES, HISTORY, PDF)}
RAW = b"%PDF-1.6\n%%EOF"
RECORD = dict(provider="aqp", utility="water", contract_id="00123", number="000600000")


def data():
    supplies = [{"AQP_Numero_Contratto__c": key, "Account": {
        "ParentId": "parent", "Parent": {"Id": "parent", "AQP_Business_Partner__c": "partner"},
        "AQP_Conto_Contrattuale__c": "account" + key}} for key in ("00123", "00456")]
    history = {"response": [{"T_EC_ITEMS": [{"XBLNR": str(600000+n)} for n in range(37)]}]}
    return [(SUPPLIES, {"accountId": ["private"]}, supplies),
            (HISTORY, dict(numeroContratto="00123", codiceBP="partner", codiceCA="account00123"), history),
            (PDF, dict(contratto="00123", fattura="600000", recordId="parent"),
             {"file": base64.b64encode(RAW).decode()})]


def send(check, items, url=session.portal.ENDPOINT):
    for method, params, result in items:
        req = Mock(method="POST", url=url)
        req.post_data = json.dumps(dict(method=method, params=params, classname="@udd/test",
                                        namespace="", isContinuation=method == PDF))
        req.response.return_value.status = 200
        req.response.return_value.body.return_value = json.dumps({"returnValue": result}).encode()
        req.response.return_value.request = req
        check.requested(req)
        check.response(req.response.return_value)
    check.drain()


class Profiles(TestCase):
    def test_literal_tilde_is_separate_and_check_is_read_only(self):
        with TemporaryDirectory() as tmp, patch.dict("os.environ", {"HOME": tmp}):
            root = Path(tmp) / "repo"
            old = root / "~" / "myaqp-private" / "browser" / "Default"
            old.mkdir(parents=True)
            (old / "Preferences").touch()
            selected = session.profile_path("~/myaqp-private")
            self.assertEqual(selected, Path(tmp) / "myaqp-private")
            report = session.profile_report(selected, root)
            self.assertEqual(report["tilde_nel_repository"], "inizializzato")
            self.assertFalse(report["usa_tilde_nel_repository"])
            self.assertEqual(report["profilo_scelto"], "assente")
            self.assertFalse(selected.exists())
            self.assertNotIn(tmp, json.dumps(report))

    def test_explicit_absolute_profile_stays_unchanged(self):
        path = Path("/tmp/repo/~/myaqp-private")
        self.assertEqual(session.profile_path(path), path)


class Session(TestCase):
    @patch("_aqp_local.portals.parse_pdf", return_value=RECORD)
    def test_browser_events(self, parse):
        check = session.Check()
        read = Mock()
        check.observe({"method": "loginUser"}, 200, read)
        read.assert_not_called()
        self.assertIsNone(check.schema)
        send(check, data())
        self.assertEqual(check.pdf, RAW)
        self.assertEqual(check.report["righe"], 37)
        for value in ("00123", "private", "partner", "parent", "600000"):
            self.assertNotIn(value, json.dumps(check.report))

    def test_diagnostics_and_download_stop(self):
        check = session.Check()
        req = Mock(method="POST", url="https://other.invalid/private")
        check.requested(req)
        req.url = session.portal.ENDPOINT + "/?private"
        check.requested(req)
        response = Mock(request=req, status=200)
        for payload in (None, '{"method":"private"}', '{"method":"loginUser"}'):
            req.post_data = payload
            check.response(response)
        check.drain()
        response.body.assert_not_called()
        self.assertEqual(check.counts["endpoint"], 1)
        self.assertEqual(check.counts["json_assente"], 1)
        self.assertEqual(check.counts["altri_metodi"], 1)
        self.assertEqual(check.report["http"], {"loginUser": 200})
        self.assertNotIn("private", json.dumps(check.report))
        with patch.object(session.time, "monotonic", return_value=15):
            check.downloaded(None)
            self.assertEqual(check.stop_at, 25)

    @patch("_aqp_local.portals.parse_pdf", return_value=RECORD)
    def test_other_path_on_official_site(self, parse):
        check = session.Check()
        send(check, data(), "https://my.aqp.it/private/api/apex/execute?private")
        self.assertEqual(check.counts["endpoint"], 0)
        self.assertEqual(check.routes["metodi_fuori_percorso"], 3)
        self.assertEqual(check.pdf, RAW)
        self.assertNotIn("private", json.dumps(check.report))

    def test_foreign_requests_are_excluded(self):
        check = session.Check()
        for url in ("https://my.aqp.it.invalid/", "https://my.aqp.it@other.invalid/",
                    "http://my.aqp.it/", "https://my.aqp.it:444/"):
            send(check, data(), url)
        self.assertEqual(check.routes["esterno"], 12)
        self.assertEqual(check.counts["risposte"], 0)
        self.assertFalse(check.schema)

    @patch("_aqp_local.parsers.parse_pdf", return_value=RECORD)
    @patch("_aqp_local.portals.parse_pdf", return_value=RECORD)
    def test_file_alone_never_enables_import(self, validate, parse):
        check = session.Check()
        download = Mock()
        download.page.url = "https://my.aqp.it/"
        download.path.return_value.stat.return_value.st_size = len(RAW)
        download.path.return_value.read_bytes.return_value = RAW
        check.downloaded(download)
        check.inspect_download()
        self.assertEqual(check.report["file_browser"], "pdf_aqp_letto")
        send(check, data()[:2])
        check.inspect_download()
        self.assertEqual(check.report["file_browser"], "corrisponde_allo_storico")
        self.assertIsNone(check.pdf)

    def test_invalid_join(self):
        for index, key in [(1, "codiceCA"), (1, "codiceBP"), (2, "recordId"),
                           (2, "fattura"), (2, "contratto")]:
            items = data()
            items[index][1][key] = "00456"
            check = session.Check()
            send(check, items)
            self.assertIsNone(check.pdf)

    def test_duplicate_or_expired(self):
        items = data()
        rows = items[1][2]["response"][0]["T_EC_ITEMS"]
        rows.append(rows[0])
        check = session.Check()
        send(check, items)
        self.assertFalse(check.bills)
        check.observe({"method": SUPPLIES}, 401, None)
        self.assertIsNone(check.schema)
        self.assertEqual(check.report["esito"], "accesso_richiesto")


class Integration(IsolatedAsyncioTestCase):
    @patch("_aqp_local.portals.parse_pdf", return_value=RECORD)
    async def test_native_pull(self, parse):
        class Fake:
            async def read(inner, request, limit):
                method, params, result = next(events)
                self.assertEqual(request["method"], method)
                self.assertEqual(request["params"], params)
                return result
        events = iter(data())
        client = session.portal.MyAQP(Fake(), BillingSchema(["private"], CLASSES), ["00123"])
        records = [row async for row in pull(client, set(), limit=1)]
        self.assertEqual(records[0][1:], (RECORD, RAW))
        retry = data()[:2]
        del retry[1][2]["response"][0]["T_EC_ITEMS"][1:]
        events = iter(retry)
        self.assertEqual([row async for row in pull(client, {records[0][0]})], [])


class Restart(TestCase):
    def test_password_field_only_on_official_site(self):
        page = Mock(url="https://example.org")
        self.assertFalse(session.login_visible([page]))
        page.locator.assert_not_called()
        page.url = session.PORTAL
        page.locator.return_value.count.return_value = 1
        self.assertTrue(session.login_visible([page]))

    def test_session_outcomes(self):
        first, again = session.Check(), session.Check()
        send(first, data()[:1])
        self.assertEqual(session.session_result(first, again), "inconcludente")
        again.report["modulo_login_visibile"] = True
        self.assertEqual(session.session_result(first, again), "modulo_login_visibile")
        send(again, data()[:1])
        self.assertEqual(session.session_result(first, again), "stesse_forniture")
        again.schema.records.popitem()
        self.assertEqual(session.session_result(first, again), "forniture_diverse")
        again.report["http"]["loginUser"] = 200
        self.assertEqual(session.session_result(first, again), "nuovo_login_osservato")

    @patch("builtins.print")
    @patch.object(session, "visit")
    def test_visible_success_does_not_imply_automatic_access(self, visit, output):
        first = session.Check()
        send(first, data()[:1])
        visit.side_effect = [first, first, session.Check()]
        self.assertEqual(session.session_test(None, None, None), 2)
        self.assertEqual([call.kwargs["mode"] for call in visit.call_args_list],
                         ["prima", "visibile", "automatica"])


class Tabs(TestCase):
    @patch.object(session, "check_home", side_effect=["modulo_login_visibile", "stesse_forniture"])
    def test_compare_without_restarting(self, probe):
        ctx = Mock()
        original = Mock(url=session.PORTAL)
        original.locator.return_value.count.return_value = 0
        ctx.pages = [original]
        first = session.Check()
        result = session.compare_tabs(ctx, first)
        self.assertEqual(result, {"nuova_scheda": "modulo_login_visibile",
                                  "scheda_originale": "stesse_forniture"})
        self.assertEqual(probe.call_args_list[0].args[0], ctx.new_page.return_value)
        self.assertEqual(probe.call_args_list[1].args[0], original)
        ctx.new_page.return_value.close.assert_called_once()
        ctx.close.assert_not_called()

    def test_login_with_no_new_supplies(self):
        first = session.Check()
        send(first, data()[:1])
        tab = Mock(url=session.PORTAL)
        tab.locator.return_value.count.return_value = 1
        with patch.object(session.time, "monotonic", side_effect=[1, 2, 3, 14]):
            self.assertEqual(session.check_home(tab, first), "modulo_login_visibile")
        tab.remove_listener.assert_called_once()


class SyncTrial(TestCase):
    def test_select_restored_portal(self):
        browser = Mock()
        browser.pages = [Mock(url="about:blank"), Mock(url=session.PORTAL)]
        self.assertIs(session.portal_page(browser), browser.pages[1])
        browser.new_page.assert_not_called()

    @patch("_aqp_local.portals.parse_pdf", return_value=RECORD)
    def test_one_invoice(self, parse):
        first, check = session.Check(), session.Check()
        send(first, data()[:2])
        page = Mock(url=session.PORTAL)
        events = iter(data())
        page.goto.side_effect = lambda *a, **kw: send(check, [next(events)])
        button = Mock()
        result = page.evaluate_handle.return_value
        result.evaluate.return_value = dict(row=-1, action="assente",titoli=0,link_fattura=0)
        page.locator.return_value.evaluate_all.return_value = {"index": 0, "row": 0}
        page.locator.return_value.nth.return_value.element_handle.return_value = button
        button.evaluate.return_value = {"index": 0, "row": 0}
        button.click.side_effect = lambda **kw: send(check, [next(events)])
        result = session.automatic_invoice(page, check, first, session.PORTAL + "history")
        self.assertEqual(result, "pdf_verificato_senza_login")
        button.click.assert_called_once()

    def test_history_change_stops_before_click(self):
        first, check = session.Check(), session.Check()
        send(first, data()[:2])
        page = Mock(url=session.PORTAL)
        changed = data()
        changed[1][2]["response"][0]["T_EC_ITEMS"].pop()
        events = iter(changed)
        page.goto.side_effect = lambda *a, **kw: send(check, [next(events)])
        result = session.automatic_invoice(page, check, first, session.PORTAL + "history")
        self.assertEqual(result, "storico_diverso")
        page.locator.assert_not_called()

    def test_rerender_before_click(self):
        page, button = Mock(), Mock()
        check = session.Check()
        send(check, data()[:2])
        page.locator.return_value.evaluate_all.return_value = {"index": 2, "row": 1}
        page.locator.return_value.nth.return_value.element_handle.return_value = button
        button.evaluate.return_value = {"index": 0, "row": 2}
        self.assertEqual(session.invoice_control(page, check), (None, None))
        button.click.assert_not_called()

    def test_no_button_exposes_only_counts(self):
        page = Mock()
        check = session.Check()
        page.locator.return_value.evaluate_all.return_value = {"index": -1, "row": -1, "visibili": 7}
        self.assertEqual(session.invoice_control(page, check), (None, None))
        self.assertEqual(check.report["controlli"], {"visibili": 7})

    def test_dom_scan(self):
        import shutil
        import subprocess
        if not shutil.which("node"):
            self.skipTest("Node required to execute the DOM matcher")
        script = "const scan = " + session.SCAN + r"""
const assert = require("node:assert/strict");
global.getComputedStyle = () => ({visibility:"visible",cursor:"pointer"});
function scanRow(label, icon, number="000600000", link=null) {
    const row = {innerText:number, matches:s=>s.includes("tr"),parentElement:null};
    const button = {
        parentElement:row, innerText:label, tagName:"BUTTON",
        getBoundingClientRect:()=>({width:24,height:24}),
        matches:s=>s.startsWith("button,"),
        closest:()=>link,
        getAttribute:()=>null,
        querySelectorAll:()=>[{getAttribute:k=>k==="icon-name"?icon:null}]
    };
    return scan([button],["600000","600001"]);
}
assert.equal(scanRow("Scarica fattura","").index,0);
assert.equal(scanRow("","utility:download").row,0);
assert.equal(scanRow("PDF","").index,0);
assert.equal(scanRow("Paga fattura","utility:download").index,-1);
assert.equal(scanRow("Scarica bollettino","pdf").index,-1);
assert.equal(scanRow("","utility:download","888888").index,-1);
assert.equal(scanRow("","utility:download","600000 600001").index,-1);
assert.equal(scanRow("","utility:download","600000",{protocol:"javascript:"}).index,-1);
"""
        subprocess.run(["node", "-e", script], check=True)


class GuidedDownload(TestCase):
    @patch("builtins.print")
    def test_require_verified_number(self, output):
        first, page = session.Check(), Mock()
        first.pdf, first.pdf_key = RAW, ("00123", "000600000")
        reader = page.evaluate_handle.return_value
        reader.evaluate.return_value = {"state":"ok", "row":"600001", "path":["private"]}
        self.assertEqual(session.learn_control(page, first), "riga_non_corrispondente")
        self.assertIsNone(first.sample)
        reader.evaluate.return_value["row"] = "600000"
        self.assertEqual(session.learn_control(page, first), "ok")
        self.assertNotIn("private", json.dumps(first.report))
        self.assertEqual(reader.dispose.call_count, 2)

    @patch("_aqp_local.portals.parse_pdf", return_value=RECORD)
    def test_different_pdf_rejected(self, parse):
        first, check = session.Check(), session.Check()
        send(first, data()[:2])
        first.pdf_key = ("00123", "600001")
        first.sample = {"state":"ok", "row":"600001", "path":[["button"]]}
        page = Mock(url=session.PORTAL)
        events = iter(data())
        page.goto.side_effect = lambda *a, **kw: send(check, [next(events)])
        result = page.evaluate_handle.return_value
        result.evaluate.return_value = {"stabili": 1}
        button = result.get_property.return_value.as_element.return_value
        button.evaluate.return_value = first.sample
        button.click.side_effect = lambda **kw: send(check, [next(events)])
        outcome = session.automatic_invoice(page, check, first, session.PORTAL + "history")
        self.assertEqual(outcome, "fattura_diversa_dalla_riga")
        button.click.assert_called_once()

    def test_guided_diagnostics_are_redacted(self):
        first, check, page = session.Check(), session.Check(), Mock()
        result = page.evaluate_handle.return_value
        result.evaluate.return_value = {"stabili":2, "private":"secret", "nella_riga":3}
        result.get_property.return_value.as_element.return_value = None
        self.assertEqual(session.learned_control(page, check, first), (None, None))
        self.assertEqual(check.report["controlli"], {"stabili":2,"nella_riga":3,"stato":"ambiguo"})
        result.dispose.assert_called_once()

    def test_guided_rechecks_identity(self):
        first, check, page = session.Check(), session.Check(), Mock()
        result = page.evaluate_handle.return_value
        result.evaluate.return_value = {"stabili":1}
        button = result.get_property.return_value.as_element.return_value
        button.evaluate.return_value = False
        self.assertEqual(session.learned_control(page, check, first), (None, None))
        self.assertEqual(check.report["controlli"]["stato"], "cambiato")
        button.click.assert_not_called()

    def test_dom_match_requires_unique_control(self):
        import shutil
        import subprocess
        if not shutil.which("node"):
            self.skipTest("Node required to execute the DOM matcher")
        source = "const arm=" + session.ARM + "; const find=" + session.FIND + ";"
        source += r"""
const assert = require("node:assert/strict");
global.window = {addEventListener:(name,fn)=>global.listen=fn,removeEventListener:()=>{}};
global.getComputedStyle = () => ({cursor:'pointer',visibility:'visible'});
global.Element = class {};
function make(number,title) {
    const row={innerText:number,matches:s=>s.startsWith("tr")};
    const el=Object.assign(new Element(), {localName:"span",parentElement:row,
        matches:()=>false,getAttribute:k=>k==="title"?title:null,getClientRects:()=>[1]});
    return el;
}
const numbers=["000600000","600001"];
const read=arm(numbers);
listen({button:0,isTrusted:true,composedPath:()=>[make("600000","Documento")]});
const sample=read();
assert.equal(sample.state,"ok");
const ok=make("600000","Documento");
const icon=Object.assign(new Element(), {localName:"path",parentElement:ok,matches:()=>false});
ok.matches=s=>s.startsWith("button,");
const learnIcon=arm(numbers);
listen({button:0,isTrusted:true,composedPath:()=>[icon,ok]});
assert.deepEqual(learnIcon(),sample);
const nodes=[make("600001","Documento"),make("600000","Paga"),ok];
global.document={querySelectorAll:()=>nodes};
assert.equal(find({sample,numbers}),ok);
ok.getAttribute=k=>({title:"Documento",class:"lwc-abc89 slds-is-active hover"})[k];
const probe=find({sample,numbers,diagnose:true});
assert.equal(probe.element,ok);
assert.equal(probe.stats.esatti,0);
assert.equal(probe.stats.stabili,1);
assert.equal(probe.stats.esclusi,1);
nodes.push(make("600000","Documento"));
assert.equal(find({sample,numbers}),null);
"""
        subprocess.run(["node","-e",source],check=True)

    def test_distinct_containers_and_duplicate_shadow_traversal(self):
        import shutil
        import subprocess
        if not shutil.which("node"):
            self.skipTest("Node required to execute the DOM matcher")
        source = "const describe=" + session.DESCRIBE + "; const find=" + session.FIND + ";"
        source += r"""
const assert = require("node:assert/strict");
global.getComputedStyle = () => ({cursor:"pointer",visibility:"visible"});
const body = {localName:"body",children:[]};
function row() {
    const parent={localName:"section",parentNode:body,parentElement:body,
        innerText:"600000",matches:()=>false,children:[]};
    body.children.push(parent);
    const el={localName:"button",parentNode:parent,parentElement:parent,
        getAttribute:()=>null,getClientRects:()=>[1],matches:s=>s.startsWith("button,")};
    parent.children.push(el);
    return el;
}
const a=row(), b=row(), numbers=["600000"];
const sample=describe(b,numbers);
assert.deepEqual(describe(a,numbers).path,sample.path);
let nodes=[a,b];
global.document={querySelectorAll:()=>nodes};
const probe=()=>find({sample,numbers,diagnose:true});
assert.equal(probe().stats.esatti,2);
assert.equal(probe().stats.stesso_ramo,1);
assert.equal(probe().element,b);
nodes=[b,a];
assert.equal(probe().element,b);
nodes=[{shadowRoot:{querySelectorAll:()=>[b]}},b];
assert.equal(probe().stats.duplicati_dom,1);
assert.equal(probe().stats.stabili,1);
assert.equal(probe().element,b);
nodes=[a,b];
body.children.unshift({localName:"section"});
assert.equal(probe().element,null);
body.children.shift();
b.querySelectorAll=()=>[{localName:"path",getAttribute:k=>k==="d"?"M1 2":null}];
assert.equal(probe().element,null);
"""
        subprocess.run(["node","-e",source],check=True)


class GuidedClick(TestCase):
    def test_partial_render_is_not_clicked(self):
        first, check, page = session.Check(), session.Check(), Mock(url=session.PORTAL)
        partial, final = Mock(), Mock()
        observations = iter([(20, partial), (36, None), (36, final), (36, final), (36, final)])

        def read(*args):
            count, target = next(observations)
            check.report["controlli"] = {"visibili": count, "stabili": int(target is not None)}
            return target, None

        with patch.object(session, "learned_control", side_effect=read):
            self.assertIs(session.stable_control(page, check, first)[0], final)
        partial.dispose.assert_called_once()
        partial.click.assert_not_called()
        self.assertEqual(check.report["controlli"]["letture_stabili"], 3)

    def test_pdf_in_popup(self):
        page, popup = Mock(), Mock()
        check = session.Check()
        stats = session.watch_click(page, check)
        def listener(tab, event):
            return next(c.args[1] for c in tab.on.call_args_list if c.args[0] == event)
        listener(page, "popup")(popup)
        req = Mock(url=session.portal.ENDPOINT, method="POST",
                   post_data=json.dumps({"method":PDF, "params":{"recordId":"private"}}))
        listener(popup, "request")(req)
        listener(popup, "response")(Mock(request=req, status=200))
        listener(popup, "requestfailed")(req)
        self.assertEqual(stats, {"popup":1,"richieste_pdf":1,"fallite_pdf":1})
        self.assertEqual(len(check.pending), 1)
        self.assertNotIn("private", json.dumps(check.report))

    def test_position_requires_same_anchor(self):
        import shutil
        import subprocess
        if not shutil.which("node"):
            self.skipTest("Node required to execute the DOM matcher")
        source = "const position=" + session.POSITION + ";"
        source += r"""
const assert = require("node:assert/strict");
const el={matches:s=>s.startsWith("button,"),clientLeft:1,clientTop:2,
    getBoundingClientRect:()=>({width:100,height:40,left:30,top:50})};
const path={localName:"path",matches:()=>false,parentElement:el};
const point={x:0.25,y:0.5,tag:"path"};
global.document={elementFromPoint:(x,y)=>x===55&&y===70?path:null};
assert.deepEqual(position(el,point),{x:24,y:18});
path.parentElement={...el};
assert.equal(position(el,point),null);
"""
        subprocess.run(["node","-e",source],check=True)


class InvoiceCards(TestCase):
    def test_expands_once_then_selects_same_invoice(self):
        first, check = session.Check(), session.Check()
        send(first, data()[:2])
        send(check, data()[:2])
        page = Mock(url=session.PORTAL)
        title, link = Mock(), Mock()
        def result(node, action):
            handle = Mock()
            handle.evaluate.return_value = dict(row=1,action=action,titoli=1,
                                                link_fattura=int(action == "scarica"))
            handle.get_property.return_value.as_element.return_value = node
            return handle
        page.evaluate_handle.side_effect = [result(title,"espandi") for _ in range(6)] + [result(link,"scarica")]
        control, key = session.card_control(page, check, first)
        self.assertIs(control, link)
        self.assertEqual(key, ("00123", "600001"))
        title.click.assert_called_once()
        link.click.assert_not_called()

    def test_card_labels(self):
        import shutil
        import subprocess
        if not shutil.which("node"):
            self.skipTest("Node required to execute the DOM matcher")
        source = "const card=" + session.CARD + ";"
        source += r"""
const assert = require("node:assert/strict");
global.getComputedStyle = () => ({visibility:"visible"});
const nodes=[];
function make(innerText,parentElement=null,href=null) {
    const item={innerText,parentElement,getRootNode:()=>({}),getClientRects:()=>[{height:12,width:50,top:0,left:0}],
      getBoundingClientRect:()=>({top:0,bottom:50,left:0,right:100}),
      getAttribute:k=>k==="href"?href:null,closest:()=>null,contains:()=>false,
      matches:s=>href!==null && s.startsWith("a,")};
    nodes.push(item);
    return item;
}
global.document={querySelectorAll:()=>nodes};
const title=make("Invoice Number: 0000600000");
make("Invoice Number: 0000600001");
const args={numbers:["600000","600001"],wanted:-1};
assert.equal(card(args).node,title);
const panel=make("Additional details: Invoice Number 0000600000 Total Amount Download Invoice CLICK HERE");
const field=make("Download Invoice\nCLICK HERE",panel);
make("CLICK HERE",make("Payment CLICK HERE",panel),"javascript:void(0);");
make("CLICK HERE",field,"javascript:pay()");
assert.equal(card(args).node,title);
const link=make("CLICK HERE",field,"javascript:void(0);");
assert.equal(card(args).node,link);
assert.equal(card(args).info.action,"scarica");
assert.equal(card({...args,wanted:1}).info.action,"espandi");
make("CLICK HERE",field,"javascript:void(0);");
assert.equal(card(args).node,null);
assert.equal(card(args).info.action,"ambiguo");
"""
        subprocess.run(["node","-e",source],check=True)


class SyncDiagnostics(TestCase):
    def test_error_redaction(self):
        check = session.Check()
        check.step = "apertura_dettagli"
        exc = TimeoutError("Timeout 8000ms: private123 intercepts pointer events https://private.test")
        report = session.failure_report(exc, check)
        self.assertEqual(report["errore"], "clic_ostruito")
        self.assertEqual(report["passaggio"], "apertura_dettagli")
        self.assertNotIn("private", json.dumps(report))

    def test_reread_only_before_click(self):
        first, check = session.Check(), session.Check()
        send(first, data()[:2])
        send(check, data()[:2])
        page = Mock(url=session.PORTAL)
        result = Mock()
        result.evaluate.return_value = dict(row=0,action="scarica",titoli=1,link_fattura=1)
        page.evaluate_handle.side_effect = [RuntimeError("Execution context was destroyed"), result]
        node, key = session.card_control(page, check, first)
        self.assertEqual(check.report["riletture"], 1)
        self.assertEqual(key, ("00123", "600000"))
        node.click.assert_not_called()

    @patch("builtins.print")
    def test_failure_in_browser_launch(self, output):
        pw = Mock()
        pw.chromium.launch_persistent_context.side_effect = RuntimeError("ProcessSingleton private")
        self.assertEqual(session.sync_test(pw, Path("/private"), None), 1)
        report = json.loads(output.call_args.args[0])
        self.assertEqual(report["passaggio"], "avvio_visibile")
        self.assertEqual(report["errore"], "profilo_occupato")
        self.assertIsInstance(report["riga_script"], int)
        self.assertNotIn("private", json.dumps(report))


class ChromiumCards(TestCase):
    def test_clipped_and_open_panels(self):
        import os
        executable = os.getenv("AQP_TEST_CHROMIUM")
        if not executable:
            self.skipTest("Set AQP_TEST_CHROMIUM to run the offline browser regression")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=executable, args=["--disable-gpu"])
            try:
                for folded in (True, False):
                    page = browser.new_page()
                    html = """<article>
                      <div onclick="document.querySelector('section').style.maxHeight='500px'">
                        <strong>Invoice Number: 0000600000</strong><p>Due Date: 31/12/2026</p>
                      </div>
                      <section style="max-height:HEIGHT;overflow:hidden">
                        <input type=checkbox>Additional details:<div>Invoice Number 0000600000</div>
                        <div>Download Invoice <a href="javascript:void(0);"
                            onclick="window.downloads++">CLICK HERE</a></div>
                      </section>
                    </article>
                    <article><strong>Invoice Number: 0000600001</strong></article>
                    <script>window.downloads=0</script>""".replace("HEIGHT", "0" if folded else "500px")
                    page.route("**/*", lambda route: route.fulfill(content_type="text/html", body=html))
                    page.goto(session.PORTAL)
                    check = session.Check()
                    check.bills = {("123", "600000"): 1, ("123", "600001"): 1}
                    node, key = session.card_control(page, check, check)
                    self.assertEqual(key, ("123", "600000"))
                    self.assertEqual(check.report["controlli"]["espansione_eseguita"], folded)
                    self.assertTrue(session.prepare_card_click(page, check, node, key))
                    node.click(timeout=2000)
                    self.assertEqual(page.evaluate("window.downloads"), 1)
                    self.assertFalse(page.locator("input").is_checked())
                    if not folded:
                        page.evaluate("""() => {
                            const cover=document.createElement('dialog');
                            cover.style.cssText='width:100vw;height:100vh;margin:0';
                            document.body.append(cover); cover.showModal();
                        }""")
                        self.assertFalse(session.prepare_card_click(page, check, node, key))
                        self.assertEqual(check.report["controlli"]["punto_clic"], "dialogo")
                        self.assertEqual(page.evaluate("window.downloads"), 1)
                    page.close()
            finally:
                browser.close()

    def test_four_titles_and_one_clipped_download(self):
        import os
        executable = os.getenv("AQP_TEST_CHROMIUM")
        if not executable:
            self.skipTest("Set AQP_TEST_CHROMIUM for offline browser tests")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=executable, args=["--disable-gpu"])
            try:
                page = browser.new_page()
                html = """<body>
                    <aside><strong>Invoice Number: 0000600000</strong></aside>
                    <article>
                    <div id="summary" onclick="document.querySelector('section').style.maxHeight='500px'">
                        <strong>Invoice Number: 0000600000</strong><span>Due Date: 31/12/2026</span>
                    </div>
                    <section style="max-height:0;overflow:hidden">
                        <strong>Invoice Number: 0000600000</strong>
                        <input type=checkbox>Additional details:
                        <div>Download Invoice <a href="javascript:void(0);" onclick="window.downloads++">CLICK HERE</a></div>
                    </section>
                    </article>
                    <aside><strong>Invoice Number: 0000600000</strong></aside>
                    <script>window.downloads=0</script></body>"""
                page.route("**/*", lambda route: route.fulfill(content_type="text/html", body=html))
                page.goto(session.PORTAL)
                args = dict(numbers=["600000"],wanted=0)
                info = page.evaluate("a=>("+session.CARD+")(a).info", args)
                self.assertEqual((info["titoli"],info["nascosti"]), (4,1))
                self.assertEqual(info["action"], "espandi")
                check = session.Check()
                check.bills = {("123","600000"): 1}
                node, key = session.card_control(page, check, check)
                self.assertTrue(check.report["controlli"]["espansione_eseguita"])
                self.assertTrue(session.prepare_card_click(page, check, node, key))
                node.click(timeout=2000)
                self.assertEqual(page.evaluate("window.downloads"), 1)
                self.assertFalse(page.locator("input").is_checked())
                page.evaluate("""() => {
                    document.querySelector('section').style.maxHeight='0';
                    const title=document.querySelector('#summary');
                    title.after(title.cloneNode(true));
                }""")
                self.assertEqual(page.evaluate("a=>("+session.CARD+")(a).info.action", args), "ambiguo")
            finally:
                browser.close()

    def test_learn_separate_expander_and_reopen(self):
        import os
        executable = os.getenv("AQP_TEST_CHROMIUM")
        if not executable:
            self.skipTest("Set AQP_TEST_CHROMIUM for offline browser tests")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=executable, args=["--disable-gpu"])
            try:
                page = browser.new_page()
                html = """<body>
                    <aside><b>Invoice Number: 0000600000</b></aside>
                    <article><header><b>Invoice Number: 0000600000</b>
                    <button id="chevron"><svg width="20" height="20"><rect width="20" height="20"/></svg></button>
                    </header><section style="max-height:0;overflow:hidden">
                    <input type=checkbox>Additional details:<b>Invoice Number: 0000600000</b>
                    <div>Download Invoice <a href="javascript:void(0);" onclick="window.downloads++">CLICK HERE</a></div>
                    </section></article>
                    <aside><b>Invoice Number: 0000600000</b></aside>
                    <script>window.downloads=0;
                    document.querySelector('button').addEventListener('click',()=>{
                        document.querySelector('section').style.maxHeight='500px'
                    });</script></body>"""
                page.route("**/*", lambda route: route.fulfill(content_type="text/html", body=html))
                page.goto(session.PORTAL)
                first, check = session.Check(), session.Check()
                first.bills = check.bills = {("123","600000"): 1}
                with patch("builtins.print", side_effect=lambda *a,**kw: page.locator("rect").click()):
                    self.assertEqual(session.learn_opener(page, first), "ok")
                self.assertEqual(first.open_key, ("123","600000"))
                page.reload()
                node, key = session.card_control(page, check, first)
                self.assertTrue(check.report["controlli"]["espansione_eseguita"])
                self.assertTrue(session.prepare_card_click(page, check, node, key))
                node.click(timeout=2000)
                self.assertEqual(page.evaluate("window.downloads"), 1)
                self.assertFalse(page.locator("input").is_checked())
                page.reload()
                page.locator("#chevron").evaluate("el=>el.setAttribute('title','Paga ora')")
                args = dict(numbers=["600000"],wanted=0,opener=first.opener)
                self.assertEqual(page.evaluate("a=>("+session.CARD+")(a).info.action", args),
                                 "apertura_non_identificata")
            finally:
                browser.close()

    def test_sibling_opener_on_pointerdown(self):
        import os
        executable = os.getenv("AQP_TEST_CHROMIUM")
        if not executable:
            self.skipTest("Set AQP_TEST_CHROMIUM for offline browser tests")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=executable, args=["--disable-gpu"])
            try:
                page = browser.new_page()
                html = """<body><article>
                    <button id="chevron" aria-label="Details">+</button>
                    <div><b>Invoice Number: 0000600000</b>
                    <section style="max-height:0;overflow:hidden">
                    <input type=checkbox>Additional details:<b>Invoice Number: 0000600000</b>
                    <div>Download Invoice <a href="javascript:void(0);"
                       onclick="window.downloads++">CLICK HERE</a></div>
                    </section></div></article>
                    <article><b>Invoice Number: 0000600001</b></article>
                    <script>window.downloads=0;
                    document.querySelector('button').addEventListener('pointerdown',()=>{
                        document.querySelector('section').style.maxHeight='500px'
                    });</script></body>"""
                page.route("**/*", lambda route: route.fulfill(content_type="text/html", body=html))
                page.goto(session.PORTAL)
                first, check = session.Check(), session.Check()
                first.bills = check.bills = {("123","600000"):1,("123","600001"):1}
                with patch("builtins.print", side_effect=lambda *a,**kw: page.locator("button").click()):
                    self.assertEqual(session.learn_opener(page, first), "ok")
                self.assertEqual(first.opener["up"], 1)
                page.reload()
                node, key = session.card_control(page, check, first)
                self.assertEqual(key, ("123","600000"))
                self.assertTrue(session.prepare_card_click(page, check, node, key))
                node.click(timeout=2000)
                self.assertEqual(page.evaluate("window.downloads"), 1)
                self.assertFalse(page.locator("input").is_checked())
                page.reload()
                page.evaluate("document.querySelector('article').append(document.querySelectorAll('article')[1])")
                args = dict(numbers=["600000","600001"],wanted=0,opener=first.opener)
                self.assertEqual(page.evaluate("a=>("+session.CARD+")(a).reason", args), "piu_fatture")
            finally:
                browser.close()

    @patch("_aqp_local.portals.parse_pdf", return_value=RECORD)
    def test_selectable_card_download_end_to_end(self, parse):
        import os
        executable = os.getenv("AQP_TEST_CHROMIUM")
        if not executable:
            self.skipTest("Set AQP_TEST_CHROMIUM for offline browser tests")
        from playwright.sync_api import sync_playwright
        operations = data()
        def payload(i):
            method, params, _ = operations[i]
            return json.dumps(dict(method=method, params=params, classname="@udd/test",
                                   namespace="", isContinuation=method == PDF))
        calls = []
        def route(req):
            if req.request.method == "POST":
                method = req.request.post_data_json["method"]
                calls.append(method)
                result = next(value for name, _, value in operations if name == method)
                req.fulfill(json={"returnValue":result})
                return
            idx = int(req.request.url.endswith("history"))
            html = """<body><c-a-q-p_-p-c_selectable-card-list><div>
              <div><div>Invoice Number: 0000600000</div><div>Due Date</div>
              <div style="overflow:hidden;max-height:0"><div><div>
              <div>Invoice Number 0000600000</div><div>Issue Date</div><div>Due Date</div>
              <div>Residual amount to pay</div><div>Total Amount</div>
              <div>Download Invoice <a href="javascript:void(0);">CLICK HERE</a></div>
              </div></div></div></div>
              <div>Invoice Number: 0000600001</div></div></c-a-q-p_-p-c_selectable-card-list>
              <script>
              function send(payload){fetch('/apex/test',{method:'POST',body:JSON.stringify(payload)})}
              document.querySelector('a').onclick=()=>send(PDF_PAYLOAD);
              send(START_PAYLOAD);
              </script></body>""".replace("PDF_PAYLOAD",payload(2)).replace("START_PAYLOAD",payload(idx))
            req.fulfill(content_type="text/html", body=html)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=executable, args=["--disable-gpu"])
            try:
                page = browser.new_page()
                page.route("**/*",route)
                first, check = session.Check(), session.Check()
                send(first, operations[:2])
                page.on("response",check.response)
                outcome = session.automatic_invoice(page,check,first,session.PORTAL+"history")
                self.assertEqual(outcome,"pdf_verificato_senza_login")
                self.assertEqual(calls,[SUPPLIES,HISTORY,PDF])
                self.assertEqual(check.report["controlli"]["azione"],"link_dettagli")
                self.assertEqual(check.pdf_key,("00123","600000"))
                link = page.query_selector("a")
                args = dict(numbers=["600000","600001"],wanted=0)
                link.evaluate("el=>el.parentElement.append(el.cloneNode(true))")
                self.assertFalse(link.evaluate(session.ACTIVATE_DOWNLOAD,args))
                link.evaluate("el=>{el.nextSibling.remove();el.parentElement.firstChild.data='Pay now'}")
                self.assertFalse(link.evaluate(session.ACTIVATE_DOWNLOAD,args))
                self.assertEqual(calls.count(PDF),1)
            finally:
                browser.close()


class NativeHTTP(IsolatedAsyncioTestCase):
    def capture(self):
        return [dict(request=dict(method="POST", url="https://my.aqp.it/private/apex/execute?q=secret",
                                  headers=[dict(name="Authorization", value="secret")],
                                  postData=dict(text=json.dumps(dict(method=m, params=p, classname=CLASSES[m],
                                                                      namespace="", isContinuation=m == PDF)))),
                     response=dict(status=200, content=dict(text=json.dumps(dict(returnValue=r)))))
                for m, p, r in data()]

    @patch("_aqp_local.portals.parse_pdf", return_value=RECORD)
    async def test_offline(self, parse):
        from tools import aqp_sync as worker
        entries = self.capture()
        for indices in (None, [1, 2, 3]):
            result = await worker.verify(entries, indices)
            self.assertEqual(result["esito"], "http_verificato_su_har")
            self.assertEqual((result["forniture"], result["righe"]), (2, 37))
            self.assertEqual(result["operazioni"][0]["percorso"], "/*/apex/execute")
            for value in ("private", "secret", "00123", "600000", "partner"):
                self.assertNotIn(value, json.dumps(result))
        schema = BillingSchema(["private"], CLASSES)
        schema.supplies(data()[0][2])
        config = dict(binding=worker.digest("00123", schema.records["00123"]), seen=[])
        self.assertFalse((await worker.verify(entries, config=config))["gia_elaborata"])
        config["binding"] = "wrong"
        self.assertEqual((await worker.verify(entries, config=config))["esito"], "fornitura_diversa")
        entries[-1]["request"]["url"] = "https://my.aqp.it.invalid/"
        self.assertEqual((await worker.verify(entries))["esito"], "sequenza_incompleta")
        entries = self.capture()
        post = entries[-1]["request"]["postData"]
        post["text"] = post["text"].replace("parent", "another")
        self.assertEqual((await worker.verify(entries))["operazioni"][-1]["campi_diversi"], ["params"])
        entries = self.capture()
        entries[-1]["response"]["content"]["text"] = '{"returnValue":"bad"}'
        self.assertEqual((await worker.verify(entries))["esito"], "verifica_incompleta")

    @patch("_aqp_local.portals.parse_pdf", return_value=RECORD)
    async def test_loopback(self, parse):
        from aiohttp import web, ClientSession
        from aiohttp.test_utils import TestServer
        from tools import aqp_sync as worker
        from unittest.mock import AsyncMock
        calls = []
        status = 200
        async def handler(request):
            payload = await request.json()
            self.assertEqual(payload["namespace"], "")
            self.assertEqual(dict(request.query), {"language": "it", "asGuest": "false", "htmlEncode": "false"})
            calls.append((payload["method"], payload["params"]))
            result = next(r for m, p, r in data() if m == payload["method"])
            return web.json_response({"returnValue": result}, status=status)

        async def authorize():
            return ClientSession()

        app = web.Application()
        app.router.add_post("/execute", handler)
        schema = BillingSchema(["private"], CLASSES)
        schema.supplies(data()[0][2])
        binding = worker.digest("00123", schema.records["00123"])
        seen = [worker.digest("00123", str(n)) for n in range(600001, 600037)]
        config = dict(binding=binding, seen=seen)
        async with TestServer(app) as server, worker.portal.Access(authorize) as access:
            client = worker.portal.MyAQP(access, schema, ["00123"])
            with patch.object(worker.portal, "ENDPOINT", str(server.make_url("/execute"))):
                result = await worker.sync_http(client, config)
                self.assertEqual(calls, [(m, p) for m, p, r in data()])
                self.assertEqual(result["depositati"], 0)
                bad = await worker.sync_http(client, dict(config, binding="wrong"))
                self.assertEqual(bad["state"], "selection_mismatch")
                with self.assertRaises(OSError):
                    await worker.sync_http(client, config, AsyncMock(side_effect=OSError()))
                self.assertEqual(len(config["seen"]), 36)
                commit = AsyncMock()
                result = await worker.sync_http(client, config, commit)
                key = worker.digest("00123", "600000")
                commit.assert_awaited_once_with(RECORD, RAW, key)
                self.assertEqual(result["depositati"], 1)
                seen.append(key)
                calls.clear()
                self.assertEqual((await worker.sync_http(client, config))["da_elaborare"], 0)
                self.assertEqual(len(calls), 2)
                status = 401
                self.assertEqual((await worker.sync_http(client, config))["state"], "auth_required")

    def test_transport_redaction(self):
        from tools import aqp_sync as worker
        entries = self.capture()
        req = entries[0]["request"]
        req["url"] += "&language=secret&secretKey=private&language="
        req["headers"].extend([dict(name="X-CSRF-Token", value="secret"),
                               dict(name="secret-xsrf", value="private")])
        post = req["postData"]
        post["mimeType"] = "application/json; charset=utf-8"
        post["text"] = json.dumps(dict(json.loads(post["text"]), namespace="secret",
                                       privateName="private"))
        info, = worker.transport(entries, [1])
        self.assertEqual(info["query"], ["*", "language", "*", "language"])
        self.assertFalse(info["namespace_vuoto"])
        self.assertEqual(info["extra"], [("*", "testo")])
        self.assertEqual(info["intestazioni"], ["x-csrf-token"])
        self.assertTrue(info["csrf_altro"])
        self.assertTrue(info["post_json"])
        for value in ("secret", "private", "Authorization"):
            self.assertNotIn(value, json.dumps(info))
        req["url"] = "https://example.org/"
        with self.assertRaises(ValueError):
            worker.transport(entries, [1])

    def test_native_query(self):
        from tools import aqp_sync as worker
        body = {"method": PDF, "classname": "@udd/test"}
        query = [("asGuest", "false"), ("language", "it"), ("htmlEncode", "false")]
        self.assertTrue(worker.query_check(query, body)["query_completa"])
        for extra in [("language", "it"), ("asGuest", "false"), ("private", "secret")]:
            result = worker.query_check(query + [extra], body)
            self.assertFalse(result["query_completa"])
            self.assertNotIn("secret", json.dumps(result))
        result = worker.query_check(query + [("private." + PDF, "")], body)
        self.assertEqual(result["residui"], [["contiene_metodo", "vuoto"]])
        with self.assertRaises(ValueError):
            worker.portal.billing_query("it&private=secret")

    def test_html_encode_round_trip(self):
        from tools import aqp_sync as worker
        for flag, text in [(False, "false"), (True, "true")]:
            entries = self.capture()
            for item in entries:
                item["request"]["url"] = (worker.portal.ENDPOINT +
                    "?language=it&asGuest=false&htmlEncode=" + text)
            for info in worker.transport(entries, [1, 2, 3]):
                check = info["confronto"]
                self.assertIs(check["htmlEncode"], flag)
                self.assertEqual(check["query_completa"], not flag)
                self.assertEqual(check["residui"], [])
            self.assertEqual(worker.portal.billing_query("it", html_encode=flag)["htmlEncode"], text)

    def test_invalid_html_encode(self):
        from tools import aqp_sync as worker
        query = [("language", "it"), ("asGuest", "false")]
        for values in ([""], ["secret"], ["true", "false"], ["false", "false"]):
            result = worker.query_check(query + [("htmlEncode", v) for v in values], {"method": PDF})
            self.assertFalse(result["query_completa"])
            self.assertIsNone(result["htmlEncode"])
            self.assertNotIn("secret", json.dumps(result))
        with self.assertRaises(ValueError):
            worker.portal.billing_query("it", html_encode="false")
        with self.assertRaises(ValueError):
            worker.portal.Access(Mock(), language=None, html_encode=True)

    def test_compare_to_deployed_defaults(self):
        from tools import aqp_sync as worker
        query = {"language": "it", "asGuest": "false", "htmlEncode": "false"}
        self.assertEqual(worker.portal.billing_query(), query)
        for key in query:
            for replacement in [None, "en_US" if key == "language" else "true"]:
                variant = query.copy()
                if replacement is None:
                    del variant[key]
                else:
                    variant[key] = replacement
                self.assertFalse(worker.query_check(list(variant.items()), {"method": PDF})["query_completa"])
