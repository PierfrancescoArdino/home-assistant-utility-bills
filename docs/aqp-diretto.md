# MyAQP diretto in Home Assistant

La modalità sperimentale usa il client HTTP di Home Assistant. Serve una sessione personale già autorizzata. Il browser serve per l'accesso e per una nuova autorizzazione alla scadenza. La compatibilità con una sessione limitata al solo cookie sid e al token CSRF va verificata sul proprio account. Il portale può revocare la sessione in qualsiasi momento.

1. In Utility Bills → Configura → MyAQP aggiungi o attiva la fornitura acqua. Mantieni eventuali zeri iniziali del contratto.
2. Dalla radice del progetto, nell'ambiente dei test, esegui localmente `python tools/aqp_mapping.py "/percorso/archivio.har"` su una registrazione sanitizzata già verificata. Servono le operazioni di elenco forniture, storico e PDF di un solo account. Il comando restituisce solo gli identificativi account e le tre classi di fatturazione. Tratta anche questi dati come privati.
3. Accedi a MyAQP dal tuo browser. In Home Assistant, su HTTPS e da un dispositivo fidato, apri **MyAQP → Portale diretto · collega o rinnova**. Inserisci il JSON del punto 2, il solo valore della sessione sid e il CSRF-Token della stessa sessione. Evita di condividere questi dati, il file HAR o richieste complete. Il passaggio è manuale. Non sono richiesti file di fatture né la password del portale.
4. Se desideri mantenere attiva la sessione, abilita il rinnovo. Quando resta al massimo un'ora, il client richiede una proroga e verifica nuovamente il tempo residuo. Se il portale rifiuta la sessione, esegui di nuovo l'accesso. Il rinnovo della sessione già attiva non garantisce accesso permanente.
5. Seleziona le forniture e conferma esplicitamente lo storico anche per quelle con stato sconosciuto. La prima importazione può includere lo storico, fino a 25 documenti per ciclo. Per una verifica immediata usa l'azione `utility_bills.sync` con `source_id` pari a `aqp_native`.

Le credenziali sono conservate nello Store privato di Home Assistant, separato dal registro. Proteggi anche i backup. Alla scadenza confermata rimane la mappa, così al prossimo accesso puoi ometterla. **Scollega portale diretto** rimuove i dati di accesso e la mappa locali, mantenendo le fatture. Per invalidare la sessione sul portale usa anche il logout MyAQP.

La sorgente IMAP si configura separatamente e può restare attiva. Le fatture coincidenti conservano la provenienza delle diverse fonti. Per evitare un doppio accesso al portale, disattiva il precedente connettore a cartella se era abilitato.

Il portale diretto limita i nuovi PDF agli ultimi 12 mesi dalla data corrente (data di emissione inclusiva). Le date dello storico sono confrontate con quelle delle fatture già verificate; se una data non è determinabile prima del download, il PDF viene verificato e le fatture precedenti alla soglia non vengono importate. I documenti esistenti, anche quelli rimossi, non vengono modificati. La diagnostica distingue le righe storiche fuori intervallo da quelle con data non verificabile.
