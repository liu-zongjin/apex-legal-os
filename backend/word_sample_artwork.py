"""Local-only artwork for the editable Word layout renderer.

A private sidecar holds decoded raster pixels, numeric positions and printable
labels. It never contains a document part, URL target, field instruction or
drawing XML. The public formatting profile still has only styles and slots.
"""
from __future__ import annotations

from base64 import b64decode, b64encode
from copy import deepcopy
from io import BytesIO
import re

from lxml import etree as ET

from .word_sample import A, DOC_TYPES, W, _num
from .word_sample_furniture import (
    _LABEL, _MC, _R, _SLOTS, _SPACE_NAME, _WP, _WPS, _blocks, _children,
    _drawing, _labels, _position_shape, _render_paragraph, _segments,
)

_MAX_IMAGES = 32
_MAX_BYTES = 4 * 1024 * 1024
_SEAL = re.compile(r"印章|盖章|公章|签章|签名|签字|骑缝|签署|signature|seal|stamp", re.I)


def _raster(blob):
    # Only re-encode actual pixels. Drop EXIF, XMP, comments, thumbnails,
    # appended files and alternate frames. Never instantiate a vector decoder.
    from PIL import Image, ImageChops
    if len(blob) > _MAX_BYTES:
        return
    try:
        with Image.open(BytesIO(blob), formats=("PNG", "JPEG")) as src:
            if src.width * src.height > 6000000 or getattr(src, "is_animated", False):
                return
            if src.mode == "CMYK":
                # Writer subtracts both inks from white. Pillow's default
                # multiplicative conversion lightens mixed-ink letterheads.
                cyan, magenta, yellow, black = src.split()
                white = ImageChops.invert(black)
                image = Image.merge("RGB", tuple(ImageChops.subtract(white, ink)
                                                  for ink in (cyan, magenta, yellow)))
            else:
                image = src.convert("RGBA" if "A" in src.mode or "transparency" in src.info else "RGB")
        if image.width < 2*image.height:
            # Unlabelled scans of red seals can occur on stationery too.
            preview = image.convert("RGB").resize((64,64))
            if sum(r>100 and r>max(g,b)+40 for r,g,b in preview.getdata()) >= 40:
                return
        image.info.clear()
        out = BytesIO()
        image.save(out, "PNG")
        if out.tell() <= _MAX_BYTES:
            return out.getvalue()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return


def _pale_backdrop(data):
    # Only pale, opaque, neutral backgrounds with broad shapes. Reject
    # scans, coloured marks, dark strokes and dense rows of small glyphs.
    from PIL import Image, ImageChops
    with Image.open(BytesIO(data)) as image:
        if image.mode != "RGB" or min(image.size) < 100:
            return False
        if min(lo for lo, _ in image.getextrema()) < 180:
            return False
        red, green, blue = image.split()
        if any(ImageChops.difference(red, channel).getextrema()[1] > 5 for channel in (green,blue)):
            return False
        small = red.resize((160,64)).point(lambda n: 255 if n<230 else 0)
        for mask in (small, small.transpose(Image.Transpose.ROTATE_90)):
            data = mask.tobytes()
            if any(data[i:i+mask.width].count(b"\xff\x00")>3 for i in range(0,len(data),mask.width)):
                return False
        return True


class _Pictures:
    def __init__(self):
        self.data = []
        self._index = {}
        self._remaining = _MAX_BYTES
        self.backdrops = set()

    def get(self, drawing, part):
        from docx.opc.constants import RELATIONSHIP_TYPE as RT
        blip = drawing.find(".//" + A + "blip")
        if blip is None:
            return
        rel = part.rels.get(blip.get(_R+"embed"))
        if not rel or rel.is_external or rel.reltype != RT.IMAGE:
            return
        image = rel.target_part
        if image.content_type not in ("image/png", "image/jpeg"):
            return
        if image in self._index:
            return self._index[image]
        if len(self._index) >= _MAX_IMAGES or not self._remaining:
            return
        self._index[image] = None
        data = _raster(image.blob)
        if not data or len(data) > self._remaining:
            return
        self._remaining -= len(data)
        if _pale_backdrop(data):
            self.backdrops.add(len(self.data))
        self._index[image] = len(self.data)
        self.data.append(b64encode(data).decode("ascii"))
        return self._index[image]


def _theme(doc):
    """Resolve the source colour/style matrix locally. No theme parts are stored."""
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    for rel in doc.part.rels.values():
        if rel.reltype != RT.THEME or rel.is_external:
            continue
        blob = rel.target_part.blob
        if len(blob)>512*1024:
            break
        try:
            tree = ET.fromstring(blob, ET.XMLParser(resolve_entities=False, no_network=True, load_dtd=False))
        except ET.XMLSyntaxError:
            break
        if not tree.getroottree().docinfo.doctype:
            return tree
    return ET.Element(A+"theme")


def _color(node, theme, base=None):
    """Resolve scheme placeholders to RGB before applying ordered colour transforms."""
    if node is None or not len(node):
        return
    child = node[0]
    value = child.get("val","")
    changes = []
    if child.tag==A+"schemeClr":
        if value=="phClr" and base:
            value,changes = base[0],list(base[1])
        else:
            slot = {"tx1":"dk1","tx2":"dk2","bg1":"lt1","bg2":"lt2"}.get(value,value)
            if not re.fullmatch(r"(?:dk[12]|lt[12]|accent[1-6]|hlink|folHlink)",slot):
                return
            rgb = theme.find(f".//{A}clrScheme/{A}{slot}/{A}srgbClr")
            system = theme.find(f".//{A}clrScheme/{A}{slot}/{A}sysClr")
            value = rgb.get("val","") if rgb is not None else system.get("lastClr","") if system is not None else ""
    elif child.tag!=A+"srgbClr":
        return
    if not re.fullmatch(r"[0-9a-fA-F]{6}",value) or len(child)>12:
        return
    for tag in child:
        if tag.tag not in (A+"lumMod",A+"satMod",A+"lumOff",A+"satOff",A+"shade",A+"tint",A+"alpha"):
            return
        key = tag.tag[len(A):]
        n = _num(tag.get("val"))
        if n is None or not (-100000 if key.endswith("Off") else 0)<=n<=(400000 if key.endswith("Mod") else 100000):
            return
        changes.append([key,n])
    return [value,changes]


def _vector(shape,theme):
    """Read only unlabelled rectangles and straight connectors, never arbitrary paths."""
    props = shape.find(_WPS+"spPr")
    geom = props.find(A+"prstGeom") if props is not None else None
    if geom is None or geom.get("prst") not in ("rect","line","straightConnector1"):
        return
    result = {"geometry":geom.get("prst")}
    transform = props.find(A+"xfrm")
    if transform is not None:
        for key in ("flipV","flipH"):
            if transform.get(key) in ("true","1"):
                result[key] = True

    def reference(kind):
        ref = shape.find(f"{_WPS}style/{A}{kind}Ref")
        index = _num(ref.get("idx"),0) if ref is not None else 0
        entries = theme.find(f".//{A}fmtScheme/{A}{kind}StyleLst")
        default = entries[index-1] if entries is not None and 1<=index<=min(16,len(entries)) else None
        return default,_color(ref,theme)

    if result["geometry"]=="rect":
        default,base = reference("fill")
        fill = next((n for n in props if n.tag in (A+"solidFill",A+"noFill",A+"gradFill")),default)
        if fill is not None and fill.tag==A+"solidFill":
            if color := _color(fill,theme,base):
                result["solid"] = color
        elif fill is not None and fill.tag==A+"gradFill":
            linear = fill.find(A+"lin")
            angle = linear.get("ang","") if linear is not None else ""
            stops = fill.findall(f"{A}gsLst/{A}gs")
            if not re.fullmatch("[0-9]{1,8}",angle) or int(angle)>21600000 or not 2<=len(stops)<=16:
                return
            colors = []
            for stop in stops:
                pos = _num(stop.get("pos"))
                color = _color(stop,theme,base)
                if pos is None or not 0<=pos<=100000 or not color:
                    return
                colors.append([pos,color])
            result["gradient"] = dict(stops=colors,angle=int(angle),scaled=linear.get("scaled") in ("1","true"))
    default,base = reference("ln")
    line = props.find(A+"ln")
    if line is None:
        line = default
    if line is not None and line.find(A+"noFill") is None:
        width = _num(line.get("w"),_num(default.get("w")) if default is not None else None)
        fill = line.find(A+"solidFill")
        if fill is None and default is not None:
            fill = default.find(A+"solidFill")
        color = _color(fill,theme,base)
        if width and 0<width<=254000 and color:
            result["stroke"] = dict(width=width,color=color)
            for key in ("headEnd","tailEnd"):
                arrow = line.find(A+key)
                if arrow is not None and arrow.get("type") in ("arrow","triangle","diamond","oval","stealth"):
                    result[key] = {"type":arrow.get("type"), **{
                        k:arrow.get(k) for k in ("w","len") if arrow.get(k) in ("sm","med","lg")}}
    if "stroke" in result or "solid" in result or "gradient" in result:
        return result


def _graphic(drawing, part, pictures, *, theme=None):
    """Read geometry for pictures, straight rules and bounded body vectors."""
    if any(_SEAL.search(value) for node in drawing.iter() for key, value in node.attrib.items()
           if key in ("descr", "name", "title")):
        return
    extent = drawing.find(".//"+_WP+"extent")
    if extent is None:
        return
    size = [_num(extent.get(k),-1) for k in ("cx", "cy")]
    if not all(0 <= n <= 18000000 for n in size) or not any(size) or (theme is None and not all(size)):
        return
    result = {"box": size}
    if drawing.find(_WP+"anchor") is not None:
        pos = _drawing(drawing, position_only=True).get("anchor")
        if not pos:
            return
        result["anchor"] = pos
    elif drawing.find(_WP+"inline") is None:
        return
    # In an inline drawing an explicit zero distance overrides the reader's
    # default inset. Omission can shift a wide banner by roughly nine points.
    distances = {key: _num(drawing[0].get(key)) for key in ("distL", "distR", "distT", "distB")}
    result["distances"] = {k:v for k,v in distances.items() if v is not None and 0 <= v <= 1800000}
    effect = drawing.find(".//"+_WP+"effectExtent")
    if effect is not None:
        offsets = {k: _num(effect.get(k), 0) for k in "ltrb"}
        if all(abs(v) <= 1800000 for v in offsets.values()):
            result["effect"] = offsets
    if theme is not None:
        shape = drawing.find(f"{_WP}anchor/{A}graphic/{A}graphicData/{_WPS}wsp")
        if (shape is None or next(drawing.iter(W+"txbxContent",W+"t",A+"t",A+"blip",A+"custGeom"),None) is not None
                or any(n.get("hidden") in ("1","true") or any(k.startswith(_R) for k in n.attrib)
                       for n in drawing.iter())):
            return
        if vector := _vector(shape,theme):
            return dict(result,vector=vector)
        return
    geom = drawing.find(".//"+A+"prstGeom")
    if geom is not None and geom.get("prst") in ("line", "straightConnector1"):
        line = drawing.find(".//"+A+"ln")
        color = drawing.find(f".//{A}ln/{A}solidFill/{A}srgbClr")
        width = _num(line.get("w"),0) if line is not None else 0
        if color is not None and re.fullmatch("[0-9a-fA-F]{6}", color.get("val","")) and 0 < width <= 254000:
            return dict(result, rule=width, color=color.get("val"), geometry=geom.get("prst"))
        return
    if geom is not None and geom.get("prst") != "rect":
        return
    crop = drawing.find(".//"+A+"srcRect")
    if crop is not None:
        offset = {k: _num(crop.get(k),0) for k in "ltrb"}
        if any(abs(v)>100000 for v in offset.values()) or any(offset[a]+offset[b]>=99000 for a,b in ("lr","tb")):
            return
        result["crop"] = offset
    index = pictures.get(drawing, part)
    if index is not None:
        return dict(result, picture=index)


def _printed_labels(p):
    if any(next(p.iter(W+k), None) is not None for k in ("vanish", "webHidden", "specVanish")):
        return []
    fields = next(p.iter(W+"fldChar", W+"fldSimple"), None) is not None
    labels = []
    for _, item in _segments(p, printed=True):
        text = item.get("text", "")
        if not text or text in ("\n", "\t") or (fields and not item.get("label") and _LABEL.fullmatch(text)):
            continue
        if text.strip():
            labels.append([text,""])
        elif labels:
            # A separate space is not part of the preceding link. Merging
            # the runs changes justification and extends the underline.
            labels[-1][1] += text
    return labels


def _generic(text):
    # New matter: recognise an institutional running head, not a client,
    # addressee, reference number, date, personal name or arbitrary annotation.
    value = "".join(text.split())
    return value in DOC_TYPES or bool(re.fullmatch(
        r"(?!.*(?:申请|原告|被告|诉讼|案件|委托|代理人))[\u4e00-\u9fff]{2,30}律师事务所|"
        r"[a-zA-Z]{2,48}(?:LawFirm|Lawyers)", value))


def _drawings(p):
    for run in _children(p):
        if run.tag != W+"r":
            continue
        for obj in run:
            if obj.tag == W+"drawing":
                yield obj
            elif obj.tag == _MC+"AlternateContent":
                shape = obj.find(_MC+"Choice/"+W+"drawing")
                if shape is not None:
                    yield shape


def _active_sections(doc, slot):
    """Skip hidden first/even parts unless a following linked section uses them."""
    active = set()
    previous = None
    for i, section in enumerate(doc.sections):
        if not getattr(section,slot).is_linked_to_previous:
            previous = i
        if not slot.startswith("first_") or section.different_first_page_header_footer:
            active.add(previous)
    return active


def _blank_positions(doc):
    """Identify empty hosts locally, including a paragraph ending a section."""
    from .word_sample_toc import _text
    section = visible = 0
    pending = []
    for p in doc.paragraphs[:48]:
        end = p._p.find(f"{W}pPr/{W}sectPr") is not None
        filled = bool(_text(p._p))
        if not filled:
            pending.append(p)
        if end or filled:
            for distance, host in enumerate(reversed(pending),1):
                yield (section, visible, distance), host
            pending.clear()
        if end:
            section += 1
            visible = 0
        elif filled:
            visible += 1
    for distance, host in enumerate(reversed(pending),1):
        yield (section, visible, distance), host


def _visible_paragraphs(doc):
    from .word_sample_toc import _text
    return [p for p in doc.paragraphs[:2000] if _text(p._p)]


def capture(doc):
    """Capture only bounded local assets for the supported layout slots."""
    pictures = _Pictures()
    sections = [{} for _ in range(min(len(doc.sections),24))]
    budget = 16000
    for slot in _SLOTS:
        if slot.startswith("even_") and not doc.settings.odd_and_even_pages_header_footer:
            continue
        active = _active_sections(doc, slot)
        for i, entry in enumerate(sections):
            if i not in active:
                continue
            area = getattr(doc.sections[i],slot)
            rows = []
            for p, _ in _blocks(area._element, []):
                if len(rows) == 16:
                    break
                row = {}
                labels = _printed_labels(p)
                n = sum(len(t) + len(spaces) for t, spaces in labels)
                if 0 < n <= min(1024,budget) and len(labels)<=48:
                    row["labels"] = labels
                    budget -= n
                for shape in _drawings(p):
                    if len(row.get("images",())) >= 8:
                        break
                    asset = _graphic(shape, area.part, pictures)
                    if asset:
                        row.setdefault("images", []).append(asset)
                rows.append(row)
            if any(rows):
                entry[slot] = rows
    body = []
    # Floating cover graphics sit on otherwise blank lines. Position them
    # within the gap before the next visible paragraph, including sectPr hosts.
    for (section, visible, distance), p in _blank_positions(doc):
        for shape in _drawings(p._p):
            if len(body)>=16 or shape.find(_WP+"anchor") is None:
                continue
            if shape.find(".//"+W+"txbxContent") is not None:
                continue
            asset = _graphic(shape, doc.part, pictures)
            if not asset:
                continue
            anchor = asset["anchor"]
            if (section == 0 and visible <= 8 and asset.get("picture") in pictures.backdrops
                    and anchor["behind"] and not anchor.get("wrap") and anchor["HRef"]=="page"
                    and asset["box"][0] >= 0.9 * (doc.sections[0].page_width or 7500000)):
                asset["backdrop"] = True
            body.append(dict(asset, section=section, before=visible, distance=distance))
    # Native shapes can also be anchored directly to text well beyond the
    # cover. Their positions are meaningful only in the original document.
    vectors = []
    if next(doc._element.body.iter(_WPS+"wsp"),None) is not None:
        theme = _theme(doc)
        visible = _visible_paragraphs(doc)
        for i,p in enumerate(visible):
            if len(vectors)>=32:
                break
            if next(p._p.iter(W+"vanish",W+"webHidden",W+"specVanish",W+"fldChar",W+"instrText"),None) is not None:
                continue
            for drawing in _drawings(p._p):
                if len(vectors)>=32:
                    break
                asset = _graphic(drawing,doc.part,pictures,theme=theme)
                if asset:
                    vectors.append(dict(asset,paragraph=i))
    if not any(sections) and not body and not vectors:
        return {}
    result = {"sections": sections, "body": body, "pictures": pictures.data}
    if vectors:
        result.update(vectors=vectors,paragraphs=len(visible))
    return result


def _paint_vector(shape, vector):
    def paint_color(node, color):
        rgb = ET.SubElement(node,A+"srgbClr",val=color[0])
        for name,n in color[1]:
            ET.SubElement(rgb,A+name,val=str(n))

    shape[0].attrib.clear()
    if vector["geometry"]!="rect":
        shape[0].tag = _WPS+"cNvCnPr"
    props = shape.find(_WPS+"spPr")
    props.find(A+"prstGeom").set("prst",vector["geometry"])
    for key in ("flipV","flipH"):
        if vector.get(key):
            props.find(A+"xfrm").set(key,"1")
    fill = props.find(A+"noFill")
    if "solid" in vector:
        fill.tag = A+"solidFill"
        paint_color(fill,vector["solid"])
    elif "gradient" in vector:
        gradient = vector["gradient"]
        fill.tag = A+"gradFill"
        fill.set("rotWithShape","1")
        stops = ET.SubElement(fill,A+"gsLst")
        for pos,color in gradient["stops"]:
            paint_color(ET.SubElement(stops,A+"gs",pos=str(pos)),color)
        ET.SubElement(fill,A+"lin",ang=str(gradient["angle"]),scaled=str(int(gradient["scaled"])))
    if "stroke" in vector:
        line = props.find(A+"ln")
        line.clear()
        line.set("w",str(vector["stroke"]["width"]))
        paint_color(ET.SubElement(line,A+"solidFill"),vector["stroke"]["color"])
        for key in ("headEnd","tailEnd"):
            if key in vector:
                ET.SubElement(line,A+key,vector[key])
    ET.SubElement(shape,_WPS+"bodyPr")


def _paint(run, item, pictures):
    from .word_sample_furniture import _blank_shape
    width,height = item["box"]
    if "vector" in item:
        inline,shape = _blank_shape(run,item["box"],textbox=True)
        inline.find(_WP+"docPr").set("name","Layout shape")
        _paint_vector(shape,item["vector"])
    elif "rule" in item:
        inline, shape = _blank_shape(run, item["box"], textbox=True)
        shape[0].tag = _WPS+"cNvCnPr"
        shape[0].attrib.clear()
        props = shape.find(_WPS+"spPr")
        props.find(A+"prstGeom").set("prst", item["geometry"])
        line = props.find(A+"ln")
        line.clear()
        line.set("w", str(item["rule"]))
        ET.SubElement(ET.SubElement(line, A+"solidFill"), A+"srgbClr", val=item["color"])
        ET.SubElement(line,A+"round")
        ET.SubElement(shape,_WPS+"bodyPr")
    else:
        data = b64decode(pictures[item["picture"]], validate=True)
        inline = run.add_picture(BytesIO(data), width=width, height=height)._inline
        if "crop" in item:
            inline.find(".//"+A+"blip").addnext(ET.Element(A+"srcRect",{k:str(v) for k,v in item["crop"].items()}))
    for key, value in item.get("distances",{}).items():
        inline.set(key, str(value))
    if "effect" in item:
        inline.find(_WP+"extent").addnext(ET.Element(_WP+"effectExtent", {k:str(v) for k,v in item["effect"].items()}))
    if "anchor" in item:
        _position_shape(inline,item["anchor"])


def _reusable(image, kind):
    # Negative source offsets add padding around a logo. Only positive
    # cropping can conceal parts of the picture that should stay private.
    w,h = image["box"]
    return "rule" in image or (w >= 1000000 and h <= 1300000
                               and w >= h*(2.5 if kind=="header" else 8)
                               and all(v <= 15000 for v in image.get("crop",{}).values()))


def _restore_area(doc, area, kind, rows, learned, pictures, layout, same):
    from docx.text.paragraph import Paragraph
    from docx.text.run import Run
    blocks = list(_blocks(area._element, []))
    if len(rows) != len(learned) or len(blocks) != len(rows):
        return
    override = layout.get(kind+"_text","")
    labels = iter(_labels(rows,override))
    sample = layout["sample"]
    logo = sample["page"].get("useLogo",True) and not layout.get("use_stella_logo")
    for (p,_), raw, saved in zip(blocks,rows,learned):
        runs = raw["runs"]
        values = [next(labels,"") for token in runs if token.get("label")]
        if not saved:
            continue
        row = deepcopy(raw)
        restore = False
        text = saved.get("labels",[])
        if text and not override and (same or _generic("".join(t for t, _ in text))):
            if len(values)==len(text):
                printed = iter(text)
                tokens = []
                for token in row["runs"]:
                    tokens.append(token)
                    if token.pop("label", False):
                        token["text"], spaces = next(printed)
                        if spaces:
                            style = {k:v for k,v in token.get("style",{}).items() if k in ("sz","szCs")}
                            tokens.append(dict(text=spaces, style=style))
                row["runs"] = tokens
                restore = True
            elif (same and not values and len(text)==1 and text[0][0].isascii() and text[0][0].isdecimal()
                  and len(runs)==1 and runs[0].get("field")=="PAGE"):
                # A literal footer can repeat on several physical pages.
                row["runs"] = [dict(text=text[0][0],style=runs[0].get("style",{}))]
                restore = True
        images = [x for x in saved.get("images",[]) if same or _reusable(x,kind)]
        rules = [x for x in images if "rule" in x]
        photos = [x for x in images if "picture" in x and (kind=="footer" or logo)]
        if not restore and not rules and not photos:
            continue
        existing = [r for r in p.findall(W+"r") if r.find(".//"+A+"blip") is not None]
        if existing and not photos:
            # Preserve an explicit Stella image when only text is replaced.
            if not restore:
                continue
        for token in row["runs"]:
            if "logoWidth" in token and (photos or existing):
                token["space"] = token.get("inlineBox", [12700,12700])
                del token["logoWidth"]
        para = Paragraph(p,area)
        para.clear()
        if p.pPr is not None:
            p.remove(p.pPr)
        _render_paragraph(doc, para, row, kind, layout, None, iter(values))
        blanks = [r for r in p.findall(W+"r") if r.find(f'.//{_WP}docPr[@name="{_SPACE_NAME}"]') is not None]
        for blank, image in zip(blanks,photos):
            run = Run(blank,para)
            run.clear()
            _paint(run,image,pictures)
        if not photos:
            for blank, old in zip(blanks,existing):
                p.replace(blank,old)
        for image in rules + photos[len(blanks):]:
            _paint(para.add_run(),image,pictures)


def apply(doc, assets, *, same_content, layout, pages=None):
    """Recreate native Word drawings after body, sections and running heads."""
    if not assets:
        return
    profile = layout["sample"]
    original = [profile["page"]] + [item["page"] for item in profile.get("sections",())]
    pictures = assets.get("pictures",[])
    sections = assets.get("sections",[])
    # Section restoration preserves the list objects even where it merges
    # inherited slots. Two visually identical slots can carry different logos.
    owners = {id(rows): learned[slot]
              for page,learned in zip(original,sections)
              for slot,rows in page.get("furniture",{}).items() if slot in learned}
    active = pages if pages is not None else original
    for section, page in zip(doc.sections,active):
        for slot,(kind,_) in _SLOTS.items():
            rows = page.get("furniture",{}).get(slot)
            if not rows or id(rows) not in owners:
                continue
            area = getattr(section,slot)
            if not area.is_linked_to_previous:
                _restore_area(doc,area,kind,rows,owners[id(rows)],pictures,layout,same_content)
    if assets.get("body") and len(active)==len(sections):
        hosts = dict(_blank_positions(doc))
        for item in assets["body"]:
            if not same_content and not item.get("backdrop") and "rule" not in item:
                continue
            p = hosts.get((item["section"],item["before"],item["distance"]))
            if p is not None:
                _paint(p.add_run(),item,pictures)
    if same_content and assets.get("vectors"):
        hosts = _visible_paragraphs(doc)
        if len(hosts)==assets["paragraphs"]:
            for item in reversed(assets["vectors"]):
                p = hosts[item["paragraph"]]
                run = p.add_run()
                p._p.insert(int(p._p.pPr is not None),run._r)
                _paint(run,item,pictures)
