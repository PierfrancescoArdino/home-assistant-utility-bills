# Installazione e configurazione (IT)

## 1. Gmail

Attivare la verifica in due passaggi e creare una password per app da https://myaccount.google.com/apppasswords. Non inserire la password in chat, nel repository, in un ticket o in uno screenshot.

Creare l'etichetta `Bollette`. Nelle impostazioni Gmail → Filtri e indirizzi bloccati → Crea un nuovo filtro, usare tre filtri separati. Esempi di query per il campo "Contiene le parole":

- `subject:"La tua bolletta Luce" "INDIRIZZO_FORNITURA_LUCE" has:attachment filename:pdf`
- `subject:"La tua bolletta Gas" "INDIRIZZO_FORNITURA_GAS" has:attachment filename:pdf`
- `{subject:"MyAQP - Fattura Online" subject:"AQP Facile - Fattura Online"} "NUMERO_CONTRATTO" has:attachment filename:pdf`

Sostituire i segnaposto con i dati propri e, se possibile, aggiungere il mittente esatto verificato in una fattura originale. Verificare i risultati prima di creare il filtro; selezionare "Applica l'etichetta: Bollette" e "Applica il filtro anche alle conversazioni corrispondenti". Non archiviare, cancellare o segnare come lette le email. Non includere OTP, solleciti o forniture estranee. Il connettore Gmail eventualmente usato per il backfill delle etichette non crea i filtri persistenti.

Per Edison attendere una fattura reale e il relativo parser prima di aggiungere il filtro. Verificare che l'etichetta sia visibile via IMAP, se l'interfaccia Gmail presenta questa impostazione.

## 2. Home Assistant

La versione di sviluppo è distribuita come repository personalizzato, non ancora come release stabile nel catalogo.
1. Marketplace (HACS nelle versioni precedenti): aggiungere il repository `PierfrancescoArdino/home-assistant-utility-bills`, categoria Integration.
2. Scaricare `main` e riavviare Home Assistant dopo la validazione della configurazione.
3. Impostazioni → Dispositivi e servizi → Aggiungi integrazione → Utility Bills.
4. Inserire indirizzo Gmail, password per app, etichetta Bollette, data iniziale di ricezione delle email e percentuali per fornitura (default: luce 100%, gas 100%, acqua 50%, condominio 50%). La data iniziale non è la data di competenza della fattura: controllare gli eventuali periodi a cavallo dell'inizio della locazione.

Le credenziali rimangono nella configurazione locale di Home Assistant: proteggere la directory di configurazione e i backup. Per minimizzare l'accesso alla posta si può usare una casella dedicata alle sole fatture.

## 3. Collaudo

- Verificare i sensori Invoice count, Review count, Pending review, Outstanding, Reimbursed, Import errors.
- Le fatture importate sono tutte inizialmente da verificare. Outstanding deve essere zero finché non vengono approvate.
- Confrontare importo, scadenza, periodo, numero fattura e quota con i PDF originali. Controllare anche conguagli, note di credito, morosità pregresse ed eventuali componenti non a carico dell'inquilino; non approvare automaticamente.
- Verificare che un secondo sync non crei duplicati. L'importazione legge al massimo 25 messaggi per ciclo.
- Approvare una fattura con utility_bills.review_bill. Registrare il totale già rimborsato con utility_bills.set_reimbursement, non il singolo versamento incrementale.
- Verificare persistenza dopo riavvio e comportamento con credenziali errate, messaggi non supportati e assenza di rete.
- Non rimuovere l'integrazione precedente finché il collaudo non è completato.

## 4. Limiti della v0.1.0

Parser Edison, dashboard dedicata, notifiche, esportazione, gestione di più immobili, riconfigurazione delle credenziali e interfaccia per tutto lo storico non sono ancora implementati. La verifica su un'istanza HA reale è un passaggio distinto dai test Python. I documenti e le credenziali reali non devono mai essere pubblicati.

Per aggiornare, usare il Marketplace, quindi riavviare se richiesto. Per un rollback conservare prima una copia della configurazione, dell'archivio privato e dei PDF (vedere README). Non cancellare l'entry per modificare una password: la versione iniziale non dispone di migrazione dell'archivio tra entry.

## Aggiornamento 0.1.1

Impostazioni → Dispositivi e servizi → Utility Bills → Configura: modificare la data iniziale di ricezione e le quote delle nuove fatture senza cancellare l'entry. Le quote già archiviate restano immutate. Il sensore Invoice count espone `import_since` e `mailbox_label`. Se il conteggio è zero e non vi sono errori, verificare data ed etichetta, estendere la data e avviare `utility_bills.sync`.

## Dashboard di esempio

Creare una dashboard riservata agli amministratori, con card Tile per i sei sensori dell'integrazione, azioni `utility_bills.sync` e `utility_bills.retry_failed`, e un registro Markdown basato sull'attributo `recent_invoices` del sensore Invoice count (ultime 25 fatture). Per approvare e registrare rimborsi usare le azioni documentate nel README. Una dashboard completa con controlli per singola fattura è ancora da implementare. Non esporre pubblicamente dati di fatturazione o PDF.

## Aggiornamento 0.1.2

Le vecchie fatture AQP possono arrivare come allegati `application/octet-stream` anziché `application/pdf`. Sono ora accettate se il nome termina in `.pdf` e i byte iniziali corrispondono alla firma PDF. Dopo aggiornamento e riavvio, eseguire `utility_bills.retry_failed` per riprovare gli import falliti; le fatture già archiviate non vengono duplicate.

## 0.2.0 — forniture configurabili

La configurazione iniziale richiede solo i dati della posta e la data di importazione. Da Utility Bills → Configura si accede a Impostazioni importazione, Aggiungi fornitura e Modifica o disattiva fornitura. Per ogni fornitura impostare nome, immobile (etichetta facoltativa), codice fornitore, tipo, identificativo esatto, percentuale da 0 a 100 (due decimali, es. 50.25) e stato attivo. Non occorre modificare YAML o codice per aggiungere altre utenze. I parser attuali riconoscono windtre/electricity (POD), windtre/gas (PDR) e aqp/water (contratto). Edison richiede ancora il parser.

### Migrazione

Prima dell'aggiornamento annotare conteggi e totali e predisporre un backup HA. La migrazione conserva ogni fattura, quota, stato, rimborso, PDF, UID già visto ed errore. Un'istantanea privata del registro precedente viene salvata automaticamente con suffisso .pre_020. Le forniture riconoscibili nei PDF storici diventano proposte inattive con identificativo e vecchia percentuale precompilati. Verificare e attivare ogni proposta. I vecchi campi rimangono internamente solo per compatibilità con il rollback, non sono più usati per le nuove fatture.

Un contratto non riconosciuto è da assegnare (non è una fattura gratuita); l'importo originale rimane disponibile e l'approvazione è bloccata finché non viene definita una quota. Una regola attiva assegna solo le nuove fatture e quelle in verifica ancora prive di quota. Le quote già calcolate non cambiano automaticamente. Disattivare una fornitura per archiviarla senza perdere lo storico.

Per correggere una quota o assegnare una fornitura usare utility_bills.set_invoice_share e utility_bills.assign_supply (vedere README); solo per fatture in verifica e non rimborsate. Il nuovo sensore Unassigned invoices conta le fatture senza quota; Supplies contiene l'elenco delle forniture e i loro ID interni, non i codici di contratto. Verificare invariati i conteggi e gli importi dopo la migrazione e dopo un secondo reload. Il registro completo interattivo, lo storico delle revisioni, le regole per data, la rimozione e Drive restano nella roadmap.

## 0.3.0 — card interattiva

1. Aggiornare dal Marketplace e riavviare HA. La migrazione salva una copia privata del registro con suffisso .pre_030; non cancellare la config entry.
2. In Impostazioni → Plance → Risorse aggiungere una risorsa di tipo modulo JavaScript con URL `/utility_bills_static/utility-bills-card.js?v=0.3.0`. Se necessario abilitare la modalità avanzata del profilo.
3. Aggiungere una card manuale `type: custom:utility-bills-card` in una dashboard riservata agli amministratori. La card usa il registro completo, con paginazione, ricerca, filtri per anno/fornitura/stato. Non richiede entity_id.
4. Espandere una fattura per vedere importo, quota, periodo, scadenza, PDF e cronologia. Controllare i dati prima di approvare o escludere. Per cambiare una quota già approvata occorre riaprire la verifica e non avere rimborsi registrati.
5. Il rimborso è il totale ricevuto per la fattura, non un nuovo versamento. La card registra la differenza, la data e una nota; per correggere in diminuzione la nota è obbligatoria. I rimborsi precedenti sono conservati come saldo storico senza data inventata.
6. Archiviare per nascondere una fattura elaborata senza alterare la contabilità. Rimuovere solo con conferma: il record resta ripristinabile e non sarà reimportato. Le fatture rimborsate non possono essere rimosse senza correggere il saldo; preferire l'archiviazione. Nessuna cancellazione automatica di email o documenti.
7. Nuova fattura: inserire i dati manualmente e allegare facoltativamente un PDF (massimo 5 MB). Il PDF non viene interpretato automaticamente. Scaricare i PDF già archiviati tramite la card. L'API è riservata agli amministratori; i PDF restano fuori da www.
8. Aggiornare la card dopo modifiche esterne con Aggiorna. Verificare che conteggi e importi siano invariati dopo l'upgrade, che il PDF sia accessibile e che una seconda sincronizzazione non crei duplicati. Testare le azioni contabili con dati sintetici o fatture che si intende effettivamente modificare.

Restano da implementare azioni massive, parsing automatico dei PDF caricati manualmente, cancellazione definitiva dei documenti, parser Edison e Google Drive.

## 0.3.1 — più email e immobili

Dopo aggiornamento e riavvio, in Utility Bills → Configura sono disponibili Aggiungi sorgente email, Modifica o disattiva sorgente email, Aggiungi immobile, Modifica immobile e le opzioni delle forniture. La casella precedente viene migrata automaticamente; non reinserire la password.

Per una seconda casella indicare un nome, server IMAP, porta TLS, utente, password dedicata, cartella e data di importazione. La connessione è validata prima di attivarla. Per Gmail usare la password per app e l'opzione di rimozione degli spazi; per altri gestori usare le credenziali IMAP compatibili senza alterarle. Non sono ancora supportati OAuth-only e STARTTLS. Per cambiare server, utente o cartella aggiungere una nuova sorgente e disattivare la precedente. Ogni casella ha UID e stato indipendenti; un errore in una sorgente non blocca le altre.

Creare gli immobili con il rispettivo nome. Modificare le forniture e selezionare l'immobile. Spuntare "Associa anche le fatture storiche senza immobile" per collegare lo storico della fornitura, incluse le fatture rimosse, senza modificare importi, quote o rimborsi. I documenti con immobile già assegnato non vengono spostati automaticamente. Una fornitura può ricevere fatture da più caselle; una casella può ricevere fatture di più immobili. Se la stessa fattura arriva più volte viene deduplicata per fornitore, tipo, contratto e numero; i casi ambigui sono segnalati come errori. Nessuna email viene modificata.

La card 0.3.1 consente di selezionare tutti gli immobili, uno specifico oppure le fatture senza immobile. I totali della card sono relativi all'immobile selezionato; i sensori precedenti sono globali. Gli errori di importazione e delle caselle sono globali. Per una dashboard dedicata è possibile configurare `property_id` nella card. Aggiornare la risorsa JS a `/utility_bills_static/utility-bills-card.js?v=0.3.1`.

La migrazione crea una copia privata del registro con suffisso .pre_031 e conserva anche le fatture rimosse. Le credenziali restano nella configurazione/archivio privato di HA e non vanno pubblicate. Controllare i conteggi e saldi prima e dopo, poi testare una seconda casella con fatture note, verificando che non compaiano duplicati. Drive e OAuth sono sviluppi successivi.

## 0.3.2 — utenze condivise e tipi localizzati

Selezionare Elettricità, Gas, Acqua o Telefono. Il nome e la nota sono liberamente configurabili: ad esempio Elettricità casa ed Elettricità condominio appartengono entrambe al tipo Elettricità. La categoria Telefono non introduce automaticamente un parser.

Creando un immobile si può proseguire con una nuova fornitura (immobile precompilato), collegarne una esistente oppure terminare. Il collegamento è disponibile anche dalle opzioni dell'integrazione.

Esempio: sulla fornitura AQP già associata all'appartamento fittato lasciare 50% come quota da rimborsare. Creare Casa, scegliere Collega fornitura esistente, selezionare AQP e impostare Quota di costo (non da rimborsare), 50%. Attivare Applica anche allo storico compatibile se si desidera associare anche le fatture precedenti. Il PDF è unico; ogni immobile vede il proprio costo, il saldo da rimborsare rimane soltanto quello del fittuario. Le quote complessive non possono superare il 100%. Per una fornitura esclusivamente personale usare 0% da rimborsare senza immobile principale, poi collegare Casa come costo al 100%.

L'aggiunta storica non riscrive quote o rimborsi precedenti. Se una fattura storica non è compatibile con la nuova percentuale, l'operazione non viene salvata. La rimozione di un collegamento vale per il futuro; le quote storiche restano. Per approvare, rimuovere o modificare una fattura condivisa usare Tutti gli immobili o l'immobile principale; le azioni valgono per la fattura intera. Le viste di costo sono in sola lettura salvo download PDF. La gestione di più fittuari che rimborsano la stessa fattura separatamente è futura.

Aggiornare la risorsa JS a `/utility_bills_static/utility-bills-card.js?v=0.3.2`. Verificare che i saldi precedenti rimangano invariati e che la stessa fattura appaia una volta nel registro generale e in entrambi gli immobili.

## 0.3.3 — dispositivi ed entità native

L'integrazione rimane unica. Crea dispositivi logici per ogni immobile, fornitura e sorgente IMAP oltre al dispositivo generale. Le entità esistenti conservano gli identificativi. I nuovi sensori contabili utilizzano lo stesso registro della card e distinguono costo di competenza da saldo da rimborsare. Le forniture condivise sono dispositivi unici. I sensori mese/anno e prossima scadenza per immobile sono disabilitati di default; attivarli dall'elenco entità se servono. Il costo mensile/annuale usa la data di emissione; la scadenza non significa che il gestore non sia stato pagato.

La diagnostica è raggruppata sotto Generale e le singole caselle. I pulsanti sincronizza e riprova usano le azioni amministratore; le azioni accettano source_id facoltativo. Le nuove azioni archive_bill, unarchive_bill, remove_bill (confirm: true) e restore_bill lavorano sulla fattura unica. Le configurazioni sensibili restano nel menu Configura.

Il sensore Numero fatture non espone più l'attributo recent_invoices: usare la card amministrativa per le fatture. Gli stati numerici precedenti non cambiano e il database Recorder storico non viene cancellato automaticamente. La visibilità dei sensori segue i permessi HA; il filtro per immobile non è un controllo di accesso per il fittuario. Dopo aggiornamento verificare dispositivi, entità e saldi, senza modificare le fatture. La card 0.3.2 è compatibile.
