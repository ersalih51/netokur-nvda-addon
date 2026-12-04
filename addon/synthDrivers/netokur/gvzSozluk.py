# Copyright (C) 2026 Salih Eroğul
# This file is covered by the GNU General Public License, version 2 or later (COPYING.txt).
#
# NetOkur for NVDA: the GVZ voices' own dictionary (abbr.txt of the 2005 GVZ engine), in
# four categories, as in the NetOkur program. The voices' own files are never changed: the
# user's changes are kept in veri\GvzSozluk.txt ("kayit<TAB>written<TAB>spoken" or
# "sil<TAB>written" per line), which the GVZ engine applies on top of every GVZ voice's own
# abbr.txt from the next utterance on. The file is written at once after every change.

import os

from . import ayarlar
from .motor import Liste, Satir, Tanim

GVZ = "gvz"
BASLIK = "# GVZ sözlük değişiklikleri"


def _tanim(baslik):
	return Tanim(baslik, GVZ, ("yazilis", "okunus"), ("Yazılış", "okunuşu"))


TANIMLAR = (
	_tanim("GVZ: Kelimeler ve yabancı sözcükler"),
	_tanim("GVZ: Kısaltmalar"),
	_tanim("GVZ: İşaretler"),
	_tanim("GVZ: Duraklamalar"),
)


def gvzMi(tanim):
	return tanim.dosya == GVZ


def sesler():
	"""The installed GVZ voices, Levent first when there (the lists are made from its abbr.txt)."""
	gvz = [s for s in ayarlar.sesleriBul().values() if s.gvz]
	return sorted(gvz, key=lambda s: 0 if s.kod.endswith("Levent") else 1)


def ozgunKayitlar(yol):
	"""abbr.txt as the GVZ engine reads it: cp1254 text, lines of at most 127 characters,
	the key up to the first space, the first entry of a key wins."""
	with open(yol, "rb") as f:
		metin = f.read().decode("cp1254", "replace").replace("\r\n", "\n")
	ctrlZ = metin.find("\x1a")
	if ctrlZ >= 0:
		metin = metin[:ctrlZ]
	sonuc, gorulen, i = [], set(), 0
	while i < len(metin):
		son = metin.find("\n", i)
		son = len(metin) if son < 0 else son + 1
		bitis = i + 127 if son - i > 127 else son
		satir = metin[i:bitis]
		i = bitis
		b = satir.find(" ")
		if b <= 0 or b + 1 >= len(satir):
			continue
		anahtar = satir[:b]
		if anahtar not in gorulen:
			gorulen.add(anahtar)
			sonuc.append((anahtar, satir[b + 1:].rstrip("\n")))
	return sonuc


def kategorisi(yazilis, okunus):
	"""The category an entry is shown in."""
	if not yazilis or not any(c.isalnum() for c in yazilis) or not yazilis[0].isalnum():
		return TANIMLAR[2]
	harfler = [c for c in yazilis if c.isalpha()]
	if any(c.isdigit() for c in yazilis) or "." in yazilis or (len(yazilis) > 1 and harfler and all(c.isupper() for c in harfler)):
		return TANIMLAR[1]
	o = okunus.strip()
	if o.startswith(",") or o.endswith(",") or o == yazilis:
		return TANIMLAR[3]
	return TANIMLAR[0]


def degisiklikDosyasiMi(metin):
	return metin.lstrip("﻿").startswith(BASLIK)


def degisiklikleriOku(metin):
	sonuc = []
	for satir in metin.lstrip("﻿").replace("\r\n", "\n").split("\n"):
		if not satir or satir[0] == "#":
			continue
		p = satir.split("\t")
		if len(p) >= 2 and p[1] and (p[0] == "sil" or (p[0] == "kayit" and len(p) >= 3)):
			sonuc.append(p[:2] if p[0] == "sil" else p[:3])
	return sonuc


class GvzSozlugu:
	def __init__(self):
		ses = next(iter(sesler()), None)
		if ses is None or not os.path.isfile(ses.gvz["abbr"]):
			raise FileNotFoundError("GVZ sesinin sözlüğü bulunamadı.")
		ozgun = {t: [] for t in TANIMLAR}
		for yazilis, okunus in ozgunKayitlar(ses.gvz["abbr"]):
			ozgun[kategorisi(yazilis, okunus)].append(Satir([yazilis, okunus]))
		self.listeler = {t: Liste(t, [s.kopya() for s in ozgun[t]], ozgun[t]) for t in TANIMLAR}
		try:
			with open(ayarlar.GVZ_SOZLUK, encoding="utf-8-sig") as f:
				self._uygula(degisiklikleriOku(f.read()))
		except FileNotFoundError:
			pass
		for l in self.listeler.values():
			l.degisti = False

	def liste(self, tanim):
		return self.listeler[tanim]

	def _uygula(self, islemler):
		# Each change goes to the category of its entry; a new entry to the one it looks like.
		adet = 0
		for islem in islemler:
			t = next((c for c in TANIMLAR if self.listeler[c].bulSilinenDahil(islem[1]) is not None), None)
			if t is None:
				t = kategorisi(islem[1], islem[2] if len(islem) > 2 else "")
			if self.listeler[t].uygula(islem):
				adet += 1
		return adet

	@property
	def degisiklikVar(self):
		return any(l.degisti for l in self.listeler.values())

	def degisiklikMetni(self):
		"""Every change of all four categories, for the file, an export and a backup; and their number."""
		satirlar = [BASLIK]
		for t in TANIMLAR:
			for d in self.listeler[t].degisiklikler():
				satirlar.append("\t".join((x or "").replace("\t", " ").replace("\r", " ").replace("\n", " ") for x in d))
		return "\r\n".join(satirlar) + "\r\n", len(satirlar) - 1

	def kaydet(self):
		"""Writes veri\\GvzSozluk.txt, or removes it when nothing is changed. Raises OSError."""
		metin, adet = self.degisiklikMetni()
		if not adet:
			if os.path.isfile(ayarlar.GVZ_SOZLUK):
				os.remove(ayarlar.GVZ_SOZLUK)
		else:
			os.makedirs(ayarlar.VERI, exist_ok=True)
			gecici = ayarlar.GVZ_SOZLUK + ".yeni"
			with open(gecici, "w", encoding="utf-8-sig", newline="") as f:
				f.write(metin)
			os.replace(gecici, ayarlar.GVZ_SOZLUK)
		for l in self.listeler.values():
			l.degisti = False

	def iceAktar(self, metin):
		"""A change file applied on top of the lists and written; the number taken."""
		adet = self._uygula(degisiklikleriOku(metin))
		self.kaydet()
		return adet
