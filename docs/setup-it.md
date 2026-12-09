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
