from pathlib import Path

import streamlit as st

import core

st.set_page_config(page_title="Card Sheet Builder", page_icon="🃏", layout="centered")
st.title("🃏 Card Sheet Builder")
st.caption("Incolla una lista di carte Magic: il tool cerca le immagini su Scryfall e genera un PDF A4 3×3 pronto da stampare.")

LANGUAGES = {
    "Italiano (fallback EN)": "it",
    "English": "en",
    "Español": "es",
    "Français": "fr",
    "Deutsch": "de",
    "Português": "pt",
    "日本語": "ja",
    "한국어": "ko",
    "Русский": "ru",
    "简体中文": "zhs",
    "繁體中文": "zht",
}


def show_result() -> None:
    result = st.session_state.get("result")
    if not result:
        return
    stats = result["stats"]
    st.success(f"PDF pronto: {result['filename']}")
    cols = st.columns(4)
    cols[0].metric("Carte", stats["cards"])
    cols[1].metric("Retro", stats["backs"])
    cols[2].metric("Pagine", stats["pages"])
    cols[3].metric("Non trovate", len(stats["missing"]))
    if stats["missing"]:
        st.warning("Non trovate: " + ", ".join(stats["missing"]))
    if stats["skipped_lines"]:
        st.warning("Righe non lette: " + " | ".join(stats["skipped_lines"]))
    st.write("Selezione versioni:", stats["whys"])
    st.download_button("Scarica PDF", data=result["pdf"], file_name=result["filename"], mime="application/pdf", key="download_pdf")


with st.sidebar:
    st.header("Impostazioni")
    title = st.text_input("Titolo PDF", value="Lista Magic")
    lang_label = st.selectbox("Lingua preferita", list(LANGUAGES.keys()), index=0)
    lang = LANGUAGES[lang_label]
    english_only = st.checkbox("Full EN HD", value=False, help="Forza solo carte inglesi HD quando disponibili.")
    include_basics = st.checkbox("Includi terre base", value=False)
    basic_edition = "latest"
    if include_basics:
        edition_mode = st.selectbox("Edizione terre base", ["Random", "Ultima uscita", "Set specifico"], index=0)
        if edition_mode == "Random":
            basic_edition = "random"
        elif edition_mode == "Ultima uscita":
            basic_edition = "latest"
        else:
            basic_edition = st.text_input("Codice set", value="mh3").strip().lower() or "latest"
    raw = st.checkbox("Includi ripetizioni per nome", value=False, help="Le quantità scritte nella riga (es. 3 Sol Ring) vengono sempre rispettate; questo flag riguarda solo nomi ripetuti su righe separate.")
    gap_mm = st.number_input("Spazio tra carte (mm)", min_value=0.0, max_value=10.0, value=0.0, step=0.1, help="0 = bordi consecutivi; aumenta per aggiungere spazio bianco tra le carte.")
    st.caption("La cache locale riduce le chiamate a Scryfall fra un job e l’altro.")

lista = st.text_area(
    "Lista carte",
    height=320,
    placeholder="1 Sol Ring\n2 Island\n1 Disciple of Freyalise // Garden of Freyalise\n1 Gaea's Cradle (USG) 321",
)

show_result()

if st.button("Genera PDF", type="primary", disabled=not lista.strip()):
    entries, skipped = core.parse_list(lista)
    requested = sum(q for q, *_ in entries)
    st.info(f"Righe lette: {len(entries)} voci, {requested} carte richieste, {len(skipped)} righe non valide.")
    progress = st.progress(0)
    status = st.empty()

    def cb(i: int, total: int, name: str) -> None:
        progress.progress(min(i / max(total, 1), 1.0))
        status.text(f"Elaboro {i}/{total}: {name}")

    try:
        result = core.process_list(
            lista,
            workdir=Path(".cache/card_sheets"),
            title=title or "Lista Magic",
            include_basics=include_basics,
            english_only=english_only,
            raw=raw,
            lang=lang,
            basic_edition=basic_edition,
            gap_mm=gap_mm,
            progress=cb,
        )
        st.session_state["result"] = result
        st.toast("PDF generato", icon="✅")
        st.rerun()
    except Exception as exc:
        st.error(f"Errore durante la generazione: {exc}")
        st.stop()
