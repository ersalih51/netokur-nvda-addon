# Copyright (C) 2026 Salih Eroğul
# This file is covered by the GNU General Public License, version 2 or later (COPYING.txt).
#
# NetOkur for NVDA, Dinle: a document as a list of sentences to listen to one by one, as
# the Dinle tab of the NetOkur program (DinleSekmesi.cs), and what is remembered about it.
#
# Where the listening stopped and the bookmarks of each document are kept in the add-on's
# veri\dinle folder (one small file per document), not in the registry; they go with the
# add-on. Nothing of NVDA is used here.

import json
import os

from . import ayarlar, belge as belgeModulu, motor, okuma

KLASOR = os.path.join(ayarlar.VERI, "dinle")


class Dinleme:
	"""The sentences of a document, with the page and the paragraph of each."""

	def __init__(self, b):
		self.belge = b
		self.cumleler = []
		self.sayfalar = []        # the page of each sentence
		self.paragraflar = []     # the paragraph of each sentence (numbered through the document)
		self.oncekiKarakter = []  # characters before each sentence
		self.toplamKarakter = 0
		paragraf = 0
		for s, sayfa in enumerate(b.sayfalar):
			for p in sayfa:
				for c in okuma.cumlelereBol(p):
					self.cumleler.append(c)
					self.sayfalar.append(s)
					self.paragraflar.append(paragraf)
					self.oncekiKarakter.append(self.toplamKarakter)
					self.toplamKarakter += len(c)
				paragraf += 1
		self.yerImleri = []  # sentence numbers, in order
		self._yerImleriniYukle()

	def __len__(self):
		return len(self.cumleler)

	def paragrafSonu(self, i):
		return i + 1 >= len(self.cumleler) or self.paragraflar[i + 1] != self.paragraflar[i]

	def paragrafBasi(self, i, yon):
		"""The first sentence of the next (yon 1) or previous (yon -1) paragraph."""
		return self._basi(self.paragraflar, i, yon)

	def sayfaBasi(self, i, yon):
		"""The first sentence of the next or previous page; ten paragraphs without pages."""
		if not self.belge.bolumlu:
			hedef = i
			for _ in range(10):
				hedef = self.paragrafBasi(hedef, yon)
			return hedef
		return self._basi(self.sayfalar, i, yon)

	def _basi(self, gruplar, i, yon):
		n = len(self.cumleler)
		if yon > 0:
			j = i
			while j < n and gruplar[j] == gruplar[i]:
				j += 1
			return min(j, n - 1)
		bas = i
		while bas > 0 and gruplar[bas - 1] == gruplar[i]:
			bas -= 1
		if bas == 0:
			return 0
		onceki = bas - 1
		while onceki > 0 and gruplar[onceki - 1] == gruplar[bas - 1]:
			onceki -= 1
		return onceki

	def konumMetni(self, i):
		"""'bölüm 3 / 12, yüzde 27'."""
		yuzde = 100 * self.oncekiKarakter[i] // self.toplamKarakter if self.toplamKarakter else 0
		metin = "yüzde %d" % yuzde
		if self.belge.bolumlu:
			metin = "%s %d / %d, %s" % (self.belge.bolumAdi, self.sayfalar[i] + 1, len(self.belge.sayfalar), metin)
		return metin

	def yerImiMetni(self, i):
		c = self.cumleler[i]
		k = self.konumMetni(i)
		return "%s%s: %s" % (motor.trBuyuk(k[:1]), k[1:], c[:70] + "..." if len(c) > 70 else c)

	# --- What is remembered: a file per document in veri\dinle ---

	def _yol(self):
		return os.path.join(KLASOR, belgeModulu.kayitAdi(self.belge.yol) + ".json") if self.belge.yol else None

	def _oku(self):
		yol = self._yol()
		if not yol:
			return None
		try:
			with open(yol, encoding="utf-8") as f:
				d = json.load(f)
		except (OSError, ValueError):
			return None
		# Of no use once the document has changed.
		if not os.path.isfile(self.belge.yol) or d.get("kimlik") != belgeModulu.dosyaKimligi(self.belge.yol):
			self._sil()
			return None
		return d

	def _yaz(self, d):
		yol = self._yol()
		if not yol:
			return  # the clipboard's text keeps nothing once closed
		if d.get("cumle", 0) <= 0 and not d.get("yerImleri"):
			self._sil()
			return
		d.update(belge=self.belge.yol, kimlik=belgeModulu.dosyaKimligi(self.belge.yol))
		os.makedirs(KLASOR, exist_ok=True)
		with open(yol + ".yeni", "w", encoding="utf-8") as f:
			json.dump(d, f, ensure_ascii=False)
		os.replace(yol + ".yeni", yol)

	def _sil(self):
		yol = self._yol()
		if not yol:
			return
		try:
			os.remove(yol)
		except OSError:
			pass
		try:
			os.rmdir(KLASOR)
		except OSError:
			pass

	def kalinanYer(self):
		"""The sentence where the listening stopped last time, 0 when there is none."""
		d = self._oku() or {}
		i = d.get("cumle", 0)
		return i if isinstance(i, int) and 0 < i < len(self.cumleler) else 0

	def kalinanYeriKaydet(self, i):
		d = self._oku() or {}
		d["cumle"] = i
		d["yerImleri"] = self.yerImleri
		try:
			self._yaz(d)
		except OSError:
			pass

	def kalinanYeriSil(self):
		self.kalinanYeriKaydet(0)

	def _yerImleriniYukle(self):
		d = self._oku() or {}
		self.yerImleri = sorted({i for i in d.get("yerImleri", []) if isinstance(i, int) and 0 <= i < len(self.cumleler)})

	def yerImiEkleKaldir(self, i, kalinan):
		"""Adds a bookmark at sentence i, or removes the one there; True when added."""
		if i in self.yerImleri:
			self.yerImleri.remove(i)
			eklendi = False
		else:
			self.yerImleri = sorted(self.yerImleri + [i])
			eklendi = True
		self.kalinanYeriKaydet(kalinan)
		return eklendi

	def yerImleriniAyarla(self, liste, kalinan):
		self.yerImleri = sorted(set(liste))
		self.kalinanYeriKaydet(kalinan)

	def yerImi(self, i, yon):
		"""The next (yon 1) or previous (yon -1) bookmark from sentence i, or None."""
		if yon > 0:
			return next((x for x in self.yerImleri if x > i), None)
		return next((x for x in reversed(self.yerImleri) if x < i), None)
