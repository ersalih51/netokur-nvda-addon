# Copyright (C) 2026 Salih Eroğul
# This file is covered by the GNU General Public License, version 2 or later (COPYING.txt).
#
# NetOkur for NVDA: the files selected in File Explorer (a folder window or the desktop),
# through Windows' own Shell.Application object. Nothing is registered or written; this
# takes the place of the NetOkur program's context menu, which needs the registry.

import os

import api
from logHandler import log

def _bilinenKlasor(kimlik):
	"""A known folder's path (the desktop may be moved, to OneDrive for example)."""
	import ctypes
	import uuid

	guid = (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(kimlik).bytes_le)
	yol = ctypes.c_wchar_p()
	if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(yol)) != 0:
		return None
	try:
		return yol.value
	finally:
		ctypes.windll.ole32.CoTaskMemFree(yol)


def _masaustundeOdaktaki(odak):
	"""On the desktop: the focused file, found by its name (the extension may be hidden)
	in the user's and the shared desktop folder."""
	ad = getattr(odak, "name", None) or ""
	if not ad:
		return []
	# FOLDERID_Desktop, FOLDERID_PublicDesktop
	for kimlik in ("B4BFCC3A-DB2C-424C-B029-7FE99A87C641", "C4AA340D-F20F-4863-AFEF-F87EF2E6BA25"):
		klasor = _bilinenKlasor(kimlik)
		if not klasor or not os.path.isdir(klasor):
			continue
		for dosya in os.listdir(klasor):
			yol = os.path.join(klasor, dosya)
			if os.path.isfile(yol) and ad in (dosya, os.path.splitext(dosya)[0]):
				return [yol]
	return []


def _secilenler(pencere):
	ogeler = pencere.Document.SelectedItems()
	return [ogeler.Item(i).Path for i in range(ogeler.Count)]


def secilenDosyalar():
	"""The full paths of the files selected in the File Explorer window in front, in the
	order shown; None when the window in front is not File Explorer."""
	import comtypes.client

	on = api.getForegroundObject()
	odak = api.getFocusObject()
	hwnd = on.windowHandle if on else None
	try:
		kabuk = comtypes.client.CreateObject("Shell.Application", dynamic=True)
		pencereler = kabuk.Windows()
		# With tabs (Windows 11) every tab of a window has the window's handle: the one
		# whose selection holds the focused item is the tab in front.
		adaylar = []
		for i in range(pencereler.Count):
			try:
				p = pencereler.Item(i)
				if p is not None and p.hwnd == hwnd:
					adaylar.append(_secilenler(p))
			except Exception:
				continue
	except Exception:
		log.error("NetOkur: Dosya Gezgini'nde seçili dosyalar alınamadı", exc_info=True)
		adaylar = []
	if not adaylar:
		if on is not None and on.windowClassName in ("Progman", "WorkerW"):
			return _masaustundeOdaktaki(odak)
		return None
	ad = getattr(odak, "name", None) or ""
	secim = next((a for a in adaylar if any(os.path.basename(y) == ad or os.path.splitext(os.path.basename(y))[0] == ad for y in a)), adaylar[0])
	return [y for y in secim if os.path.isfile(y)]
