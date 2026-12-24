# WordPress Backup Verifier

Applicazione desktop Python per confrontare una copia WordPress locale con una directory remota SFTP.

## Architettura
- `models/`: accesso SQLite e calcolo SHA-256/CRC32.
- `views/`: interfaccia grafica PySide6.
- `controllers/`: coordinamento tra interfaccia e scansione.
- `workers/`: scansione concorrente locale/remota.

## Requisiti
- Python 3.10+
- PySide6
- Paramiko
- openpyxl (esportazione dei rapporti Excel)
- cryptography (cifratura della configurazione locale)
- Server SFTP raggiungibile con autenticazione a chiave SSH
- Host key del server già presente in `~/.ssh/known_hosts`

## Installazione su Linux Mint
```bash
cd wordpress_verifier
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
python main.py
```

Se il pacchetto PySide6 non è installato, installarlo nel virtual environment con pip. Non usare `sudo pip`.

## Uso
1. Inserire host, utente, chiave privata e directory remota; i campi non hanno
   valori precompilati.
2. Verificare il percorso locale del backup.
3. Scegliere il numero di operazioni parallele (iniziare con 4).
4. Avviare la scansione. Al termine vengono confrontati i dati e generato
   automaticamente un rapporto Excel accanto al database.
5. In alternativa, usare **Confronta database / Esporta Excel** per confrontare
   l'ultima scansione salvata senza ripetere l'accesso SFTP; il pulsante richiede
   un database esistente e permette di scegliere il percorso del rapporto.
6. Consultare il riepilogo, il registro delle differenze e il rapporto `.xlsx`.

## Database
Vengono create due tabelle con la stessa struttura:
- `remote_files`
- `local_files`

All'avvio di una scansione vengono svuotate entrambe le tabelle: il database conserva
solo i risultati dell'esecuzione corrente. Gli hash completati vengono scritti in batch
man mano che il lavoro procede; il batch viene svuotato al raggiungimento di 20 volte
il numero di operazioni parallele configurato e anche quando la sorgente termina o si
interrompe.

Con **Annulla** si interrompe la scoperta di nuovi file e l'hashing in corso; le
connessioni SFTP vengono chiuse per sbloccare eventuali letture ferme. I risultati
completi nel buffer vengono scritti nel database, mentre gli hash parziali vengono
scartati. Chiudendo la finestra si richiede lo stesso annullamento e si attende la
terminazione del worker prima di uscire.

Il campo `creation_date` remoto è NULL: il protocollo SFTP standard non espone in modo portabile la data di creazione. Anche su Linux, `ctime` non equivale alla data di creazione.

## Configurazione cifrata
I pulsanti **Salva configurazione cifrata** e **Carica configurazione cifrata**
permettono di conservare localmente host, utente, percorsi e impostazioni. Al
primo salvataggio viene richiesta una password principale e la relativa
conferma; la password non viene memorizzata. A ogni caricamento l'utente deve
sbloccare il file con la password principale.

Il JSON cifrato usa AES-256-GCM e una chiave derivata tramite scrypt. Viene
salvato nella directory di configurazione utente del sistema, fuori dal
repository, con permessi restrittivi su Linux e macOS. Una passphrase SSH
opzionale può essere inclusa nel contenuto cifrato. Il file della chiave privata
non viene copiato né modificato: viene conservato solo il suo percorso.
Password principale errata o file alterato producono un errore esplicito; non
esiste un salvataggio in chiaro di ripiego. Se la password principale viene
dimenticata, il file non è recuperabile: si può eliminare la configurazione
cifrata e crearne una nuova.

## Dati sensibili e Git
Le credenziali e i percorsi locali non sono precompilati; se salvati, restano
nella configurazione cifrata fuori dal repository. `.gitignore` esclude i
formati comuni di chiavi, certificati, file ambiente e configurazioni locali;
non protegge però valori sensibili incollati nel codice né rimuove file già
tracciati o dati presenti nella storia Git. Prima di pubblicare, verificare
sempre l'intera cronologia.

## Hash
- SHA-256: confronto principale per verificare l'identità dei contenuti.
- CRC32: controllo aggiuntivo rapido, non crittografico.
- Un file presente su entrambi i lati è considerato sostanzialmente diverso
  se cambia la dimensione, lo SHA-256 o il CRC32. Le date di creazione e modifica
  restano nel rapporto per riferimento, ma non determinano le differenze.

Non rinominare o spostare la cartella dell'applicazione o il suo virtual
environment mentre una scansione è in corso: il processo Python conserva i
percorsi dei moduli caricati all'avvio e può non trovare moduli importati
successivamente durante l'esportazione Excel. Dopo uno spostamento, riavviare
l'applicazione dalla nuova posizione. Se la scansione ha completato gli hash ma
fallisce solo l'esportazione, usare **Confronta database / Esporta Excel** sul
database della scansione per rigenerare il rapporto senza ripetere l'accesso
SFTP.

## Note operative e limiti della prima versione
- L'inventario remoto viene attraversato progressivamente e gli hash sono calcolati leggendo i file tramite SFTP; non vengono salvati in una cartella temporanea.
- Le directory SFTP vengono enumerate con una richiesta READDIR alla volta per compatibilità con il server e timeout di canale di 120 secondi; gli errori d'inventario indicano la directory coinvolta.
- I contenuti remoti vengono letti in finestre SFTP pipelined da 4 MiB anche per i file grandi; le richieste in volo sono ripartite fra i worker per contenere il carico sul server.
- I link simbolici sono esclusi da entrambi gli inventari. Gli errori di lettura locale interrompono la scansione invece di produrre confronti incompleti.
- Il server viene verificato tramite `known_hosts`; non viene accettata automaticamente una host key sconosciuta.
- La prima scansione può essere lunga, soprattutto per `wp-content` e per connessioni con banda limitata.
- Il numero di operazioni parallele si applica ai file. Aumentarlo troppo può sovraccaricare il server o la connessione.
- Il rapporto Excel contiene un riepilogo e un foglio con tutti i file mancanti
  o differenti, includendo dimensione, date disponibili, SHA-256 e CRC32 di
  entrambi i lati. Non modifica né sincronizza i file.
- Per una scansione affidabile, evitare di modificare WordPress mentre il controllo è in corso.
