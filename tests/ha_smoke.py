"""Run against the loopback-only, disposable Home Assistant instance started by CI."""
import asyncio
from io import BytesIO
import secrets
import shutil
import subprocess
import aiohttp
from playwright.async_api import async_playwright
from pypdf import PdfWriter

URL = "http://127.0.0.1:8123"
FLOW = "/api/config/config_entries/flow"
OPTIONS = "/api/config/config_entries/options/flow"


async def smoke():
    async with aiohttp.ClientSession() as session:
        for _ in range(150):
            try:
                async with session.get(URL + "/api/onboarding") as response:
                    if response.status == 200:
                        break
            except aiohttp.ClientConnectionError:
                pass
            await asyncio.sleep(2)
        else:
            raise TimeoutError("Home Assistant onboarding did not start")

        async def post(path, body):
            async with session.post(URL + path, json=body) as response:
                if response.status >= 400 and path.startswith(OPTIONS):
                    raise AssertionError((response.status, (await response.text())[:300]))
                response.raise_for_status()
                return await response.json()

        client_id = URL + "/"
        owner = await post("/api/onboarding/users", {"name": "Billing test", "username": "billing",
            "password": secrets.token_urlsafe(24), "language": "en", "client_id": client_id})
        async with session.post(URL + "/auth/token", data={"grant_type": "authorization_code",
                "code": owner["auth_code"], "client_id": client_id}) as response:
            response.raise_for_status()
            token = (await response.json())["access_token"]
        session.headers["Authorization"] = "Bearer " + token
        flow = await post(FLOW, {"handler": "utility_bills"})
        assert flow["step_id"] == "user", flow.get("reason")
        created = await post(FLOW + "/" + flow["flow_id"], {"home": "Casa"})
        assert created["type"] == "create_entry", created.get("reason")
        entry_id = created["result"]["entry_id"]

        async with session.ws_connect(URL + "/api/websocket") as socket:
            assert (await socket.receive_json())["type"] == "auth_required"
            await socket.send_json({"type": "auth", "access_token": token})
            assert (await socket.receive_json())["type"] == "auth_ok"
            counter = 0

            async def ws(command, **data):
                nonlocal counter
                counter += 1
                await socket.send_json({"id": counter, "type": command, **data})
                result = await socket.receive_json(timeout=30)
                assert result["id"] == counter and result["success"], result.get("error")
                return result.get("result")

            async def ledger():
                return await ws("utility_bills/list")

            async def ready():
                for _ in range(80):
                    entries = await ws("config_entries/get", domain="utility_bills")
                    if any(e["entry_id"] == entry_id and e["state"] == "loaded" for e in entries):
                        return
                    await asyncio.sleep(0.5)
                raise AssertionError("Ledger entry did not load")

            async def configure(step, values, finish=False):
                form = await post(OPTIONS, {"handler": entry_id})
                resource = OPTIONS + "/" + form["flow_id"]
                section = {"folder_source": "advanced", "add_property": "homes"}[step]
                form = await post(resource, {"next_step_id": section})
                form = await post(resource, {"next_step_id": step})
                assert form["step_id"] == step
                form = await post(resource, values)
                if finish:
                    form = await post(resource, {"next_step_id": "finish_property"})
                assert form["type"] == "create_entry", form.get("errors")
                await ready()

            await ready()
            assert [p["name"] for p in (await ledger())["properties"]] == ["Casa"]
            form = await post(OPTIONS, {"handler": entry_id})
            resource = OPTIONS + "/" + form["flow_id"]
            assert form["menu_options"][0] == "add_source"
            assert "windtre_energy" not in form["menu_options"]
            assert "skip_intro" in form["menu_options"]
            form = await post(resource, {"next_step_id":"aqp_add"})
            assert not {"percent", "others", "property_id"} & {f["name"] for f in form["data_schema"]}
            async with session.delete(URL + resource) as response:
                assert response.status in (200, 204)
            form = await post(OPTIONS, {"handler": entry_id})
            form = await post(OPTIONS + "/" + form["flow_id"], {"next_step_id":"skip_intro"})
            assert form["type"] == "create_entry"
            await ready()
            assert (await ledger())["sources"] == []
            form = await post(OPTIONS, {"handler": entry_id})
            resource = OPTIONS + "/" + form["flow_id"]
            form = await post(resource, {"next_step_id": "connections"})
            assert "windtre_energy" in form["menu_options"]
            form = await post(resource, {"next_step_id": "windtre_energy"})
            assert form["step_id"] == "windtre_energy" and [f["name"] for f in form["data_schema"]] == ["token", "authorization", "refresh_token"]
            form = await post(resource, {"token": "invalid token", "authorization": "invalid client"})
            assert form["errors"]["base"] == "windtre_format" and "invalid token" not in str(form)
            form = await post(resource, {"token": "synthetic", "authorization": "invalid client"})
            assert form["errors"]["base"] == "windtre_client_format"
            assert "synthetic" not in str(form) and "invalid client" not in str(form)
            async with session.delete(URL + resource) as response:
                assert response.status in (200, 204)
            form = await post(OPTIONS, {"handler": entry_id})
            resource = OPTIONS + "/" + form["flow_id"]
            form = await post(resource, {"next_step_id": "connections"})
            form = await post(resource, {"next_step_id": "edison_account"})
            form = await post(resource, {"account": "test"})
            assert form["step_id"] == "edison_test"
            form = await post(resource, {"token": "invalid token"})
            assert form["errors"]["base"] == "edison_auth"
            assert "invalid token" not in str(form)
            async with session.delete(URL + resource) as response:
                assert response.status in (200, 204)
            assert (await ledger())["sources"] == []
            form = await post(OPTIONS, {"handler": entry_id})
            resource = OPTIONS + "/" + form["flow_id"]
            form = await post(resource, {"next_step_id": "connections"})
            form = await post(resource, {"next_step_id": "edison_account"})
            form = await post(resource, {"account": "new"})
            assert form["step_id"] == "edison_login"
            from datetime import date
            form = await post(resource, {"name": "Edison", "start": date.today().isoformat(),
                                         "token": "invalid token"})
            assert form["errors"]["base"] == "edison_auth" and "invalid token" not in str(form)
            async with session.delete(URL + resource) as response:
                assert response.status in (200, 204)
            for name in ("Appartamento fittato",):
                await configure("add_property", {"name": name, "active": True}, finish=True)
            form = await post(OPTIONS, {"handler": entry_id})
            assert form["menu_options"] == ["homes","contracts","connections","archive","advanced"]
            resource = OPTIONS + "/" + form["flow_id"]
            form = await post(resource, {"next_step_id":"archive"})
            assert form["step_id"] == "archive"
            form = await post(resource, {})
            form = await post(resource, {"next_step_id":"advanced"})
            form = await post(resource, {"next_step_id":"entity_profile"})
            form = await post(resource, {"compact":True,"confirm":True})
            assert form["type"] == "create_entry"
            await ready()
            ids = [p["id"] for p in (await ledger())["properties"]]
            form = await post(OPTIONS, {"handler": entry_id})
            resource = OPTIONS + "/" + form["flow_id"]
            form = await post(resource, {"next_step_id": "connections"})
            form = await post(resource, {"next_step_id": "aqp_home"})
            assert form["step_id"] == "aqp_home"
            form = await post(resource, {"next_step_id": "aqp_add"})
            assert not {"provider", "utility"} & {field["name"] for field in form["data_schema"]}
            values = {"name": "Acqua comune",
                      "contract_id": "123456", "property_id": ids[0], "percent": "50%", "active": True}
            form = await post(resource, values)
            assert form["errors"]["base"] == "invalid_split"
            form = await post(resource, dict(values, others=[ids[1]]))
            assert form["type"] == "create_entry"
            await ready()
            assert (await ledger())["supplies"][0]["shared_properties"] == {ids[1]: "50.00"}
            data = await ledger()
            sid = data["supplies"][0]["id"]
            assert data["supplies"][0]["provider"] == "aqp"
            assert (await ws("utility_bills/aqp_check", supply_id=sid))["missing"] == "1"
            form = await post(OPTIONS, {"handler": entry_id})
            resource = OPTIONS + "/" + form["flow_id"]
            form = await post(resource, {"next_step_id": "connections"})
            form = await post(resource, {"next_step_id": "aqp_home"})
            form = await post(resource, {"next_step_id": "aqp_native"})
            assert form["step_id"] == "aqp_native"
            form = await post(resource, {"mapping": "{}", "session": "masked-session", "csrf": "masked-csrf"})
            assert form["errors"]["base"] == "aqp_mapping" and "masked-" not in str(form)
            async with session.delete(URL + resource) as response:
                assert response.status in (200, 204)
            # Exercise the MyAQP bridge with a synthetic connection, no external traffic.
            import hashlib
            import json
            import time
            form = await post(OPTIONS, {"handler": entry_id})
            resource = OPTIONS + "/" + form["flow_id"]
            form = await post(resource, {"next_step_id": "advanced"})
            form = await post(resource, {"next_step_id": "aqp_http"})
            assert form["step_id"] == "aqp_http"
            directory = f"/config/utility_bills_inbox/{entry_id}/aqp_http"
            assert form["description_placeholders"]["path"] == directory
            key = hashlib.sha256(b"utility-bills/aqp/123456").hexdigest()
            await asyncio.to_thread(subprocess.run, ["docker", "exec", "-i", "utility-ha",
                "tee", directory + "/connection.json"],
                input=json.dumps({"state": "waiting_selection", "checked": time.time(),
                                  "available": [key]}).encode(),
                stdout=subprocess.DEVNULL, check=True)
            form = await post(resource, {})
            assert {f["name"] for f in form["data_schema"]} >= {"supplies", "confirm"}
            form = await post(resource, {"supplies": [sid], "confirm": True})
            assert form["type"] == "create_entry"
            await ready()
            selection = await asyncio.to_thread(subprocess.check_output,
                ["docker", "exec", "utility-ha", "cat", directory + "/selection.json"])
            assert json.loads(selection)["selected"] == [key]
            portal_row = next(row for row in (await ledger())["sources"] if row["id"] == "aqp_http")
            assert portal_row["supply_ids"] == [sid] and key not in str(portal_row)
            properties = [p["id"] for p in data["properties"]]
            await ws("utility_bills/rule", supply_id=sid, revision=0, data={"mode": "percent",
                "effective": "2023-01-01", "members": [{"property_id": p, "weight": w, "recover": 100}
                for p, w in zip(properties, (60, 40), strict=True)]})
            # Navigate the actual options API, including the menu returned after selection.
            form = await post(OPTIONS, {"handler": entry_id})
            resource = OPTIONS + "/" + form["flow_id"]
            await post(resource, {"next_step_id": "connections"})
            await post(resource, {"next_step_id": "add_source"})
            form = await post(resource, dict(name="Test offline", host="imap.example.org", port=993,
                email="test@example.org", folder="Bills", password="dummy", start_date="2026-01-01",
                gmail_app_password=False, active=False))
            assert form["type"] == "create_entry", form.get("errors")
            await ready()
            mail = next(s for s in (await ledger())["sources"] if s["kind"] == "imap")
            for action, expected in (("edit_connection", "edit_source"), ("toggle_connection", "toggle_connection")):
                form = await post(OPTIONS, {"handler": entry_id})
                resource = OPTIONS + "/" + form["flow_id"]
                await post(resource, {"next_step_id": "connections"})
                await post(resource, {"next_step_id": "manage_connection"})
                form = await post(resource, {"source_id": mail["id"]})
                assert form["step_id"] == "connection_actions" and action in form["menu_options"]
                form = await post(resource, {"next_step_id": action})
                assert form["step_id"] == expected
                async with session.delete(URL + resource) as response:
                    assert response.status in (200, 204)
            await configure("folder_source", {"active": True, "myaqp": False})
            writer = PdfWriter()
            writer.add_blank_page(width=200, height=200)
            pdf = BytesIO()
            writer.write(pdf)
            await asyncio.to_thread(subprocess.run, ["docker", "exec", "-i", "utility-ha", "tee",
                f"/config/utility_bills_inbox/{entry_id}/demo.pdf"], input=pdf.getvalue(),
                stdout=subprocess.DEVNULL, check=True)
            await ws("call_service", domain="utility_bills", service="sync", service_data={"source_id": "folder"})
            data = await ledger()
            assert len(data["candidates"]) == data["errors"] == 1
            added = await ws("utility_bills/manual", candidate=data["candidates"][0], data={
                "provider": "aqp", "utility": "water", "supply_id": sid, "number": "TEST-001",
                "issued": "2024-01-01", "due": "2024-02-01", "period_start": "2023-12-01",
                "period_end": "2023-12-31", "amount": "123.45"})
            key = added["invoice"]
            data = await ledger()
            assert data["totals"]["cost"] == 0 and data["totals"]["pending_cost"] == 12345
            assert data["items"][0]["has_pdf"] and not data["candidates"] and not data["errors"]
            fresh = await post(FLOW, {"handler": "utility_bills"})
            assert fresh["step_id"] == "drive"
            invalid = await post(FLOW + "/" + fresh["flow_id"], {"project_number": "wrong", "picker_key": "fake"})
            assert invalid.get("errors", {}).get("base") == "invalid_picker"
            await browser_check(token)
            data = await ledger()
            assert data["totals"]["cost"] == 12345 and data["totals"]["pending_cost"] == 0
            scoped = await ws("utility_bills/list", property_id=properties[0])
            assert scoped["totals"]["cost"] == 7407
            await ws("call_service", domain="utility_bills", service="set_supplier_payment",
                     service_data={"invoice": key, "amount": "123.45", "date": "2024-02-01"})
            await ws("call_service", domain="utility_bills", service="set_reimbursement",
                     service_data={"invoice": key, "property_id": properties[0], "amount": 20})
            final = await ledger()
            assert final["items"][0]["supplier_state"] == "paid"
            assert final["totals"]["reimbursed"] == 2000 and final["totals"]["outstanding"] == 10345
    print("Home Assistant config and options flows, PDF inbox, approval, card and settlements passed.")


async def browser_check(token):
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(executable_path=shutil.which("google-chrome") or shutil.which("chromium"))
        try:
            page = await browser.new_page()
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.on("dialog", lambda dialog: dialog.accept())
            await page.goto(URL + "/utility_bills_static/utility-bills-card.js")
            await page.evaluate("document.body.replaceChildren()")
            # Load UTF-8 modules the same way as the Lovelace resource.
            await page.add_script_tag(url=URL + "/utility_bills_static/utility-bills-card.js",
                                      type="module")
            await page.evaluate("""async token => {
              const socket = new WebSocket('ws://' + location.host + '/api/websocket');
              const pending = new Map(); let seq = 0;
              await new Promise((resolve, reject) => {
                socket.onmessage = ({data}) => {
                  const msg = JSON.parse(data);
                  if (msg.type === 'auth_required') socket.send(JSON.stringify({type:'auth',access_token:token}));
                  if (msg.type === 'auth_invalid') reject(Error('Authentication failed'));
                  if (msg.type === 'auth_ok') resolve();
                  if (msg.type === 'result') {
                    const [ok,fail] = pending.get(msg.id); pending.delete(msg.id);
                    msg.success ? ok(msg.result) : fail(Error(msg.error.message));
                  }
                };
              });
              const callWS = cmd => new Promise((ok,fail) => {
                pending.set(++seq,[ok,fail]); socket.send(JSON.stringify({...cmd,id:seq}));
              });
              const card = document.createElement('utility-bills-card');
              card.setConfig({}); card.hass={language:'it',user:{is_admin:true},callWS};
              document.body.append(card);
            }""", token)
            await page.locator("utility-bills-card").evaluate("""card => {
                card.result.supplies.push(...['electricity','gas'].map(utility=>({
                    id:utility, name:utility, utility, provider:'windtre', active:true,
                    bills:{total:4,pdf:4,review:0}})));
                card.result.sources.push({id:'windtre_native', name:'WINDTRE', kind:'portal',
                    provider:'windtre', active:true, supply_ids:['electricity','gas'],
                    health:{state:'ok'}});
                card.providerPanel();
            }""")
            wind = page.locator('[data-provider="windtre"]')
            await wind.click()
            assert await page.locator('.provider-panel.windtre .supply-row').count() == 2
            assert await page.locator('.provider-panel.windtre').get_by_text('Controllo ogni 24 ore').count() == 1
            await page.locator("utility-bills-card").evaluate("""card => {
                const portal = card.result.sources.find(s => s.id === 'windtre_native');
                portal.active = false;
                portal.health = {state:'paused',sync_reason:'gateway_failed',
                    last_scan:{gateway:[{http:302,redirect:'other_host',dns_suffix:'perfdrive.com'}]}};
                card.result.sources.push({id:'mail',active:true,name:'Primary mailbox',
                    kind:'imap',health:{state:'ok'}});
                card.providerPanel();
            }""")
            assert await wind.get_by_text("Portale in pausa").count() == 1
            paused = page.locator('.provider-panel.windtre')
            assert await paused.locator('.supply-row').count() == 2
            detail = await paused.inner_text()
            assert "Email principale · Sincronizzato" in detail, ascii(detail)
            assert "302" not in detail and "Riprova in automatico" not in detail
            assert "Controllo ogni 24 ore" not in detail
            await wind.click()
            await page.locator("utility-bills-card").evaluate("card => card.load()")
            water = page.locator('[data-provider="aqp"]')
            await water.click()
            await page.get_by_role("button", name="Verifica ultimo PDF").click()
            await page.locator(".check-result").filter(has_text="Apri lo storico").wait_for()
            await water.click()
            await page.get_by_role("button", name="Impostazioni").click()
            await page.get_by_role("button", name="Google Drive", exact=True).click()
            await page.get_by_text("Aggiungi nuovamente Utility Bills", exact=False).wait_for()
            assert not await page.get_by_role("button", name="Nuova bolletta").count()
            await page.locator("utility-bills-card").evaluate("card => card.setConfig({allow_manual:true})")
            await page.get_by_role("button", name="Nuova bolletta").click()
            await page.get_by_role("combobox", name="Scegli fornitura").select_option(label="Acqua comune")
            await page.locator("form").get_by_role("button", name="Chiudi").click()
            await page.get_by_role("button", name="Storico", exact=True).click()
            await page.get_by_role("button", name="TEST-001", exact=False).click()
            await page.get_by_role("button", name="Approva", exact=True).click()
            await page.locator("article.invoice .pill").filter(has_text="Approvata").wait_for()
            await page.set_viewport_size({"width": 360, "height": 850})
            await page.evaluate("""async () => {
              const h = document.querySelector('utility-bills-card')._hass;
              const data = await h.callWS({type:'utility_bills/list',status:'approved'});
              for (const kind of ['supply','property','statistics','connections','estimate','deadlines','overview']) {
                const tag = 'utility-'+kind+'-card';
                await customElements.whenDefined(tag);
                const view = document.createElement(tag);
                // hui-card sets this property even when the dashboard is not being edited.
                view.preview = false;
                const editor = customElements.get(tag).getConfigElement();
                for (const el of [view,editor]) {
                  el.setConfig({supply_id:data.items[0].supply_id});
                  el.hass=h;
                  document.body.append(el);
                }
                await view.load();
                if (!view.d || !view.shadowRoot.querySelector('header') ||
                    !editor.shadowRoot.querySelector('input') || view.scrollWidth>view.clientWidth+1)
                  throw Error(kind);
                if (kind==='statistics') {
                  const before=view.shadowRoot.querySelector('strong').textContent;
                  const sel=view.shadowRoot.querySelector('[data-field=criterio]');
                  sel.value='period';sel.dispatchEvent(new Event('change',{bubbles:true}));
                  if(view.opts.criterio!=='period' || !before || view.shadowRoot.querySelectorAll('.chart button').length!==12)
                    throw Error('Chart not rendered');
                }
              }
            }""")
            card = page.locator("utility-supply-card")
            modal = card.locator("dialog[open]")
            await card.locator('[data-action="history"]').click(timeout=5000)
            await modal.get_by_text("Fatture approvate · 1").wait_for(timeout=5000)
            await modal.locator('[data-action="invoice:0"]').click()
            await modal.locator('iframe[src^="blob:"]').wait_for(timeout=5000)
            async with page.expect_download(timeout=5000) as pending:
                await modal.locator("a[download]").click()
            download = await pending.value
            assert (await download.path()).read_bytes().startswith(b"%PDF-")
            await modal.get_by_text("Torna allo storico").click()
            await modal.get_by_text("Chiudi").click()
            assert not await modal.count()
            await card.get_by_role("button", name="PDF ultima bolletta").click()
            await modal.locator("a[download]").wait_for(timeout=5000)
            await page.keyboard.press("Escape")
            await modal.wait_for(state="detached", timeout=5000)
            await card.evaluate("""v => {
                const original=v.hassForTest=v.h;
                v.h={...original,callWS:async()=>{throw Error('offline')}};
            }""")
            await card.get_by_role("button", name="PDF ultima bolletta").click()
            await modal.get_by_text("Riprova", exact=True).wait_for(timeout=5000)
            await card.evaluate("v => {v.h=v.hassForTest}")
            await modal.get_by_text("Riprova", exact=True).click()
            await modal.locator("a[download]").wait_for(timeout=5000)
            await modal.get_by_text("Chiudi").click()
            await page.evaluate("""async () => {
              const h = document.querySelector('utility-bills-card')._hass;
              const data = await h.callWS({type:'utility_bills/list',status:'approved',limit:1});
              for (const tag of ['utility-collection-card','utility-configuration-card']) {
                await customElements.whenDefined(tag);
                const card = document.createElement(tag);
                card.setConfig(tag.includes('collection')
                  ? {collection:'properties',layout:'tabs',card_templates:[{type:'custom:utility-property-card',details:false}]}
                  : {show_paused:false,show_windtre_http:false});
                document.body.append(card);card.hass=h;await card.load();
                if(!card.data || !card.shadowRoot.querySelector('ha-card')) throw Error(tag);
                if(tag.includes('collection')){
                  const active=data.properties.filter(p=>p.active!==false);
                  const tabs=card.shadowRoot.querySelectorAll('nav button');
                  if(tabs.length!==active.length || card.childrenCards.length!==1) throw Error('Dynamic properties');
                  if(tabs.length>1){
                    tabs[1].click();
                    if(card.selected!==active[1].id || card.childrenCards[0].c.property_id!==active[1].id)
                      throw Error('Property scope');
                  }
                  card.setConfig({collection:'properties',layout:'grid',exclude_ids:active.map(p=>p.id)});
                  await card.load();
                  if(card.childrenCards.length!==0) throw Error('Excluded properties');
                }else if(card.shadowRoot.querySelectorAll('.tile').length!==4) throw Error('Configuration metrics');
                card.remove();
              }
            }""")
            await page.evaluate("""async () => {
              const h = document.querySelector('utility-bills-card')._hass;
              const data = await h.callWS({type:'utility_bills/list',status:'approved',limit:1});
              const pid=Object.entries(data.items[0].allocations).find(([,line])=>line.recoverable_cents>0)[0];
              for (const mode of ['supplier','property','combined']) {
                const card=document.createElement('utility-bills-card');
                card.setConfig({view_mode:mode,initial_status:'all',show_providers:false,
                  ...(mode==='property'?{property_id:pid}:{})});
                document.body.append(card);card.hass=h;await card.load();
                const row=card.result.items[0];
                if(mode==='supplier'){
                  if(card.reportButton.isConnected || card.list.querySelector('.amount').textContent!==card.money(row.amount_cents))
                    throw Error('Supplier register');
                  if(!card.tabs.querySelector('[data-status=approved]')) throw Error('Supplier filters');
                }else if(mode==='property'){
                  if(!card.reportButton.isConnected || card.reportButton.disabled ||
                     card.list.querySelector('.amount').textContent!==card.money(row.view_cost_cents))
                    throw Error('Property register');
                  await card.showReport();
                  if(!card.reportBox.querySelector('.report') || !card.reportBox.textContent.includes(card.t('openWhatsApp')))
                    throw Error('Scoped statement did not render');
                  const copy=card.reportBox.querySelector('[data-action=copy-report]');
                  if(!copy)throw Error('Missing copy action');
                  const expected=card.reportBox.querySelector('.report').textContent;
                  let copied;
                  card.copyReportText=async message=>{copied=message;};
                  copy.click();
                  if(copied!==expected)throw Error('Copy must use the exact rendered message');
                }else if(!card.reportButton.disabled)throw Error('Unscoped statement');
                if(mode!=='combined'){
                  const details=card.details(row);
                  const summaries=[...details.querySelectorAll('summary')].map(e=>e.textContent);
                  const supplier=summaries.includes(card.t('supplierPay'));
                  const tenant=summaries.filter(t=>t.startsWith(card.t('recordPayment')));
                  if(mode==='supplier'&&(!supplier||tenant.length))throw Error('Supplier actions');
                  if(mode==='supplier'){
                    card.shadowRoot.append(details);
                    const finance=details.querySelector('.invoice-finance');
                    const states=finance?.querySelector('.finance-status');
                    if(!finance || !states || states.querySelector('.invoice-section'))
                      throw Error('Finance editors must not be in the status grid');
                    const section=[...details.querySelectorAll('.invoice-section')].find(x=>x.querySelector('.payment-fields'));
                    if(!section)throw Error('Missing supplier payment section');
                    section.open=true;
                    for(const width of [320,960]){
                      card.style.width=width+'px';
                      details.style.width='100%';
                      await new Promise(resolve=>requestAnimationFrame(resolve));
                      if(section.getBoundingClientRect().width<details.getBoundingClientRect().width-30)
                        throw Error('Payment section collapsed into a column');
                    }
                    details.remove();
                  }
                  if(mode==='property'&&(supplier||tenant.length!==1))throw Error('Property actions');
                }
                card.remove();
              }
            }""")
            assert not errors, errors
        finally:
            await browser.close()


if __name__ == "__main__":
    asyncio.run(smoke())
