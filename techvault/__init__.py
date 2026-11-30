"""TechVault: archivio personale di risorse tecnologiche.

Il package è diviso per responsabilità, così ogni modulo può essere
letto e testato in isolamento:

- config.py            -> impostazioni locali (data/config.json)
- database.py          -> connessione e schema SQLite
- models.py            -> modelli dati (Resource, ResourceStatus)
- security.py          -> validazione URL e protezione da SSRF
- bookmark_importer.py -> lettura dei preferiti HTML di Chrome/Edge
- article_extractor.py -> estrazione del contenuto delle pagine web
- lm_studio_client.py  -> comunicazione con LM Studio
- summarizer.py        -> generazione e validazione dei riassunti AI
- resource_service.py  -> casi d'uso (importa, elabora, cerca)

Flusso tipico di una risorsa:

    URL -> security (validazione) -> bookmark_importer / inserimento manuale
        -> database (salvataggio, stato "pending")
        -> article_extractor (testo) -> summarizer (LM Studio)
        -> database (riassunto, categoria, tag, stato "processed")
"""

__version__ = "0.1.0"
