import os

from backend.citation_preview_cache import reuse_pdf_citation


def test_located_preview_is_reused_until_source_or_citation_changes(tmp_path):
    source = tmp_path / 'sample.pdf'
    source.write_bytes(b'first')
    calls = []

    @reuse_pdf_citation
    def render(path, page, quote):
        calls.append((page, quote))
        return (path.read_bytes(), 'local_ocr', 0.25), page

    assert render(source, 1, '引句甲') == ((b'first', 'local_ocr', 0.25), 1)
    assert render(source, 1, '引句甲')[0][0] == b'first'
    assert len(calls) == 1
    render(source, 1, '引句乙')
    render(source, 2, '引句甲')
    assert len(calls) == 3

    replacement = tmp_path / 'replacement.pdf'
    replacement.write_bytes(b'other')
    stamp = source.stat().st_mtime_ns
    os.utime(replacement, ns=(stamp, stamp))
    replacement.replace(source)
    assert render(source, 1, '引句甲')[0][0] == b'other'
    assert len(calls) == 4


def test_unavailable_recognition_can_be_retried(tmp_path):
    source = tmp_path / 'sample.pdf'
    source.touch()
    responses = iter([((b'', 'unavailable', None), 1), ((b'located', 'local_ocr', 0.25), 1)])
    render = reuse_pdf_citation(lambda path, page, quote: next(responses))

    assert render(source, 1, '引句甲')[0][1] == 'unavailable'
    assert render(source, 1, '引句甲')[0][1] == 'local_ocr'
    assert render(source, 1, '引句甲')[0][0] == b'located'
