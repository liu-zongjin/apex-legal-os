"""Cross-reference the approved manifest, never walk the case root or persist extracts."""

from __future__ import annotations

import re
import tempfile
from collections import defaultdict
from pathlib import Path
from time import monotonic

from fastapi import HTTPException

from .case_folder_materials import Entry, _copy, _stat_version
from .folder_organizer_classification import CHAT_RECORDS, in_bundle, phase, unknown
from .folder_organizer_filing import _submitter, is_register
from .folder_organizer_store import check, version


_RELATED = re.compile(
    r"证据册|庭审笔录|举证通知|补充意见|质证意见|代理意见|起诉状|答辩状|上诉状|材料收据|提交回执"
)
_OTHER = re.compile(r"范本|模板|参考|废弃|作废|另案|他案|仲裁|类案")
_FOOTER = re.compile(
    r"(被上诉人|上诉人|原告|被告|第三人)([\u4e00-\u9fff]{2,50}?)(?:补充)?证据册第(\d{1,3})页$"
)
_MAX_FILE = 100 * 1024 * 1024
_MAX_VOLUMES = 16


def reference(f):
    return is_register(f) or bool(_RELATED.search(Path(f["src"]).stem))


def _edition(src):
    path = Path(src)
    # A year alone must not join different editions such as _2026-05-01
    # and _2026-06-01. Multiple candidate version tags are ambiguous.
    if len(re.findall(r"[_-]\d{4,}", path.stem)) != 1:
        return None
    tags = re.findall(
        r"[_-](\d{4}[-_.]\d{1,2}[-_.]\d{1,2}|\d{4,8})(?!\d|[-_.]\d|年|月|日)", path.stem
    )
    return (path.parent, tags[0]) if len(tags) == 1 else None


def _register_pages(pdf, live):
    """Read only unambiguous sequence/page columns. Refuse gaps, overlaps or partial rows."""
    if not 1 < len(pdf) <= 8:
        return {}
    rows = {}
    number = 1
    for i in range(1, len(pdf)):
        live()
        words = pdf[i].get_text("words")
        heads = [w for w in words if w[4] == "序号"]
        ends = [w for w in words if w[4] == "页码"]
        if len(heads) != 1 or len(ends) != 1 or abs(heads[0][1] - ends[0][1]) > 6:
            return {}
        left, right = heads[0], ends[0]
        if left[2] >= right[0]:
            return {}

        def column(header):
            x = (header[0] + header[2]) / 2
            return sorted((w[1], w[4]) for w in words if w[1] > header[3]
                          and abs((w[0] + w[2]) / 2 - x) < 14 and re.match(r"\d", w[4]))

        seq, ranges = column(left), column(right)
        if not seq or len(seq) != len(ranges):
            return {}
        for (y, label), (y2, span) in zip(seq, ranges):
            match = re.fullmatch(r"(\d{1,3})(?:[-–—至](\d{1,3}))?", span)
            if not match or label != str(number) or abs(y - y2) > 6:
                return {}
            start, stop = int(match[1]), int(match[2] or match[1])
            if start != len(rows) + 1 or not start <= stop <= 480:
                return {}
            for n in range(start, stop + 1):
                rows[n] = (i + 1, number)
            number += 1
    return rows


def _register_hint(volume, hint):
    rows = volume.get("rows")
    if rows and hint["pages"]:
        hits = {rows[n] for n in hint["pages"]}
        if len(hits) == 1:
            page, number = hits.pop()
            hint.update(register=volume["register"], register_page=page, item_number=number)


def _cover(path, live):
    import fitz

    with fitz.open(path) as pdf:
        signer = _submitter(pdf[0].get_text()[:600]) if len(pdf) else ("", "")
        return signer, _register_pages(pdf, live) if all(signer) else {}


def _volume(path, src, title, covers, live):
    """A volume title alone is too weak. Bind its printed filer to this matter."""
    import fitz

    with fitz.open(path) as pdf:
        if not 0 < len(pdf) <= 480:
            return None
        pages = {}
        total = len(pdf)
        aligned = True
        for n, page in enumerate(pdf, 1):
            live()
            # Landscape attachments can carry a vertical folio along a side.
            # Inspect the margins only and reject inconsistent running labels.
            bounds = page.rect * page.derotation_matrix
            labels = set()
            for x0, y0, x1, y1 in (
                (0, 0.8, 1, 1),
                (0, 0, 1, 0.2),
                (0, 0, 0.12, 1),
                (0.88, 0, 1, 1),
            ):
                strip = fitz.Rect(
                    bounds.width * x0,
                    bounds.height * y0,
                    bounds.width * x1,
                    bounds.height * y1,
                )
                for line in page.get_text(clip=strip).splitlines():
                    footer = _FOOTER.fullmatch(re.sub(r"\s+", "", line))
                    if footer:
                        labels.add(footer.groups())
            if len(labels) > 1:
                return None
            if labels:
                role, name, folio = labels.pop()
                pages[n] = role, name
                aligned = aligned and int(folio) == n
    if len(set(pages.values())) != 1:
        return None
    role, name = next(iter(pages.values()))
    if set(re.findall(r"被上诉人|上诉人|原告|被告|第三人", Path(src).stem)) != {role}:
        return None
    # An abbreviated company name needs the matching edition's signed cover.
    cover = covers.get(_edition(src), set())
    if cover:
        if len(cover) != 1:
            return None
        signer, full = next(iter(cover))
        short = name.removesuffix("公司")
        if signer != role or len(short) < 2 or short not in full or full not in title:
            return None
    elif name not in title:
        return None
    return dict(
        party=role, stage=phase(src), pages=set(pages), name=full if cover else name,
        aligned_count=total if aligned and total == len(pages) else 0,
    )


def _inspect(root, f, live, operation):
    live()
    src = f["src"]
    check(version(root, src) == f["version"])
    with tempfile.TemporaryDirectory(prefix="stella-exhibits-") as tmp:
        target = Path(tmp) / ("input" + Path(src).suffix)
        try:
            _copy(root, Entry(1, src, _stat_version((root / src).stat())), target)
            live()
            check(version(root, src) == f["version"])
            return operation(target)
        except HTTPException as exc:
            if exc.status_code in (403, 409):
                raise
        except (ImportError, OSError, ValueError, IndexError, RuntimeError, KeyError):
            # Encrypted, unreadable and malformed documents retain ordinary AI review.
            pass
    return None


def _page_hints(hits, sources, **flags):
    pages = defaultdict(set)
    for key, page in hits:
        if key in sources:
            pages[key].add(page)
    return [
        dict(book=k, title=sources[k], pages=sorted(pages[k]), **flags)
        for k in sorted(pages)
    ]


def _compilation_hints(root, candidates, pictures, index, deadline, live, result):
    # The formal pass is over. Reuse its time, memory and placement limits,
    # but never admit a compilation ID into the volumes used to assign a party.
    sources = {}
    for f in candidates:
        if monotonic() >= deadline:
            result["incomplete"] = True
            return
        key = f["id"]

        def add(path, key=key):
            return index.add_compilation(path, key)

        if not _inspect(root, f, live, add):
            result["incomplete"] = True
            continue
        sources[key] = Path(f["src"]).name
    if not sources:
        return
    for f in pictures:
        if monotonic() >= deadline:
            result["incomplete"] = True
            break
        hits = _inspect(root, f, live, index.match)
        hints = _page_hints(hits or [], sources, compilation=True)
        if hints:
            result["hints"].setdefault(f["id"], []).extend(hints)


def build(root, files, title, live):
    """Only called after authorization, with plan.inputs. No inferences from neighbours."""
    from .folder_organizer_images import ImageIndex

    deadline = monotonic() + 45
    eligible = [
        f for f in files if f["supported"] and not f["keep"] and not f.get("locked")
    ]
    ordered = sorted(
        (f for f in eligible if reference(f)), key=lambda f: not is_register(f)
    )
    result = dict(references=[], links={}, hints={})
    budget = 2400
    for f in ordered[:32]:
        label = f["src"][-160:]
        if len(label) > budget:
            break
        result["references"].append(dict(id=f["id"], src=label))
        budget -= len(label)
    pdfs = [
        f
        for f in eligible
        if f["src"].lower().endswith(".pdf")
        and not _OTHER.search(f["src"])
        and "投诉" not in f["src"]
    ]
    books = [f for f in pdfs if "证据册" in Path(f["src"]).stem and not is_register(f)]
    compilations = [
        f
        for f in pdfs
        if not f.get("special")
        and not f.get("manual_labels")
        and f["version"][2] <= _MAX_FILE
        and not reference(f)
        and (
            re.search("群聊|私聊", stem := Path(f["src"]).stem)
            or CHAT_RECORDS.search(stem)
            and not re.search("通话|录音", stem)
        )
    ]
    if not books and not compilations:
        return result
    result["incomplete"] = True
    if len(books) > _MAX_VOLUMES or any(f["version"][2] > _MAX_FILE for f in books):
        return result
    covers = defaultdict(set)
    registers = defaultdict(list)
    editions = {_edition(f["src"]) for f in books}
    for f in pdfs:
        if monotonic() >= deadline:
            return result
        edition = _edition(f["src"])
        if (
            edition
            and edition in editions
            and is_register(f)
            and f["version"][2] <= _MAX_FILE
        ):
            record = _inspect(root, f, live, lambda path: _cover(path, live))
            registers[edition].append((f["id"], record[1] if record else {}))
            if record and all(record[0]):
                covers[edition].add(record[0])
    index, volumes = ImageIndex(), {}
    for book in books:
        key = book["id"]

        def add(path, book=book, key=key):
            info = _volume(path, book["src"], title, covers, live)
            live()
            index.add_book(path, key)
            return {"info": info}

        indexed = _inspect(root, book, live, add)
        if not indexed or not index.complete or monotonic() >= deadline:
            return result
        info = volumes[key] = indexed["info"]
        matches = registers.get(_edition(book["src"]), [])
        if info and len(matches) == 1:
            register, rows = matches[0]
            if rows and len(rows) == info["aligned_count"]:
                info.update(register=register, rows=rows)
    sources = {f["id"]: Path(f["src"]).name for f in books}

    def match(path):
        partial = []
        hits = index.match(path, partial=partial)
        if not hits and path.suffix.lower() == ".pdf" and monotonic() < deadline:
            live()
            return [], index.similar_pages(path, deadline), []
        if not hits and not partial and path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
            return [], index.similar_photo(path, deadline), []
        return hits, [], partial

    unmatched = []
    for f in eligible:
        if monotonic() >= deadline:
            break
        if (
            not in_bundle(f)
            or f.get("special")
            or f.get("manual_labels")
            or f["id"] in volumes
            or _OTHER.search(f["src"])
            or f["version"][2] > _MAX_FILE
            or Path(f["src"]).suffix.lower()
            not in {".png", ".jpg", ".jpeg", ".webp", ".pdf"}
        ):
            continue
        matches = _inspect(root, f, live, match) if books else None
        hits, similar, partial = matches or ([], [], [])
        if not hits:
            if similar:
                result["hints"][f["id"]] = _page_hints(similar, sources, similar=True)
            elif partial:
                result["hints"][f["id"]] = _page_hints(partial, sources, partial=True)
                continue
            if (
                compilations
                and not f["src"].lower().endswith(".pdf")
                and "投诉" not in f["src"]
            ):
                unmatched.append(f)
            continue
        # A visible match can still guide a human or the agent to the right
        # page when the book has no signature, or another procedure reused it.
        key = hits[0][0]
        pages = sorted({n for k, n in hits if k == key})
        position = dict(book=key, title=sources[key], pages=pages)
        result["hints"][f["id"]] = _page_hints(hits, sources)
        if "投诉" in f["src"] or any(
            not volumes.get(k) or n not in volumes[k]["pages"] for k, n in hits
        ):
            continue
        owners = {
            (volumes[k]["party"], volumes[k]["name"], volumes[k]["stage"])
            for k, _ in hits
        }
        if len(owners) != 1:
            continue
        role, _, stage = owners.pop()
        if not unknown(f.get("party")) and role != f["party"]:
            continue
        if stage and not unknown(f.get("stage")) and f["stage"] != stage:
            continue
        result["links"][f["id"]] = dict(
            **position,
            party=role,
            confirmed=bool(stage and stage == f.get("stage")),
        )
    else:
        result["incomplete"] = False
        available = _MAX_VOLUMES - len(books)
        if unmatched and available:
            _compilation_hints(
                root, compilations[:available], unmatched, index, deadline, live, result
            )
        if unmatched and len(compilations) > available:
            result["incomplete"] = True
    # A volume's printed source is a useful lookup even for a copy reused
    # in a complaint. Do not infer the filer of that copy from the volume.
    for hints in result["hints"].values():
        for hint in hints:
            volume = volumes.get(hint["book"])
            if volume and all(page in volume["pages"] for page in hint["pages"]):
                hint["book_party"] = volume["party"]
                _register_hint(volume, hint)
    for link in result["links"].values():
        _register_hint(volumes[link["book"]], link)
    live()
    return result


def show_compilation_clues(files):
    """Annotate response copies only. Never inherit party, filing date or reading coverage."""
    books = {
        f["id"]: f for f in files
        if f.get("preparation") and f["preparation"] != "归属未定"
        and f.get("action") == "review" and f.get("basis") == "ai"
        and f.get("reading", "").startswith(("已读正文", "部分正文", "完整调阅", "部分调阅"))
        and not (f.get("keep") or f.get("locked") or f.get("manual_labels"))
    }
    if not books:
        return
    for f in files:
        hint = f.get("book_match") or {}
        if not hint.get("compilation") or not hint.get("pages") or any(
            hint.get(k) for k in ("alternatives", "partial", "similar", "confirmed")
        ):
            continue
        book = books.get(hint.get("book"))
        if (not book or f.get("action") != "review" or f.get("basis") != "ai"
                or f.get("reading") != "未调阅" or not unknown(f.get("party", ""))
                or f.get("stage") != book.get("stage") or unknown(f.get("stage", ""))
                or f.get("keep") or f.get("locked") or f.get("manual_labels") or f.get("preparation")):
            continue
        f["related_preparation"] = book["preparation"]


def anchor(data, f):
    if (
        data["mode"] == "refine"
        or data["business"] != "court"
        or f.get("manual_labels")
        or f.get("locked")
    ):
        return None
    link = data.get("_crosscheck", {}).get("links", {}).get(f["id"])
    if not link or not link["confirmed"] or not in_bundle(f) or f.get("special"):
        return None
    return link


def contradiction(f, row, link):
    if not row.get("reading", "").startswith(
        ("已读正文", "部分正文", "完整调阅", "部分调阅")
    ):
        return False
    role = re.match("被上诉人|上诉人|原告|被告|第三人", row.get("party", ""))
    stage = phase(row.get("stage", ""))
    return bool(
        (role and role[0] != link["party"])
        or (stage and stage != f["stage"])
        or row.get("special")
    )


def anchored_row(f, row, link):
    """Correct only this exhibit. Never take another file's dates, events or group."""
    pages = "、".join(map(str, link["pages"][:12])) + (
        "等" if len(link["pages"]) > 12 else ""
    )
    return dict(
        row,
        party=link["party"],
        kind="证据",
        stage=f["stage"],
        special="",
        folders=[],
        event=f.get("event", ""),
        needs_content=False,
        group=f.get("group", ""),
        reason=f"原图与《{link['title']}》第{pages}页相符，册内标明举证方为{link['party']}。",
    )
