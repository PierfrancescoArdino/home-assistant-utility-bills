# Verifica locale di MyAQP

Dal repository, con l'ambiente virtuale attivo, installa le dipendenze ed esegui la prova.

```sh
python -m pip install -r requirements-dev.txt playwright
python tools/aqp_sessione.py
```

Con Chromium di sistema puoi specificare `--chromium /usr/bin/chromium`. Se manca un browser compatibile esegui `python -m playwright install chromium`. Chiudi prima il worker MyAQP. La cartella privata predefinita è `~/myaqp-private`. Contiene il profilo del browser, che può mantenere l'accesso al portale. Non condividerla.

Accedi nel browser aperto dal programma, completa le eventuali verifiche, apri lo storico di un contratto e scarica una fattura entro cinque minuti. Lascia aperta la finestra fino alla chiusura automatica. Il programma osserva le operazioni eseguite dal sito e confronta i parametri con quelli prodotti dal client. Il report riporta solo codici HTTP, fasi e conteggi. Un codice HTTP 200 da solo non prova l'accesso.

La seconda apertura visita la pagina iniziale con lo stesso profilo in modalità senza interfaccia. Il codice di uscita 0 indica PDF verificato e stesse forniture ritrovate senza loginUser. Il codice 2 indica PDF verificato ma riapertura inconcludente, ad esempio se occorre navigare per vedere le forniture. Il codice 1 indica prova incompleta. La riapertura non dimostra il rinnovo dopo una scadenza.

Per verificare soltanto la cattura precedente usa `python tools/aqp_sessione.py --har FILE.har`. Gli indici predefiniti sono 109, 116 e 143, modificabili con `--indici`. Il file rimane locale.

## Importazione facoltativa

Abilita MyAQP nelle opzioni della cartella PDF di Utility Bills. Monta la cartella di ingresso sul computer locale. Aggiungi alla prova dal vivo `--inbox /percorso/montato/utility_bills_inbox/ENTRY_ID/myaqp` con il percorso reale già esistente. Viene depositato un solo PDF validato, anche se la seconda apertura fallisce. La normale sincronizzazione di Home Assistant può importarlo e attivare eventuali esportazioni configurate. Senza questa opzione il test non scrive nella cartella. Per il worker periodico vedi [configurazione](setup-it.md). Questa prova non registra un account nativo né trasferisce la sessione a Home Assistant.
