# Third-Party Notices / Avvisi sulle dipendenze di terze parti

The following direct dependencies are declared in
[requirements.txt](requirements.txt). License identifiers reflect the package
metadata available in the development environment at the time of review;
terms may differ between versions or redistributed packages.

Le seguenti dipendenze dirette sono dichiarate in
[requirements.txt](requirements.txt). Gli identificatori riflettono i metadati
dei pacchetti disponibili nell'ambiente di sviluppo al momento della verifica;
le condizioni possono variare tra versioni o pacchetti ridistribuiti.

| Package / Dipendenza | Declared license / Licenza dichiarata | Notes / Note |
| --- | --- | --- |
| PySide6 | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` | Its GPL-3.0-only option is compatible when distributing this application under GPLv3; this does not relicense PySide6 under later GPL versions. / L'opzione GPL-3.0-only è compatibile distribuendo l'applicazione secondo GPLv3; ciò non estende la licenza di PySide6 alle versioni GPL successive. |
| Paramiko | `LGPL-2.1` | GNU LGPL 2.1 is GPLv3-compatible. / La GNU LGPL 2.1 è compatibile con GPLv3. |
| openpyxl | MIT | Permissive license compatible with GPLv3. / Licenza permissiva compatibile con GPLv3. |
| cryptography | `Apache-2.0 OR BSD-3-Clause` | Both options are GPLv3-compatible. / Entrambe le opzioni sono compatibili con GPLv3. |

References / Riferimenti:

- [GNU GPL-compatible licenses (Free Software Foundation)](https://www.gnu.org/licenses/license-list.html#GPLCompatibleLicenses)
- [PySide6 licensing](https://doc.qt.io/qtforpython-6/licenses.html)
- [Paramiko license](https://github.com/paramiko/paramiko/blob/main/LICENSE)
- [openpyxl license](https://github.com/ericgazoni/openpyxl/blob/master/LICENCE.rst)
- [cryptography licensing](https://cryptography.io/en/latest/faq/#what-license-is-cryptography-under)

These dependencies are not vendored in this repository; they are installed
separately by `pip`. Anyone creating or distributing an executable or package
that includes them must check the licenses of the versions actually included,
retain required notices, and meet applicable obligations for Qt libraries and
transitive dependencies.

Queste dipendenze non sono incluse nel repository: vengono installate
separatamente da `pip`. Chi crea o distribuisce un eseguibile o un pacchetto
che le include deve verificare le licenze delle versioni effettivamente
incluse, conservare gli avvisi richiesti e adempiere agli obblighi applicabili
alle librerie Qt e alle dipendenze transitive.
