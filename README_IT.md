# WordPress Backup Verifier

[English](README.md) | Italiano

**Il tuo backup WordPress è davvero completo?** Confrontalo file per file con il
sito online via SFTP e ottieni un rapporto Excel di ciò che manca o è diverso.

![Finestra principale con connessione SFTP, cartella del backup e comandi di scansione](screenshot/2027-01-01%2021-53-18.png)

*La finestra principale.*

## Il problema

Un backup può terminare senza errori evidenti e avere comunque delle lacune: un
trasferimento interrotto, un file troncato, una cartella mai inclusa. Di solito
lo si scopre quando serve ripristinarlo.

WordPress Backup Verifier controlla i file prima. Legge tutti i file regolari sul
server e nella copia locale, ne confronta dimensione, SHA-256 e CRC32 e ti dice:

- **che cosa manca** nel backup, o esiste solo nel backup;
- **che cosa è diverso**, anche quando la dimensione è la stessa;
- **che cosa non è stato possibile verificare**, e perché.

È un'applicazione desktop per Linux, libera e open source. Non richiede plugin
WordPress e non modifica né sincronizza mai i tuoi file. Controlla solo i file,
non il contenuto del database MySQL/MariaDB.

[Per iniziare](#installazione-e-avvio-su-linux) · [Come si usa](#uso)

## Funzioni e limiti

- Inventario e hash dei file regolari locali e remoti; i link simbolici sono
  esclusi.
- Confronto per percorso relativo. Per i file presenti su entrambi i lati sono
  sostanziali le differenze di dimensione, SHA-256 e CRC32.
- Date di creazione e modifica riportate come informazioni, non usate per
  stabilire se i contenuti differiscono.
- Archivio SQLite dei risultati dell'ultima scansione e rapporto Excel con
  riepilogo, file mancanti e file con differenze sostanziali.
- Più configurazioni locali cifrate per credenziali e percorsi.

Il programma confronta file, non verifica l'eseguibilità del sito, il contenuto
di un database MySQL/MariaDB, l'assenza di malware o la possibilità di
ripristinare il sito. I file di database presenti nel backup vengono trattati
come normali file e ne viene calcolato l'hash; il loro contenuto non viene
analizzato.

## Requisiti

- Python 3.10 o successivo.
- Linux con supporto desktop Qt; l'applicazione usa PySide6.
- Server SFTP raggiungibile e autenticazione tramite chiave SSH.
- Chiave host del server presente in `~/.ssh/known_hosts`: le chiavi host
  sconosciute vengono rifiutate.

Le dipendenze Python sono indicate in [requirements.txt](requirements.txt).
Per le relative licenze consultare [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Installazione e avvio su Linux

Dalla directory del progetto:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python main.py
```

Non installare dipendenze nel Python di sistema con `sudo pip`.

## Lingue

All'avvio l'interfaccia è in italiano se il sistema è in italiano, in inglese
negli altri casi. Dal menù **Lingua** si può scegliere una lingua diversa,
attiva al riavvio, e caricare traduzioni proprie:

1. **Esporta modello da tradurre…** crea un file di testo con tutte le scritte.
2. Il file va salvato in UTF-8 con il codice della lingua come nome, per esempio
   `de.lang` o, per personalizzare l'italiano, `it-custom.lang`.
3. **Carica file di lingua…** lo controlla e lo aggiunge al menù.

I testi mancanti o con segnaposto errati usano quelli predefiniti. I file caricati
stanno nella cartella `languages` della configurazione utente; la lingua scelta è
in `settings.json`, non cifrato perché non contiene dati di connessione. I testi
inclusi sono in [lang/](lang/): ogni nuova scritta va aggiunta a entrambi i file.

## Uso

La guida completa si apre dal menù **Aiuto > Guida**, dalla toolbar o con `F1`.
È il file [help/guida.html](help/guida.html), consultabile anche con un browser;
per le altre lingue si apre [help/guide.html](help/guide.html), in inglese.

1. Inserire host, porta, utente, percorso della chiave privata e directory
   remota; i campi di connessione non hanno valori precompilati.
2. Scegliere la cartella locale del backup e un percorso per il database SQLite.
3. Lasciare inizialmente il parallelismo al valore predefinito (4).
4. Selezionare **Avvia scansione e confronto**. Al termine viene creato
   automaticamente un rapporto Excel accanto al database, con nome
   `AAAA-MM-GG-HHMMSS-report_confronto.xlsx`.
5. Per rigenerare il rapporto dai risultati già salvati, usare
   **Confronta database / Esporta Excel**: non ripete la connessione SFTP.

Il rapporto mostra i percorsi e i valori rilevati su entrambi i lati, comprese
dimensioni, date disponibili, SHA-256 e CRC32. Le differenze di data sono
visibili come metadati ma non fanno comparire da sole un file tra le differenze
sostanziali.

I file presenti su entrambi i lati ma illeggibili su almeno uno sono indicati
come **Non verificato**, con il motivo dell'errore, e non come mancanti. Il
riepilogo riporta lo stato della scansione e gli eventuali avvisi.

## Risultati e annullamento

Il database contiene i risultati (`remote_files` e `local_files`), lo stato delle
scansioni (`scans`) e gli errori sui singoli file (`scan_errors`). L'ultima
scansione completa viene eliminata solo quando una nuova arriva al termine: se
la nuova viene annullata o non riesce, **Confronta database / Esporta Excel** usa
ancora quella completa e lo segnala. Se esiste solo una scansione incompleta, i
file trovati su un solo lato sono indicati come non verificati. Gli hash completi vengono scritti a blocchi; gli
hash parziali non vengono salvati.

Con **Annulla** si interrompe la scoperta di nuovi file e l'hashing in corso; le
connessioni SFTP vengono chiuse per sbloccare eventuali letture ferme. I
risultati completi già bufferizzati vengono salvati. Alla chiusura della
finestra viene richiesto lo stesso annullamento e si attende il termine del
worker.

SFTP non fornisce in modo portabile una data di creazione; il campo remoto
`creation_date` resta quindi vuoto. Su Linux `ctime` non equivale alla data di
creazione.

## Configurazione cifrata

![Gestione configurazioni con l'elenco di quelle salvate e il modulo di modifica](screenshot/2027-01-01%2021-55-06.png)

*La finestra di gestione delle configurazioni.*

**Gestione configurazioni…** apre una finestra dedicata in cui creare,
modificare, duplicare ed eliminare più configurazioni con nome. **Usa** compila
i campi della finestra principale senza avviare la scansione; **Dai campi
attuali** fa l'inverso e prepara una nuova configurazione con i valori già
inseriti.

La password principale, unica per tutte le configurazioni, viene richiesta
all'apertura della finestra e non all'avvio dell'applicazione. Non viene
memorizzata: finché la finestra è aperta l'applicazione conserva in memoria la
chiave derivata, scartata alla chiusura.

Tutte le configurazioni, compresi i nomi, stanno in un solo file cifrato con
AES-256-GCM e chiave derivata tramite scrypt, salvato nella directory di
configurazione utente, fuori dal repository. Su Linux e macOS vengono impostati
permessi restrittivi. A ogni salvataggio la versione precedente resta, sempre
cifrata, in `config.enc.json.bak`: per ripristinarla, chiudere l'applicazione e
copiarla al posto di `config.enc.json`. Cambiando la password principale anche
questa copia viene cifrata con quella nuova.

Un file creato dalle versioni con una sola configurazione viene convertito al
primo sblocco con il nome "Configurazione importata". L'originale cifrato resta
in `config.enc.json.v1.bak` fino al cambio della password principale. Le
versioni precedenti dell'applicazione non leggono il nuovo formato.

È possibile includere la passphrase della chiave SSH nel contenuto cifrato. La
chiave privata non viene copiata né modificata: viene memorizzato solo il suo
percorso. Password errata o file alterato causano un errore esplicito; non
esiste un salvataggio in chiaro di ripiego. Se si dimentica la password
principale, nessuna configurazione è recuperabile: dalla richiesta di sblocco si
può solo eliminarle tutte e ricominciare.

Usare un database SQLite diverso per ogni sito: una scansione completa elimina i
risultati precedenti presenti nello stesso database. L'applicazione avvisa se due
configurazioni usano lo stesso file.

## Dati e privacy

L'applicazione legge i file locali e quelli remoti tramite l'endpoint SFTP
configurato dall'utente; non contiene funzioni di telemetria. Il database e il
rapporto possono contenere nomi e percorsi dei file, dimensioni, date e hash:
considerarli dati potenzialmente sensibili e non condividerli senza averli
controllati.

`.gitignore` esclude chiavi, configurazioni locali, database SQLite, rapporti
Excel e file temporanei comuni. `.gitignore` non rimuove file già tracciati e
non protegge la cronologia Git. Prima di rendere pubblico un repository,
controllare i file tracciati e tutta la cronologia per segreti, dati personali,
percorsi locali o dati del sito. Non inserire mai credenziali reali nel codice,
nei test, nei log o nei rapporti pubblicati.

## Sostieni il progetto

Se questo strumento ti è servito per controllare un backup, una stella su GitHub
aiuta altri utenti WordPress a trovarlo. Segnalazioni di errori e suggerimenti
sono benvenuti nelle [issue](https://github.com/Tonky75/wordpress_verifier/issues).

## Licenza e distribuzione

Il progetto è distribuito secondo i termini della GNU General Public License
versione 3 o, a scelta, qualsiasi versione successiva; consultare
[LICENSE](LICENSE). Le licenze delle dipendenze dirette sono riepilogate in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
Per una traduzione italiana non ufficiale, consultare [LICENSE_IT](LICENSE_IT);
il testo inglese è quello che determina i termini della licenza.

Il programma usa SSH e librerie crittografiche. La licenza GPL non sostituisce
le leggi applicabili su esportazione, crittografia, sanzioni o restrizioni
commerciali. Chi pubblica, distribuisce o offre il programma deve verificare
gli obblighi pertinenti alla propria giurisdizione, alla destinazione e agli
utenti coinvolti, ottenendo consulenza legale quando necessario.

## Sviluppo e test

I test usano la libreria standard `unittest` e possono essere eseguiti senza
collegarsi a un server SFTP:

```bash
python -m unittest discover -s tests -v
```

Per eseguire i test dell'interfaccia senza un display, impostare
`QT_QPA_PLATFORM=offscreen`.

## Note operative

- Le directory SFTP sono enumerate con una richiesta READDIR alla volta; il
  timeout del canale è 120 secondi.
- I file remoti sono letti tramite SFTP in finestre pipelined; il parallelismo
  riguarda i file e valori elevati possono sovraccaricare server o connessione.
- Se una connessione SFTP cade durante il calcolo degli hash viene riaperta, con
  un massimo di tre tentativi. Se il server non è più raggiungibile la scansione
  termina con un errore.
- Gli errori nell'elenco delle directory interrompono la scansione; gli errori
  di lettura di un singolo file vengono registrati e riportati nel rapporto.
- Non rinominare o spostare l'applicazione o il virtual environment durante una
  scansione. Dopo uno spostamento, riavviare l'applicazione dalla nuova
  posizione.
- Per risultati coerenti, non modificare il sito o il backup durante il
  controllo.
