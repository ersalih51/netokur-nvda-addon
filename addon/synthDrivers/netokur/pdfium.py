# Copyright (C) 2026 Salih Eroğul
# This file is covered by the GNU General Public License, version 2 or later (COPYING.txt).
#
# NetOkur for NVDA, Dosya Okur: PDF files through PDFium (Google's PDF library, the one in
# Chrome), which comes with the add-on in its pdf folder. The text of each page, and a
# page drawn as a picture for text recognition when it has no text of its own.
#
# PDFium may be used by one thread at a time; every call here holds _kilit.

import ctypes
import os
import threading

from . import ayarlar

YOL = os.path.join(ayarlar.KLASOR, "pdf", "pdfium.dll")
_kilit = threading.RLock()
_kitaplik = None

FPDF_ANNOT = 0x01
FPDF_LCD_TEXT = 0x02


class PdfHatasi(Exception):
	pass


def _yukle():
	global _kitaplik
	if _kitaplik is None:
		k = ctypes.CDLL(YOL)
		p = ctypes.c_void_p
		k.FPDF_InitLibrary.argtypes = ()
		k.FPDF_LoadMemDocument64.restype = p
		k.FPDF_LoadMemDocument64.argtypes = (ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p)
		k.FPDF_CloseDocument.argtypes = (p,)
		k.FPDF_GetLastError.restype = ctypes.c_ulong
		k.FPDF_GetPageCount.argtypes = (p,)
		k.FPDF_LoadPage.restype = p
		k.FPDF_LoadPage.argtypes = (p, ctypes.c_int)
		k.FPDF_ClosePage.argtypes = (p,)
		k.FPDF_GetPageWidthF.restype = ctypes.c_float
		k.FPDF_GetPageWidthF.argtypes = (p,)
		k.FPDF_GetPageHeightF.restype = ctypes.c_float
		k.FPDF_GetPageHeightF.argtypes = (p,)
		k.FPDFText_LoadPage.restype = p
		k.FPDFText_LoadPage.argtypes = (p,)
		k.FPDFText_ClosePage.argtypes = (p,)
		k.FPDFText_CountChars.argtypes = (p,)
		k.FPDFText_GetText.argtypes = (p, ctypes.c_int, ctypes.c_int, ctypes.c_void_p)
		k.FPDFBitmap_Create.restype = p
		k.FPDFBitmap_Create.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_int)
		k.FPDFBitmap_FillRect.argtypes = (p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong)
		k.FPDFBitmap_GetBuffer.restype = p
		k.FPDFBitmap_GetBuffer.argtypes = (p,)
		k.FPDFBitmap_GetStride.argtypes = (p,)
		k.FPDFBitmap_Destroy.argtypes = (p,)
		k.FPDF_RenderPageBitmap.argtypes = (p, p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int)
		k.FPDF_InitLibrary()
		_kitaplik = k
	return _kitaplik


_HATALAR = {
	2: "PDF dosyası bulunamadı ya da açılamadı.",
	3: "Bu dosya bir PDF dosyası değil ya da bozuk.",
	4: "Bu PDF parolayla korunuyor; NetOkur parolalı PDF'leri okuyamaz.",
	5: "Bu PDF'nin güvenlik ayarları okunmasına izin vermiyor.",
}


class Pdf:
	"""An open PDF. The file is read into memory, so its path may have any letters."""

	def __init__(self, yol):
		with open(yol, "rb") as f:
			self._veri = f.read()
		with _kilit:
			k = _yukle()
			self._belge = k.FPDF_LoadMemDocument64(self._veri, len(self._veri), None)
			if not self._belge:
				raise PdfHatasi(_HATALAR.get(k.FPDF_GetLastError(), "PDF dosyası açılamadı."))
			self.sayfaSayisi = k.FPDF_GetPageCount(self._belge)

	def kapat(self):
		with _kilit:
			if self._belge:
				_yukle().FPDF_CloseDocument(self._belge)
				self._belge = None

	def __enter__(self):
		return self

	def __exit__(self, *a):
		self.kapat()

	def metin(self, i):
		"""The text of page i, its lines separated by line breaks."""
		with _kilit:
			k = _yukle()
			sayfa = k.FPDF_LoadPage(self._belge, i)
			if not sayfa:
				return ""
			try:
				m = k.FPDFText_LoadPage(sayfa)
				if not m:
					return ""
				try:
					n = k.FPDFText_CountChars(m)
					if n <= 0:
						return ""
					tampon = ctypes.create_string_buffer((n + 1) * 2)
					yazilan = k.FPDFText_GetText(m, 0, n, tampon)
					return tampon.raw[: max(0, yazilan - 1) * 2].decode("utf-16-le", "replace")
				finally:
					k.FPDFText_ClosePage(m)
			finally:
				k.FPDF_ClosePage(sayfa)

	def resim(self, i, dpi=300):
		"""Page i drawn at about dpi dots per inch on white: (BGRA bytes, width, height, stride)."""
		with _kilit:
			k = _yukle()
			sayfa = k.FPDF_LoadPage(self._belge, i)
			if not sayfa:
				raise PdfHatasi("Sayfa %d açılamadı." % (i + 1))
			try:
				# Points are 1/72 inch; very large pages are kept within what OCR takes (10000 pixels).
				olcek = dpi / 72.0
				en, boy = k.FPDF_GetPageWidthF(sayfa) * olcek, k.FPDF_GetPageHeightF(sayfa) * olcek
				kucult = min(1.0, 9999.0 / max(en, boy, 1))
				en, boy = max(1, int(en * kucult)), max(1, int(boy * kucult))
				bitmap = k.FPDFBitmap_Create(en, boy, 1)
				if not bitmap:
					raise PdfHatasi("Sayfa %d çizilemedi." % (i + 1))
				try:
					k.FPDFBitmap_FillRect(bitmap, 0, 0, en, boy, 0xFFFFFFFF)
					k.FPDF_RenderPageBitmap(bitmap, sayfa, 0, 0, en, boy, 0, FPDF_ANNOT)
					adim = k.FPDFBitmap_GetStride(bitmap)
					return ctypes.string_at(k.FPDFBitmap_GetBuffer(bitmap), adim * boy), en, boy, adim
				finally:
					k.FPDFBitmap_Destroy(bitmap)
			finally:
				k.FPDF_ClosePage(sayfa)
