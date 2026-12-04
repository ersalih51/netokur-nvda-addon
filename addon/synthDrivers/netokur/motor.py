# Copyright (C) 2026 Salih Eroğul
# This file is covered by the GNU General Public License, version 2 or later (COPYING.txt).
#
# NetOkur for NVDA: the voice engine's own Turkish rule lists (the motor sözlüğü), as in
# the NetOkur program: abbr1055.txt, transformation1055.txt and the lists in 1055.xml.
#
# The originals stay in the add-on's kurallar folder; the user's lists are written to
# veri\kurallar (all four files, so the engine always gets a whole set), and when every
# list is back to the original that folder is removed again. 1055.xml is edited as text:
# only the changed lines are rewritten, everything else stays byte for byte as it was.

import os
import re
import shutil

from . import ayarlar

KELIMELER, KARAKTERLER, XML = "kelimeler", "karakterler", "xml"


class Tanim:
	"""One rule list: its title, file, place in 1055.xml and fields."""

	def __init__(self, baslik, dosya, alanlar, etiketler, yol=None, oge=None, dinleme="{0}", ayarlar_=False, tekiller=None):
		self.tekiller = tekiller    # single values in different places of 1055.xml (Tekil)
		self.baslik = baslik
		self.dosya = dosya
		self.alanlar = alanlar      # attribute names (1055.xml) or the two parts of a text line
		self.etiketler = etiketler  # what each field is called, the first one being the entry's name
		self.yol = yol              # 1055.xml: container path below the root, e.g. "measurement/units"
		self.oge = oge              # 1055.xml: element name, e.g. "unit"; "*" for the settings
		self.dinleme = dinleme      # what Dinle speaks for an entry
		self.ayarlar = ayarlar_     # the on/off settings: only switched, not added or removed

	def __str__(self):
		return self.baslik

	@property
	def dosyaAdi(self):
		return {KELIMELER: "abbr1055.txt", KARAKTERLER: "transformation1055.txt"}.get(self.dosya, "1055.xml")

	@property
	def kimlik(self):
		"""A name that stays the same across versions, used in change files (as in the program)."""
		if self.dosya != XML:
			return self.dosya
		if self.tekiller:
			return "sayi-harf-ayarlari"
		return "ayarlar" if self.ayarlar else self.yol + "/" + self.oge

	@property
	def yalnizDegistir(self):
		"""Settings: only changed, not added or removed."""
		return self.ayarlar or bool(self.tekiller)


class Tekil:
	"""A single value of 1055.xml: an attribute of the element at a path."""

	def __init__(self, anahtar, ad, yol, nitelik, tur, ornek):
		self.anahtar = anahtar  # its name in change files
		self.ad = ad            # what the user reads
		self.yol = yol          # the element's path below the root
		self.nitelik = nitelik  # the attribute holding the value
		self.tur = tur          # "acik" (true/false), "sayi" or "metin"
		self.ornek = ornek      # what Dinle speaks


# Not in the NetOkur program's 19 lists. Measured with the engine (26 November 2026):
# the codes make single letters and abbreviations read as "bursa" for b; the group
# length other than 3 breaks the reading of numbers; the decimal separator made no
# difference in any sample.
TEKILLER = (
	Tekil("harfKodu", "Harfleri ve kısaltmaları kodlarıyla okuma (örneğin b için bursa)", "spellings", "usecodeforspelling", "acik", "ŞKG"),
	Tekil("internetHarfKodu", "İnternet adreslerinde harfleri kodlarıyla okuma", "internet/usecodeforspelling", "value", "acik", "www.nvda.com"),
	Tekil("sifirlar", "Ondalık kısmın sonundaki sıfırları okuma (örneğin 5,0)", "number/readzerosafterfloatingpoint", "value", "acik", "5,0"),
	Tekil("yuz", "Yüzler basamağının okunuşu", "number/hundred", "value", "metin", "300"),
	Tekil("ondalikAyiraci", "Ondalık ayıracı", "number/decimalseparator", "value", "metin", "3,5"),
	Tekil("basamakGrubu", "Basamak grubu uzunluğu (Türkçede 3; değiştirmek sayıların okunuşunu bozar)", "number/grouplength", "value", "sayi", "1234567"),
)


def _xml(baslik, yol, oge, alanlar, etiketler, dinleme="{0}"):
	return Tanim(baslik, XML, alanlar, etiketler, yol, oge, dinleme)


TANIMLAR = (
	Tanim("Motorun kelime ve kısaltma okunuşları", KELIMELER, ("yazilis", "okunus"), ("Yazılış", "okunuşu")),
	Tanim("Motorun karakter dönüşümleri", KARAKTERLER, ("karakter", "donusum"), ("Karakter", "dönüşümü")),
	_xml("Ölçü birimleri", "measurement/units", "unit", ("abbreviation", "name"), ("Birim", "okunuşu"), "5{0} geldi."),
	_xml("Para birimleri", "money/currencies", "currency", ("abbreviation", "name"), ("Kısaltma", "okunuşu"), "10 {0} ödendi."),
	_xml("Kuruş birimleri", "money/cents", "cent", ("currency", "name"), ("Para birimi", "kuruş adı")),
	_xml("Kural kısaltmaları", "abbreviations", "abbreviation", ("name", "value"), ("Kısaltma", "açılımı")),
	_xml("Harf okunuşları", "spellings", "char", ("name", "value", "code"), ("Harf", "okunuşu", "kodu")),
	_xml("İnternette harf okunuşları", "internet/spellings", "char", ("name", "value", "code"), ("Harf", "okunuşu", "kodu")),
	_xml("İnternet adları", "internet/domains", "domain", ("name", "value"), ("Ad", "okunuşu")),
	_xml("Dosya uzantıları", "extensions", "extension", ("value",), ("Uzantı",)),
	_xml("Aylar", "months", "month", ("order", "name"), ("Sıra", "adı")),
	_xml("Romen rakamları", "romannumbers", "romannumber", ("value",), ("Rakam",)),
	_xml("Sayıların okunuşu: birler", "number/units", "unit", ("name", "value"), ("Rakam", "okunuşu")),
	_xml("Sayıların okunuşu: onlar", "number/tens", "ten", ("name", "value"), ("Rakam", "okunuşu")),
	_xml("Sayıların okunuşu: basamaklar", "number/places", "place", ("name", "zerocount", "onedescriptor"), ("Basamak", "sıfır sayısı", "bir ile okunuşu")),
	_xml("Çoğul kelimeler", "plurals", "word", ("value", "plural"), ("Kelime", "çoğulu")),
	_xml("Ad listesi", "names", "name", ("value",), ("Ad",)),
	_xml("Hece istisnaları", "internet/syllableexcpetions", "exception", ("value",), ("Kelime",)),
	Tanim("Motorun metin ayarları", XML, ("enable",), ("Ayar",), "settings", "*", ayarlar_=True),
	Tanim("Motorun sayı ve harf ayarları", XML, ("deger",), ("Ayar",), tekiller=TEKILLER),
)

AYAR_ADLARI = {
	"abbreviationnormalization": "Kısaltmaları açarak okuma",
	"punctuationnormalization": "Noktalama işaretlerini düzenleme",
	"letternormalization": "Harf ve harf dizilerini düzenleme",
	"webandmailnormalization": "Web ve e-posta adreslerini okuma",
	"licenseplateforcecoding": "Plakaları harf harf okuma",
}

# --- Turkish letter case ---


def trKucuk(s):
	return s.replace("I", "ı").replace("İ", "i").lower()


def trBuyuk(s):
	return s.replace("i", "İ").replace("ı", "I").upper()


KUCUK, BAS, BUYUK, OLDUGU = range(4)


def _bicim(s):
	if not any(c.isalpha() for c in s):
		return OLDUGU
	if s == trKucuk(s):
		return KUCUK
	if s == trBuyuk(s) and sum(c.isalpha() for c in s) > 1:
		return BUYUK
	if s[0].isupper() and s[1:] == trKucuk(s[1:]):
		return BAS
	return OLDUGU


def _varsayilanBicimler(yazilis):
	# As Sestek wrote them: a lower-case word also with a capital first letter.
	return [BAS, KUCUK] if _bicim(yazilis) == KUCUK else [OLDUGU]


def _uygulaBicim(b, s):
	if b == KUCUK:
		return trKucuk(s)
	if b == BUYUK:
		return trBuyuk(s)
	if b == BAS:
		return trBuyuk(s[:1]) + trKucuk(s[1:]) if s else s
	return s


# --- 1055.xml as text ---

_ETIKET = re.compile(
	r"<!--.*?-->|<\?.*?\?>|<(/?)([A-Za-z_][\w.\-]*)((?:\s*[^\s=/>]+\s*=\s*(?:\"[^\"]*\"|'[^']*'))*)\s*(/?)>",
	re.S,
)
_NITELIK = re.compile(r"([^\s=/>]+)(\s*=\s*)(\"[^\"]*\"|'[^']*')")


def _coz(s):
	return s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&apos;", "'").replace("&amp;", "&")


def _kodla(s):
	return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


class XmlOge:
	"""A self-closing element: where it is in the text, and its attributes."""

	def __init__(self, belge, bas, son, ad, ham):
		self.belge = belge
		self.bas = bas
		self.son = son
		self.ad = ad
		self.ham = ham  # the element's text as it is in the file

	def nitelikler(self):
		return {m.group(1): _coz(m.group(3)[1:-1]) for m in _NITELIK.finditer(self.ham)}

	def get(self, ad):
		return self.nitelikler().get(ad, "")


def _nitelikKoy(ham, ad, deger):
	"""The element's text with one attribute set; the rest of it stays as it was."""
	for m in _NITELIK.finditer(ham):
		if m.group(1) == ad:
			tirnak = m.group(3)[0]
			return ham[: m.start(3)] + tirnak + _kodla(deger) + tirnak + ham[m.end(3):]
	kapanis = re.search(r"\s*/>$", ham)
	yer = kapanis.start() if kapanis else len(ham) - 1
	return ham[:yer] + ' %s="%s"' % (ad, _kodla(deger)) + ham[yer:]


class XmlBelge:
	"""1055.xml: its text, the inside of each container and the elements in it, by path."""

	def __init__(self, metin):
		self.metin = metin
		self.ic = {}       # path -> (start, end) of the text between its tags
		self.ogeler = {}   # path of the container -> its self-closing elements
		self.etiketler = {}  # path -> the start tag of the first element there
		# Open elements: [name, end of the start tag, path below the root, end of its last child].
		yigin = []
		for m in _ETIKET.finditer(metin):
			if m.group(2) is None:
				continue  # comment or declaration
			kapanan, ad, kendi = m.group(1), m.group(2), m.group(4)
			if kapanan:
				while yigin:
					a, bas, yol, _ = yigin.pop()
					if a == ad:
						self.ic[yol] = (bas, m.start())
						break
				if yigin:
					yigin[-1][3] = m.end()
				continue
			ust = yigin[-1][2] if yigin else None
			yol = "" if ust is None else (ust + "/" + ad if ust else ad)
			# Every element's start tag by its path (the first one), for the single values.
			self.etiketler.setdefault(yol, XmlOge(self, m.start(), m.end(), ad, m.group(0)))
			if kendi:
				if ust is not None:
					o = XmlOge(self, m.start(), m.end(), ad, m.group(0))
					o.once = metin[yigin[-1][3]:m.start()]  # its indentation
					yigin[-1][3] = m.end()
					self.ogeler.setdefault(ust, []).append(o)
			else:
				yigin.append([ad, m.end(), yol, m.end()])
		self.satirSonu = "\r\n" if "\r\n" in metin else "\n"

	def liste(self, tanim):
		return [o for o in self.ogeler.get(tanim.yol, []) if tanim.oge == "*" or o.ad == tanim.oge]


# --- One list: what the user sees, against Sestek's original ---


class Satir:
	def __init__(self, degerler, oge=None, sira=None):
		self.degerler = list(degerler)
		self.oge = oge  # 1055.xml only: the element it came from (keeps attributes not shown)
		self.sira = sira  # where it is written: its place in the current file; None until placed
		self.ozgunSira = None  # a line of Sestek's file: its place there

	def kopya(self):
		s = Satir(self.degerler, self.oge)
		s.ozgunSira = self.ozgunSira
		return s


OZGUN, DEGISTIRILDI, EKLENDI, SILINDI = range(4)


class Kayit:
	"""The lines with the same name. In the word list Sestek wrote most entries twice
	("Gazete gaste", "gazete gaste"); both are one entry."""

	def __init__(self, anahtar):
		self.anahtar = anahtar
		self.satirlar = []  # current lines
		self.ozgun = []     # lines in Sestek's file
		self.ozgunSira = 1 << 30
		self.yer = None  # the place of its first line in the current file

	@property
	def durum(self):
		if not self.satirlar:
			return SILINDI
		if not self.ozgun:
			return EKLENDI
		ayni = len(self.satirlar) == len(self.ozgun) and all(a.degerler == b.degerler for a, b in zip(self.satirlar, self.ozgun))
		return OZGUN if ayni else DEGISTIRILDI

	@property
	def degerler(self):
		# The lower-case form is shown when the entry has one ("gazete", not "Gazete").
		s = self.satirlar or self.ozgun
		kucuk = next((x for x in s if x.degerler[0] == self.anahtar), None)
		return (kucuk or s[0]).degerler


def _metinSatirlari(metin):
	"""'written spoken' per line; the first space separates them."""
	liste = []
	for satir in metin.splitlines():
		if not satir:
			continue
		yazilis, _, okunus = satir.partition(" ")
		liste.append(Satir([yazilis, okunus]))
	return liste


def _xmlSatirlari(tanim, belge):
	if tanim.tekiller:
		satirlar = []
		for x in tanim.tekiller:
			o = belge.etiketler.get(x.yol)
			if o is not None:
				satirlar.append(Satir([x.anahtar, o.get(x.nitelik)], o))
		return satirlar
	if tanim.ayarlar:
		return [Satir([o.ad, o.get("enable")], o) for o in belge.liste(tanim)]
	return [Satir([o.get(a) for a in tanim.alanlar], o) for o in belge.liste(tanim)]


class Liste:
	def __init__(self, tanim, etkin, ozgun):
		self.tanim = tanim
		self.kayitlar = []
		self.degisti = False
		harita = {}

		def kayit(anahtar):
			k = harita.get(anahtar)
			if k is None:
				k = harita[anahtar] = Kayit(anahtar)
				self.kayitlar.append(k)
			return k

		self._ozgunSahibi = []  # per line of Sestek's file: its entry and its index in it
		for i, s in enumerate(ozgun):
			k = kayit(self._anahtar(s.degerler[0]))
			s.ozgunSira = i
			self._ozgunSahibi.append((k, len(k.ozgun)))
			k.ozgun.append(s)
			k.ozgunSira = min(k.ozgunSira, i)
		for i, s in enumerate(etkin):
			s.sira = i
			kayit(self._anahtar(s.degerler[0])).satirlar.append(s)
		for k in self.kayitlar:
			k.yer = k.satirlar[0].sira if k.satirlar else None
		self._son = len(etkin)

	def _yerle(self, kayit):
		"""Gives the entry's new lines their place: where its first line was in the file, or
		at the end for an entry that was not there. Every other line keeps its own place,
		so an untouched file is written back byte for byte as it was."""
		for j, s in enumerate(kayit.satirlar):
			if s.sira is not None:
				continue
			if s.ozgunSira is not None:
				# A line of Sestek's brought back: after the line that came before it there.
				s.sira = self._ozgunundenSonra(s.ozgunSira)
				continue
			if kayit.yer is None:
				kayit.yer = self._son
				self._son += 1
			s.sira = kayit.yer + j / 1000.0

	def _ozgunundenSonra(self, ozgunSira):
		self._ek = getattr(self, "_ek", 0) + 1
		for i in range(ozgunSira - 1, -1, -1):
			k, j = self._ozgunSahibi[i]
			yerli = [s for s in k.satirlar if s.sira is not None]
			if yerli:
				s = k.satirlar[j] if len(k.satirlar) == len(k.ozgun) and k.satirlar[j].sira is not None else yerli[-1]
				return s.sira + 0.5 + self._ek / 1e7
		return -1 + self._ek / 1e7

	def _anahtar(self, ad):
		# Entries are matched by their name; in the word list case does not matter.
		return trKucuk(ad or "") if self.tanim.dosya == KELIMELER else (ad or "")

	# --- editing ---

	def degistir(self, kayit, degerler):
		degerler = list(degerler)
		if self.tanim.dosya == KELIMELER:
			# Each case form of the entry is kept: "gazete" and "Gazete" both get the new reading.
			bicimler = []
			for s in kayit.satirlar or kayit.ozgun:
				b = _bicim(s.degerler[0])
				if b not in bicimler:
					bicimler.append(b)
			if not bicimler:
				bicimler = _varsayilanBicimler(degerler[0])
			kayit.satirlar = self._bicimSatirlari(bicimler, degerler)
			kayit.anahtar = trKucuk(degerler[0])
		elif kayit.satirlar:
			for s in kayit.satirlar:
				s.degerler = list(degerler)
			kayit.anahtar = degerler[0]
		else:
			kayit.satirlar.append(Satir(degerler, kayit.ozgun[0].oge if kayit.ozgun else None))
		self.degisti = True

	@staticmethod
	def _bicimSatirlari(bicimler, degerler):
		satirlar, gorulen = [], set()
		for b in bicimler:
			yazilis = _uygulaBicim(b, degerler[0])
			if yazilis not in gorulen:
				gorulen.add(yazilis)
				satirlar.append(Satir([yazilis, degerler[1]]))
		return satirlar

	def ekle(self, degerler):
		k = Kayit(self._anahtar(degerler[0]))
		if self.tanim.dosya == KELIMELER:
			k.satirlar = self._bicimSatirlari(_varsayilanBicimler(degerler[0]), degerler)
		else:
			k.satirlar.append(Satir(degerler))
		self.kayitlar.append(k)
		self.degisti = True
		return k

	def bul(self, ad):
		anahtar = self._anahtar(ad)
		return next((k for k in self.kayitlar if k.anahtar == anahtar and k.durum != SILINDI), None)

	def bulSilinenDahil(self, ad):
		# Also a removed entry, so that a change from a file can bring it back.
		anahtar = self._anahtar(ad)
		return self.bul(ad) or next((k for k in self.kayitlar if k.anahtar == anahtar), None)

	def sil(self, kayit):
		kayit.satirlar = []
		if not kayit.ozgun:
			self.kayitlar.remove(kayit)
		self.degisti = True

	def ozgunHalineDon(self, kayit):
		if kayit.durum == OZGUN:
			return
		eski = kayit.satirlar
		kayit.satirlar = [s.kopya() for s in kayit.ozgun]
		if len(eski) == len(kayit.satirlar):
			# A changed entry goes back where its lines are.
			for a, b in zip(eski, kayit.satirlar):
				b.sira = a.sira
		if not kayit.ozgun:
			self.kayitlar.remove(kayit)
		self.degisti = True

	def tumunuSil(self):
		for k in list(self.kayitlar):
			self.sil(k)

	def tumunuOzgunHalineDondur(self):
		for k in list(self.kayitlar):
			self.ozgunHalineDon(k)

	# --- change files ---

	def degisiklikler(self):
		"""The user's changes as operations: ["sil", name] or ["kayit", values...]."""
		for k in sorted(self.kayitlar, key=lambda k: k.ozgunSira):
			d = k.durum
			if d == SILINDI:
				yield ["sil", k.degerler[0]]
			elif d != OZGUN:
				yield ["kayit"] + list(k.degerler)

	def uygula(self, islem):
		"""Applies one operation; True when it changes something."""
		if len(islem) < 2:
			return False
		if islem[0] == "sil":
			k = self.bul(islem[1])
			if k is None or self.tanim.yalnizDegistir:
				return False
			self.sil(k)
			return True
		if islem[0] != "kayit":
			return False
		adet = 2 if self.tanim.yalnizDegistir else len(self.tanim.alanlar)
		degerler = [islem[i + 1] if i + 1 < len(islem) else "" for i in range(adet)]
		var = self.bulSilinenDahil(degerler[0])
		if var is not None:
			if var.durum != SILINDI and list(var.degerler) == degerler:
				return False
			self.degistir(var, degerler)
		elif self.tanim.yalnizDegistir:
			return False
		else:
			self.ekle(degerler)
		return True

	def cakisir(self, islem):
		"""True when the operation would replace a change the user has made here."""
		if len(islem) < 2:
			return False
		k = self.bulSilinenDahil(islem[1])
		if k is None or k.durum == OZGUN:
			return False
		if islem[0] == "sil":
			return k.durum != SILINDI
		return k.durum == SILINDI or list(k.degerler) != list(islem[1: 1 + len(k.degerler)])

	# --- writing ---

	def _sirali(self):
		# The lines in the order of the current file; added entries at the end.
		for k in self.kayitlar:
			self._yerle(k)
		return sorted((s for k in self.kayitlar for s in k.satirlar), key=lambda s: s.sira)

	def metinOlarak(self, satirSonu):
		return "".join(
			s.degerler[0] + (" " + s.degerler[1] if s.degerler[1] else "") + satirSonu for s in self._sirali()
		)

	def xmlIci(self, belge):
		"""The new text inside this list's container of the current 1055.xml: changed
		entries get their new values, removed ones go with their line, new ones come after
		the entry before them with the same indentation."""
		bas, son = belge.ic[self.tanim.yol]
		eskiler = belge.liste(self.tanim)
		if self.tanim.ayarlar:
			yeni = {s.degerler[0]: s.degerler[1] for s in self._sirali()}
			parcalar, yer = [], bas
			for o in eskiler:
				parcalar.append(belge.metin[yer:o.bas])
				ham = o.ham
				if o.ad in yeni and o.get("enable") != yeni[o.ad]:
					ham = _nitelikKoy(ham, "enable", yeni[o.ad])
				parcalar.append(ham)
				yer = o.son
			parcalar.append(belge.metin[yer:son])
			return "".join(parcalar)
		# What comes before each element: its indentation (and anything else, kept).
		onunde = {}
		yer = bas
		for o in eskiler:
			onunde[id(o)] = belge.metin[yer:o.bas]
			yer = o.son
		sonda = belge.metin[yer:son]
		varsayilan = belge.satirSonu + "\t" * (self.tanim.yol.count("/") + 2)
		bosluklar = [onunde[id(o)] for o in eskiler if onunde[id(o)].strip() == ""]
		girinti = max(set(bosluklar), key=bosluklar.count) if bosluklar else varsayilan
		kullanilan = set()
		parcalar = []
		for s in self._sirali():
			o = s.oge if s.oge is not None and s.oge.belge is belge and id(s.oge) not in kullanilan else None
			if o is not None:
				kullanilan.add(id(o))
				ham, once = o.ham, onunde[id(o)]
			else:
				# A new or restored entry: attributes not shown here come with a restored one.
				ham = s.oge.ham if s.oge is not None else "<%s />" % self.tanim.oge
				if s.oge is not None and s.oge.ad != self.tanim.oge:
					ham = "<%s />" % self.tanim.oge
				# A restored line of Sestek's comes back with its own indentation.
				once = s.oge.once if s.oge is not None and s.oge.once.strip() == "" else girinti
			for i, a in enumerate(self.tanim.alanlar):
				deger = s.degerler[i] if i < len(s.degerler) else ""
				if o is None or o.get(a) != deger or a not in o.nitelikler():
					ham = _nitelikKoy(ham, a, deger)
			parcalar.append(once + ham)
		# Something other than indentation before a removed element is kept.
		for o in eskiler:
			if id(o) not in kullanilan and onunde[id(o)].strip():
				parcalar.append(onunde[id(o)])
		return "".join(parcalar) + sonda

	# --- what the user reads ---

	def metin(self, k):
		d = k.degerler
		tekil = self.tekil(k)
		if tekil is not None:
			yazi = tekil.ad + ", " + self.degerMetni(tekil, d[1])
		elif self.tanim.ayarlar:
			yazi = AYAR_ADLARI.get(d[0], d[0]) + (", açık" if d[1] == "true" else ", kapalı")
		else:
			yazi = self._gorunen(d[0])
			for i in range(1, min(len(d), len(self.tanim.etiketler))):
				yazi += ", %s %s" % (self.tanim.etiketler[i], d[i] or "boş")
		durum = k.durum
		if durum == DEGISTIRILDI:
			yazi += ", değiştirildi"
			if tekil is not None and k.ozgun:
				yazi += " (özgünü %s)" % self.degerMetni(tekil, k.ozgun[0].degerler[1])
			elif not self.tanim.ayarlar and k.ozgun and len(k.ozgun[0].degerler) > 1:
				yazi += " (özgünü %s)" % (k.ozgun[0].degerler[1] or "boş")
		elif durum == EKLENDI:
			yazi += ", eklendi"
		elif durum == SILINDI:
			yazi += ", silindi"
		return yazi

	def _gorunen(self, s):
		# A character written as \XXXX in the file is shown with its code.
		if self.tanim.dosya != KARAKTERLER:
			return s
		if len(s) == 5 and s[0] == "\\":
			return "U+" + s[1:]
		if len(s) == 1 and (ord(s) < 32 or ord(s) > 126):
			return "%s (U+%04X)" % (s, ord(s))
		return s

	def tekil(self, k):
		"""The single value an entry of Motorun sayı ve harf ayarları is, else None."""
		return next((x for x in self.tanim.tekiller or () if x.anahtar == k.degerler[0]), None)

	@staticmethod
	def degerMetni(tekil, deger):
		if tekil.tur == "acik":
			return "açık" if deger == "true" else "kapalı"
		return deger or "boş"

	def dinlemeMetni(self, k):
		tekil = self.tekil(k)
		if tekil is not None:
			return tekil.ornek
		ad = k.degerler[0]
		if self.tanim.dosya == KARAKTERLER and len(ad) == 5 and ad[0] == "\\":
			try:
				ad = chr(int(ad[1:], 16))
			except ValueError:
				pass
		return self.tanim.dinleme.format(ad)


# --- All lists, loaded once, and their writing ---

DEGISIKLIK_BASLIGI = "# NetOkur motor değişiklikleri 1"


def _oku(yol):
	with open(yol, encoding="utf-8-sig", newline="") as f:
		return f.read()


def _satirSonu(metin):
	return "\r\n" if "\r\n" in metin else "\n"


class MotorSozlugu:
	def __init__(self):
		self.etkinKlasor = ayarlar.kuralKlasoru()
		self.yuklu = {}
		self._metin = {}   # file name -> current text
		self._belge = None
		self._ozgunBelge = None

	def _etkinMetin(self, ad):
		if ad not in self._metin:
			self._metin[ad] = _oku(os.path.join(self.etkinKlasor, ad))
		return self._metin[ad]

	def liste(self, tanim):
		l = self.yuklu.get(tanim)
		if l is None:
			ozgunYol = os.path.join(ayarlar.OZGUN_KURALLAR, tanim.dosyaAdi)
			if tanim.dosya == XML:
				if self._belge is None:
					self._belge = XmlBelge(self._etkinMetin("1055.xml"))
					self._ozgunBelge = XmlBelge(_oku(ozgunYol)) if self.etkinKlasor != ayarlar.OZGUN_KURALLAR else self._belge
				etkin = _xmlSatirlari(tanim, self._belge)
				ozgun = _xmlSatirlari(tanim, self._ozgunBelge) if self._ozgunBelge is not self._belge else [s.kopya() for s in etkin]
			else:
				etkin = _metinSatirlari(self._etkinMetin(tanim.dosyaAdi))
				ozgun = _metinSatirlari(_oku(ozgunYol)) if self.etkinKlasor != ayarlar.OZGUN_KURALLAR else [s.kopya() for s in etkin]
			l = self.yuklu[tanim] = Liste(tanim, etkin, ozgun)
		return l

	@property
	def degisiklikVar(self):
		return any(l.degisti for l in self.yuklu.values())

	# --- change files: only the user's changes, all categories in one file (as in the program)
	#   # NetOkur motor değişiklikleri 1
	#   [kategori kimliği]
	#   kayit<TAB>alan1<TAB>alan2...    an entry with these values (changed or added)
	#   sil<TAB>ad                      a removed entry

	def degisiklikMetni(self):
		"""The text and the number of changes."""
		satirlar = [DEGISIKLIK_BASLIGI]
		adet = 0
		for t in TANIMLAR:
			islemler = list(self.liste(t).degisiklikler())
			if not islemler:
				continue
			satirlar += ["", "# " + t.baslik, "[%s]" % t.kimlik]
			satirlar += ["\t".join((x or "").replace("\t", " ").replace("\r", " ").replace("\n", " ") for x in i) for i in islemler]
			adet += len(islemler)
		return "\r\n".join(satirlar) + "\r\n", adet

	@staticmethod
	def degisiklikDosyasiMi(metin):
		return metin.lstrip("﻿").startswith(DEGISIKLIK_BASLIGI)

	@staticmethod
	def degisiklikleriOku(metin):
		"""The operations of a change file: (definition, operation) pairs."""
		sonuc, bolum = [], None
		for satir in metin.lstrip("﻿").splitlines():
			if not satir or satir.startswith("#"):
				continue
			if satir.startswith("[") and satir.endswith("]"):
				bolum = next((t for t in TANIMLAR if t.kimlik == satir[1:-1]), None)
				continue
			if bolum is not None:
				sonuc.append((bolum, satir.split("\t")))
		return sonuc

	def cakisanlar(self, islemler):
		return sum(1 for t, i in islemler if self.liste(t).cakisir(i))

	def uygula(self, islemler, ustuneYaz):
		adet = 0
		for t, i in islemler:
			l = self.liste(t)
			if not ustuneYaz and l.cakisir(i):
				continue
			if l.uygula(i):
				adet += 1
		return adet

	# --- writing ---

	def yeniMetinler(self):
		"""The four rule files as they are to be, by name."""
		metinler = {ad: self._etkinMetin(ad) for ad in ayarlar.KURAL_DOSYALARI}
		for l in self.yuklu.values():
			if l.degisti and l.tanim.dosya != XML:
				ad = l.tanim.dosyaAdi
				metinler[ad] = l.metinOlarak(_satirSonu(metinler[ad]))
		degisenXml = [l for l in self.yuklu.values() if l.degisti and l.tanim.dosya == XML]
		if degisenXml:
			belge = self._belge
			yeniler = []
			for l in degisenXml:
				if l.tanim.tekiller:
					# A single value: only its own tag changes.
					for k in l.kayitlar:
						x = l.tekil(k)
						o = belge.etiketler.get(x.yol) if x is not None and k.satirlar else None
						if o is not None and o.get(x.nitelik) != k.satirlar[0].degerler[1]:
							yeniler.append(((o.bas, o.son), _nitelikKoy(o.ham, x.nitelik, k.satirlar[0].degerler[1])))
				else:
					yeniler.append((belge.ic[l.tanim.yol], l.xmlIci(belge)))
			# Each part is replaced from the last one in the file to the first.
			yeniler.sort(key=lambda x: x[0][0], reverse=True)
			metin = belge.metin
			for (bas, son), ic in yeniler:
				metin = metin[:bas] + ic + metin[son:]
			XmlBelge(metin)  # it must still read as the engine's file
			metinler["1055.xml"] = metin
		return metinler

	def kaydet(self):
		"""Writes the lists to veri\\kurallar, or removes that folder when all of them are
		Sestek's originals again. Raises OSError."""
		metinler = self.yeniMetinler()
		ozgunler = {ad: _oku(os.path.join(ayarlar.OZGUN_KURALLAR, ad)) for ad in ayarlar.KURAL_DOSYALARI}
		if metinler == ozgunler:
			if os.path.isdir(ayarlar.KURALLAR):
				shutil.rmtree(ayarlar.KURALLAR)
		else:
			os.makedirs(ayarlar.KURALLAR, exist_ok=True)
			for ad, metin in metinler.items():
				hedef = os.path.join(ayarlar.KURALLAR, ad)
				gecici = hedef + ".yeni"
				with open(gecici, "w", encoding="utf-8-sig", newline="") as f:
					f.write(metin)
				os.replace(gecici, hedef)
		self.__init__()
