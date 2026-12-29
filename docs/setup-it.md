# Configurare Utility Bills 1.0.0

## Impostazioni in cinque sezioni

Al primo avvio puoi indicare un immobile. In **Configura** trovi le seguenti sezioni.

- **Immobili** gestisce case e appartamenti. Dopo aver aggiunto un immobile puoi collegare una fonte oppure associare un contratto.
- **Forniture e quote** serve per le utenze via email e le ripartizioni. Con un solo immobile attivo le nuove forniture sono inizialmente a suo carico senza rimborso. Per configurare un rimborso modifica la fornitura. Per più immobili indica il soggetto che rimborsa e seleziona chi sostiene la spesa residua. Per quote personalizzate usa le regole della scheda.
- **Connessioni** permette di scegliere WINDTRE, Edison, MyAQP o email. Per Edison seleziona i contratti rilevati dal portale. Per MyAQP registra il numero di contratto e poi collega la sessione. Controlla il primo esito nella scheda Bollette.
- **Archivio e Google Drive** mostra il collegamento facoltativo. Le destinazioni si scelgono dalla scheda Bollette.
- **Impostazioni avanzate** raccoglie diagnostica, vecchi connettori e profilo entità. Prima di applicare il profilo essenziale a un registro esistente controlla i riferimenti in plance e automazioni. Disattiva il profilo e conferma per riabilitare le entità gestite dall'integrazione.

La scheda nasconde l'inserimento manuale salvo abilitazione esplicita di `allow_manual: true`. La correzione dei documenti da verificare resta disponibile.

## Registro e dashboard

1. Installa questa versione da HACS come repository personalizzato di tipo **Integrazione**, oppure copia la cartella `custom_components/utility_bills` del ramo desiderato nella directory `custom_components` di Home Assistant. Riavvia Home Assistant. Per un aggiornamento, effettua prima un backup che comprenda la configurazione e gli originali.
2. Apri **Impostazioni → Dispositivi e servizi → Aggiungi integrazione → Utility Bills** e crea il registro locale. Se Utility Bills è già presente, mantieni la configurazione esistente. Il dominio `utility_bills` e gli identificativi delle entità restano invariati.
3. In **Impostazioni → Plance → Risorse** aggiungi o aggiorna il modulo JavaScript `/utility_bills_static/utility-bills-card.js?v=1.1.0`. La voce Risorse può richiedere la modalità avanzata del profilo.
4. Aggiungi alla plancia una scheda manuale. Un amministratore può gestire il registro e scaricare i PDF originali.

```yaml
type: custom:utility-bills-card
title: Bollette
```

Per una seconda vista dedicata all'appartamento fittato, usa la stessa scheda con `property_id` impostato all'ID dell'immobile. Trovi gli ID negli attributi del sensore degli immobili. Entrambe le schede leggono lo stesso registro.

## Appartamenti, forniture e riparti

In **Utility Bills → Configura** aggiungi gli immobili, ad esempio “Casa” e “Appartamento fittato”. Crea una fornitura per ciascun contratto individuale, anche quando il fornitore e il tipo coincidono. Inserisci il POD per la luce, il PDR per il gas o il numero di contratto AQP per l'acqua. Puoi inserire un codice personalizzato per altri tipi di utenza. Attiva le forniture che devono essere associate automaticamente.

Per l'acqua condominiale crea **una sola fornitura**. Dalla scheda scegli **Riparti e Google Drive → Regole di riparto**, seleziona la fornitura e gli immobili, specifica la decorrenza e salva. La percentuale recuperabile si applica al costo del singolo immobile. Con una bolletta di 123,45 € puoi ottenere questo risultato.

| Immobile | Quota di costo | Costo attribuito | Percentuale da recuperare | Da rimborsare |
| --- | ---: | ---: | ---: | ---: |
| Casa | 60% | 74,07 € | 0% | 0,00 € |
| Appartamento fittato | 40% | 49,38 € | 100% | 49,38 € |

Sono disponibili parti uguali, percentuali e millesimi. Se gestisci soltanto 350 millesimi di un condominio, inserisci le quote degli appartamenti e attiva **Attribuisci il residuo a unità esterne**. Il totale globale comprende il documento intero e la scheda mostra anche la quota degli immobili gestiti. Una bolletta che attraversa due decorrenze resta in verifica finché scegli il suo riparto. Per correggere una singola fattura in verifica, apri **Riparto della bolletta**. Le regole di fornitura successive si applicano ai nuovi inserimenti.

## WINDTRE tramite email

1. In **Forniture e quote** controlla che siano attive le forniture da seguire. Usa il POD per la luce e il PDR per il gas. Mantieni i contratti già registrati.
2. Al primo avvio scegli **Email · IMAP**. Per un registro esistente apri **Configura → Connessioni → Aggiungi sorgente email**. Se la casella è già collegata, verifica che la cartella scelta riceva i messaggi originali con i PDF allegati.
3. Per sospendere il portale apri **Configura → Connessioni → Gestisci collegamenti**, scegli il profilo WINDTRE e poi **Sospendi o riattiva**. Disattiva solo il collegamento al portale. Le forniture, lo storico e i PDF restano disponibili.
4. Nella scheda WINDTRE puoi vedere **Portale in pausa** e l'esito del controllo delle caselle attive. Il controllo IMAP avviene ogni 15 minuti. **Sincronizzato** indica che la casella è stata controllata. Per confermare la ricezione di una nuova fattura, verifica il numero e il PDF nello storico della fornitura.

### Portale WINDTRE sperimentale e secondo profilo

Il portale può richiedere una verifica interattiva che impedisce il rinnovo automatico. Se vuoi provarlo, in **Configura → Connessioni → WINDTRE · Portale HTTP sperimentale** segui le indicazioni sui campi riservati. Con un profilo già presente scegli **Aggiungi profilo** e assegna un nome riconoscibile. Accedi con il secondo account nel browser e compila il modulo in Home Assistant. Conserva token e autorizzazioni fuori da chat, schermate e log. Il rinnovo OAuth è sperimentale. La posta rimane indipendente.

Dopo il collegamento seleziona le forniture rilevate. Un POD o PDR associato a un altro profilo viene escluso. Per ciascuna nuova fornitura scegli l’immobile e poi controlla **Forniture e quote** per eventuali rimborsi. Per aggiornare l’accesso seleziona il profilo esistente. Per sospendere o scollegare un profilo usa **Gestisci collegamenti**. Lo storico resta disponibile.

## Resoconto e stime

Seleziona un immobile e apri **Resoconto**. Filtra per mese di emissione o lascia tutti i mesi. Sono incluse le quote approvate ancora da rimborsare. WhatsApp apre solo il testo. Su dispositivi compatibili **Prepara PDF** rende disponibile la condivisione manuale dei documenti. Verifica gli allegati prima di condividerli. Per Drive scegli il criterio di rimborso dell’immobile. Solo i documenti abilitati vengono spostati dopo il saldo completo.

Per le proiezioni un amministratore associa tramite WebSocket `utility_bills/forecast_meter` i campi `supply` e `entity` al sensore mensile della scheda (kWh o Smc, azzeramento a inizio mese). Una stringa vuota per entity rimuove il collegamento. Il primo mese è provvisorio. La proiezione usa il ritmo medio dopo sette giorni, fino a dodici mesi di storico e una regressione lineare con almeno tre mesi comparabili. Se i coefficienti non sono plausibili usa la media lorda. Dal mese successivo conserva una previsione dal giorno 15 per confrontarla con la bolletta approvata. Conserva fino a 24 previsioni.

## Inserimento e controllo automatico

- **Nuova fattura** permette di scegliere una fornitura già configurata o compilare i campi. Inserisci l'importo del documento e, se diverso, quello da pagare al fornitore. Il PDF è facoltativo. Puoi allegarlo in seguito dalla fattura. Un layout AQP riconosciuto precompila i dati.
- **Cartella di ingresso PDF** si attiva nelle opzioni. Copia i file completati nella directory indicata, sotto `utility_bills_inbox/<entry_id>/`. Per trasferimenti da un altro processo, scrivi prima un file temporaneo e rinominalo con estensione `.pdf` a copia terminata.
- **Sorgente email** permette di aggiungere caselle IMAP indipendenti. Scegli una cartella dedicata alle fatture e la data di inizio. Su Gmail puoi usare un'etichetta come `Bollette`, la verifica in due passaggi e una password per le app. Il lettore WINDTRE usa il riepilogo Luce/Gas del messaggio e conserva il PDF. AQP può essere letto direttamente dal PDF.
- La casella email viene controllata ogni 15 minuti. I portali nativi controllano le bollette ogni 24 ore dal tentativo precedente. Per MyAQP la manutenzione facoltativa della sessione rimane separata. **Controlla ora** avvia una sincronizzazione. **Riprova errori** rimette in coda i documenti da esaminare. Se un PDF ha un formato sconosciuto o dati discordanti, puoi scaricarlo e completare la registrazione da **Documenti da verificare**. La stessa bolletta identificata da più fonti conserva un'unica voce e la provenienza.

In **Da verificare** controlla importo, periodo e riparto, poi premi **Approva**. Da quel momento la spesa entra nei conteggi globali e per appartamento. **Pagamento al fornitore** registra il totale effettivamente versato. **Registra rimborso** registra quanto ricevuto per l'appartamento selezionato. Un pagamento parziale lascia aperto il saldo. Per ridurre un importo registrato inserisci una nota. Una ricevuta già archiviata può essere riaperta dalla vista Archiviate.

## Edison · Dove trovare i dati

Apri **Impostazioni → Dispositivi e servizi → Utility Bills → Configura → Connessioni → Edison · Luce e gas**. Per un account già collegato scegli **Aggiorna le credenziali**. Conserva la data di inizio desiderata e controlla le forniture prima di confermare.

1. Prima di accedere alla tua area clienti Edison in Chrome, premi **F12** e apri **Network (Rete) → All (Tutte)**. Attiva **Preserve log** per conservare le richieste durante i reindirizzamenti.
2. Accedi normalmente. Filtra per `login` e apri **/ping/clienti/v1/login → Response (Risposta)**. Il pannello Payload del login contiene informazioni sensibili e non serve per questo passaggio.
3. Copia in Home Assistant i singoli valori della tabella, senza virgolette. Se è già avvenuto un rinnovo, usa entrambi i token della risposta riuscita più recente a `/ping/as/token`.

| Campo | Valore da usare |
| --- | --- |
| Access token | `access_token` senza prefisso `Bearer`. |
| Refresh token | `refresh_token` della stessa risposta. |
| OAuth client ID | Lascia vuoto. Se il token Edison contiene `client_id`, Utility Bills lo legge localmente. Se il modulo lo richiede, usa **/ping/as/token → Payload → Form Data → client_id** al successivo rinnovo. Evita `companyId`, `flowId` e `sessionToken`. |
| Rinnovo automatico tramite il portale Edison | Attiva per i token ottenuti con questa procedura. Usa un solo dispositivo per il rinnovo. |

Con il solo access token il collegamento dura fino alla scadenza. La scelta delle forniture conferma che il portale ha accettato l'accesso. Il rinnovo si verifica alla prima sostituzione del token. Dopo il salvataggio, usa **Controlla ora** per verificare anche la sincronizzazione delle fatture.

Inserisci i valori solo nella tua istanza Home Assistant tramite una connessione sicura. Evita di condividere richieste, risposte, screenshot o file HAR. Non usare servizi esterni per decodificare i token. Cancella il registro di rete e disattiva **Preserve log** al termine.

## Google Drive

1. In un progetto Google Cloud abilita **Google Drive API** e **Google Picker API**. Configura la schermata di consenso OAuth e gli utenti di prova, se usi la modalità Testing. Crea un client OAuth di tipo **Web application**. Con My Home Assistant attivo, registra il redirect `https://my.home-assistant.io/redirect/oauth`. Se usi un redirect locale, copia esattamente l'indirizzo mostrato da Home Assistant.
2. Nello stesso progetto crea la chiave API per Google Picker e annota il **numero del progetto**. Per la restrizione Web della chiave, includi l'origine HTTPS da cui apri Home Assistant e `https://docs.google.com/*`. Limita la chiave alla Google Picker API. [Guida ufficiale di Google Picker](https://developers.google.com/workspace/drive/picker/guides/web-picker)
3. In **Impostazioni → Dispositivi e servizi → ⋮ → Credenziali applicazione** aggiungi una credenziale per Utility Bills con client ID e client secret. Aggiungi **Utility Bills** una seconda volta per collegare Google Drive. Inserisci numero del progetto e chiave Picker, poi autorizza l'accesso Google con il tuo account. L'integrazione richiede lo scope `drive.file`. [Credenziali applicazione in Home Assistant](https://www.home-assistant.io/integrations/application_credentials/)
4. In **Dispositivi e servizi → Utility Bills**, apri il menu della voce **Utility Bills · Google Drive** e scegli **Riconfigura**. Sul sito Google seleziona le due cartelle e conferma l’accesso. Nella scheda **Riparti e Google Drive → Google Drive**, scegli la destinazione predefinita oppure una fornitura e seleziona per nome le due cartelle nei campi Nuove e Pagate. Se sono autorizzate anche le cartelle superiori, l’elenco mostra il percorso disponibile. Salva.
5. Con **Fornitore saldato**, un nuovo originale entra in Nuove. Il saldo completo lo sposta in Pagate mantenendo lo stesso ID Drive. Se registri una rettifica che riapre il saldo, ritorna in Nuove. Puoi scegliere come criterio il rimborso completo di tutte le quote recuperabili. **Includi le bollette già presenti** richiede conferma ed estende la destinazione allo storico interessato.

La scheda indica se un originale attende il PDF, è sincronizzato o ha riscontrato un errore. Un problema Drive lascia disponibile la contabilità locale. I tentativi successivi riutilizzano l'ID del file prenotato. Se il file remoto è stato modificato o cestinato, il dettaglio mostra l'errore per consentire il ripristino dell'originale.

Per un archivio di un appartamento, scegli la fornitura e **Quota rimborsata** con il nome dell’appartamento. Imposta come destinazioni le cartelle degli stati (per esempio `non_pagate` e `pagate`). All’interno di ciascuna il sistema cerca il tipo di utenza e l’anno di fine del periodo di competenza. Un rimborso parziale mantiene il PDF in `non_pagate`. Autorizza una volta le sottocartelle già esistenti da riutilizzare. Durante l’esportazione Utility Bills crea automaticamente le cartelle di tipo e anno mancanti sotto la destinazione autorizzata. Con il permesso `drive.file`, una sottocartella creata manualmente e mai autorizzata può risultare invisibile e dare luogo a un omonimo. Se ci sono più corrispondenze visibili il sistema chiede una verifica.

## MyAQP sperimentale

Apri **Configura → Connessioni → MyAQP** e segui la [guida al portale diretto](aqp-diretto.md). Se usi ancora il [connettore locale](aqp-sessione.md), lascialo attivo sul computer di accesso per consegnare i PDF tramite la cartella privata `aqp_http`.

## Automazioni e migrazione

I servizi amministrativi `utility_bills.sync` e `utility_bills.retry_failed` accettano un ID sorgente facoltativo. `utility_bills.review_bill`, `utility_bills.set_reimbursement` e `utility_bills.set_supplier_payment` permettono di gestire il ciclo di una fattura. In caso di più quote recuperabili, indica `property_id` per il rimborso. Gli importi dei servizi sono in euro.

Home Assistant conserva i PDF in `utility_bills_documents/<entry_id>/`. Al primo aggiornamento salva una copia privata del registro precedente in `.storage/utility_bills.<entry_id>.pre_040`. Chiavi delle fatture, associazioni, quote e rimborsi esistenti, PDF originali e cursori delle sorgenti vengono conservati. Lo stato storico del pagamento al fornitore parte da “Sconosciuto”. Per confrontare i totali con la 0.3.3, considera separatamente la spesa approvata e quella ancora in verifica. Per tornare a un backup precedente ripristina insieme versione, registro e documenti della stessa data.

## Appartamenti e resoconti
La card apre **Da rimborsare**. **Da verificare** mostra le bollette in attesa di approvazione, **Storico** include anche le archiviate. In **Impostazioni** scegli il contatto WhatsApp per appartamento e le destinazioni Drive. Una destinazione specifica della fornitura prevale su quella dell’appartamento principale della bolletta, seguita dalla predefinita globale. Le cartelle già configurate per fornitura sono conservate.
L’azione amministrativa `utility_bills.get_statement` accetta `property_id` e restituisce `count`, `total_cents`, `items` e `message`. In uno script Home Assistant usa `response_variable` per utilizzare il risultato. Il pulsante WhatsApp prepara il messaggio. Per inviare una notifica direttamente a un dispositivo configura il nome del servizio mobile nell’editor della card.

## Plancia e collegamenti

Usa una sola risorsa JavaScript di tipo modulo, `/utility_bills_static/utility-bills-card.js?v=1.1.0`. Aggiorna la risorsa esistente e ricarica la pagina. Le card richiedono un amministratore. Seleziona un immobile o una fornitura nell'editor visivo.

| Card | Uso |
| --- | --- |
| utility-bills-card | Registro, resoconto e rimborsi. Per lo storico usa `initial_status: all`. |
| utility-supply-card | Ultima fattura, confronto in euro con la precedente, PDF e storico. |
| utility-property-card | Spese e rimborsi. Usa `details: false` se il registro è già nella vista. |
| utility-statistics-card | Seleziona anno, mese, grafico e raggruppamento. La competenza ripartisce per giorni inclusivi, con arrotondamento cumulativo. Se manca il periodo usa l'emissione. I consumi sono dell'intera fornitura. I prezzi medi dividono la spesa selezionata per i consumi documentati. |
| utility-estimate-card | Associa un sensore di prelievo mensile, azzerato a inizio mese. Il costo medio delle ultime 12 fatture disponibili include spese fisse. Senza associazione al registro la stima riguarda solo i consumi misurati. |
| utility-connections-card | Stato e aggiornamento per singola fonte. |

In Configura → Connessioni → Gestisci collegamenti puoi sospendere o ricollegare una fonte. In MyAQP puoi aggiungere un altro account dopo aver configurato il primo. Ogni fornitura può appartenere a un solo account MyAQP nativo. Le sessioni restano separate. Un avviso in Riparazioni segnala quando occorre rientrare nel portale. Non inserire mai credenziali nella plancia.

### Novità della plancia 1.1

Consulta la [guida alle card e agli esempi YAML](dashboard.md) per generare automaticamente le viste degli immobili e delle forniture, scegliere indicatori, colori, filtri, grafici e configurazione separata. Il registro e le sessioni dei portali non cambiano.
