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
1. Verificare server, utente, chiave privata e directory `/blog`.
2. Verificare il percorso locale del backup.
3. Scegliere il numero di operazioni parallele (iniziare con 4).
4. Avviare la scansione.
5. Consultare il riepilogo e il registro delle differenze.

## Database
Vengono create due tabelle con la stessa struttura:
- `remote_files`
- `local_files`

All'avvio di una scansione vengono svuotate entrambe le tabelle: il database conserva
solo i risultati dell'esecuzione corrente. Gli hash completati vengono scritti in batch
man mano che il lavoro procede; la dimensione del batch è pari a 20 volte il numero
di operazioni parallele configurato.

Con **Annulla** si interrompe la scoperta e l'accodamento di nuovi file. Gli hash già
in elaborazione terminano e i risultati completi nel buffer vengono scritti nel database.
I file non ancora elaborati non vengono registrati.

Il campo `creation_date` remoto è NULL: il protocollo SFTP standard non espone in modo portabile la data di creazione. Anche su Linux, `ctime` non equivale alla data di creazione.

## Hash
- SHA-256: confronto principale per verificare l'identità dei contenuti.
- CRC32: controllo aggiuntivo rapido, non crittografico.

## Note operative e limiti della prima versione
- L'inventario remoto viene attraversato progressivamente e gli hash sono calcolati leggendo i file tramite SFTP; non vengono salvati in una cartella temporanea.
- Il server viene verificato tramite `known_hosts`; non viene accettata automaticamente una host key sconosciuta.
- La prima scansione può essere lunga, soprattutto per `wp-content` e per connessioni con banda limitata.
- Il numero di operazioni parallele si applica ai file. Aumentarlo troppo può sovraccaricare il server o la connessione.
- La versione iniziale registra i risultati e mostra le differenze nella finestra. Non modifica né sincronizza i file.
- Per una scansione affidabile, evitare di modificare WordPress mentre il controllo è in corso.
