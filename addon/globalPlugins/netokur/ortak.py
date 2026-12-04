# Copyright (C) 2026 Salih Eroğul
# This file is covered by the GNU General Public License, version 2 or later (COPYING.txt).
#
# NetOkur for NVDA: what the windows of the NetOkur menu share.

import synthDriverHandler
import ui
import wx
import gui
from logHandler import log


def _etkinSurucu():
	"""The NetOkur synthesizer when it is the one speaking, else None."""
	s = synthDriverHandler.getSynth()
	return s if s is not None and s.name == "netokur" else None


def _dinlet(kod, metin):
	surucu = _etkinSurucu()
	if surucu is None:
		ui.message("Dinlemek için önce sentezleyici olarak NetOkur'u seçin.")
		return
	try:
		surucu.dinlet(kod, metin)
	except Exception:
		log.error("NetOkur: deneme metni okunamadı", exc_info=True)


class SayiKutusu(wx.SpinCtrl):
	"""A number box where, as in the NetOkur program, Page Up and Page Down move ten steps
	and Home and End go to the lowest and highest value. The arrows move one step."""

	def __init__(self, ust, adim=1, **kw):
		super().__init__(ust, **kw)
		self.adim = adim
		if adim != 1 and hasattr(self, "SetIncrement"):
			self.SetIncrement(adim)

	def tus(self, kod):
		"""Handles a key of the window's key hook; False when it is not one of these."""
		if kod == wx.WXK_PAGEUP:
			yeni = self.GetValue() + 10 * self.adim
		elif kod == wx.WXK_PAGEDOWN:
			yeni = self.GetValue() - 10 * self.adim
		elif kod == wx.WXK_HOME:
			yeni = self.GetMin()
		elif kod == wx.WXK_END:
			yeni = self.GetMax()
		else:
			return False
		yeni = max(self.GetMin(), min(self.GetMax(), yeni))
		if yeni != self.GetValue():
			self.SetValue(yeni)
			# SetValue sends no event; the tab hears of the change as from the arrows.
			olay = wx.SpinEvent(wx.wxEVT_SPINCTRL, self.GetId())
			olay.SetEventObject(self)
			olay.SetPosition(yeni)
			self.GetEventHandler().ProcessEvent(olay)
		return True


def _sayi(yardimci, etiket, en, cok, deger, adim=1):
	return yardimci.addLabeledControl(etiket, SayiKutusu, adim=adim, min=en, max=cok, initial=deger)


def _sor(ust, soru):
	return gui.messageBox(soru, "NetOkur", wx.YES_NO | wx.ICON_QUESTION, ust) == wx.YES


def _hata(ust, metin):
	gui.messageBox(metin, "NetOkur", wx.OK | wx.ICON_ERROR, ust)


def _bilgi(ust, metin):
	gui.messageBox(metin, "NetOkur", wx.OK | wx.ICON_INFORMATION, ust)
