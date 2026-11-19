"""Мудборд: волна 5 (`21-wave5-spec.md`), с 19.11 — v4 (`docs/research/moodboard-v4-2026-11-18`)."""

from __future__ import annotations

_IPTC_SOURCE = "http://cv.iptc.org/newscodes/digitalsourcetype/"


def ai_xmp(composite: bool = False) -> bytes:
    """Невидимая метка ИИ в JPEG (решение владельца 23.10, гейты 22.10 п. 7): XMP с IPTC
    `DigitalSourceType`. Коллаж — `trainedAlgorithmicMedia`; картинка шеринга — коллаж с нашими
    словами и палитрой, `compositeWithTrainedAlgorithmicMedia`. По ней соцсети ставят «ИИ» сами."""
    kind = "compositeWithTrainedAlgorithmicMedia" if composite else "trainedAlgorithmicMedia"
    return (
        '<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>'
        '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        '<rdf:Description rdf:about="" xmlns:Iptc4xmpExt="http://iptc.org/std/Iptc4xmpExt/2008-02-29/">'
        f"<Iptc4xmpExt:DigitalSourceType>{_IPTC_SOURCE}{kind}</Iptc4xmpExt:DigitalSourceType>"
        '</rdf:Description></rdf:RDF></x:xmpmeta><?xpacket end="w"?>'
    ).encode()
