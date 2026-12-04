# Copyright (C) 2026 Salih Eroğul
# This file is covered by the GNU General Public License, version 2 or later (COPYING.txt).
#
# NetOkur for NVDA, Dosya Okur: the text of a document as pages (or EPUB chapters) of
# paragraphs, as in the NetOkur program (Belge.cs). Plain text, DOCX and EPUB are read
# here with Python's own modules; nothing outside the add-on is used.

import hashlib
import html
import os
import re
import zipfile
import xml.etree.ElementTree as ET

# What the open dialog offers.
UZANTILAR = (".txt", ".docx", ".doc", ".pdf", ".epub", ".rtf", ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp")
SUZGEC = (
	"Belgeler ve resimler (*.txt;*.doc;*.docx;*.pdf;*.epub;*.rtf;*.jpg;*.jpeg;*.png;*.tif;*.tiff;*.bmp)|"
	"*.txt;*.doc;*.docx;*.pdf;*.epub;*.rtf;*.jpg;*.jpeg;*.png;*.tif;*.tiff;*.bmp|Tüm dosyalar (*.*)|*.*"
)


class BelgeHatasi(Exception):
	pass


class Belge:
	def __init__(self, yol=None, ad=None):
		self.yol = yol
		self.sayfalar = []  # pages of paragraphs
		# True when the pages are real pages (DOCX with page breaks) or chapters (EPUB).
		self.bolumlu = False
		self.bolumAdi = "sayfa"
		self.basliklar = []  # the title of each page (EPUB: the chapter's name), or None
		self.taranmis = []   # PDF: pages without text of their own (scanned), for text recognition
		self.taninan = 0     # pages (or pictures) whose text was recognised
		self.ocrYok = False  # scanned pages left unread: Windows has no Turkish OCR
		self._ad = ad

	@property
	def ad(self):
		return os.path.splitext(os.path.basename(self.yol))[0] if self.yol else self._ad

	def baslik(self, sayfa):
		return self.basliklar[sayfa] if 0 <= sayfa < len(self.basliklar) else None

	@property
	def karakterSayisi(self):
		return sum(len(p) for s in self.sayfalar for p in s)


def metinden(metin, ad):
	"""A text with no file behind it (the clipboard)."""
	b = Belge(ad=ad)
	b.sayfalar.append(paragraflaraBol(metin or ""))
	return b


def kayitAdi(yol):
	"""A short name for a document: what is remembered about it is kept under it."""
	return hashlib.sha1(os.path.abspath(yol).lower().encode("utf-8")).hexdigest()[:16].upper()


def dosyaKimligi(yol):
	"""Size and time of the file: a remembered place is of no use once the document has changed."""
	s = os.stat(yol)
	return "%d/%d" % (s.st_size, s.st_mtime_ns)


RESIMLER = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp")


def ac(yol, baslikAtla=True, ilerleme=None):
	"""baslikAtla: in a PDF, the header and page number repeated on every page are left out.
	ilerleme(metin): what is being done while text is recognised (it takes a while)."""
	belge = Belge(yol)
	with open(yol, "rb") as f:
		bas = f.read(8)
	tur = os.path.splitext(yol)[1].lower()
	# The content decides when the extension is misleading (an RTF or a DOCX saved as .doc).
	if bas.startswith(b"{\\rtf"):
		tur = ".rtf"
	elif tur == ".doc" and bas[:2] == b"PK":
		tur = ".docx"
	try:
		if tur == ".rtf":
			with open(yol, "rb") as f:
				belge.sayfalar.append(paragraflaraBol(rtfMetni(f.read())))
		elif tur == ".docx":
			_docx(belge)
		elif tur == ".epub":
			_epub(belge)
		elif tur == ".pdf" or bas.startswith(b"%PDF"):
			_pdf(belge, baslikAtla, ilerleme)
		elif tur in RESIMLER:
			_resim(belge, ilerleme)
		elif tur == ".doc" or bas.startswith(b"\xd0\xcf\x11\xe0"):
			from .katman import filtreMetni

			metin = filtreMetni(yol)
			if metin is None:
				raise BelgeHatasi("Bu DOC dosyası okunamadı. Dosyayı Word ile açıp DOCX olarak kaydederek deneyebilirsiniz.")
			belge.sayfalar.append(paragraflaraBol(metin))
		elif tur in (".txt", "") or not bas.startswith((b"PK", b"%PDF", b"{\\rtf", b"\xd0\xcf\x11\xe0")):
			belge.sayfalar.append(paragraflaraBol(metinOku(yol)))
		else:
			raise BelgeHatasi("Bu dosya türü henüz okunamıyor.")
	except (zipfile.BadZipFile, ET.ParseError, KeyError) as h:
		raise BelgeHatasi("Belge okunamadı: %s" % h)
	if not belge.bolumlu:
		belge.sayfalar = [s for s in belge.sayfalar if s]
	if not belge.sayfalar:
		belge.sayfalar.append([])
	return belge


def metinOku(yol):
	"""Plain text: BOM, then strict UTF-8, then the Turkish Windows code page."""
	with open(yol, "rb") as f:
		b = f.read()
	if b.startswith(b"\xef\xbb\xbf"):
		return b[3:].decode("utf-8", "replace")
	if b.startswith(b"\xff\xfe"):
		return b[2:].decode("utf-16-le", "replace")
	if b.startswith(b"\xfe\xff"):
		return b[2:].decode("utf-16-be", "replace")
	try:
		return b.decode("utf-8")
	except UnicodeDecodeError:
		return b.decode("cp1254", "replace")


def paragraflaraBol(metin):
	"""Paragraphs are separated by blank lines when the text has any; otherwise every line
	is a paragraph. Lines inside a paragraph are joined."""
	metin = (metin or "").replace("\r\n", "\n").replace("\r", "\n").replace("\f", "\n")
	parcalar = re.split(r"\n[ \t]*\n", metin) if re.search(r"\n[ \t]*\n", metin) else metin.split("\n")
	return [t for t in (_duzelt(p) for p in parcalar) if t]


def _duzelt(s):
	"""Joins hyphenated line ends ("kita-\\nbı") and collapses white space."""
	s = re.sub(r"([^\W\d_])-\n([^\W\d_])", lambda m: m.group(1) + m.group(2) if m.group(2).islower() else m.group(0), s)
	return re.sub(r"\s+", " ", s).strip()


# --- PDF (PdfOkuyucu.cs) ---
# Lines of a PDF are hard-wrapped, so they are joined; a line that ends a sentence and is
# followed by one that starts with a capital letter ends the paragraph. With baslikAtla the
# running header and footer (the book's title, the chapter name, the page number) are left
# out: a line among the first or last two of a page that comes back on many pages (numbers
# aside), and a line that is only a page number.

_KENAR = 2
_SAYFA_NUMARASI = re.compile(
	r"^[\s\-–—.()\[\]|]*((sayfa|page|s\.)\s*)?(\d{1,4}|[ivxlcdm]{1,7})(\s*(/|of|-|–)\s*\d{1,4})?[\s\-–—.()\[\]|]*$", re.I
)


def _trKucuk(s):
	return s.replace("I", "ı").replace("İ", "i").lower()


def _ozu(satir):
	"""'Bölüm 3 · Kitabın Adı 127' and 'Bölüm 4 · Kitabın Adı 128' are the same line."""
	return re.sub(r"\s+", " ", re.sub(r"\d+", "#", _trKucuk(satir))).strip()


def _kenarlar(s):
	"""Indexes of the non-empty lines at the top and bottom of a page."""
	dolu = [i for i, x in enumerate(s) if x.strip()]
	return dolu[:_KENAR] + dolu[max(_KENAR, len(dolu) - _KENAR):]


def basliklariAt(sayfalar):
	metinli = sum(1 for s in sayfalar if any(x.strip() for x in s))
	if metinli < 3:
		return
	# On how many pages each top or bottom line comes back.
	sayac = {}
	for s in sayfalar:
		for oz in {_ozu(s[i]) for i in _kenarlar(s)}:
			if oz:
				sayac[oz] = sayac.get(oz, 0) + 1
	esik = max(3, -(-metinli * 3 // 10))
	for s in sayfalar:
		for i in _kenarlar(s):
			satir = s[i].strip()
			if _SAYFA_NUMARASI.match(satir) or (sayac.get(_ozu(satir), 0) >= esik and len(satir) <= 120):
				s[i] = ""


def pdfParagraflari(satirlar):
	liste, parca = [], ""
	for i, ham in enumerate(satirlar):
		satir = ham.strip()
		if not satir:
			if parca.strip():
				liste.append(re.sub(r"\s+", " ", parca).strip())
			parca = ""
			continue
		if parca.endswith("-") and satir[0].islower():
			parca = parca[:-1]  # a word split over two lines
		elif parca:
			parca += " "
		parca += satir
		sonraki = satirlar[i + 1].strip() if i + 1 < len(satirlar) else ""
		if re.search(r"[.!?:…]$", satir) and sonraki and sonraki[0].isupper():
			liste.append(re.sub(r"\s+", " ", parca).strip())
			parca = ""
	if parca.strip():
		liste.append(re.sub(r"\s+", " ", parca).strip())
	return liste


def _pdf(belge, baslikAtla, ilerleme):
	from . import katman, pdfium

	belge.bolumlu = True
	try:
		with pdfium.Pdf(belge.yol) as pdf:
			sayfalar = [pdf.metin(i).replace("\r", "").split("\n") for i in range(pdf.sayfaSayisi)]
			# Pages without text of their own (before the header is left out) may be scanned.
			belge.taranmis = [i for i, s in enumerate(sayfalar) if sum(c.isalnum() for x in s for c in x) < 10]
			if baslikAtla:
				basliklariAt(sayfalar)
			belge.sayfalar = [pdfParagraflari(s) for s in sayfalar]
			if not belge.taranmis:
				return
			if not katman.ocrHazir():
				# Some text is better than none; with no text at all, why is said.
				if len(belge.taranmis) == len(sayfalar):
					raise BelgeHatasi("Bu PDF taranmış sayfalardan oluşuyor. " + katman.OCR_YOK)
				belge.ocrYok = True
				return
			for n, i in enumerate(belge.taranmis):
				if ilerleme:
					ilerleme("Taranmış sayfaların metni tanınıyor: %d / %d..." % (n + 1, len(belge.taranmis)))
				paragraflar = ocrParagraflari(katman.ocrBgra(*pdf.resim(i)))
				if paragraflar:
					belge.sayfalar[i] = paragraflar
					belge.taninan += 1
	except pdfium.PdfHatasi as h:
		raise BelgeHatasi(str(h))
	except katman.OcrHatasi as h:
		raise BelgeHatasi(str(h))


def _resim(belge, ilerleme):
	"""A picture: each of its frames (a TIFF may hold pages) is a page, its text recognised."""
	from . import katman

	belge.bolumlu = True
	with open(belge.yol, "rb") as f:
		veri = f.read()
	try:
		kare, adet = 0, 1
		while kare < adet:
			if ilerleme:
				ilerleme("Metin tanınıyor: sayfa %d / %d..." % (kare + 1, adet) if adet > 1 else "Metin tanınıyor...")
			satirlar, adet = katman.ocrResim(veri, kare)
			belge.sayfalar.append(ocrParagraflari(satirlar))
			kare += 1
	except katman.OcrHatasi as h:
		raise BelgeHatasi(str(h))
	belge.taninan = len(belge.sayfalar)


def ocrParagraflari(satirlar):
	"""Recognised lines (text, left, top, right, bottom) as paragraphs (Ocr.cs): a new one
	where the gap between lines is wider than usual, at a new column, or after a short line
	that ends a sentence."""
	satirlar = [s for s in satirlar if s[0]]
	if not satirlar:
		return []
	yukseklikler = sorted(s[4] - s[2] for s in satirlar)
	yukseklik = yukseklikler[len(yukseklikler) // 2]
	genislik = max(s[3] - s[1] for s in satirlar)
	liste, parca = [], ""
	for i, s in enumerate(satirlar):
		if parca:
			o = satirlar[i - 1]
			yeni = (
				s[2] - o[4] > yukseklik * 0.8  # a blank line between them
				or s[2] < o[2] - yukseklik  # a new column
				or (re.search(r"[.!?:…\"»]$", o[0]) and o[3] - o[1] < genislik * 0.75)  # a short line ending a sentence
			)
			if yeni:
				liste.append(re.sub(r"\s+", " ", parca).strip())
				parca = ""
			elif parca.endswith("-") and s[0][0].islower():
				parca = parca[:-1]  # a word split over two lines
			else:
				parca += " "
		parca += s[0]
	if parca.strip():
		liste.append(re.sub(r"\s+", " ", parca).strip())
	return liste


# --- RTF ---

# Groups whose text is not part of the document.
_RTF_ATLA = {
	"fonttbl", "colortbl", "stylesheet", "info", "pict", "object", "header", "footer", "headerl", "headerr",
	"headerf", "footerl", "footerr", "footerf", "listtable", "listoverridetable", "revtbl", "rsidtbl",
	"themedata", "colorschememapping", "latentstyles", "datastore", "xmlnstbl", "generator", "filetbl",
	"field", "fldinst", "bkmkstart", "bkmkend", "pgdsctbl", "footnote", "annotation", "comment",
}
# charset of the font table: the code page a font's 'hh bytes are in.
_RTF_KARAKTER_KUMESI = {
	0: 1252, 161: 1253, 162: 1254, 163: 1258, 177: 1255, 178: 1256, 186: 1257, 204: 1251, 238: 1250,
	222: 874, 128: 932, 134: 936, 129: 949, 136: 950,
}
_RTF_SIMGE = re.compile(r"\\([a-zA-Z]+)(-?\d+)? ?|\\'([0-9a-fA-F]{2})|\\(.)|([{}])|([^\\{}\r\n]+)|[\r\n]+", re.S)


def rtfMetni(veri):
	"""The text of an RTF document: paragraphs and line breaks, special characters in the
	document's code page (\\ansicpg) or as Unicode (\\u), without fonts, pictures and the like."""
	kod = "cp1254"
	m = re.search(rb"\\ansicpg(\d+)", veri[:4096])
	if m:
		kod = "cp%s" % m.group(1).decode()
	try:
		"".encode(kod)
	except LookupError:
		kod = "cp1254"
	metin = veri.decode("latin-1")
	# The fonts' code pages; N switches to that font's (as RichTextBox does).
	yaziKodlari = {}
	for f in re.finditer(r"\{\\f(\d+)[^{}]*?\\fcharset(\d+)", metin):
		sayfa = _RTF_KARAKTER_KUMESI.get(int(f.group(2)))
		if sayfa:
			yaziKodlari[int(f.group(1))] = "cp%d" % sayfa
	belgeKodu = kod
	cikti = []
	yigin = []          # (skipping, uc, code page) of the enclosing groups
	atla = False        # inside a group whose text is skipped
	uc = 1              # characters after \uN that stand in for it
	gec = 0             # how many of them are still to be skipped
	baytlar = bytearray()  # \'hh bytes, decoded together (a code page may need two)

	def bosalt():
		if baytlar:
			if not atla:
				cikti.append(baytlar.decode(kod, "replace"))
			baytlar.clear()

	yildiz = False
	for s in _RTF_SIMGE.finditer(metin):
		kelime, sayi, onaltilik, simge, parantez, duz = s.groups()
		if onaltilik is not None:
			if gec:
				gec -= 1
				continue
			baytlar.append(int(onaltilik, 16))
			continue
		bosalt()
		if parantez == "{":
			yigin.append((atla, uc, kod))
			yildiz = True
			continue
		if parantez == "}":
			if yigin:
				atla, uc, kod = yigin.pop()
			yildiz = False
			continue
		ilk, yildiz = yildiz, False
		if simge is not None:
			if simge == "*":
				atla = True  # an optional destination this reader does not know
			elif simge in "\\{}":
				if not atla and not gec:
					cikti.append(simge)
				gec = max(0, gec - 1)
			elif simge == "~" and not atla:
				cikti.append("\u00a0")
			elif simge in "-_" and not atla:
				cikti.append("" if simge == "-" else "-")
			continue
		if kelime is not None:
			if ilk and kelime in _RTF_ATLA:
				atla = True
			elif kelime == "f" and not atla:
				kod = yaziKodlari.get(int(sayi or 0), belgeKodu)
			elif kelime == "uc":
				uc = int(sayi or 1)
			elif kelime == "u":
				n = int(sayi or 0)
				if not atla:
					cikti.append(chr(n + 65536 if n < 0 else n))
				gec = uc
			elif atla:
				pass
			elif kelime in ("par", "sect", "page"):
				cikti.append("\n\n")
			elif kelime in ("line", "row"):
				cikti.append("\n")
			elif kelime in ("tab", "cell"):
				cikti.append(" ")
			elif kelime in ("emdash", "endash"):
				cikti.append("–")
			elif kelime in ("lquote", "rquote"):
				cikti.append("'")
			elif kelime in ("ldblquote", "rdblquote"):
				cikti.append('"')
			elif kelime == "bullet":
				cikti.append("•")
			continue
		if duz is not None:
			if gec:
				# The stand-in characters after \uN.
				kalan = duz[gec:]
				gec = max(0, gec - len(duz))
				duz = kalan
			if not atla and duz:
				cikti.append(duz)
	bosalt()
	# RichTextBox ends its files with a NUL; control characters are not text.
	return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", "".join(cikti))


# --- DOCX ---

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_MC_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"


def _docx(belge):
	with zipfile.ZipFile(belge.yol) as z:
		try:
			kok = ET.fromstring(z.read("word/document.xml"))
		except KeyError:
			raise BelgeHatasi("Bu DOCX dosyasında belge metni bulunamadı.")
	sayfa = []
	belge.sayfalar.append(sayfa)
	# Paragraphs in the order of the document; text boxes appear twice (new and old
	# form): only the new one is read. A paragraph inside a text box is read on its own.
	paragraflar = []

	def gez(e, yedekte):
		for c in e:
			icinde = yedekte or c.tag == _MC_FALLBACK
			if c.tag == _W + "p" and not icinde:
				paragraflar.append(c)
			gez(c, icinde)

	gez(kok, False)
	for p in paragraflar:
		parca = []

		def topla(e):
			nonlocal sayfa
			for c in e:
				if c.tag == _W + "p":
					continue  # a paragraph in a text box: on its own
				ad = c.tag
				if ad == _W + "t":
					parca.append(c.text or "")
				elif ad in (_W + "tab", _W + "cr"):
					parca.append(" ")
				elif ad == _W + "br" and c.get(_W + "type") != "page":
					parca.append(" ")
				elif (ad == _W + "br" and c.get(_W + "type") == "page") or ad == _W + "lastRenderedPageBreak":
					once = _duzelt("".join(parca))
					if once:
						sayfa.append(once)
					parca.clear()
					if sayfa:
						sayfa = []
						belge.sayfalar.append(sayfa)
					belge.bolumlu = True
				topla(c)

		topla(p)
		metin = _duzelt("".join(parca))
		if metin:
			sayfa.append(metin)


# --- EPUB ---


def _yerel(e):
	return e.tag.rsplit("}", 1)[-1]


def _yolBirlestir(kok, goreli):
	parcalar = []
	for p in (kok + goreli).split("/"):
		if p == "..":
			if parcalar:
				parcalar.pop()
		elif p != ".":
			parcalar.append(p)
	return "/".join(parcalar)


def _xml(z, yol):
	try:
		return ET.fromstring(z.read(yol))
	except KeyError:
		raise BelgeHatasi("EPUB dosyasında %s bulunamadı." % yol)


def _epub(belge):
	from urllib.parse import unquote

	belge.bolumlu = True
	belge.bolumAdi = "bölüm"
	with zipfile.ZipFile(belge.yol) as z:
		kap = _xml(z, "META-INF/container.xml")
		opfYolu = next(e.get("full-path") for e in kap.iter() if _yerel(e) == "rootfile")
		opf = _xml(z, opfYolu)
		kok = opfYolu[: opfYolu.rfind("/") + 1] if "/" in opfYolu else ""
		ogeler = {e.get("id"): e.get("href") for e in opf.iter() if _yerel(e) == "item"}
		icindekiler = _icindekiler(z, opf, kok)
		adlar = set(z.namelist())
		for itemref in (e for e in opf.iter() if _yerel(e) == "itemref"):
			href = ogeler.get(itemref.get("idref") or "")
			if not href:
				continue
			yol = _yolBirlestir(kok, unquote(href.split("#")[0]))
			if yol not in adlar:
				continue
			metin = z.read(yol).decode("utf-8", "replace")
			paragraflar = htmlParagraflari(metin)
			if paragraflar:
				belge.sayfalar.append(paragraflar)
				belge.basliklar.append(icindekiler.get(yol.lower()) or _ilkBaslik(metin))


def _icindekiler(z, opf, kok):
	"""Chapter names by file from the table of contents (EPUB 3 nav or EPUB 2 NCX)."""
	from urllib.parse import unquote

	sonuc = {}
	try:
		oge = next((e for e in opf.iter() if _yerel(e) == "item" and "nav" in (e.get("properties") or "").split()), None)
		if oge is None:
			oge = next((e for e in opf.iter() if _yerel(e) == "item" and e.get("media-type") == "application/x-dtbncx+xml"), None)
		if oge is None:
			return sonuc
		yol = _yolBirlestir(kok, unquote(oge.get("href")))
		dizin = yol[: yol.rfind("/") + 1] if "/" in yol else ""
		d = _xml(z, yol)
		kayitlar = []
		if _yerel(d) == "ncx":
			for n in (e for e in d.iter() if _yerel(e) == "navPoint"):
				icerik = next((c for c in n if _yerel(c) == "content"), None)
				etiket = next((c for c in n if _yerel(c) == "navLabel"), None)
				kayitlar.append((icerik.get("src") if icerik is not None else None, "".join(etiket.itertext()) if etiket is not None else None))
		else:
			kayitlar = [(a.get("href"), "".join(a.itertext())) for a in d.iter() if _yerel(a) == "a"]
		for href, ad in kayitlar:
			if not href or not ad or not ad.strip():
				continue
			dosya = _yolBirlestir(dizin, unquote(href.split("#")[0])).lower()
			sonuc.setdefault(dosya, re.sub(r"\s+", " ", ad).strip())
	except Exception:
		pass
	return sonuc


def _ilkBaslik(metin):
	"""The first heading of a chapter's page, when the table of contents does not name it."""
	m = re.search(r"<h[1-3]\b[^>]*>(.*?)</h[1-3]\s*>", metin, re.S | re.I)
	if not m:
		return None
	s = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", m.group(1)))).strip()
	return s or None


def htmlParagraflari(metin):
	"""Block elements end paragraphs; everything else is text."""
	metin = re.sub(r"<(script|style|head)\b.*?</\1\s*>", " ", metin, flags=re.S | re.I)
	metin = re.sub(r"<(br|/p|/div|/h[1-6]|/li|/tr|/blockquote|/dd|/dt|/section|/article)\b[^>]*>", "\n\n", metin, flags=re.I)
	metin = re.sub(r"<[^>]+>", " ", metin)
	return paragraflaraBol(html.unescape(metin))
