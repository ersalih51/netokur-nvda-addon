# Copyright (C) 2026 Salih Eroğul
# This file is covered by the GNU General Public License, version 2 or later (COPYING.txt).
#
# NetOkur for NVDA: netokur.dll through ctypes, for the synthesizer and for Dosya Okur.
# Nothing of NVDA is used here.

import array
import ctypes
import math
import os

from . import ayarlar


class NkAyar(ctypes.Structure):
	_fields_ = [(ad, ctypes.c_int) for ad in ayarlar.NKAYAR_ALANLARI]


class NkParca(ctypes.Structure):
	_fields_ = [("metin", ctypes.c_wchar_p), ("perde", ctypes.c_int), ("hecele", ctypes.c_int), ("yerImi", ctypes.c_int)]


# tur 0: audio (veri, boy bytes); tur 1: an index reached (boy is its number).
NkGeri = ctypes.WINFUNCTYPE(None, ctypes.c_int, ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p)

# The whole text of a document from Windows' filter: (text, length, context).
NkMetinGeri = ctypes.WINFUNCTYPE(None, ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p)

# A line recognised by Windows' OCR: (text, length, left, top, right, bottom, context).
NkOcrGeri = ctypes.WINFUNCTYPE(
	None, ctypes.c_void_p, ctypes.c_int, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_double, ctypes.c_void_p
)

_katman = None


def _gunlukleriTemizle():
	"""The engine keeps a log of its own next to itself, a new file every day
	(motor\\Log\\TTSSapi-<date>.txt, empty in NVDA). Before it is loaded the old ones go, so
	the folder never grows: at most the day's file is there."""
	klasor = os.path.join(os.path.dirname(ayarlar.MOTOR), "Log")
	try:
		adlar = os.listdir(klasor)
	except OSError:
		return
	for ad in adlar:
		if ad.startswith("TTSSapi-") and ad.endswith(".txt"):
			try:
				os.remove(os.path.join(klasor, ad))
			except OSError:
				pass


def _katmaniYukle():
	global _katman
	if _katman is None:
		_gunlukleriTemizle()
		k = ctypes.WinDLL(ayarlar.KATMAN)
		k.nk_ses_ac.restype = ctypes.c_void_p
		k.nk_ses_ac.argtypes = (ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_wchar_p)
		k.nk_ses_ac2.restype = ctypes.c_void_p
		k.nk_ses_ac2.argtypes = (ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_int)
		k.nk_ses_kapat.argtypes = (ctypes.c_void_p,)
		k.nk_bicim.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int))
		k.nk_ayar.argtypes = (ctypes.c_void_p, ctypes.POINTER(NkAyar))
		k.nk_sozluk.argtypes = (ctypes.c_wchar_p,)
		k.nk_durdur.argtypes = (ctypes.c_void_p,)
		k.nk_konus.restype = ctypes.c_int
		k.nk_konus.argtypes = (ctypes.c_void_p, ctypes.POINTER(NkParca), ctypes.c_int, ctypes.c_int, ctypes.c_int, NkGeri, ctypes.c_void_p)
		k.nk_mp3_ac.restype = ctypes.c_void_p
		k.nk_mp3_ac.argtypes = (ctypes.c_wchar_p, ctypes.c_int, ctypes.c_int)
		k.nk_mp3_yaz.restype = ctypes.c_int
		k.nk_mp3_yaz.argtypes = (ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int)
		k.nk_mp3_bitir.restype = ctypes.c_int
		k.nk_mp3_bitir.argtypes = (ctypes.c_void_p,)
		k.nk_mp3_kapat.argtypes = (ctypes.c_void_p,)
		k.nk_guvenli_ekran.argtypes = (ctypes.c_int,)
		k.nk_filtre_metin.restype = ctypes.c_int
		k.nk_filtre_metin.argtypes = (ctypes.c_wchar_p, NkMetinGeri, ctypes.c_void_p)
		k.nk_ocr_hazir.restype = ctypes.c_int
		k.nk_ocr_resim.restype = ctypes.c_int
		k.nk_ocr_resim.argtypes = (ctypes.c_char_p, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_int), NkOcrGeri, ctypes.c_void_p)
		k.nk_ocr_bgra.restype = ctypes.c_int
		k.nk_ocr_bgra.argtypes = (ctypes.c_char_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, NkOcrGeri, ctypes.c_void_p)
		_katman = k
	return _katman


class _Ses:
	"""An open voice: its handle in netokur.dll and its audio format."""

	def __init__(self, bilgi, a=None):
		k = _katmaniYukle()
		self.bilgi = bilgi
		if bilgi.gvz:
			# The GVZ engine takes SAPI's own volume, Sestek's five times it. Its values are fixed
			# while the voice is open; the driver opens it again when they change (degerler).
			self.degerler = ayarlar.gvzDegerleri(bilgi, a if a is not None else ayarlar.Ayarlar())
			self.tutamac = k.nk_ses_ac2(ayarlar.GVZ_MOTOR, bilgi.dosya, "NetOkur_" + bilgi.kod, self.degerler, 1)
		else:
			ayarlar.kurallariYerlestir(bilgi)
			self.degerler = None
			self.tutamac = k.nk_ses_ac(ayarlar.MOTOR, bilgi.dosya, "NetOkur_" + bilgi.kod)
		if not self.tutamac:
			raise RuntimeError("NetOkur: %s sesi açılamadı" % bilgi.ad)
		hz, bit, kanal = ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
		k.nk_bicim(self.tutamac, ctypes.byref(hz), ctypes.byref(bit), ctypes.byref(kanal))
		self.hz, self.bit, self.kanal = hz.value, bit.value, kanal.value

	def ayarla(self, a):
		_katmaniYukle().nk_ayar(self.tutamac, ctypes.byref(NkAyar(*a.katmanIcin(self.bilgi.kod))))

	def kapat(self):
		if self.tutamac:
			_katmaniYukle().nk_ses_kapat(self.tutamac)
			self.tutamac = None


OLCUM_METNI = "Merhaba, bu cümle seslerin yüksekliğini ölçmek için okunuyor. Saat on dörtte görüşelim."


def _yukseklik(pcm):
	"""Loudness of the spoken parts in decibels (silence is left out), or None."""
	ornekler = array.array("h")
	ornekler.frombytes(pcm[: len(pcm) // 2 * 2])
	toplam = 0
	adet = 0
	for x in ornekler:
		if -300 < x < 300:
			continue
		toplam += x * x
		adet += 1
	return 10 * math.log10(toplam / adet) if adet else None


def olc(sesler):
	"""Speaks the same sentence with every voice without any NetOkur settings and gives,
	by code, each one's correction to the voices' average loudness (percent, 25..400).
	It opens the voices on its own, so it is slow; it is meant for a background thread."""
	k = _katmaniYukle()
	notr = NkAyar(sozluk=0, ekHiz=100, kirp=0, sonSessizlikMs=0, enUzunDuraklama=0, sinirlayici=0, seviye=20, tiz=0, bas=0, yanki=0, esitleme=0)
	parca = (NkParca * 1)(NkParca(OLCUM_METNI, 0, 0, -1))
	olculen = {}
	for kod, bilgi in sesler.items():
		ses = _Ses(bilgi)
		try:
			k.nk_ayar(ses.tutamac, ctypes.byref(notr))
			toplanan = bytearray()

			def topla(tur, veri, boy, baglam):
				if tur == 0 and boy > 0:
					toplanan.extend(ctypes.string_at(veri, boy))

			k.nk_konus(ses.tutamac, parca, 1, 0, 100, NkGeri(topla), None)
		finally:
			ses.kapat()
		db = _yukseklik(bytes(toplanan))
		if db is not None:
			olculen[kod] = db
	if not olculen:
		return {}
	ortalama = sum(olculen.values()) / len(olculen)
	return {kod: max(25, min(400, round(100 * 10 ** ((ortalama - db) / 20)))) for kod, db in olculen.items()}


def filtreMetni(yol):
	"""The text of a document through the Windows search filter for its type (an old Word
	document, .doc), or None when Windows has no filter for it."""
	parcalar = []

	def geri(metin, uzunluk, baglam):
		parcalar.append(ctypes.wstring_at(metin, uzunluk))

	g = NkMetinGeri(geri)
	hr = _katmaniYukle().nk_filtre_metin(yol, g, None)
	return "".join(parcalar) if hr >= 0 else None


# --- Text recognition with Windows' own OCR (Turkish) ---

OCR_YOK = (
	"Taranmış sayfaları ve resimleri okumak için Windows'ta Türkçe metin tanıma (OCR) desteği gerekiyor ama yüklü değil. "
	"Ayarlar, Saat ve dil, Dil ve bölge bölümünde Türkçe'nin Dil seçeneklerinden Optik karakter tanıma özelliğini yükleyin."
)


class OcrHatasi(Exception):
	pass


def ocrHazir():
	return bool(_katmaniYukle().nk_ocr_hazir())


def _satirlar(cagri):
	"""The lines a recognition gives: [(text, left, top, right, bottom)]."""
	satirlar = []

	def geri(metin, uzunluk, sol, ust, sag, alt, baglam):
		satirlar.append((ctypes.wstring_at(metin, uzunluk).strip(), sol, ust, sag, alt))

	g = NkOcrGeri(geri)
	hr = cagri(g)
	if hr < 0:
		if hr & 0xFFFF == 50:  # ERROR_NOT_SUPPORTED: no Turkish OCR
			raise OcrHatasi(OCR_YOK)
		raise OcrHatasi("Metin tanınamadı (0x%08X)." % (hr & 0xFFFFFFFF))
	return satirlar


def ocrResim(veri, kare=0):
	"""The lines of one frame of a picture file, and the number of frames (a TIFF may hold pages)."""
	adet = ctypes.c_int(0)
	satirlar = _satirlar(lambda g: _katmaniYukle().nk_ocr_resim(veri, len(veri), kare, ctypes.byref(adet), g, None))
	return satirlar, adet.value


def ocrBgra(bgra, en, boy, adim):
	"""The lines of a picture in memory (a PDF page drawn by PDFium)."""
	return _satirlar(lambda g: _katmaniYukle().nk_ocr_bgra(bgra, en, boy, adim, g, None))
