# Card Sheet Builder (Streamlit)

App minima per trasformare una lista di carte Magic in un PDF A4 pronto da stampare.

- Parsing liste: `1 Nome Carta`, `2 Island`, `1 Nome (SET) 123`
- Ricerca carte su Scryfall
- Scelta IT/EN con preferenza per scansioni HD e confronto nitidezza
- PDF A4, griglia 3×3, carte 63×88 mm, crocette e tacche di taglio
- Cache locale in `.cache/card_sheets`

## Run locale

```bash
pip install -r requirements.txt
streamlit run app.py
```

## Deploy su Streamlit Community Cloud

1. Crea un repository GitHub e carica questi file.
2. Vai su `https://streamlit.io/cloud` e fai login con GitHub.
3. Crea una nuova app: scegli repository, branch `main` e `Main file path = app.py`.
4. Deploy.

L’app pubblica è gratuita ma con risorse condivise: per liste da ~100 carte va bene se non ci sono molti utenti contemporanei.

## Impostazioni disponibili

- Lingua preferita Scryfall (`it`, `en`, `es`, `fr`, `de`, `pt`, `ja`, `ko`, `ru`, `zhs`, `zht`) con fallback EN quando la qualità è bassa; flag separato **Full EN HD**.
- **Includi terre base**: quando attivo, appare il selettore edizione terre base (`Random`, `Ultima uscita`, `Set specifico`).
- **Spazio tra carte (mm)**: default `0` (bordi consecutivi); aumenta per aggiungere gap bianco.
- **Includi ripetizioni per nome**: le quantità scritte nella riga (`3 Sol Ring`) sono sempre rispettate; il flag riguarda solo nomi ripetuti su righe separate.

## Note

- Rispetta rate limit e termini di Scryfall: la cache aiuta molto.
- Non inserire liste private o sensibili: l’app pubblica rende visibile l’interfaccia, non i dati degli utenti, ma evita contenuti personali nelle liste.
- Nessun modello AI dietro: è tutto codice deterministico.
