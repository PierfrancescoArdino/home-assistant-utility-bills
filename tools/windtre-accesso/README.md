# WINDTRE Luce e Gas

L'estensione usa il portale Energia aperto in Chrome. Accedi normalmente, apri
**Bollette** e ricarica la pagina dopo ogni aggiornamento dell'estensione.
Apri il popup, premi **Rileva forniture**, seleziona uno o più POD e PDR, poi premi
**Attiva su questa pagina**. Se avevi già attivato il download con una versione
precedente, scegli le forniture e riattivalo una volta. L'associazione avviene
dalla scheda visibile del portale. In caso di ambiguità il PDF viene saltato.

I PDF arrivano nella cartella Download di Chrome. Per importarli in Home
Assistant usa la cartella di ingresso PDF di Utility Bills. Il registro applica
le regole della fornitura già configurata e richiede l'approvazione.

## Diagnostica del connettore nativo

Con **Diagnostica accesso WINDTRE → Avvia**, aggiorna **Bollette** e, se
disponibile, scarica un solo PDF. Quindi premi **Ferma** e **Copia riepilogo**.
Le nuove righe Energia indicano host, metodo, percorso con identificativi
mascherati, formato di Authorization, presenza del cookie e nomi dei soli
header di autenticazione riconosciuti. Il riepilogo non
contiene i valori delle credenziali, gli identificativi delle forniture o
i contenuti delle risposte. Condividi il riepilogo e tieni sul PC eventuali
registrazioni complete del browser.

Per osservare il passaggio SSO, avvia la diagnostica prima di aprire **Visualizza
bollette** dall'Area Clienti. La riga `Energia SSO` riporta il codice del
redirect, la destinazione tra quelle note e la sola presenza di `Set-Cookie`.
La riga non include parametri dell'URL, valori di header o contenuti dei cookie.
