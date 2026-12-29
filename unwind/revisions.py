"""Bring a sequence of ordinary saved folders into a new, local history."""

from __future__ import annotations

import os
from pathlib import Path

from . import require
from .documents import parse
from .journal import MAX_TOTAL, Folder


def read_copies(folder, earlier, private):
    """Validate the full selection before opening a journal. Never order by file mtime."""
    sources = earlier if isinstance(earlier, list) else [earlier]
    require(1 <= len(sources) <= 24, "Choose one to 24 earlier folders, oldest first.")
    private = Path(private).resolve()
    identities = [folder.identity]
    files, _ = folder.scan()
    require(files, "No supported files in today's folder.")
    total = 0
    fields = 0
    records = []
    for path in sources:
        require(isinstance(path, (str, Path)) and path, "Select a folder of earlier versions.")
        old = Folder(path)
        try:
            require(
                old.identity not in identities
                and not old.path.is_relative_to(private)
                and not private.is_relative_to(old.path),
                "Choose each earlier folder once, separate from today’s files and private history.",
            )
            identities.append(old.identity)
            names = set(os.listdir(old.fd)) & files.keys()
            require(names, "Each earlier folder needs at least one matching filename.")
            docs = {}
            for name in sorted(names):
                raw, _ = old.read(name)
                total += len(raw)
                require(total <= 4 * MAX_TOTAL, "Select fewer copies, up to 160 MB combined.")
                docs[name] = parse(name, raw)
                fields += len(docs[name].fields)
                require(fields <= 200000, "Select fewer earlier documents.")
            old.verify()
            records.append(docs)
        finally:
            os.close(old.fd)
    require(folder.scan(files)[0] == files, "Today's files changed during import. Check them again.")
    return records, files, folder.identity


def import_copies(journal, copies):
    records, files, identity = copies
    require(not journal.snapshots, "Use a new history for saved revisions.")
    require(
        journal.folder.identity == identity and journal.folder.scan(files)[0] == files,
        "The selected folder changed while connecting.",
    )
    for i, docs in enumerate(records, 1):
        journal.capture(
            f"Saved copy {i}", "Imported", archived=docs, origin={"kind": "copies", "position": i}
        )
    journal.capture("Current files", "On this Mac")
    require(journal.current == files, "The current documents changed. Check the folder again.")
    journal.verify_current()
