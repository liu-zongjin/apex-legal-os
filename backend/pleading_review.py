"""Local cross-checks on the delivered Word text, limited to sources actually cited."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path
import re
import unicodedata

from fastapi import HTTPException

from . import pleading_files as word, task_case_scope
from .workbuddy_tasks import _PDF_LOCK

_REF = re.compile(r"(?<![A-Za-z0-9])([CA][1-9]\d{0,7})(?![A-Za-z0-9])")
_PAGE = re.compile(r"(?:第\s*|(?<![A-Za-z])(?P<p>[pP])\.?\s*)(?P<pages>\d{1,6}(?:\s*[-—至~、,，]\s*\d{1,6}){0,24})\s*(?(p)(?!\d)|页)")
_VALUE = re.compile(r"(?<![\d.])(?P<n>-?\d{1,16}(?:,\d{3}){0,5}(?:\.\d{1,6})?)(?P<unit>[万亿]?)(?P<yuan>元)?(?![\d.])")
_QUOTE = re.compile(r'“([^”\n]{8,1500})”|"([^"\n]{8,1500})"')
_SCALE = {"":1,"万":10000,"亿":100000000}


def amounts_in(line, source=False):
    line = re.sub(r"(?<=\d)\s+(?=[万亿]?元)","",unicodedata.normalize("NFKC",line).replace("−","-"))
    for m in _VALUE.finditer(line):
        value = m["n"].replace(",","")
        if m["yuan"] or (source and "." in value) or (m.start() and m.string[m.start()-1]=="¥"):
            yield Decimal(value)*_SCALE[m["unit"]],m.group()


def _compact(line):
    return re.sub(r"\s+","",unicodedata.normalize("NFKC",line))


def _citations(lines):
    by_file = {}
    for line in lines:
        hits = list(_REF.finditer(line))
        for i,match in enumerate(hits):
            detail = line[match.end():hits[i+1].start() if i+1<len(hits) else None]
            pages = by_file.setdefault(match[1],{})
            for page in _PAGE.finditer(detail):
                for part in re.split("[、,，]",page["pages"]):
                    if len(pages)>=36:
                        pages[0] = None
                        break
                    bounds = re.split("[-—至~]",part)
                    start,end = int(bounds[0]),int(bounds[-1])
                    for n in range(start,min(end,start+36)+1):
                        pages.setdefault(n,None)
                    if len(bounds)>2 or end<start or end>start+36:
                        pages[0] = None
    return by_file


class SourceReview:
    """Never use a model's source summary as corroboration or open an uncited case file."""
    def __init__(self, task, db):
        self.task = task
        self.db = db
        self.cache = {}
        self.pages = 36
        self.scans = 3
        self.bytes = 64*1024**2
        self.chars = 600000

    def _pdf(self,pdf,numbers,scans,gaps):
        selected = numbers or range(1,len(pdf)+1)
        out = []
        for number in selected:
            if not self.pages or not self.chars:
                gaps.add("超出本次快速核对范围")
                break
            if not 1<=number<=len(pdf):
                gaps.add("引用页码超出范围")
                continue
            self.pages -= 1
            page = pdf[number-1]
            raw = page.get_text(sort=True).strip()
            if len(raw)<12 and numbers and self.scans:
                # Release the shared PDF lock before running any local recognizer.
                self.scans -= 1
                edge = max(page.rect.width,page.rect.height)
                if 0<edge<=3600:
                    pix = page.get_pixmap(dpi=max(1,min(216,int(1800*72/edge))),alpha=False)
                    scans.append((pix.tobytes("png"),pix.width,pix.height))
                    if raw:
                        out.append(raw)
                    continue
            if not raw:
                gaps.add("扫描页未能读取")
            out.append(raw[:self.chars])
            if len(raw)>self.chars:
                gaps.add("仅核对部分文字")
            self.chars -= len(out[-1])
        return out

    @staticmethod
    def _file(suffix,blob):
        if suffix in (".doc", ".docx"):
            if suffix == ".doc":
                from .task_legacy_doc import convert_doc
                blob = convert_doc(blob)
            parts = {}
            word.checked_package(blob,parts)
            return parts["正文"]
        return blob.decode("utf-8-sig")

    def _read(self,ref,pages):
        number = int(ref[1:])
        files = self.task["pleading"]["files"]
        gaps, scans = set(), []
        if ref in self.task["pleading"]["internal"]:
            return "",{"仅供内部分析"}
        if ref.startswith("A") and number<=len(files):
            name,blob = files[number-1]
            size = len(blob)
            entry = None
        elif ref.startswith("C") and number in self.task.get("opened",{}):
            scope = self.task["materials"]
            entry = scope.entries[number]
            name,size = entry.name,entry.version[3]
        else:
            return "",{"未调阅或编号无效"}
        suffix = Path(name).suffix.lower()
        if suffix not in (".txt",".md",".csv",".doc",".docx",".pdf"):
            return "",{"此格式需对照原件"}
        if size>self.bytes or not self.chars:
            return "",{"超出本次快速核对范围"}
        self.bytes -= size
        if entry is not None:
            scope.verify(self.db,entry)
            with task_case_scope._original(scope,entry) as (path,pdf):
                texts = self._pdf(pdf,pages,scans,gaps) if pdf is not None else [self._file(suffix,path.read_bytes())]
            scope.verify(self.db,entry)
        elif suffix==".pdf":
            import fitz
            with _PDF_LOCK, fitz.open(stream=blob,filetype="pdf") as pdf:
                texts = self._pdf(pdf,pages,scans,gaps)
        else:
            texts = [self._file(suffix,blob)]
        if scans:
            from .case_source_preview import _recognize_ocr_lines, _OCR_CHINESE
            for png,width,height in scans:
                lines = _recognize_ocr_lines(png,width,height,language=_OCR_CHINESE,timeout=5)
                if lines:
                    texts.append("\n".join(row["text"] for row in lines))
                    gaps.add("含本机识别的扫描页")
                else:
                    gaps.add("扫描页未能读取")
        if suffix!=".pdf":
            if len(texts[0])>self.chars:
                gaps.add("仅核对部分文字")
            texts[0] = texts[0][:self.chars]
            self.chars -= len(texts[0])
        return "\n".join(texts),gaps

    def _label(self,ref,pages):
        n = int(ref[1:])
        files = self.task["pleading"]["files"]
        name = files[n-1][0] if ref.startswith("A") and n<=len(files) else (
            self.task.get("opened",{}).get(n) if ref.startswith("C") else None)
        if not name:
            return ref
        title = "《"+Path(name).name+"》"
        if name.lower().endswith(".pdf") and pages:
            numbers = list(pages)
            if 0 not in pages:
                if len(numbers)<=4:
                    title += "第"+"、".join(map(str,numbers))+"页"
                else:
                    title += "第"+str(numbers[0])+"页等"
        return title

    def check(self,parts,notes,title,checks):
        amounts,quotes = {},{}
        for i,line in enumerate(parts["正文"].splitlines(),1):
            for number,literal in amounts_in(line):
                amounts.setdefault(number,(i,literal))
            for a,b in _QUOTE.findall(line):
                quotes.setdefault(_compact(a or b),i)
        if not (amounts or quotes):
            return ""
        excerpts,limits = [],{}
        refs = _citations(notes)
        for ref,pages in refs.items():
            label = self._label(ref,pages)
            key = (ref,tuple(pages))
            if key not in self.cache:
                if len(self.cache)>=24:
                    limits.setdefault("超出本次快速核对范围",[]).append(label)
                    break
                try:
                    self.cache[key] = self._read(ref,pages)
                except HTTPException as exc:
                    if exc.status_code in (403,409):
                        raise
                    self.cache[key] = "",{"原件文字不可用"}
                except (OSError,UnicodeError,ValueError,RuntimeError):
                    self.cache[key] = "",{"原件文字不可用"}
            excerpt,gaps = self.cache[key]
            if excerpt:
                excerpts.append(excerpt)
            for reason in gaps:
                limits.setdefault(reason,[]).append(label)
        evidence = "\n".join(excerpts)
        where = "、".join(self._label(key,refs[key]) for key in list(refs)[:3])+("等" if len(refs)>3 else "")
        if not evidence.strip():
            labels = "和".join(k for k,v in (("金额",amounts),("引文",quotes)) if v)
            checks.setdefault("核对范围",[]).append(title+"的"+labels+"需对照原件。"+
                ((where+" "+("、".join(limits) or "没有可用文字")) if refs else "没有可定位的材料编号。"))
            return ""
        if limits:
            detail = "，".join("、".join(files[:4])+" "+reason for reason,files in limits.items())
            checks.setdefault("核对范围",[]).append(title+"仅比对可读文字。"+detail+"，请对照原图或原件。")
        known = {value for value,_ in amounts_in(evidence,True)}
        # A hit only supports a literal. It does not establish the payee, calculation or legal conclusion.
        missing = [f"第{i}段 {literal}" for value,(i,literal) in amounts.items() if value not in known]
        if missing:
            checks.setdefault("金额",[]).append(title+" "+"、".join(missing[:6])+
                (" 等 "+str(len(missing))+" 处" if len(missing)>6 else "")+"。在"+where+"的可读文字中未找到，请核对原数或算式。")
        compact = "\n".join(_compact(s) for s in excerpts)
        missing = sorted({n for quote,n in list(quotes.items())[:100] if quote not in compact})
        if missing:
            checks.setdefault("引文",[]).append(title+"第"+"、".join(map(str,missing[:10]))+
                "段的引文未在"+where+"的可读文字中逐字找到，请对照原文或法条。")
        if len(quotes)>100:
            checks.setdefault("核对范围",[]).append(title+"仅核对前 100 条不同引文。")
        return evidence
