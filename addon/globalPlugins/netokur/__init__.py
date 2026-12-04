# Copyright (C) 2026 Salih Eroğul
# This file is covered by the GNU General Public License, version 2 or later (COPYING.txt).
#
# NetOkur for NVDA: the NetOkur submenu of the NVDA menu (between Tools and Help) and
# its Ayarlar window, with the Sesler and Konuşma tabs of the NetOkur program. Every
# change is heard at once; Tamam keeps the changes, İptal or Escape puts back the saved
# ones. The settings are kept in the add-on's own folder (veri\Ayarlar.ini), not in nvda.ini.

import datetime
import threading

import addonHandler
import controlTypes
import core
import globalPluginHandler
import globalVars
import gui
import ui
import winUser
import wx
from gui import guiHelper
from logHandler import log
from NVDAObjects import NVDAObject
from scriptHandler import script

from synthDrivers import netokur as surucuModulu
from synthDrivers.netokur import ayarlar, gvzSozluk, motor

from . import gezgin, sesYoneticisi
from .dinle import DinleAlani, DinlePenceresi
from .dosyaOkur import DosyaOkurPenceresi, varsayilanOkuma
from .ortak import SayiKutusu, _bilgi, _dinlet, _etkinSurucu, _hata, _sayi, _sor

OZEL_HAZIR = "Özel ayar"


class SeslerSekmesi(wx.Panel):
	"""Installed NetOkur voices: level, the voice's own treble, bass and reverb, and equal
	loudness for all voices."""

	def __init__(self, ust, pencere):
		super().__init__(ust)
		self.pencere = pencere
		a = pencere.ayar
		self.sesler = list(pencere.sesler.values())
		kutu = wx.BoxSizer(wx.VERTICAL)
		y = guiHelper.BoxSizerHelper(self, sizer=kutu)
		self.liste = y.addLabeledControl("Kurulu NetOkur sesleri:", wx.ListBox, choices=[s.ad for s in self.sesler])
		self.seviye = _sayi(y, "Seviye (20 sesin kendisi):", 1, 100, 20)
		self.seviyeDon = y.addItem(wx.Button(self, label="Varsayılan seviyeye dön (20)"))
		self.ozel = y.addItem(wx.CheckBox(self, label="Bu sese özel tiz, bas ve yankı kullan"))
		self.tiz = _sayi(y, "Bu sesin tizi (-12 ile 12 arası):", -12, 12, 0)
		self.bas = _sayi(y, "Bu sesin bası (-12 ile 12 arası):", -12, 12, 0)
		self.yanki = _sayi(y, "Bu sesin yankısı (0 ile 100 arası):", 0, 100, 0, 5)
		# GVZ voices only, as in the program; shown while one is chosen.
		self.netOkurSozlugu = y.addItem(wx.CheckBox(self, label="Bu ses NetOkur motor sözlüklerini de kullansın"))
		self.gelismisHiz = y.addItem(wx.CheckBox(self, label="Bu seste geliştirilmiş hız ayarını kullan (hız sonuna kadar artar, yavaşlatma da çalışır)"))
		self.esitle = y.addItem(wx.CheckBox(self, label="Bütün seslerin yüksekliğini eşitle"))
		self.esitle.SetValue(bool(a.genel("sesEsitle")))
		self.deneme = y.addLabeledControl("Deneme metni:", wx.TextCtrl, value="Merhaba, ben NetOkur. Bu sesi dinliyorsunuz.")
		self.dinle = y.addItem(wx.Button(self, label="Dinle"))
		self.SetSizer(kutu)

		self.yukleniyor = False
		secili = 0
		surucu = _etkinSurucu()
		for i, s in enumerate(self.sesler):
			if surucu is not None and s.kod == surucu.voice:
				secili = i
		if self.sesler:
			self.liste.SetSelection(secili)
		else:
			for c in (self.seviye, self.seviyeDon, self.ozel, self.esitle):
				c.Disable()
		self.liste.Bind(wx.EVT_LISTBOX, lambda o: self.secimDegisti())
		for c in (self.seviye,):
			c.Bind(wx.EVT_SPINCTRL, self.seviyeDegisti)
			c.Bind(wx.EVT_TEXT, self.seviyeDegisti)
		self.seviyeDon.Bind(wx.EVT_BUTTON, lambda o: self._seviyeKoy(20))
		self.ozel.Bind(wx.EVT_CHECKBOX, self.ozelDegisti)
		for c in (self.tiz, self.bas, self.yanki):
			c.Bind(wx.EVT_SPINCTRL, self.renkDegisti)
			c.Bind(wx.EVT_TEXT, self.renkDegisti)
		self.esitle.Bind(wx.EVT_CHECKBOX, self.esitleDegisti)
		self.netOkurSozlugu.Bind(wx.EVT_CHECKBOX, lambda o: self._gvzKoy("netOkurSozlugu", self.netOkurSozlugu))
		self.gelismisHiz.Bind(wx.EVT_CHECKBOX, lambda o: self._gvzKoy("gelismisHiz", self.gelismisHiz))
		self.dinle.Bind(wx.EVT_BUTTON, lambda o: self.secili and _dinlet(self.secili.kod, self.deneme.GetValue()))
		self.secimDegisti()

	@property
	def secili(self):
		i = self.liste.GetSelection()
		return self.sesler[i] if 0 <= i < len(self.sesler) else None

	def secimDegisti(self):
		s = self.secili
		if s is None:
			self._etkinlik()
			return
		a = self.pencere.ayar
		self.yukleniyor = True
		self.seviye.SetValue(a.ses(s.kod, "seviye"))
		self.ozel.SetValue(bool(a.ses(s.kod, "ozel")))
		self.tiz.SetValue(a.ses(s.kod, "tiz"))
		self.bas.SetValue(a.ses(s.kod, "bas"))
		self.yanki.SetValue(a.ses(s.kod, "yanki"))
		self.netOkurSozlugu.SetValue(bool(s.gvz) and bool(a.ses(s.kod, "netOkurSozlugu")))
		self.gelismisHiz.SetValue(bool(s.gvz) and bool(a.ses(s.kod, "gelismisHiz")))
		self.yukleniyor = False
		self._etkinlik()

	def _etkinlik(self):
		# The voice's own boxes are in the Tab order only while they are used.
		acik = self.ozel.IsEnabled() and self.ozel.GetValue()
		for c in (self.tiz, self.bas, self.yanki):
			c.Enable(acik)
		s = self.secili
		self.netOkurSozlugu.Show(bool(s and s.gvz))
		self.gelismisHiz.Show(bool(s and s.gvz and s.gvz["hiz"]))
		self.Layout()

	def _gvzKoy(self, ad, kutu):
		if self.yukleniyor or self.secili is None or not self.secili.gvz:
			return
		self.pencere.ayar.koy(ad, kutu.GetValue(), self.secili.kod)
		self.pencere.uygula()

	def _seviyeKoy(self, deger):
		self.seviye.SetValue(deger)
		self.seviyeDegisti(None)

	def seviyeDegisti(self, olay):
		if olay is not None:
			olay.Skip()
		if self.yukleniyor or self.secili is None:
			return
		self.pencere.ayar.koy("seviye", self.seviye.GetValue(), self.secili.kod)
		self.pencere.uygula()

	def ozelDegisti(self, olay):
		self._etkinlik()
		if self.yukleniyor or self.secili is None:
			return
		self.pencere.ayar.koy("ozel", self.ozel.GetValue(), self.secili.kod)
		# The boxes start from the Konuşma tab's values, so switching on changes nothing yet.
		self.renkDegisti(None)

	def renkDegisti(self, olay):
		if olay is not None:
			olay.Skip()
		s = self.secili
		if self.yukleniyor or s is None or not self.ozel.GetValue():
			return
		a = self.pencere.ayar
		a.koy("tiz", self.tiz.GetValue(), s.kod)
		a.koy("bas", self.bas.GetValue(), s.kod)
		a.koy("yanki", self.yanki.GetValue(), s.kod)
		self.pencere.uygula()

	def esitleDegisti(self, olay):
		if not self.esitle.GetValue():
			self.pencere.ayar.koy("sesEsitle", 0)
			self.pencere.uygula()
			return
		# Speaks the same sentence with every voice, without any settings, and stores
		# for each one the correction to the voices' average loudness.
		self.esitle.Disable()
		ui.message("Seslerin yüksekliği ölçülüyor, lütfen bekleyin.")
		sesler = dict(self.pencere.sesler)

		def olc():
			try:
				sonuc = surucuModulu.olc(sesler)
			except Exception:
				log.error("NetOkur: sesler ölçülemedi", exc_info=True)
				sonuc = {}
			wx.CallAfter(self._olculdu, sonuc)

		threading.Thread(target=olc, name="NetOkur ölçüm", daemon=True).start()

	def _olculdu(self, sonuc):
		if not self:
			return
		self.esitle.Enable()
		if not sonuc:
			self.esitle.SetValue(False)
			ui.message("Sesler ölçülemedi.")
			return
		a = self.pencere.ayar
		for kod, yuzde in sonuc.items():
			a.koy("esitleme", yuzde, kod)
		a.koy("sesEsitle", 1)
		self.pencere.uygula()
		ui.message("Seslerin yüksekliği ölçüldü ve eşitlendi.")


class KonusmaSekmesi(wx.Panel):
	"""The speech settings of the layer, for every voice."""

	def __init__(self, ust, pencere):
		super().__init__(ust)
		self.pencere = pencere
		kutu = wx.BoxSizer(wx.VERTICAL)
		y = guiHelper.BoxSizerHelper(self, sizer=kutu)
		self.kirp = y.addItem(wx.CheckBox(self, label="Konuşma sonundaki sessizliği kırp"))
		self.sonSessizlik = _sayi(y, "Sonda kalacak sessizlik (milisaniye):", 0, 2000, 50, 10)
		self.duraklama = y.addItem(wx.CheckBox(self, label="Cümle arasındaki uzun duraklamaları kısalt"))
		self.enUzun = _sayi(y, "En uzun duraklama (milisaniye):", 50, 5000, 500, 10)
		self.ekHiz = _sayi(y, "Ek hız (yüzde, 100 kapalı):", 100, 400, 100, 5)
		self.karakterGecikmesi = _sayi(y, "Karakter açıklaması bekleme süresi (milisaniye, 0 yalnızca açıklama):", 0, 3000, 1000, 100)
		self.tiz = _sayi(y, "Tiz (-12 ile 12 arası, 0 sesin kendisi):", -12, 12, 0)
		self.bas = _sayi(y, "Bas (-12 ile 12 arası, 0 sesin kendisi):", -12, 12, 0)
		self.yanki = _sayi(y, "Yankı (0 ile 100 arası, 0 kapalı):", 0, 100, 0, 5)
		self.hazir = y.addLabeledControl("Hazır ayar:", wx.Choice, choices=[])
		dugmeler = guiHelper.ButtonHelper(wx.HORIZONTAL)
		self.olustur = dugmeler.addButton(self, label="Hazır ayar oluştur...")
		self.cikar = dugmeler.addButton(self, label="Hazır ayarı çıkar")
		y.addItem(dugmeler)
		self.sinirlayici = y.addItem(wx.CheckBox(self, label="Ses sınırlayıcı (ani tepeleri yumuşatır)"))
		self.deneme = y.addLabeledControl(
			"Deneme metni:", wx.TextCtrl, value="Bu cümle ilk cümledir. Bu da ikinci cümle. Ayarların etkisini dinliyorsunuz."
		)
		dugmeler = guiHelper.ButtonHelper(wx.HORIZONTAL)
		self.dinle = dugmeler.addButton(self, label="Dinle")
		self.varsayilan = dugmeler.addButton(self, label="Varsayılanlara dön")
		y.addItem(dugmeler)
		self.SetSizer(kutu)

		self.yukleniyor = False
		self.yukle()
		for c in (self.kirp, self.duraklama, self.sinirlayici):
			c.Bind(wx.EVT_CHECKBOX, self.degisti)
		for c in (self.sonSessizlik, self.enUzun, self.ekHiz, self.tiz, self.bas, self.yanki, self.karakterGecikmesi):
			c.Bind(wx.EVT_SPINCTRL, self.degisti)
			c.Bind(wx.EVT_TEXT, self.degisti)
		self.hazir.Bind(wx.EVT_CHOICE, self.hazirSecildi)
		self.olustur.Bind(wx.EVT_BUTTON, self.hazirOlustur)
		self.cikar.Bind(wx.EVT_BUTTON, self.hazirCikar)
		self.dinle.Bind(wx.EVT_BUTTON, self.dinlet)
		self.varsayilan.Bind(wx.EVT_BUTTON, self.varsayilanlaraDon)

	def yukle(self):
		a = self.pencere.ayar
		self.yukleniyor = True
		self.kirp.SetValue(bool(a.genel("kirp")))
		self.sonSessizlik.SetValue(a.genel("sonSessizlikMs"))
		d = a.genel("enUzunDuraklama")
		self.duraklama.SetValue(d > 0)
		self.enUzun.SetValue(d if d > 0 else 500)
		self.ekHiz.SetValue(a.genel("ekHiz"))
		self.tiz.SetValue(a.genel("tiz"))
		self.bas.SetValue(a.genel("bas"))
		self.yanki.SetValue(a.genel("yanki"))
		self.sinirlayici.SetValue(bool(a.genel("sinirlayici")))
		self.karakterGecikmesi.SetValue(a.genel("karakterGecikmesi"))
		self.yukleniyor = False
		self.hazirlariDoldur()
		self._etkinlik()

	def _etkinlik(self):
		self.sonSessizlik.Enable(self.kirp.GetValue())
		self.duraklama.Enable(self.kirp.GetValue())
		self.enUzun.Enable(self.kirp.GetValue() and self.duraklama.GetValue())

	def degisti(self, olay):
		olay.Skip()
		self._etkinlik()
		if self.yukleniyor:
			return
		a = self.pencere.ayar
		a.koy("kirp", self.kirp.GetValue())
		a.koy("sonSessizlikMs", self.sonSessizlik.GetValue())
		a.koy("enUzunDuraklama", self.enUzun.GetValue() if self.duraklama.GetValue() else 0)
		a.koy("ekHiz", self.ekHiz.GetValue())
		a.koy("tiz", self.tiz.GetValue())
		a.koy("bas", self.bas.GetValue())
		a.koy("yanki", self.yanki.GetValue())
		a.koy("sinirlayici", self.sinirlayici.GetValue())
		a.koy("karakterGecikmesi", self.karakterGecikmesi.GetValue())
		self._hazirGoster()
		self.pencere.uygula()

	# --- Presets: choosing one fills the boxes; a change of a box shows the matching one ---

	def hazirlariDoldur(self):
		self._hazirlar = self.pencere.ayar.hazirlar()
		self.hazir.Set(["%s (tiz %d, bas %d, yankı %d)" % h[:4] for h in self._hazirlar] + [OZEL_HAZIR])
		self._hazirGoster()

	def _hazirGoster(self):
		deger = (self.tiz.GetValue(), self.bas.GetValue(), self.yanki.GetValue())
		for i, h in enumerate(self._hazirlar):
			if h[1:4] == deger:
				self.hazir.SetSelection(i)
				break
		else:
			self.hazir.SetSelection(len(self._hazirlar))
		self.cikar.Enable(0 <= self.hazir.GetSelection() < len(self._hazirlar) and not self._hazirlar[self.hazir.GetSelection()][4])

	def hazirSecildi(self, olay):
		i = self.hazir.GetSelection()
		if not 0 <= i < len(self._hazirlar):
			self._hazirGoster()
			return
		_, tiz, bas, yanki, _ = self._hazirlar[i]
		self.yukleniyor = True
		self.tiz.SetValue(tiz)
		self.bas.SetValue(bas)
		self.yanki.SetValue(yanki)
		self.yukleniyor = False
		self.degisti(olay)

	def hazirOlustur(self, olay):
		with wx.TextEntryDialog(self, "Hazır ayarın adı:", "Hazır ayar oluştur") as d:
			if d.ShowModal() != wx.ID_OK:
				return
			ad = d.GetValue().strip()
		if not ad:
			return
		if any(h[0].lower() == ad.lower() and h[4] for h in self._hazirlar):
			gui.messageBox("Bu ad yerleşik bir hazır ayarın adı. Başka bir ad yazın.", "NetOkur", wx.OK | wx.ICON_WARNING, self)
			return
		self.pencere.ayar.hazirKoy(ad, self.tiz.GetValue(), self.bas.GetValue(), self.yanki.GetValue())
		self.hazirlariDoldur()
		self.hazir.SetFocus()

	def hazirCikar(self, olay):
		i = self.hazir.GetSelection()
		if not 0 <= i < len(self._hazirlar) or self._hazirlar[i][4]:
			return
		self.pencere.ayar.hazirSil(self._hazirlar[i][0])
		self.hazirlariDoldur()
		self.hazir.SetFocus()

	def dinlet(self, olay):
		s = self.pencere.sesler_.secili
		if s is not None:
			_dinlet(s.kod, self.deneme.GetValue())

	def varsayilanlaraDon(self, olay):
		self.pencere.ayar.varsayilanlaraDon(ayarlar.KONUSMA)
		self.yukle()
		self.pencere.uygula()


class YedekSekmesi(wx.Panel):
	"""One file with everything the user has set: the settings, the presets, the own
	dictionary and the changed rule lists."""

	def __init__(self, ust, pencere):
		super().__init__(ust)
		self.pencere = pencere
		kutu = wx.BoxSizer(wx.VERTICAL)
		y = guiHelper.BoxSizerHelper(self, sizer=kutu)
		dugmeler = guiHelper.ButtonHelper(wx.HORIZONTAL)
		self.al = dugmeler.addButton(self, label="Tam yedek al...")
		self.yukle = dugmeler.addButton(self, label="Yedekten geri yükle...")
		y.addItem(dugmeler)
		y.addItem(
			wx.StaticText(
				self,
				label="Tam yedek; ses ve konuşma ayarlarınızı, Dosya Okur ayarlarını, hazır ayarlarınızı, telaffuz sözlüğünüzü, "
				"motor sözlüğündeki ve GVZ sözlüğündeki değişikliklerinizi ve Dinle'de kaldığınız yerlerle yer imlerinizi tek bir dosyaya kaydeder.",
			)
		)
		self.SetSizer(kutu)
		self.al.Bind(wx.EVT_BUTTON, self.yedekAl)
		self.yukle.Bind(wx.EVT_BUTTON, self.geriYukle)

	def yedekAl(self, olay):
		ad = "NetOkur NVDA Yedek %s.zip" % datetime.date.today().isoformat()
		with wx.FileDialog(
			self, "Tam yedek al", defaultFile=ad, wildcard="NetOkur yedeği (*.zip)|*.zip",
			style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
		) as d:
			if d.ShowModal() != wx.ID_OK:
				return
			yol = d.GetPath()
		try:
			ayarlar.yedekAl(yol, self.pencere.ayar.metin(), addonHandler.getCodeAddon().version)
		except Exception:
			log.error("NetOkur: yedek alınamadı", exc_info=True)
			gui.messageBox("Yedek alınamadı.", "NetOkur", wx.OK | wx.ICON_ERROR, self)
			return
		gui.messageBox("Tam yedek kaydedildi:\n" + yol, "NetOkur", wx.OK | wx.ICON_INFORMATION, self)

	def geriYukle(self, olay):
		with wx.FileDialog(
			self, "Yedekten geri yükle", wildcard="NetOkur yedeği (*.zip)|*.zip|Tüm dosyalar (*.*)|*.*",
			style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
		) as d:
			if d.ShowModal() != wx.ID_OK:
				return
			yol = d.GetPath()
		try:
			dosyalar = ayarlar.yedegiOku(yol)
		except ayarlar.YedekHatasi as h:
			gui.messageBox(str(h), "NetOkur", wx.OK | wx.ICON_ERROR, self)
			return
		if gui.messageBox(
			"Yedekteki ayarlar, sözlük, motor sözlüğü ve GVZ sözlüğü değişiklikleri şu anki ayarlarınızın yerine konacak. Devam edilsin mi?",
			"NetOkur", wx.YES_NO | wx.ICON_QUESTION, self,
		) != wx.YES:
			return
		try:
			kurallarDegisti = ayarlar.yedegiYukle(dosyalar)
		except OSError:
			log.error("NetOkur: yedek geri yüklenemedi", exc_info=True)
			gui.messageBox("Yedek geri yüklenemedi.", "NetOkur", wx.OK | wx.ICON_ERROR, self)
			return
		self.pencere.yenile()
		if not kurallarDegisti:
			gui.messageBox("Yedek geri yüklendi.", "NetOkur", wx.OK | wx.ICON_INFORMATION, self)
		elif _sor(
			self,
			"Yedek geri yüklendi. Motor sözlüğü değişikliklerinin duyulması için NVDA yeniden başlatılmalı.\n\n"
			"NVDA şimdi yeniden başlatılsın mı?",
		):
			# What the window holds is the restored settings: kept, then NVDA starts again.
			self.pencere.tamam(None)
			wx.CallAfter(core.restart)


class AyarlarPenceresi(wx.Dialog):
	def __init__(self, ust):
		super().__init__(ust, title="NetOkur ayarları")
		self.ayar = ayarlar.Ayarlar()
		self.sesler = ayarlar.sesleriBul()
		ana = wx.BoxSizer(wx.VERTICAL)
		self.sekmeler = wx.Notebook(self)
		self.sesler_ = SeslerSekmesi(self.sekmeler, self)
		self.konusma = KonusmaSekmesi(self.sekmeler, self)
		self.sekmeler.AddPage(self.sesler_, "Sesler")
		self.yedek = YedekSekmesi(self.sekmeler, self)
		self.sekmeler.AddPage(self.konusma, "Konuşma")
		self.sekmeler.AddPage(self.yedek, "Yedek")
		ana.Add(self.sekmeler, proportion=1, flag=wx.EXPAND | wx.ALL, border=guiHelper.BORDER_FOR_DIALOGS)
		ana.Add(self.CreateButtonSizer(wx.OK | wx.CANCEL), flag=wx.ALIGN_RIGHT | wx.ALL, border=guiHelper.BORDER_FOR_DIALOGS)
		self.SetSizer(ana)
		ana.Fit(self)
		self.CentreOnScreen()
		self.Bind(wx.EVT_BUTTON, self.tamam, id=wx.ID_OK)
		self.Bind(wx.EVT_BUTTON, self.iptal, id=wx.ID_CANCEL)
		self.Bind(wx.EVT_CLOSE, self.iptal)
		self.Bind(wx.EVT_CHAR_HOOK, self.tus)
		self.sesler_.liste.SetFocus()

	def tus(self, olay):
		# The number boxes' Page Up, Page Down, Home and End: the native box ignores them.
		odak = wx.Window.FindFocus()
		while odak is not None and not isinstance(odak, SayiKutusu) and odak is not self:
			odak = odak.GetParent()
		if isinstance(odak, SayiKutusu) and not olay.HasAnyModifiers() and odak.tus(olay.GetKeyCode()):
			return
		olay.Skip()

	def yenile(self):
		"""After a restore: the saved settings in every tab, and heard at once."""
		self.ayar = ayarlar.Ayarlar()
		self.sesler_.esitle.SetValue(bool(self.ayar.genel("sesEsitle")))
		self.sesler_.secimDegisti()
		self.konusma.yukle()
		surucu = _etkinSurucu()
		if surucu is not None:
			surucu.ayarlariYenile()

	def uygula(self):
		"""What the window holds now, heard at once and not saved yet."""
		surucu = _etkinSurucu()
		if surucu is not None:
			surucu.ayarlariYenile(self.ayar)

	def tamam(self, olay):
		try:
			self.ayar.kaydet()
		except OSError:
			log.error("NetOkur: ayarlar kaydedilemedi", exc_info=True)
			gui.messageBox("NetOkur ayarları kaydedilemedi.", "NetOkur", wx.OK | wx.ICON_ERROR, self)
			return
		self._kapat()

	def iptal(self, olay):
		self._kapat()

	def _kapat(self):
		# The saved settings, read again: Tamam's or the ones from before the window.
		surucu = _etkinSurucu()
		if surucu is not None:
			surucu.ayarlariYenile()
		GlobalPlugin.pencere = None
		self.Destroy()


def _sozluguKullan(kullan):
	"""The Telaffuz sözlüğünü kullan setting: saved at once, also in an open Ayarlar window."""
	a = ayarlar.Ayarlar()
	a.koy("sozluk", kullan)
	try:
		a.kaydet()
	except OSError:
		log.error("NetOkur: ayarlar kaydedilemedi", exc_info=True)
	if GlobalPlugin.pencere:
		GlobalPlugin.pencere.ayar.koy("sozluk", kullan)
	surucu = _etkinSurucu()
	if surucu is not None:
		surucu.ayarlariYenile(GlobalPlugin.pencere.ayar if GlobalPlugin.pencere else None)


def _sesleDinlet(metin, tanim=None):
	"""A sample in the voice NVDA speaks with; for a GVZ list in a GVZ voice (that one when
	NVDA speaks with a GVZ voice), as in the program."""
	surucu = _etkinSurucu()
	kod = surucu.voice if surucu is not None else None
	if tanim is not None and gvzSozluk.gvzMi(tanim):
		gvz = [s.kod for s in gvzSozluk.sesler()]
		if gvz and kod not in gvz:
			kod = gvz[0]
	_dinlet(kod, metin)


class SozlukKaydiPenceresi(wx.Dialog):
	"""Adding or editing an entry of the own dictionary."""

	def __init__(self, ust, baslik, kayit):
		super().__init__(ust, title=baslik)
		ana = wx.BoxSizer(wx.VERTICAL)
		y = guiHelper.BoxSizerHelper(self, orientation=wx.VERTICAL)
		self.yazilis = y.addLabeledControl("Yazılış:", wx.TextCtrl, value=kayit.yazilis, size=(320, -1))
		self.okunus = y.addLabeledControl("Okunuş:", wx.TextCtrl, value=kayit.okunus, size=(320, -1))
		self.tamKelime = y.addItem(
			wx.CheckBox(self, label="Yalnızca tam kelime olarak geçtiğinde (örneğin 'el', 'elma'nın içinde değiştirilmez)")
		)
		self.tamKelime.SetValue(kayit.tamKelime)
		self.harf = y.addItem(wx.CheckBox(self, label="Büyük-küçük harf duyarlı"))
		self.harf.SetValue(kayit.harfDuyarli)
		dugmeler = guiHelper.ButtonHelper(wx.HORIZONTAL)
		dinle = dugmeler.addButton(self, label="Okunuşu dinle")
		tamam = dugmeler.addButton(self, id=wx.ID_OK, label="Tamam")
		dugmeler.addButton(self, id=wx.ID_CANCEL, label="İptal")
		y.addItem(dugmeler)
		ana.Add(y.sizer, flag=wx.ALL, border=guiHelper.BORDER_FOR_DIALOGS)
		self.SetSizer(ana)
		ana.Fit(self)
		self.CentreOnParent()
		tamam.SetDefault()
		dinle.Bind(wx.EVT_BUTTON, lambda o: _sesleDinlet(self.okunus.GetValue()))
		tamam.Bind(wx.EVT_BUTTON, self.tamam)
		self.kayit = None
		self.yazilis.SetFocus()

	def tamam(self, olay):
		yazilis = self.yazilis.GetValue().strip()
		if not yazilis:
			_hata(self, "Yazılış boş olamaz.")
			self.yazilis.SetFocus()
			return
		self.kayit = ayarlar.SozlukKaydi(yazilis, self.okunus.GetValue().strip(), self.harf.GetValue(), self.tamKelime.GetValue())
		self.EndModal(wx.ID_OK)


class KuralKaydiPenceresi(wx.Dialog):
	"""Adding or editing an entry of one of the engine's lists: one box per field."""

	def __init__(self, ust, tanim, degerler, baslik):
		super().__init__(ust, title=baslik)
		self.tanim = tanim
		ana = wx.BoxSizer(wx.VERTICAL)
		y = guiHelper.BoxSizerHelper(self, orientation=wx.VERTICAL)
		self.kutular = []
		for i, etiket in enumerate(tanim.etiketler):
			self.kutular.append(
				y.addLabeledControl(_buyukBasla(etiket) + ":", wx.TextCtrl, value=self._gosterim(i, degerler[i] or ""), size=(320, -1))
			)
		dugmeler = guiHelper.ButtonHelper(wx.HORIZONTAL)
		dinle = dugmeler.addButton(self, label=_buyukBasla(tanim.etiketler[1]) + " dinle" if len(tanim.etiketler) > 1 else "Dinle")
		tamam = dugmeler.addButton(self, id=wx.ID_OK, label="Tamam")
		dugmeler.addButton(self, id=wx.ID_CANCEL, label="İptal")
		y.addItem(dugmeler)
		if tanim.dosya == motor.KARAKTERLER:
			y.addItem(wx.StaticText(self, label="Görünmeyen bir karakteri U+200B gibi koduyla yazabilirsiniz."))
		elif gvzSozluk.gvzMi(tanim):
			y.addItem(wx.StaticText(self, label="Yazılış boşluk içeremez. Değişiklik bütün GVZ seslerine uygulanır."))
		elif tanim.dosya == motor.KELIMELER:
			y.addItem(
				wx.StaticText(
					self,
					label="Yazılış boşluk içeremez. Küçük harfle yazdığınız bir kelime, büyük harfle başladığında da aynı okunur.",
				)
			)
		ana.Add(y.sizer, flag=wx.ALL, border=guiHelper.BORDER_FOR_DIALOGS)
		self.SetSizer(ana)
		ana.Fit(self)
		self.CentreOnParent()
		tamam.SetDefault()
		dinle.Bind(wx.EVT_BUTTON, lambda o: _sesleDinlet(self.kutular[1 if len(self.kutular) > 1 else 0].GetValue(), tanim))
		tamam.Bind(wx.EVT_BUTTON, self.tamam)
		self.degerler = None
		self.kutular[0].SetFocus()

	def _gosterim(self, alan, deger):
		# A character stored as \XXXX is shown as U+XXXX.
		if alan == 0 and self.tanim.dosya == motor.KARAKTERLER and len(deger) == 5 and deger[0] == "\\":
			return "U+" + deger[1:]
		return deger

	def _kayit(self, alan, metin):
		if alan == 0 and self.tanim.dosya == motor.KARAKTERLER and len(metin) == 6 and metin.upper().startswith("U+"):
			return "\\" + metin[2:].upper()
		return metin

	def tamam(self, olay):
		ad = self.kutular[0].GetValue().strip()
		ilk = _buyukBasla(self.tanim.etiketler[0])
		if not ad:
			_hata(self, ilk + " boş olamaz.")
			self.kutular[0].SetFocus()
			return
		if self.tanim.dosya != motor.XML and " " in ad:
			_hata(self, ilk + " boşluk içeremez.")
			self.kutular[0].SetFocus()
			return
		self.degerler = [self._kayit(i, ad if i == 0 else k.GetValue().strip()) for i, k in enumerate(self.kutular)]
		self.EndModal(wx.ID_OK)


def _buyukBasla(s):
	return motor.trBuyuk(s[:1]) + s[1:]


KENDI_SOZLUGUM = "Kendi sözlüğüm"


LB_GETCOUNT = 0x018B


class SozlukOgesi(NVDAObject):
	"""An entry of the Sözlük window's list. NVDA gets no position from this kind of list
	(a Windows list box); it is given here, so "3 / 2415" is said as in other lists when
	the user has NVDA report object position information."""

	def _get_positionInfo(self):
		i = getattr(self, "IAccessibleChildID", 0)
		try:
			n = winUser.sendMessage(self.windowHandle, LB_GETCOUNT, 0, 0)
		except Exception:
			n = 0
		if 0 < i <= n:
			return {"indexInGroup": i, "similarItemsInGroup": n}
		return super()._get_positionInfo()


class SozlukPenceresi(wx.Dialog):
	"""The own pronunciation dictionary and the voice engine's own rule lists (words,
	characters, units, currencies ...). The own dictionary is saved at once and heard
	within a second (netokur.dll reads the file again when it changes); changes to the
	engine's lists are written when the window is closed and are heard after NVDA starts
	again, since the engine reads its lists once. With a GVZ voice installed, the GVZ
	voices' own dictionary comes after them in four categories; its changes are written at
	once and heard from the next utterance."""

	def __init__(self, ust):
		super().__init__(ust, title="NetOkur sözlüğü")
		ana = wx.BoxSizer(wx.VERTICAL)
		y = guiHelper.BoxSizerHelper(self, orientation=wx.VERTICAL)
		self.tanimlar = list(motor.TANIMLAR) + (list(gvzSozluk.TANIMLAR) if gvzSozluk.sesler() else [])
		self.kategori = y.addLabeledControl("Kategori:", wx.Choice, choices=[KENDI_SOZLUGUM] + [t.baslik for t in self.tanimlar])
		self.kategori.SetSelection(0)
		self.kullan = y.addItem(wx.CheckBox(self, label="Telaffuz sözlüğünü kullan"))
		self.kullan.SetValue(bool(ayarlar.Ayarlar().genel("sozluk")))
		self.ara = y.addLabeledControl("Ara:", wx.TextCtrl, size=(300, -1))
		y.addItem(wx.StaticText(self, label="Sözlük kayıtları:"))
		self.liste = y.addItem(wx.ListBox(self, style=wx.LB_EXTENDED, size=(560, 220)))
		# For SozlukOgesi: the entries' position in the list, as NVDA says it in other lists.
		self.listeHwnd = self.liste.GetHandle()
		self.silinenler = y.addItem(wx.CheckBox(self, label="Silinen kayıtları göster"))
		self.durum = y.addItem(wx.StaticText(self, label=""))
		dugmeler = guiHelper.ButtonHelper(wx.HORIZONTAL)
		self.ekleD = dugmeler.addButton(self, label="Ekle...")
		self.duzenleD = dugmeler.addButton(self, label="Düzenle...")
		self.silD = dugmeler.addButton(self, label="Sil")
		dinle = dugmeler.addButton(self, label="Dinle")
		y.addItem(dugmeler)
		dugmeler = guiHelper.ButtonHelper(wx.HORIZONTAL)
		self.ozgunD = dugmeler.addButton(self, label="Özgün hâline dön")
		self.tumunuSilD = dugmeler.addButton(self, label="Tümünü sil...")
		self.listeyiDondurD = dugmeler.addButton(self, label="Listeyi özgün hâline döndür...")
		disa = dugmeler.addButton(self, label="Dışa aktar...")
		ice = dugmeler.addButton(self, label="İçe aktar...")
		y.addItem(dugmeler)
		ana.Add(y.sizer, proportion=1, flag=wx.EXPAND | wx.ALL, border=guiHelper.BORDER_FOR_DIALOGS)
		ana.Add(self.CreateButtonSizer(wx.CLOSE), flag=wx.ALIGN_RIGHT | wx.ALL, border=guiHelper.BORDER_FOR_DIALOGS)
		self.SetSizer(ana)
		self.SetEscapeId(wx.ID_CLOSE)

		self.gorunen = []  # the entries in the list, in its order
		self.motor = None  # the engine's lists, loaded when a category of them is chosen
		self.gvz = None  # the GVZ voices' lists, the same way
		self.kural = None  # the chosen engine list; None for the own dictionary
		try:
			self.kayitlar = ayarlar.sozlukOku()
		except (OSError, UnicodeDecodeError):
			log.error("NetOkur: sözlük okunamadı", exc_info=True)
			_hata(self, "Sözlük okunamadı.")
			self.kayitlar = []
		self.kategori.Bind(wx.EVT_CHOICE, lambda o: self.listeDegisti())
		self.kullan.Bind(wx.EVT_CHECKBOX, lambda o: _sozluguKullan(self.kullan.GetValue()))
		self.ara.Bind(wx.EVT_TEXT, lambda o: self.doldur())
		self.silinenler.Bind(wx.EVT_CHECKBOX, lambda o: self.doldur())
		self.liste.Bind(wx.EVT_LISTBOX_DCLICK, lambda o: self.duzenle())
		self.ekleD.Bind(wx.EVT_BUTTON, lambda o: self.ekle())
		self.duzenleD.Bind(wx.EVT_BUTTON, lambda o: self.duzenle())
		self.silD.Bind(wx.EVT_BUTTON, lambda o: self.sil())
		dinle.Bind(wx.EVT_BUTTON, lambda o: self.dinle())
		self.ozgunD.Bind(wx.EVT_BUTTON, lambda o: self.ozgunHalineDon())
		self.tumunuSilD.Bind(wx.EVT_BUTTON, lambda o: self.tumunuSil())
		self.listeyiDondurD.Bind(wx.EVT_BUTTON, lambda o: self.listeyiDondur())
		disa.Bind(wx.EVT_BUTTON, lambda o: self.disaAktar())
		ice.Bind(wx.EVT_BUTTON, lambda o: self.iceAktar())
		self.Bind(wx.EVT_BUTTON, lambda o: self.kapat(), id=wx.ID_CLOSE)
		self.Bind(wx.EVT_CLOSE, lambda o: self.kapat())
		self.Bind(wx.EVT_CHAR_HOOK, self.tus)
		self._sayimlariYaz()
		self.listeDegisti()
		ana.Fit(self)
		self.CentreOnScreen()
		self.kategori.SetFocus()

	def tus(self, olay):
		# In the list: Enter edits the selected entry, Delete removes the selected ones.
		if wx.Window.FindFocus() is self.liste and not olay.HasAnyModifiers():
			if olay.GetKeyCode() in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
				self.duzenle()
				return
			if olay.GetKeyCode() in (wx.WXK_DELETE, wx.WXK_NUMPAD_DELETE):
				self.sil()
				return
		olay.Skip()

	@staticmethod
	def _sayim(l):
		"""'2415 kayıt, 3 değiştirildi' for an engine list."""
		adet = {d: sum(1 for k in l.kayitlar if k.durum == d) for d in (motor.DEGISTIRILDI, motor.EKLENDI, motor.SILINDI)}
		yazi = "%d kayıt" % (len(l.kayitlar) - adet[motor.SILINDI])
		for d, ad in ((motor.DEGISTIRILDI, "değiştirildi"), (motor.EKLENDI, "eklendi"), (motor.SILINDI, "silindi")):
			if adet[d]:
				yazi += ", %d %s" % (adet[d], ad)
		return yazi

	def _sayimlariYaz(self):
		"""The count is in each category's name, so it is read while moving over them; the
		engine lists are all loaded for it (about a tenth of a second). A list that cannot
		be read keeps its bare name."""
		self._sayimiYaz(0, "%d kayıt" % len(self.kayitlar))
		for i, t in enumerate(self.tanimlar, 1):
			try:
				self._sayimiYaz(i, self._sayim(self._liste(t)))
			except Exception:
				log.error("NetOkur: %s okunamadı", t.baslik, exc_info=True)

	def _liste(self, t):
		if gvzSozluk.gvzMi(t):
			if self.gvz is None:
				self.gvz = gvzSozluk.GvzSozlugu()
			return self.gvz.liste(t)
		if self.motor is None:
			self.motor = motor.MotorSozlugu()
		return self.motor.liste(t)

	@property
	def gvzListesi(self):
		return self.kural is not None and gvzSozluk.gvzMi(self.kural.tanim)

	def _sayimiYaz(self, i, sayim):
		ad = KENDI_SOZLUGUM if i == 0 else self.tanimlar[i - 1].baslik
		yazi = "%s, %s" % (ad, sayim)
		if self.kategori.GetString(i) != yazi:
			# The box puts the item in again; the chosen one stays chosen.
			secili = self.kategori.GetSelection()
			self.kategori.SetString(i, yazi)
			if self.kategori.GetSelection() != secili:
				self.kategori.SetSelection(secili)

	def listeDegisti(self):
		i = self.kategori.GetSelection()
		self.kural = None
		if i > 0:
			try:
				self.kural = self._liste(self.tanimlar[i - 1])
			except Exception:
				log.error("NetOkur: sözlük listesi okunamadı", exc_info=True)
				_hata(self, "Bu liste okunamadı.")
				self.kategori.SetSelection(0)
		# Only what belongs to the chosen list is shown and in the Tab order.
		m = self.kural is not None
		ayarlarListesi = m and self.kural.tanim.yalnizDegistir
		self.kullan.Show(not m)
		self.ozgunD.Show(m)
		self.listeyiDondurD.Show(m)
		# The settings are only switched: nothing to add, remove or bring back.
		self.silinenler.Show(m and not ayarlarListesi)
		self.tumunuSilD.Show(m and not ayarlarListesi)
		self.ekleD.Show(not ayarlarListesi)
		self.silD.Show(not ayarlarListesi)
		self.Layout()
		self.ara.ChangeValue("")
		self.doldur()

	def doldur(self, secilecek=None):
		filtre = self.ara.GetValue().strip().lower()
		if self.kural is not None:
			kayitlar = sorted(self.kural.kayitlar, key=lambda k: k.ozgunSira)
			self.gorunen, metinler = [], []
			for k in kayitlar:
				if k.durum == motor.SILINDI and not self.silinenler.GetValue():
					continue
				metin = self.kural.metin(k)
				if filtre and filtre not in metin.lower():
					continue
				self.gorunen.append(k)
				metinler.append(metin)
			sayim = self._sayim(self.kural)
			self._sayimiYaz(self.kategori.GetSelection(), sayim)
			durum = sayim + (", aramaya uyan %d" % len(self.gorunen) if filtre else "")
			if self.gvzListesi:
				self._gvzKaydet()
				durum += ". Değişiklikler hemen kaydedilir ve bütün GVZ seslerinde bir sonraki okumada duyulur."
			else:
				durum += ". Değişiklikler pencere kapanınca kaydedilir ve NVDA yeniden başlatıldığında duyulur."
		else:
			self.gorunen = [
				k for k in sorted(self.kayitlar, key=lambda k: k.yazilis.lower())
				if not filtre or filtre in k.yazilis.lower() or filtre in k.okunus.lower()
			]
			metinler = [str(k) for k in self.gorunen]
			self._sayimiYaz(0, "%d kayıt" % len(self.kayitlar))
			durum = "%d kayıt" % len(self.kayitlar) + (", aramaya uyan %d" % len(self.gorunen) if filtre else "") + "."
		self.liste.Set(metinler)
		if secilecek in self.gorunen:
			self.liste.SetSelection(self.gorunen.index(secilecek))
		self.durum.SetLabel(durum)
		self.Layout()

	def _gvzKaydet(self):
		# Every change to a GVZ list comes back through doldur; it is written at once.
		if self.gvz is None or not self.gvz.degisiklikVar:
			return
		try:
			self.gvz.kaydet()
		except OSError:
			log.error("NetOkur: GVZ sözlüğü kaydedilemedi", exc_info=True)
			_hata(self, "GVZ sözlüğündeki değişiklikler kaydedilemedi.")

	def secililer(self):
		return [self.gorunen[i] for i in self.liste.GetSelections() if i < len(self.gorunen)]

	def _secVeOdakla(self, sira):
		if self.gorunen:
			self.liste.SetSelection(min(sira, len(self.gorunen) - 1))
		self.liste.SetFocus()

	def kaydet(self):
		try:
			ayarlar.sozlukYaz(self.kayitlar)
			return True
		except OSError:
			log.error("NetOkur: sözlük kaydedilemedi", exc_info=True)
			_hata(self, "Sözlük kaydedilemedi.")
			return False

	# --- commands; each works on the chosen list ---

	def ekle(self):
		if self.kural is not None:
			t = self.kural.tanim
			with KuralKaydiPenceresi(self, t, [""] * len(t.alanlar), t.baslik + ": kayıt ekle") as p:
				if p.ShowModal() != wx.ID_OK:
					return
				degerler = p.degerler
			liste = self.kural
			var = liste.bul(degerler[0])
			if var is None and self.gvzListesi:
				# The GVZ engine has one entry per written form: one in another GVZ category is that one.
				for l in self.gvz.listeler.values():
					if l.bul(degerler[0]) is not None:
						liste, var = l, l.bul(degerler[0])
			if var is not None:
				yer = "bu listede" if liste is self.kural else "%s kategorisinde" % liste.tanim.baslik
				if not _sor(self, '"%s" %s zaten var. Eski kaydın yerine bu kayıt konsun mu?' % (var.degerler[0], yer)):
					return
				liste.degistir(var, degerler)
				kayit = var
			else:
				kayit = self.kural.ekle(degerler)
			self.ara.ChangeValue("")
			self.doldur(kayit)
			self.liste.SetFocus()
			return
		with SozlukKaydiPenceresi(self, "Sözlük kaydı ekle", ayarlar.SozlukKaydi()) as p:
			if p.ShowModal() != wx.ID_OK:
				return
			yeni = p.kayit
		ayni = next((k for k in self.kayitlar if k.yazilis.lower() == yeni.yazilis.lower()), None)
		if ayni is not None:
			if not _sor(self, '"%s" sözlükte zaten var. Eski kaydın yerine bu kayıt konsun mu?' % ayni.yazilis):
				return
			self.kayitlar.remove(ayni)
		self.kayitlar.append(yeni)
		self.kaydet()
		self.ara.ChangeValue("")
		self.doldur(yeni)
		self.liste.SetFocus()

	def duzenle(self):
		secili = self.secililer()
		if len(secili) != 1:
			_bilgi(self, "Düzenlemek için listeden bir kayıt seçin.")
			return
		k = secili[0]
		if self.kural is not None:
			t = self.kural.tanim
			tekil = self.kural.tekil(k)
			if t.ayarlar or (tekil is not None and tekil.tur == "acik"):
				# A setting is switched on or off directly.
				self.kural.degistir(k, [k.degerler[0], "false" if k.degerler[1] == "true" else "true"])
				self.doldur(k)
				self.liste.SetFocus()
				return
			if tekil is not None:
				self.tekilDuzenle(k, tekil)
				return
			with KuralKaydiPenceresi(self, t, list(k.degerler), t.baslik + ": kaydı düzenle") as p:
				if p.ShowModal() != wx.ID_OK:
					return
				degerler = p.degerler
			baska = self.kural.bul(degerler[0])
			if baska is not None and baska is not k:
				_hata(self, '"%s" bu listede başka bir kayıt olarak zaten var.' % degerler[0])
				return
			self.kural.degistir(k, degerler)
			self.doldur(k)
			self.liste.SetFocus()
			return
		with SozlukKaydiPenceresi(self, "Sözlük kaydını düzenle", k) as p:
			if p.ShowModal() != wx.ID_OK:
				return
			yeni = p.kayit
		self.kayitlar[self.kayitlar.index(k)] = yeni
		self.kaydet()
		self.doldur(yeni)
		self.liste.SetFocus()

	def sil(self):
		secili = self.secililer()
		if self.kural is not None:
			secili = [k for k in secili if k.durum != motor.SILINDI]
			if self.kural.tanim.yalnizDegistir:
				return
		if not secili:
			_bilgi(self, "Silmek için listeden bir kayıt seçin.")
			return
		sira = min(self.liste.GetSelections())
		if self.kural is not None:
			soru = '"%s" kaydı silinsin mi?' % secili[0].degerler[0] if len(secili) == 1 else "%d kayıt silinsin mi?" % len(secili)
			if not _sor(self, soru + "\n\nÖzgün hâline dön ile geri getirebilirsiniz."):
				return
			for k in secili:
				self.kural.sil(k)
		else:
			soru = '"%s" kaydı silinsin mi?' % secili[0].yazilis if len(secili) == 1 else "%d kayıt silinsin mi?" % len(secili)
			if not _sor(self, soru):
				return
			self.kayitlar = [k for k in self.kayitlar if k not in secili]
			self.kaydet()
		self.doldur()
		self._secVeOdakla(sira)

	def dinle(self):
		secili = self.secililer()
		if not secili:
			_bilgi(self, "Dinlemek için listeden bir kayıt seçin.")
			return
		if self.kural is not None:
			_sesleDinlet(self.kural.dinlemeMetni(secili[0]), self.kural.tanim)
		else:
			_sesleDinlet(secili[0].yazilis)

	def tekilDuzenle(self, k, tekil):
		with wx.TextEntryDialog(self, tekil.ad + ":", "Motorun sayı ve harf ayarları", value=k.degerler[1]) as d:
			if d.ShowModal() != wx.ID_OK:
				return
			deger = d.GetValue().strip()
		if not deger:
			_hata(self, "Değer boş olamaz.")
			return
		if tekil.tur == "sayi" and not (deger.isdigit() and 1 <= int(deger) <= 9):
			_hata(self, "1 ile 9 arasında bir sayı yazın.")
			return
		if tekil.anahtar == "ondalikAyiraci" and len(deger) != 1:
			_hata(self, "Ondalık ayıracı tek bir karakter olmalı.")
			return
		self.kural.degistir(k, [k.degerler[0], deger])
		self.doldur(k)
		self.liste.SetFocus()

	def ozgunHalineDon(self):
		secili = [k for k in self.secililer() if k.durum != motor.OZGUN]
		if not secili:
			_bilgi(self, "Seçili kayıtlar zaten özgün hâlinde.")
			return
		ilk = secili[0] if secili[0].ozgun else None
		for k in secili:
			self.kural.ozgunHalineDon(k)
		self.doldur(ilk)
		self.liste.SetFocus()

	def tumunuSil(self):
		adet = sum(1 for k in self.kural.kayitlar if k.durum != motor.SILINDI)
		if not adet or not _sor(
			self,
			"%s listesindeki %d kaydın hepsi silinsin mi?\n\nListeyi özgün hâline döndür ile hepsini geri getirebilirsiniz."
			% (self.kural.tanim.baslik, adet),
		):
			return
		self.kural.tumunuSil()
		self.doldur()
		self.liste.SetFocus()

	def listeyiDondur(self):
		if not _sor(
			self,
			"%s listesi %s özgün hâline döndürülsün mü? Bu listede yaptığınız bütün değişiklikler kalkar."
			% (self.kural.tanim.baslik, "GVZ'nin" if self.gvzListesi else "NetOkur'un"),
		):
			return
		self.kural.tumunuOzgunHalineDondur()
		self.doldur()
		self.liste.SetFocus()

	# --- export and import ---

	def disaAktar(self):
		if self.gvzListesi:
			self._gvzDisaAktar()
			return
		if self.kural is not None:
			metin, adet = self.motor.degisiklikMetni()
			if not adet:
				_bilgi(self, "Motor sözlüğünde dışa aktarılacak bir değişiklik yok. Bütün kategoriler NetOkur'un özgün hâlinde.")
				return
			ad, baslik, tur = "NetOkur Motor Değişiklikleri.txt", "Motor sözlüğündeki değişiklikleri dışa aktar", "NetOkur motor değişiklikleri (*.txt)|*.txt"
		else:
			ad, baslik, tur = "NetOkur Sözlük.txt", "Sözlüğü dışa aktar", "NetOkur sözlüğü (*.txt)|*.txt"
		with wx.FileDialog(self, baslik, defaultFile=ad, wildcard=tur, style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT) as d:
			if d.ShowModal() != wx.ID_OK:
				return
			yol = d.GetPath()
		try:
			if self.kural is not None:
				with open(yol, "w", encoding="utf-8-sig", newline="") as f:
					f.write(metin)
			else:
				ayarlar.sozlukYaz(self.kayitlar, yol)
		except OSError:
			log.error("NetOkur: dışa aktarılamadı", exc_info=True)
			_hata(self, "Dışa aktarılamadı.")
			return
		if self.kural is not None:
			_bilgi(self, "%d değişiklik dışa aktarıldı. Bütün kategorilerdeki değişiklikleriniz bu dosyada." % adet)
		else:
			_bilgi(self, "%d kayıt dışa aktarıldı." % len(self.kayitlar))

	def _gvzDisaAktar(self):
		metin, adet = self.gvz.degisiklikMetni()
		if not adet:
			_bilgi(self, "GVZ sözlüğünde dışa aktarılacak bir değişiklik yok. Bütün kategoriler GVZ'nin özgün hâlinde.")
			return
		with wx.FileDialog(
			self, "GVZ sözlüğündeki değişiklikleri dışa aktar", defaultFile="GVZ Sözlük Değişiklikleri.txt",
			wildcard="GVZ sözlük değişiklikleri (*.txt)|*.txt", style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
		) as d:
			if d.ShowModal() != wx.ID_OK:
				return
			yol = d.GetPath()
		try:
			with open(yol, "w", encoding="utf-8-sig", newline="") as f:
				f.write(metin)
		except OSError:
			log.error("NetOkur: dışa aktarılamadı", exc_info=True)
			_hata(self, "Dışa aktarılamadı.")
			return
		_bilgi(self, "%d değişiklik dışa aktarıldı. Bütün GVZ kategorilerindeki değişiklikleriniz bu dosyada." % adet)

	def _gvzIceAktar(self):
		with wx.FileDialog(
			self, "GVZ sözlük değişikliklerini içe aktar",
			wildcard="GVZ sözlük değişiklikleri (*.txt)|*.txt|Tüm dosyalar (*.*)|*.*", style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
		) as d:
			if d.ShowModal() != wx.ID_OK:
				return
			yol = d.GetPath()
		try:
			with open(yol, encoding="utf-8-sig") as f:
				metin = f.read()
		except (OSError, UnicodeDecodeError):
			_hata(self, "Dosya okunamadı.")
			return
		if not gvzSozluk.degisiklikDosyasiMi(metin):
			_hata(self, "Bu dosya bir GVZ sözlük değişiklikleri dosyası değil.")
			return
		try:
			alinan = self.gvz.iceAktar(metin)
		except OSError:
			log.error("NetOkur: GVZ sözlüğü kaydedilemedi", exc_info=True)
			_hata(self, "GVZ sözlüğündeki değişiklikler kaydedilemedi.")
			return
		self._sayimlariYaz()
		self.doldur()
		_bilgi(self, "%d değişiklik alındı ve kaydedildi. GVZ seslerinde bir sonraki okumada duyulur." % alinan)

	def iceAktar(self):
		if self.gvzListesi:
			self._gvzIceAktar()
			return
		motorda = self.kural is not None
		with wx.FileDialog(
			self,
			"Motor sözlüğü değişikliklerini içe aktar" if motorda else "Sözlüğü içe aktar",
			wildcard=("NetOkur motor değişiklikleri (*.txt)|*.txt" if motorda else "NetOkur sözlüğü (*.txt)|*.txt") + "|Tüm dosyalar (*.*)|*.*",
			style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
		) as d:
			if d.ShowModal() != wx.ID_OK:
				return
			yol = d.GetPath()
		try:
			with open(yol, encoding="utf-8-sig") as f:
				metin = f.read()
		except (OSError, UnicodeDecodeError):
			_hata(self, "Dosya okunamadı.")
			return
		degisiklikDosyasi = motor.MotorSozlugu.degisiklikDosyasiMi(metin)
		if motorda:
			if not degisiklikDosyasi:
				_hata(
					self,
					"Bu dosya bir NetOkur motor değişiklikleri dosyası değil. "
					"Kendi sözlüğünüzü içe aktarmak için Kategori kutusundan Kendi sözlüğüm'ü seçin.",
				)
				return
			self._degisiklikleriAl(metin)
			return
		if degisiklikDosyasi:
			_hata(self, "Bu dosya motor sözlüğü değişikliklerini içeriyor. İçe aktarmak için Kategori kutusundan bir motor kategorisi seçin.")
			return
		gelen = ayarlar.sozlukOku(yol)
		if not gelen:
			_hata(self, "Bu dosyada sözlük kaydı bulunamadı.")
			return
		if self.kayitlar:
			sonuc = gui.messageBox(
				"%d kayıt bulundu. Mevcut sözlüğe eklensin mi?\n\n"
				"Evet: mevcut kayıtlara ekle (aynı yazılışlar güncellenir).\n"
				"Hayır: mevcut sözlüğü silip yerine bunları koy." % len(gelen),
				"NetOkur", wx.YES_NO | wx.CANCEL | wx.ICON_QUESTION, self,
			)
			if sonuc == wx.CANCEL:
				return
			if sonuc == wx.NO:
				self.kayitlar = []
		for k in gelen:
			self.kayitlar = [x for x in self.kayitlar if x.yazilis.lower() != k.yazilis.lower()]
			self.kayitlar.append(k)
		if self.kaydet():
			_bilgi(self, "%d kayıt içe aktarıldı. Sözlükte şimdi %d kayıt var." % (len(gelen), len(self.kayitlar)))
		self.ara.ChangeValue("")
		self.doldur()

	def _degisiklikleriAl(self, metin):
		islemler = motor.MotorSozlugu.degisiklikleriOku(metin)
		cakisan = self.motor.cakisanlar(islemler)
		ustuneYaz = True
		if cakisan:
			sonuc = gui.messageBox(
				"%d kayıt şu anda sizin tarafınızdan farklı değiştirilmiş.\n\n"
				"Evet: dosyadaki hâli geçerli olsun.\n"
				"Hayır: şu anki hâli kalsın, diğer değişiklikler alınsın." % cakisan,
				"NetOkur", wx.YES_NO | wx.CANCEL | wx.ICON_QUESTION, self,
			)
			if sonuc == wx.CANCEL:
				return
			ustuneYaz = sonuc == wx.YES
		alinan = self.motor.uygula(islemler, ustuneYaz)
		# A change file may touch any category.
		self._sayimlariYaz()
		self.doldur()
		_bilgi(self, "%d değişiklik alındı. Pencereyi kapattığınızda kaydedilir ve NVDA yeniden başlatıldığında duyulur." % alinan)

	# --- closing ---

	def motorKaydet(self):
		"""Writes the engine's lists if they were changed; True when something was written.
		Raises OSError."""
		if self.motor is None or not self.motor.degisiklikVar:
			return False
		self.motor.kaydet()
		return True

	def kapat(self):
		try:
			yazildi = self.motorKaydet()
		except Exception:
			log.error("NetOkur: motor sözlüğü kaydedilemedi", exc_info=True)
			_hata(self, "Motor sözlüğündeki değişiklikler kaydedilemedi.")
			return
		yenidenBaslat = yazildi and _sor(
			self,
			"Motor sözlüğündeki değişiklikler kaydedildi. Duyulmaları için NVDA yeniden başlatılmalı.\n\n"
			"NVDA şimdi yeniden başlatılsın mı?",
		)
		GlobalPlugin.sozluk = None
		self.Destroy()
		if yenidenBaslat:
			wx.CallAfter(core.restart)


def _guvenliEkrandaKapali(sinif):
	"""On the sign-in screen and other secure screens (NVDA run with --secure, as the system)
	nothing of NetOkur's windows is offered: their file dialogs would give anyone there access
	to the whole computer. The voice still speaks there; only the menu and the commands go."""
	if globalVars.appArgs.secure:
		return globalPluginHandler.GlobalPlugin
	return sinif


def _sesYokkenKomutsuz(sinif):
	"""Without a NetOkur voice the NetOkur section of NVDA's Input Gestures is not there at all:
	NVDA lists the script_ methods of the class (inputCore), so they are taken off it. NVDA
	restarts after a voice add-on is installed, and the commands are there again."""
	try:
		sesYok = not ayarlar.sesleriBul()
	except Exception:
		log.error("NetOkur: sesler aranamadı", exc_info=True)
		sesYok = False
	if sesYok:
		for ad in [a for a in vars(sinif) if a.startswith("script_")]:
			delattr(sinif, ad)
	return sinif


@_guvenliEkrandaKapali
@_sesYokkenKomutsuz
class GlobalPlugin(globalPluginHandler.GlobalPlugin):
	# The NetOkur section of NVDA's Input Gestures. No key is given: a key that is free
	# for one user is taken by NVDA or another add-on for the next; each user picks one.
	scriptCategory = "NetOkur"
	pencere = None
	sozluk = None
	dosyaOkur = None
	dinle = None

	def __init__(self):
		super().__init__()
		self._menuOgesi = None
		# Older versions of the engine and the voices, and removed voices, before any is opened.
		try:
			ayarlar.temizle()
		except Exception:
			log.error("NetOkur: eski paketler silinemedi", exc_info=True)
		self._menuyuYenile()
		sesYoneticisi.degisince.append(self._menuyuYenile)
		# A download left behind by an earlier run (NVDA closed during it).
		sesYoneticisi.geciciyiTemizle()
		# After NVDA's start has settled: moving the voices installed as add-ons, the voice
		# question (once per version, without voices) or the daily update check.
		self._baslangic = wx.CallLater(8000, self._acilis)

	def _menuyuYenile(self):
		# No NetOkur voice yet: the menu has only the voice manager, the help and Hakkında;
		# every other window needs a voice. It is made again when voices come or go.
		self._sessiz = not ayarlar.sesleriBul()
		try:
			if self._menuOgesi is not None:
				gui.mainFrame.sysTrayIcon.menu.Remove(self._menuOgesi)
				self._menuOgesi = None
			self._menuyuKur()
		except Exception:
			log.error("NetOkur: menü kurulamadı", exc_info=True)

	def _acilis(self):
		try:
			if sesYoneticisi.tasimayiSor():
				return
			if self._sessiz and self._sesSorusuSorulacak():
				if _sor(
					gui.mainFrame,
					"Henüz kurulu bir NetOkur sesi yok. Sesleri şimdi indirip kurmak ister misiniz?\n\n"
					"Evet derseniz ses yöneticisi açılır. Hayır derseniz sesleri daha sonra NetOkur menüsündeki "
					"Ses yöneticisi ile kurabilirsiniz.",
				):
					sesYoneticisi.ac()
				return
			sesYoneticisi.denetle()
		except Exception:
			log.error("NetOkur: açılış denetimi yapılamadı", exc_info=True)

	@staticmethod
	def _sesSorusuSorulacak():
		"""Asked once for each version of the driver add-on (veri\\Guncelleme.ini sesSorusu)."""
		surum = addonHandler.getCodeAddon().version
		if sesYoneticisi._durumOku().get("guncelleme", "sesSorusu", fallback="") == surum:
			return False
		sesYoneticisi._durumYaz("sesSorusu", surum)
		return True

	def _menuyuKur(self):
		tepsi = gui.mainFrame.sysTrayIcon
		menu = wx.Menu()
		if not self._sessiz:
			ayar = menu.Append(wx.ID_ANY, "&Ayarlar...")
			tepsi.Bind(wx.EVT_MENU, self._ayarlariAc, ayar)
		yonetici = menu.Append(wx.ID_ANY, "Ses yö&neticisi...")
		tepsi.Bind(wx.EVT_MENU, lambda o: wx.CallAfter(sesYoneticisi.ac), yonetici)
		if not self._sessiz:
			dosyaOkur = menu.Append(wx.ID_ANY, "&Dosya Okur...")
			tepsi.Bind(wx.EVT_MENU, self._dosyaOkuruAc, dosyaOkur)
			dinle = menu.Append(wx.ID_ANY, "D&inle...")
			tepsi.Bind(wx.EVT_MENU, lambda o: wx.CallAfter(self._dinlePenceresi), dinle)
			sozluk = menu.Append(wx.ID_ANY, "&Sözlük...")
			tepsi.Bind(wx.EVT_MENU, self._sozluguAc, sozluk)
		yardim = menu.Append(wx.ID_ANY, "&Yardım")
		tepsi.Bind(wx.EVT_MENU, lambda o: self._yardimiAc(), yardim)
		hakkinda = menu.Append(wx.ID_ANY, "&Hakkında...")
		tepsi.Bind(wx.EVT_MENU, self._hakkinda, hakkinda)
		# Between Tools and Help: before the Help submenu.
		ana = tepsi.menu
		yer = ana.GetMenuItemCount()
		for i, oge in enumerate(ana.GetMenuItems()):
			if oge.GetSubMenu() is tepsi.helpMenu:
				yer = i
				break
		self._menuOgesi = ana.Insert(yer, wx.ID_ANY, "&NetOkur", menu)

	@script(description="Dosya Gezgini'nde seçili belgeleri Dosya Okur ayarlarıyla MP3 dosyasına okur")
	def script_secilenleriOku(self, gesture):
		dosyalar = gezgin.secilenDosyalar()
		if dosyalar is None:
			ui.message("Bu komut Dosya Gezgini'nde ya da masaüstünde çalışır. Önce okutmak istediğiniz belgeleri seçin.")
			return
		if not dosyalar:
			ui.message("Seçili belge yok. Okutmak istediğiniz belgeleri seçin.")
			return
		wx.CallAfter(self._dosyaOkurPenceresi, dosyalar)

	@script(description="Dosya Okur'u açar")
	def script_dosyaOkur(self, gesture):
		wx.CallAfter(self._dosyaOkurPenceresi)

	@script(description="Dinle'yi açar")
	def script_dinle(self, gesture):
		wx.CallAfter(self._dinlePenceresi)

	@script(description="Dosya Gezgini'nde seçili belgeyi Dinle'de açar")
	def script_secileniDinle(self, gesture):
		dosyalar = gezgin.secilenDosyalar()
		if dosyalar is None:
			ui.message("Bu komut Dosya Gezgini'nde ya da masaüstünde çalışır. Önce dinlemek istediğiniz belgeyi seçin.")
			return
		if not dosyalar:
			ui.message("Seçili belge yok. Dinlemek istediğiniz belgeyi seçin.")
			return
		wx.CallAfter(self._dinlePenceresi, dosyalar[0])

	def chooseNVDAObjectOverlayClasses(self, obj, clsList):
		# Dinle's reading area: NVDA takes the listening keys there.
		p = DinleAlani.pencere
		if p and obj.windowHandle == p.alanHwnd:
			clsList.insert(0, DinleAlani)
		# The Sözlük window's entries: their position in the list.
		s = GlobalPlugin.sozluk
		if s and obj.windowHandle == getattr(s, "listeHwnd", None) and obj.role == controlTypes.Role.LISTITEM:
			clsList.insert(0, SozlukOgesi)

	def _dinlePenceresi(self, yol=None):
		gui.mainFrame.prePopup()
		if not GlobalPlugin.dinle:
			d = GlobalPlugin.dosyaOkur
			GlobalPlugin.dinle = DinlePenceresi(
				gui.mainFrame,
				lambda: GlobalPlugin.dosyaOkur.dinlemeAyari() if GlobalPlugin.dosyaOkur else varsayilanOkuma(),
				d.belge if d and not yol else None,
			)
		GlobalPlugin.dinle.Show()
		GlobalPlugin.dinle.Raise()
		gui.mainFrame.postPopup()
		if yol:
			GlobalPlugin.dinle.belgeAc(yol)

	def _yardimiAc(self):
		"""The add-on's own help (doc/tr/readme.html), the one NVDA's add-on list opens, not a copy of it."""
		import os

		yol = None
		try:
			yol = addonHandler.getCodeAddon().getDocFilePath()
		except Exception:
			log.debugWarning("NetOkur: yardım dosyası eklentiden alınamadı", exc_info=True)
		if not yol or not os.path.isfile(yol):
			yol = os.path.join(ayarlar.KLASOR, "doc", "tr", "readme.html")
		try:
			os.startfile(yol)
		except OSError:
			log.error("NetOkur: yardım açılamadı", exc_info=True)
			ui.message("Yardım açılamadı.")

	@script(description="NetOkur ayarlarını açar")
	def script_ayarlar(self, gesture):
		wx.CallAfter(self._pencereAc)

	@script(description="NetOkur sözlüğünü açar")
	def script_sozluk(self, gesture):
		wx.CallAfter(self._sozlukPenceresi)

	def _ayarlariAc(self, olay):
		wx.CallAfter(self._pencereAc)

	def _pencereAc(self):
		if GlobalPlugin.pencere:
			GlobalPlugin.pencere.Raise()
			return
		gui.mainFrame.prePopup()
		GlobalPlugin.pencere = AyarlarPenceresi(gui.mainFrame)
		GlobalPlugin.pencere.Show()
		gui.mainFrame.postPopup()

	def _dosyaOkuruAc(self, olay):
		wx.CallAfter(self._dosyaOkurPenceresi)

	def _dosyaOkurPenceresi(self, dosyalar=None):
		# The window is kept while NVDA runs: a reading goes on when it is closed.
		gui.mainFrame.prePopup()
		if not GlobalPlugin.dosyaOkur:
			GlobalPlugin.dosyaOkur = DosyaOkurPenceresi(gui.mainFrame)
		GlobalPlugin.dosyaOkur.Show()
		GlobalPlugin.dosyaOkur.Raise()
		gui.mainFrame.postPopup()
		if dosyalar:
			# Read at once with the window's settings; the window shows the progress.
			GlobalPlugin.dosyaOkur.hizliOku(dosyalar)

	def _sozluguAc(self, olay):
		wx.CallAfter(self._sozlukPenceresi)

	def _sozlukPenceresi(self):
		if GlobalPlugin.sozluk:
			GlobalPlugin.sozluk.Raise()
			return
		gui.mainFrame.prePopup()
		GlobalPlugin.sozluk = SozlukPenceresi(gui.mainFrame)
		GlobalPlugin.sozluk.Show()
		gui.mainFrame.postPopup()

	def _hakkinda(self, olay):
		eklenti = addonHandler.getCodeAddon()
		metin = (
			"NetOkur, sürüm %s\n\n"
			"NetOkur seslerini NVDA'da kullanmanızı sağlar.\n\n"
			"Hazırlayan: Salih Eroğul\n"
			"Görüş, öneri ve sorunlarınızı saliherogul@gmail.com adresine yazabilirsiniz.\n\n"
			"NetOkur seslerini ve ses motorunu geliştiren Sestek'e, NetOkur'u geliştirmeme nazikçe izin verdikleri için "
			"Sestek yetkililerine içtenlikle teşekkür ederim."
		) % eklenti.version
		wx.CallAfter(gui.messageBox, metin, "NetOkur hakkında", wx.OK | wx.ICON_INFORMATION)

	@script(description="NetOkur ses yöneticisini açar")
	def script_sesYoneticisi(self, gesture):
		wx.CallAfter(sesYoneticisi.ac)

	def terminate(self):
		try:
			if self._baslangic.IsRunning():
				self._baslangic.Stop()
			if self._menuyuYenile in sesYoneticisi.degisince:
				sesYoneticisi.degisince.remove(self._menuyuYenile)
			if sesYoneticisi._pencere:
				sesYoneticisi._pencere.Destroy()
				sesYoneticisi._pencere = None
		except Exception:
			log.error("NetOkur: ses yöneticisi kapatılamadı", exc_info=True)
		try:
			if GlobalPlugin.pencere:
				GlobalPlugin.pencere.Destroy()
				GlobalPlugin.pencere = None
			if GlobalPlugin.dinle:
				GlobalPlugin.dinle.kapat()
			if GlobalPlugin.dosyaOkur:
				GlobalPlugin.dosyaOkur.kapat()
				GlobalPlugin.dosyaOkur = None
			if GlobalPlugin.sozluk:
				# NVDA is closing with the window open: the engine's lists are kept.
				try:
					GlobalPlugin.sozluk.motorKaydet()
				except Exception:
					log.error("NetOkur: motor sözlüğü kaydedilemedi", exc_info=True)
				GlobalPlugin.sozluk.Destroy()
				GlobalPlugin.sozluk = None
			if self._menuOgesi is not None:
				gui.mainFrame.sysTrayIcon.menu.Remove(self._menuOgesi)
				self._menuOgesi = None
		except Exception:
			log.error("NetOkur: menü kaldırılamadı", exc_info=True)
		super().terminate()
