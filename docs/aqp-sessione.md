# Verifica locale di MyAQP

Dal repository, con l'ambiente virtuale attivo, installa le dipendenze ed esegui la prova.

```sh
python -m pip install -r requirements-dev.txt playwright
python tools/aqp_sessione.py
```

Con Chromium di sistema puoi specificare `--chromium /usr/bin/chromium`. Se manca un browser compatibile esegui `python -m playwright install chromium`. Chiudi prima il worker MyAQP. La cartella privata predefinita è `~/myaqp-private`. Contiene il profilo del browser, che può mantenere l'accesso al portale. Non condividerla.

Accedi nel browser aperto dal programma, completa le eventuali verifiche, apri lo storico di un contratto e scarica una fattura entro cinque minuti. Dopo il download attendi 10 secondi. Se la finestra resta aperta, premi Invio nel terminale per chiudere la prova e vedere il report. Il primo aggiornamento compare dopo 5 secondi, poi ogni 15 secondi. I contatori distinguono le richieste osservate, le POST verso il servizio, le risposte e i download rilevati dal browser. Il programma osserva le operazioni eseguite dal sito e confronta i parametri con quelli prodotti dal client. Il report riporta solo codici HTTP, fasi e conteggi. Un codice HTTP 200 da solo non prova l'accesso.

La seconda apertura visita la pagina iniziale con lo stesso profilo in modalità senza interfaccia. Il codice di uscita 0 indica PDF verificato e stesse forniture ritrovate senza loginUser. Il codice 2 indica PDF verificato ma riapertura inconcludente, ad esempio se occorre navigare per vedere le forniture. Il codice 1 indica prova incompleta. La riapertura non dimostra il rinnovo dopo una scadenza.

Per verificare soltanto la cattura precedente usa `python tools/aqp_sessione.py --har FILE.har`. Gli indici predefiniti sono 109, 116 e 143, modificabili con `--indici`. Il file rimane locale.

## Importazione facoltativa

Abilita MyAQP nelle opzioni della cartella PDF di Utility Bills. Monta la cartella di ingresso sul computer locale. Aggiungi alla prova dal vivo `--inbox /percorso/montato/utility_bills_inbox/ENTRY_ID/myaqp` con il percorso reale già esistente. Viene depositato un solo PDF validato, anche se la seconda apertura fallisce. La normale sincronizzazione di Home Assistant può importarlo e attivare eventuali esportazioni configurate. Senza questa opzione il test non scrive nella cartella. Per il worker periodico vedi [configurazione](setup-it.md). Questa prova non registra un account nativo né trasferisce la sessione a Home Assistant.

Il report distingue il percorso previsto dagli altri percorsi sui due host HTTPS MyAQP e conta separatamente le POST esterne. Per la prova dal vivo riconosce le operazioni note anche su percorsi diversi degli stessi host. Non modifica l'indirizzo usato dal client HTTP. Se la risposta PDF manca, il controllo del file scaricato è soltanto diagnostico. La riapertura viene provata appena la prima sessione ha confermato le forniture, anche se il PDF non è stato verificato.

Per confrontare le directory senza avviare Chromium usa `python tools/aqp_sessione.py --controlla-profilo`. Il controllo verifica solo l'esistenza di directory e file, senza leggere i dati di accesso. Lo stato `inizializzato` indica la presenza delle preferenze del browser e non garantisce una sessione attiva. Entrambi gli script espandono la tilde iniziale anche tra virgolette. Una vecchia cartella letterale `./~/myaqp-private` resta intatta. Per selezionarla esplicitamente dalla radice del progetto usa `--profile "$PWD/~/myaqp-private"`. Evita di condividere il profilo o aggiungerlo a Git.

## Controllo della sessione senza PDF

Esegui `python tools/aqp_sessione.py --test-sessione`. Accedi solo nella prima finestra e apri le forniture. Nella seconda, se sei già autenticato, apri le forniture senza inserire credenziali. Il programma prova poi la pagina iniziale senza finestra. Le prove sono consecutive sullo stesso profilo. La navigazione manuale può quindi influire sulla prova automatica. Il rilevamento del modulo cerca un campo password visibile. Se mancano sia il campo sia le forniture, il risultato è inconcludente. La corrispondenza delle forniture verifica l'accesso immediato e non garantisce il rinnovo alla scadenza.

## Confronto prima della chiusura

Con `python tools/aqp_sessione.py --test-schede` accedi una volta e apri le forniture senza scaricare documenti. Lascia una sola scheda MyAQP aperta. Il programma apre la pagina iniziale in una nuova scheda, la chiude e visita la stessa pagina nella scheda originale. Confronta le forniture osservate in ciascuna scheda con quelle iniziali. Le due visite sono consecutive e possono influenzarsi. La prova non verifica la durata della sessione né il funzionamento del client HTTP nativo.

## Prova di sincronizzazione senza importazione

Chiudi le finestre del profilo dedicato e usa lo stesso eseguibile impiegato nella prova di sessione.

```sh
python tools/aqp_sessione.py --test-sync --chromium "$(command -v google-chrome-beta)" --profile "$HOME/myaqp-chrome-test"
```

Entro tre minuti apri lo storico di un contratto nella scheda portata in primo piano. Accedi se necessario e lascia fare al programma. La seconda apertura avviene senza finestra. Lo script confronta le forniture e le righe dello storico, poi prova un solo comando esplicito di download o visualizzazione fattura. La verifica richiede la corrispondenza tra contratto, numero e PDF. Il programma tiene l'indirizzo dello storico in memoria e non deposita file nella cartella di Home Assistant. Il profilo rimane sul computer.

Se il portale non riapre lo storico dal suo indirizzo o usa un pulsante privo di etichetta riconoscibile, il report indica la fase raggiunta. La prova non attiva la sincronizzazione periodica. Anche i comandi setup e sync di tools/myaqp.py accettano --chromium per selezionare lo stesso eseguibile.

Il test riconosce anche icone di download e comandi PDF brevi se la riga contiene un solo numero noto dello storico. Controlla nuovamente il comando prima del clic e confronta il PDF con la riga individuata. Il campo `controlli` riporta conteggi di elementi della pagina, inclusi eventuali elementi annidati nello stesso pulsante. Questi conteggi non rappresentano il numero di fatture. Non vengono riportati testi, link o numeri di fattura.

## Comando di download guidato

Se il test non riconosce il comando, aggiungi `--impara-download` a `--test-sync`. Apri lo storico e attendi la scritta **ORA** nel terminale. A quel punto fai un solo clic sul download della prima fattura visibile. Non aprire altri menu e non cambiare pagina. La prova richiede un comando diretto nella riga della fattura.

Il programma confronta il numero della riga con quello del PDF verificato. Durante la riapertura cerca un'unica corrispondenza con l'elemento selezionato e tenta lo stesso download. Se il comando è ambiguo o cambia, la prova si ferma. La descrizione del comando resta in memoria per questa esecuzione. Nessuna fattura viene importata in Home Assistant. Il profilo del browser resta locale.

Se il clic interessa una parte interna di un'icona, la prova guidata cerca il pulsante o il link che la contiene nella stessa cella. Confronta la riga e il percorso del comando ignorando l'ordine delle classi CSS e alcune classi temporanee. Nel report guidato, `nella_riga` conta i candidati nella riga appresa, `esatti` le corrispondenze complete e `stabili` quelle dopo la normalizzazione. Il clic automatico richiede un solo candidato stabile e una seconda verifica dello stesso elemento. Se la prova si ferma, `stato` distingue comando assente, ambiguo, non interagibile o cambiato durante il controllo.

Se due elementi della stessa fattura hanno lo stesso percorso locale, la prova guidata controlla anche l'icona e la posizione nei contenitori superiori osservata durante il clic manuale. Un elemento incontrato più volte nella scansione viene contato una sola volta. Il report mostra le ripetizioni in `duplicati_dom`, le corrispondenze grafiche in `stessa_icona` e quelle che coincidono anche per posizione in `stesso_ramo`. Con più candidati stabili, il clic richiede una sola corrispondenza completa. Se l'ambiguità persiste, il programma si ferma.

La prova guidata attende due secondi e tre letture consecutive con gli stessi conteggi prima del clic automatico. Se disponibile, riusa la posizione relativa del clic manuale solo dopo aver verificato che il punto appartenga allo stesso comando. Il campo `dopo_clic` riassume le richieste PDF e le nuove finestre osservate. La prova non ripete automaticamente il clic se non osserva la risposta attesa.

## Storico con schede espandibili

Per il layout con **Invoice Number** e **Additional details** usa `--test-sync` senza `--impara-download`. Apri lo storico e lascia il programma in esecuzione. Il test seleziona il primo titolo associato a una fattura dello storico. Cerca un unico link **CLICK HERE** nel campo **Download Invoice** della stessa fattura. Se necessario prova ad aprire i dettagli cliccando una sola volta sul titolo. Non seleziona la casella di pagamento. Il valore segnaposto `javascript:void(0);` viene riconosciuto senza eseguire il contenuto dell'attributo. Il PDF deve superare la verifica di contratto e numero. Il test non salva fatture in Home Assistant.

Se la prova si interrompe, il report comprende `passaggio`, `errore`, `tipo` e, quando disponibile, `riga_script`. Non include il messaggio integrale di Playwright. Se il portale sostituisce un elemento o cambia pagina durante la lettura delle schede, lo script ripete il controllo entro il limite della prova. Non ripete un clic già tentato.

Il controllo delle schede esclude i link ritagliati da un pannello chiuso anche quando hanno dimensioni misurabili. Prima di scaricare, lo script verifica quale elemento riceve il clic e prova diverse posizioni di scorrimento. Se il link resta coperto, il report indica `link_non_interagibile` e `controlli.punto_clic`. Non vengono forzati clic né chiusi dialoghi. Per eseguire il test locale delle schede sintetiche con Playwright, imposta `AQP_TEST_CHROMIUM` al percorso di un eseguibile Chromium installato ed esegui `python -m unittest discover -s tests -p 'test_aqp*.py'`.

Se lo stesso numero compare più volte, il test esclude i titoli nascosti e cerca quelli nel contenitore più vicino al link di download nascosto. Verifica nuovamente il comando di apertura dopo lo scorrimento. I campi `titoli_visibili`, `titoli_locali` e `comandi_apertura` riguardano la ricerca del comando a pannello chiuso. Se due comandi restano indistinguibili, il test non clicca.

## Apprendere il comando di apertura

Se il titolo non apre i dettagli, aggiungi `--impara-apertura` a `--test-sync`, senza `--impara-download`. Apri lo storico con la prima scheda chiusa. Quando il terminale mostra **ORA**, apri i dettagli della prima fattura usando il normale comando del portale. Non selezionare la casella e non cliccare sul link di download. Il programma controlla che compaia il link della fattura e tiene in memoria il percorso del comando nella scheda per la sola durata della prova. Dopo la riapertura richiede una corrispondenza unica prima di aprire la scheda. Se il link resta nascosto non viene tentato il download.

La prova di apertura osserva la pressione iniziale del mouse e il clic, così riconosce anche le schede che cambiano prima del rilascio del pulsante. Se il comando è accanto al blocco dei dettagli, cerca il contenitore comune e lo esclude quando contiene più fatture. Un esito che inizia con `apertura_non_associata_` specifica il motivo rilevato senza stampare testo o identificativi della pagina.

## Link di download nella scheda chiusa

Per il componente MyAQP `c-a-q-p_-p-c_selectable-card-list` usa il normale `--test-sync`, senza apprendimento. Se i dettagli chiusi contengono già un unico link “CLICK HERE” nel campo “Download Invoice” della fattura verificata, il test identifica la scheda dal numero, ricontrolla il link e ne attiva il comando DOM una sola volta. Non usa un indice fisso di fattura, non esegue il testo dell'attributo href e non ripete il clic se non osserva la risposta attesa. Il report indica `azione: link_dettagli` e in questo caso è normale che `espansione_eseguita` sia falsa. La prova non attiva la sincronizzazione periodica e non importa il PDF nel registro.

## Sincronizzazione verificata con Utility Bills

Il programma `tools/aqp_sync.py` riusa il profilo dedicato e la verifica PDF di `--test-sync`. Richiede le stesse dipendenze, un browser compatibile e una macchina accesa durante la sincronizzazione. Chiudi le altre finestre del profilo dedicato. Ogni profilo gestisce una sola fornitura. La configurazione conserva nel profilo privato l'indirizzo dello storico e le impronte della fornitura e delle fatture. Non condividere la directory.

```bash
browser="$(command -v google-chrome-beta)"
profilo="$HOME/myaqp-chrome-test"
python tools/aqp_sync.py setup --profile "$profilo" --chromium "$browser"
python tools/aqp_sync.py check --profile "$profilo" --chromium "$browser"
```

Durante setup apri lo storico del contratto scelto una sola volta e attendi la verifica automatica. Il primo setup lascia in attesa la fattura verificata ed esclude le altre righe già presenti. Un nuovo setup della stessa fornitura aggiorna il percorso senza azzerare l'elenco. Il comando check prova la consegna senza scrivere nella cartella di Home Assistant o avanzare l'elenco. Il profilo del browser resta locale.

Per consegnare i documenti abilita la sorgente MyAQP nelle opzioni della cartella PDF di Utility Bills e monta sul computer la cartella di ingresso. Sostituisci il percorso di esempio con la sottocartella myaqp già esistente del registro corretto.

```bash
inbox="/mnt/ha-config/utility_bills_inbox/ENTRY_ID/myaqp"
python tools/aqp_sync.py sync --profile "$profilo" --chromium "$browser" --inbox "$inbox"
```

Con `--interval 360` il comando sync resta in esecuzione e ripete il controllo ogni sei ore. Senza questa opzione termina dopo un ciclo. Non eseguire contemporaneamente il vecchio worker sullo stesso profilo. Ogni ciclo consegna al massimo un PDF verificato. Le successive esecuzioni cercano le nuove fatture. Il deposito nella cartella precede l'importazione nel registro ed eventuali esportazioni configurate. Un documento presente nella cartella non prova che sia già stato acquisito dal registro.

Se la sessione scade, il programma si ferma. Ripeti setup sullo stesso profilo e riavvia sync. Una pagina diversa, una fattura non raggiungibile nella vista corrente o una struttura inattesa possono richiedere un controllo manuale. Non sono previsti né il recupero integrale dello storico né il rinnovo automatico delle credenziali.
