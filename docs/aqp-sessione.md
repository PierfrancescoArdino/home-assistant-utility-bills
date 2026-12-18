# MyAQP tramite HTTP

Per la sincronizzazione usa HTTP diretto con aiohttp. Evita Playwright, clic automatici e dipendenze dal DOM. I vecchi esperimenti con il browser restano separati. Il comando di controllo ora legge una cattura HTTP locale. Le vecchie opzioni `--profile`, `--chromium` e i comandi `setup` e `sync` del precedente script sono stati rimossi.

## Attivazione in Home Assistant

La sorgente **MyAQP → Sincronizzazione HTTP locale** usa due processi. Sul computer di accesso il connettore esegue le richieste HTTP verificate con aiohttp. Home Assistant importa le fatture dalla cartella privata, applica la ripartizione del registro e gestisce le notifiche. Non è un collegamento OAuth. Il computer di accesso deve rimanere attivo per il controllo periodico. La chiusura del browser non interrompe la sincronizzazione.

1. Configura in Utility Bills le forniture AQP con il numero di contratto e attiva quelle interessate. Apri **Configura → MyAQP · Acqua → Sincronizzazione HTTP locale**. La schermata crea e mostra la sottocartella privata `aqp_http`.
2. Rendi accessibile quella sottocartella in lettura e scrittura al computer di accesso. Usa un collegamento privato e limitato al tuo utente, fuori da `www`. I PDF contengono dati personali. Se usi una condivisione di rete, servono scritture atomiche e permessi privati. Il percorso del computer può differire da quello sul Raspberry.
3. Dalla radice del progetto, su Linux, indica il percorso effettivamente montato sul computer al posto del percorso di esempio.

```bash
python -m pip install -r requirements-dev.txt playwright
python tools/aqp_worker.py --chromium "$(command -v google-chrome-beta)" \
  --inbox "/percorso/privato/aqp_http"
```

4. Accedi tu nel browser temporaneo e completa le verifiche di MyAQP. Apri le forniture, poi lo storico e richiedi una fattura del contratto da collegare. Il browser si chiude da solo. Il processo deve restare aperto. Playwright serve solo per questo avvio interattivo, non gira su Home Assistant.
5. Quando compare `waiting_selection`, torna al modulo e premi Invia per aggiornare. Seleziona le forniture corrispondenti e conferma esplicitamente anche lo stato sconosciuto. La selezione è valida finché non viene sospesa o cambiata. Se la stessa fornitura locale è duplicata o disattivata il collegamento viene escluso.
6. Il connettore cerca le richieste manuali ogni 15 secondi, controlla l’accesso e il timer ogni 15 minuti e verifica il rinnovo quando restano al massimo 3600 secondi. Controlla le fatture ogni 6 ore. Home Assistant legge la cartella al suo ciclo di aggiornamento di 15 minuti. L’azione `utility_bills.sync` con `source_id` uguale a `aqp_http` richiede un ulteriore controllo. I risultati prodotti dopo l’azione arrivano al ciclo successivo.

Al primo controllo importa la fattura verificata se il contratto è fra quelli selezionati. Le altre fatture già presenti diventano la base di partenza e da quel momento vengono importate le nuove. Con `--history` si includono anche le precedenti, fino a 25 per scansione. `--once` termina dopo una scansione e richiede una selezione già salvata. Per sospendere usa la casella nel modulo. Per riattivare dopo una pausa conferma di nuovo la selezione e riavvia il connettore.

La sessione resta sul computer di accesso. La cartella condivisa contiene solo PDF, impronte, selezione, stato e cursori. Non inserirvi HAR, file cifrati della sessione o passphrase. I file restano nella cartella per la deduplicazione e il controllo. Dopo il riavvio di Home Assistant la selezione e lo storico restano disponibili. Se il connettore si arresta, ripeti l’accesso. L’opzione `--resume-state` consuma una sola volta lo stato cifrato locale ancora valido descritto sotto, sullo stesso computer. Non esiste un rinnovo garantito dopo la revoca o la scadenza definitiva.

- `waiting_worker` indica che la cartella non contiene ancora lo stato del connettore.
- `waiting_selection` richiede di confermare le forniture.
- `stale` indica che mancano aggiornamenti da più di 45 minuti. Controlla il processo e il collegamento alla cartella.
- `auth_required` genera una notifica persistente. Ripeti il login dal connettore. La notifica scompare dopo una sincronizzazione riuscita.
- `error` indica un problema con il trasporto, il documento o la selezione. I dettagli sensibili non vengono registrati.

## Autorizzazione delegata futura

L’utente avvia il collegamento da Home Assistant e completa personalmente l’accesso e l’eventuale CAPTCHA nel proprio browser. L’integrazione deve ricevere dal flusso di autorizzazione MyAQP quanto serve per creare una sessione dedicata. Home Assistant esegue poi le richieste HTTP in autonomia. Alla scadenza, se manca un rinnovo supportato, richiede un nuovo accesso nel browser dell’utente.

Il passaggio dell’autorizzazione dal browser a Home Assistant resta da verificare. Il solo evento frontdoor nel HAR non dimostra che MyAQP consenta di delegare la sessione. Il file HAR serve soltanto per la diagnostica locale. Evita di trasferire profili, cookie o token del browser.

## Diagnostica HTTP dopo accesso interattivo

Le catture del 18 dicembre 2026 mostrano il controllo Apex `isUserLoggedIn` (risposta booleana), una pagina Frontdoor che imposta i cookie e naviga verso la home, e un token CSRF inizializzato dal runtime della pagina. Il nuovo metodo `Access.check_authenticated()` usa il controllo Apex su una sessione già autorizzata; non autentica un nuovo account e non sostituisce la verifica dell'identità associata alla delega.

Il test locale opzionale avvia un browser temporaneo, richiede il login manuale nel portale ufficiale (inclusi eventuali controlli interattivi) e usa il client HTTP dello stesso contesto per verificare l'accesso, il timer e la lettura delle forniture. Non esporta lo stato del browser, non salva password, cookie, token o PDF, e non modifica il registro delle fatture. Non dimostra ancora una sessione HTTP indipendente o riutilizzabile dopo il riavvio di HA.

```bash
python -m pip install -r requirements-dev.txt playwright
python tools/aqp_http_probe.py --chromium "$(command -v google-chrome-beta)" --renew
```

Se non si usa Chrome di sistema, installare prima Chromium con `python -m playwright install chromium` e omettere `--chromium`. Aprire le forniture nel browser dopo il login. Il browser si chiude al termine della prova; per impostazione predefinita il rinnovo non viene richiesto, mentre `--renew` verifica esplicitamente anche quel passaggio. Un timer già al massimo può non mostrare un incremento misurabile.

Condividere solo il riepilogo JSON. Il valore `http_verificato_nel_contesto_browser` indica che la richiesta HTTP ha funzionato nel contesto autorizzato del browser, non che AQP consenta l'autenticazione diretta o la delega a Home Assistant. Il campo `sessione_indipendente` resta falso. Se il flusso richiede un controllo interattivo, completarlo nel browser senza tentare di aggirarlo.

### Esperimento locale con aiohttp (opzionale)

Con `--independent` il test usa una sessione appena aperta dall'utente nel browser temporaneo e prova il client aiohttp solo dopo aver chiuso il browser e Playwright. È una prova di compatibilità della sessione web, non una delega OAuth. Eseguirla soltanto sul proprio account e se il portale consente questo utilizzo.

```bash
python tools/aqp_http_probe.py --chromium "$(command -v google-chrome-beta)" --independent --renew
```

Il test confronta le forniture con la lettura effettuata nel browser, limita la sessione al dominio HTTPS MyAQP e ai percorsi dei cookie originali, non segue redirect e non riprova il login se respinto. Lo stato temporaneo rimane nella memoria del processo locale: nessun HAR, esportazione su file, profilo persistente, credenziale salvata o trasferimento a Home Assistant. Il comportamento predefinito senza il flag non cambia. Non si aggiunge alcuna integrazione al coordinatore.

`http_verificato_con_aiohttp` con `sessione_indipendente: true`, `browser_chiuso: true` e `stesse_forniture: true` indica compatibilità tecnica per la durata del test, non autorizzazione ufficiale né persistenza a lungo termine. Condividere solo il JSON diagnostico. Un rifiuto interrompe l'esperimento senza tentativi di aggiramento.

### PDF e persistenza tra processi (prova locale opzionale)

Il nuovo flag `--pdf` richiede di aprire manualmente lo storico di un contratto e richiedere una sola fattura nel browser. Il client aiohttp controlla poi le stesse forniture, rilegge lo storico, confronta i parametri della fattura con la riga osservata e valida il PDF in memoria con il parser esistente (numero e contratto). Non importa né salva il PDF.

Per verificare entrambe le operazioni tra due processi distinti:

```bash
python -m pip install -r requirements-dev.txt playwright
python tools/aqp_http_probe.py --chromium "$(command -v google-chrome-beta)" \
  --independent --pdf --save-state "$HOME/.aqp-probe-state.enc"
python tools/aqp_http_probe.py --resume-state "$HOME/.aqp-probe-state.enc" --renew
```

La prima esecuzione richiede l'accesso manuale e una passphrase locale distinta dalla password MyAQP (almeno 12 caratteri). Il file monouso contiene soltanto lo stato necessario al test, cifrato con Fernet e chiave derivata tramite scrypt; non contiene la password MyAQP. Viene creato con permessi 0600, senza sovrascrivere file esistenti, e deve rimanere sullo stesso computer fuori dal repository. La scadenza è limitata al timer osservato e a due ore. La seconda esecuzione decifra e consuma il file prima di effettuare richieste HTTP, senza avviare alcun browser. In caso di passphrase errata il file non viene consumato; se scaduto, annullato o abbandonato va eliminato manualmente. Non condividere il file o la passphrase.

Il risultato atteso è `http_verificato_con_aiohttp`, `pdf_verificati: 1`, `persistenza: verificata_tra_processi`. Anche il rinnovo deve essere confermato per superare la prova con `--renew`. La prova non è uno store di produzione, non dimostra la persistenza dopo un riavvio HA, non garantisce accesso oltre il timeout e non autorizza il trasferimento della sessione a un'altra macchina. Eseguire esclusivamente sul proprio account e se il portale consente il riutilizzo della sessione.

### Risultato della prova tra processi (18 dicembre 2026)

La prima esecuzione ha restituito `stato_cifrato_pronto`, la seconda `http_verificato_con_aiohttp` e `persistenza: verificata_tra_processi`. Dopo la terminazione del processo originale, il ripristino locale ha confermato autenticazione, identità delle due forniture, 37 righe dello storico e un PDF validato. Il timer è passato da 7133 a 7200 secondi, confermati dalla lettura successiva.

Il risultato verifica la persistenza locale a breve termine e il percorso di lettura completo senza browser dopo l'autenticazione. Rimangono non verificati il ripristino su HA, la durata assoluta della sessione, la gestione delle rotazioni nel tempo e l'autorizzazione ufficiale a questo utilizzo. Lo store diagnostico rimane monouso e non viene attivato in produzione.

### Risultato dell'esperimento aiohttp

Il test locale del 18 dicembre 2026 con `--independent --renew` ha restituito `http_verificato_con_aiohttp`, con browser chiuso, controllo autenticazione positivo e corrispondenza delle due forniture. Il timer residuo è passato da 7196 a 7200 secondi, confermati dalla lettura successiva. Questo dimostra la compatibilità tecnica della sessione web con aiohttp sullo stesso computer dopo la chiusura del browser.

Non dimostra il supporto ufficiale alla delega, la persistenza dopo il riavvio del processo, la durata assoluta della sessione o la compatibilità su un altro dispositivo. Il test indipendente non ha scaricato PDF, non ha conservato credenziali su disco e non ha modificato Home Assistant. Il recupero end-to-end del PDF è stato verificato separatamente nel browser.

### Risultato sul servizio reale

Il test interattivo del 18 dicembre 2026 ha confermato il controllo di accesso, la lettura delle forniture e il rinnovo del timer mediante il client HTTP del contesto browser. Il timer è passato da 7197 a 7200 secondi e il controllo successivo ha confermato 7200 secondi. Nessun identificativo o dato di autenticazione è necessario per documentare il risultato.

Il collegamento indipendente resta distinto dal test appena superato. Il portale pubblico mostra reCAPTCHA e non è stata individuata documentazione pubblica MyAQP per autorizzare applicazioni esterne. Salesforce documenta un [flusso OAuth per applicazioni esterne](https://help.salesforce.com/s/articleView?id=xcloud.remoteaccess_oauth_web_server_flow.htm&language=en_US&type=5), che presuppone una configurazione applicativa lato fornitore; non è prova che MyAQP lo abbia abilitato. Non riutilizzare l'autorizzazione web come se fosse una delega OAuth.

Per la sola persistenza del browser esiste già il test storico `tools/aqp_sessione.py --test-sessione`, che confronta una riapertura visibile e una senza finestra usando lo stesso profilo locale dedicato. Non dimostra la persistenza di un client aiohttp e non richiede un nuovo login durante le riaperture.

### Riapertura del profilo locale (18 dicembre 2026)

Il test `--test-sessione` è riuscito nelle tre fasi: accesso iniziale con verifyRecaptcha e loginUser, riapertura visibile senza nuovo accesso e riapertura headless senza nuovo accesso. Entrambe le riaperture hanno restituito `stesse_forniture` (due forniture), senza errori di rete osservati. Il profilo dedicato è rimasto sul computer dell'utente.

Il risultato dimostra la persistenza a breve termine della sessione nel medesimo profilo browser, non la sua durata oltre il timeout, la persistenza dopo un riavvio di Home Assistant o l'autorizzazione di un client HTTP indipendente. Non è stato scaricato alcun PDF durante questa prova. Il percorso browser resta un'opzione separata dal client HTTP nativo.

### Verifica end-to-end del percorso browser

Il test `--test-sync` del 18 dicembre 2026 ha restituito `pdf_verificato_senza_login`: getCustomerContractsList, getEstrattoConto e createRequestGetDocumentoFattura hanno risposto con HTTP 200, con due forniture e 37 righe di storico. Il confronto delle forniture e delle righe prima e dopo la riapertura ha avuto successo; la fattura verificata corrispondeva alla riga selezionata. Una sola richiesta PDF, nessun errore PDF. Il campo file_browser nullo è compatibile con la validazione della risposta Apex, senza download tradizionale.

Questa prova verifica il percorso browser fino a un PDF, non l'importazione nel registro HA, non 37 PDF e non una sessione aiohttp indipendente. Non sono stati aggiunti scheduler o credenziali.

## Verifica delle richieste

Usa un HAR recente con le risposte delle tre operazioni. Se manca, apri il [portale](https://my.aqp.it/) in Chrome e accedi personalmente. In DevTools apri Network, attiva Preserve log, svuota la lista, ricarica le forniture, apri lo storico di un contratto e scarica una sola fattura. Esporta il HAR con contenuti nella versione sanitizzata. Anche questa può includere dati personali e PDF. Conservala fuori dal repository, evita di condividerla ed eliminala dopo il controllo.

Dalla radice del progetto, con le dipendenze di requirements-dev.txt installate, esegui

```bash
python tools/aqp_sync.py check --har "$HOME/myaqp.har"
```

Per confrontare la fornitura con una precedente configurazione aggiungi `--config "$HOME/myaqp-chrome-test/aqp-verified.json"`. Vengono confrontate le impronte del contratto e della fattura. La vecchia lista delle fatture già considerate può includere documenti esclusi durante la configurazione iniziale.

Il controllo sceglie a ritroso la sequenza che termina con l’ultima richiesta PDF. Per selezionare tre posizioni specifiche usa ad esempio `--indici 109 116 143` contando da 1 nel HAR. Il limite è 250 MB.

- `sequenza_incompleta` indica che mancano richieste riconoscibili.
- `fornitura_diversa` indica che la fornitura nel HAR e quella configurata non coincidono.
- `verifica_incompleta` richiede di controllare la fase, gli stati HTTP, i campi diversi e la presenza delle risposte.
- `http_verificato_su_har` conferma che il client ha ricostruito i campi previsti di getCustomerContractsList, getEstrattoConto e createRequestGetDocumentoFattura e che il PDF coincide con contratto e numero. Controlla separatamente percorso, query e campi extra. Gli asterischi mascherano segmenti sconosciuti. Un HAR sanitizzato può omettere intestazioni presenti nella richiesta reale.

Il controllo funziona offline, senza usare cookie o token per connettersi. Non modifica la configurazione e non deposita documenti. Il client di rete richiede ancora una sessione autorizzata fornita dal chiamante. Il rinnovo, il percorso reale e l’importazione periodica in Home Assistant restano da verificare sul servizio.

Aggiungi `--trasporto` a `check` per ottenere un riepilogo compatto delle tre richieste selezionate. Mostra nomi consentiti di parametri e intestazioni, tipi dei campi extra e presenza del tipo MIME JSON. La lingua è limitata a un elenco fisso di codici italiani e inglesi. Il controllo mostra anche il valore booleano di `htmlEncode`. Gli altri valori restano locali e i nomi sconosciuti diventano `*`. Il confronto controlla se la query corrisponde esattamente a quella predefinita del client con `language=it`, `asGuest=false` e `htmlEncode=false`, senza considerare l’ordine. `residui` classifica i parametri aggiuntivi, inclusi quelli derivati dal metodo. Il client invia `namespace` come stringa vuota nelle tre operazioni. La presenza di un campo nella cattura non dimostra che il server lo richieda.

## Rinnovo della sessione delegata

Il trasporto accetta una `DelegatedSession` da un gestore di autorizzazione esterno. Il gestore deve restituire una sessione HTTP dedicata, una chiave stabile dell’account autorizzato e una scadenza Unix in secondi. Il gestore resta responsabile del consenso, dello scambio del codice e della conservazione e rotazione delle credenziali. Il collegamento MyAQP reale è ancora in attesa di conferma da AQP.

- Alla prima lettura entro 30 secondi dalla scadenza, oppure dopo un HTTP 401, il client chiama il gestore di rinnovo al massimo una volta per lettura. Le richieste simultanee condividono la sessione rinnovata.
- Una revoca deve essere segnalata dal gestore con `ReauthenticationRequired`. Una sessione sostitutiva scaduta, priva di identità o associata a un altro account interrompe le richieste. Il coordinatore richiede una nuova autorizzazione.
- Gli errori di rete sono temporanei. Al controllo successivo il gestore deve rileggere lo stato corrente della delega.
- Il client non interpreta il passaggio Salesforce Frontdoor come consenso OAuth. Prima di attivare il collegamento servono informazioni sulla registrazione dell’app, sugli indirizzi di ritorno, sui permessi di sola lettura, sul rinnovo e sulle API effettivamente abilitate alla delega.

## Timer della sessione web (verifica sperimentale)

Il 18 dicembre 2026, in una sessione MyAQP già autenticata nel browser, tre richieste consecutive al `SessionTimeServlet` hanno restituito i valori `sr` 7160, 7200 (richiesta esplicita di rinnovo) e 7199 secondi. Il corpo è JSON preceduto da `while(1);`. Questo dimostra il rinnovo del timer nel browser, non la delegabilità della sessione né una durata assoluta illimitata.

Per le integrazioni con delega il trasporto prevede l'opzione interna `Access(..., session_maintenance=True)`, disabilitata per impostazione predefinita. Il gestore di autorizzazione può abilitarla **solo** per una sessione dedicata già autorizzata e se AQP consente questo uso. Non importa cookie, token o profili del browser e non crea una nuova autorizzazione.

- Al primo accesso e poi al massimo ogni 15 minuti durante le letture, controlla il timer residuo. Se positivo e non superiore a 3600 secondi, richiede il rinnovo sulla stessa sessione e lo conferma con un secondo controllo.
- Non rinnova una sessione scaduta o rifiutata, non segue redirect e non estende la scadenza della delega. La sostituzione di una delega resta responsabilità del gestore esterno.
- Non aggiunge un scheduler o richieste in background. La manutenzione avviene soltanto durante le letture autorizzate. Gli errori e le revoche sono trattati dal coordinatore esistente.
- I test offline simulano il timer. Il test reale ha confermato il percorso HTTP locale a breve termine. Il ripristino di una delega sul Raspberry resta da verificare.

## Comportamento del coordinatore

Per una sorgente MyAQP già associata, la perdita dell’autorizzazione sospende le letture e genera una notifica persistente per account. Una nuova scansione senza sessione non ripete l’avviso. Un errore temporaneo di rete conserva il client.

Quando il gestore fornisce un nuovo client autorizzato per lo stesso account, le forniture precedenti sono solo suggerimenti. Il coordinatore mantiene lo storico e l’ultima sincronizzazione riuscita. Prima di riprendere richiede di confermare le forniture disponibili dopo la nuova lettura, inclusi i contratti con stato sconosciuto. La conferma o la disattivazione esplicita rimuove l’avviso.

Il test locale in `tests/test_aqp_coordinator.py` simula il passaggio al nuovo client. Non esiste ancora un flusso funzionante di collegamento dal browser MyAQP a Home Assistant.
